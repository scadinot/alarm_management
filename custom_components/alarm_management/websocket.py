"""Commandes WebSocket ``alarm_management/*`` du panneau « Alarme ».

Toutes les commandes du panneau ont la source unique ``panneau``. Aucune
réponse ni trace ne contient de code ; l'état envoyé est celui
d'``etat_public`` et le journal n'a jamais d'entrée masquée (spec § 5.4).

``armer`` et ``desarmer`` demandent en plus le droit de contrôle Home Assistant
sur le panneau d'alarme de l'intégration (un administrateur l'a toujours).
"""
from __future__ import annotations

from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback

from .centrale import Centrale
from .const import CONF_ACTIF, CONF_MODES, DOMAIN
from .droits import peut_commander
from .machine import Mode
from .stockage import Entree

SOURCE_PANNEAU = "panneau"
LIMITE_JOURNAL = 500

PAS_DE_CENTRALE = "pas_de_centrale"
CAPTEURS_OUVERTS = "capteurs_ouverts"
ESSAI_REFUSE = "essai_refuse"
CAPTEUR_INCONNU = "capteur_inconnu"
REFUS = "refus"
NON_AUTORISE = websocket_api.ERR_UNAUTHORIZED  # « unauthorized », code de HA

# Messages des refus : jamais de code, seulement la raison.
MESSAGES = {
    "code_faux": "Code faux.",
    "bloque": "Trop de codes faux : le panneau est bloqué pour un moment.",
    "not_allowed": "Ce code permet la mise en marche, pas l'arrêt.",
    "code_requis": "Un code est nécessaire.",
    "mode_inactif": "Ce mode n'est pas activé.",
    "etat_incompatible": "L'alarme est déjà en marche ou déclenchée.",
    ESSAI_REFUSE: "Essai refusé : une vraie sirène est en cours.",
    CAPTEUR_INCONNU: "Capteur inconnu.",
    PAS_DE_CENTRALE: "Alarm Management n'est pas chargé.",
    NON_AUTORISE: "Votre compte n'a pas le droit de commander l'alarme.",
    REFUS: "Commande refusée.",
}

# Événement d'abonnement : plus aucune centrale ne tourne pour cette entrée.
INDISPONIBLE = {"disponible": False}
# États de passage (rechargement) : rien n'est envoyé.
_TRANSITOIRES = frozenset(
    {ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS}
)

# Le code est accepté tel quel (texte ou nombre) : une erreur de format sur ce
# champ renverrait sa valeur dans la réponse et dans la trace de HA.
CODE = vol.Any(None, vol.Coerce(str))


def _entree(hass: HomeAssistant) -> ConfigEntry[Centrale] | None:
    """Entrée unique chargée au moment de la commande."""
    for entree in hass.config_entries.async_loaded_entries(DOMAIN):
        return entree
    return None


def _etat(entree: ConfigEntry[Centrale]) -> dict[str, Any]:
    """`etat_public()` et les modes activés (boutons de marche du panneau)."""
    modes = entree.options.get(CONF_MODES, {})
    actifs = [m.value for m in Mode if modes.get(m.value, {}).get(CONF_ACTIF)]
    return {**entree.runtime_data.etat_public(), "modes_actifs": actifs}


def _ligne(entree: Entree) -> dict[str, Any]:
    """Ligne de journal envoyée : liste fermée de champs (ni masque ni alerte)."""
    return {
        "horodatage": entree.horodatage,
        "type": entree.type,
        "message": entree.message,
        "par": entree.par,
        "capteur": entree.capteur,
    }


def _erreur(connection: websocket_api.ActiveConnection, ident: int, raison: str) -> None:
    connection.send_error(ident, raison, MESSAGES.get(raison, MESSAGES[REFUS]))


def _refuser(
    connection: websocket_api.ActiveConnection, ident: int, centrale: Centrale
) -> None:
    """Renvoie le refus de la dernière commande (``centrale.dernier_refus``)."""
    refus = centrale.dernier_refus
    if refus is None:  # centrale arrêtée pendant la commande
        _erreur(connection, ident, PAS_DE_CENTRALE)
        return
    raison = refus["raison"]
    if raison == CAPTEURS_OUVERTS:
        noms = centrale.etat_public()["capteurs"]
        liste = ", ".join(noms.get(i, i) for i in refus["capteurs"])
        connection.send_error(ident, raison, f"Capteurs ouverts : {liste}.")
        return
    _erreur(connection, ident, raison if raison in MESSAGES else REFUS)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/etat"})
@callback
def ws_etat(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """État de la centrale."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    connection.send_result(msg["id"], _etat(entree))


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/abonner"})
@callback
def ws_abonner(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """État tout de suite, puis à chaque changement.

    L'abonnement suit l'entrée : à un rechargement, il passe à la nouvelle
    centrale et renvoie son état ; il prend fin à la fermeture de la connexion.
    Entrée déchargée, désactivée ou en erreur : un événement ``INDISPONIBLE``
    (le panneau n'affiche pas un état que plus rien ne surveille).
    """
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    ident = msg["id"]
    ecoute: list[CALLBACK_TYPE] = []

    @callback
    def envoyer() -> None:
        connection.send_message(websocket_api.event_message(ident, _etat(entree)))

    @callback
    def lacher() -> None:
        while ecoute:
            ecoute.pop()()

    @callback
    def suivre() -> None:
        lacher()
        if entree.state is ConfigEntryState.LOADED:
            ecoute.append(entree.runtime_data.ecouter(envoyer))
            envoyer()
        elif entree.state not in _TRANSITOIRES:
            connection.send_message(websocket_api.event_message(ident, INDISPONIBLE))

    ne_plus_suivre = entree.async_on_state_change(suivre)
    ecoute.append(entree.runtime_data.ecouter(envoyer))

    @callback
    def desabonner() -> None:
        ne_plus_suivre()
        lacher()

    connection.subscriptions[ident] = desabonner
    connection.send_result(ident)
    envoyer()


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/journal",
        vol.Optional("types"): [str],
        vol.Optional("limite", default=200): vol.All(
            int, vol.Range(min=1, max=LIMITE_JOURNAL)
        ),
    }
)
@callback
def ws_journal(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Journal, le plus récent d'abord ; jamais d'entrée masquée."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    types = set(msg["types"]) if "types" in msg else None
    lignes = entree.runtime_data.journal.lire(
        types=types, limite=msg["limite"], avec_masques=False
    )
    connection.send_result(msg["id"], [_ligne(e) for e in lignes])


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/armer",
        vol.Required("mode"): vol.In([m.value for m in Mode]),
        vol.Optional("code"): CODE,
        vol.Optional("forcer", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_armer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Mise en marche ; un code donné désigne son auteur."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    if not peut_commander(hass, connection.user, entree.entry_id):
        _erreur(connection, msg["id"], NON_AUTORISE)
        return
    centrale = entree.runtime_data
    if await centrale.async_armer(
        Mode(msg["mode"]),
        code=msg.get("code"),
        source=SOURCE_PANNEAU,
        forcer=msg["forcer"],
    ):
        connection.send_result(msg["id"])
    else:
        _refuser(connection, msg["id"], centrale)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/desarmer", vol.Required("code"): CODE}
)
@websocket_api.async_response
async def ws_desarmer(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Arrêt avec code (en plus du droit de contrôle)."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    if not peut_commander(hass, connection.user, entree.entry_id):
        _erreur(connection, msg["id"], NON_AUTORISE)
        return
    centrale = entree.runtime_data
    if await centrale.async_desarmer(code=msg["code"], source=SOURCE_PANNEAU):
        connection.send_result(msg["id"])
    else:
        _refuser(connection, msg["id"], centrale)


@websocket_api.websocket_command(
    {vol.Required("type"): f"{DOMAIN}/acquitter", vol.Required("code"): CODE}
)
@websocket_api.async_response
async def ws_acquitter(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Acquittement par code des alertes publiques ouvertes (jamais une
    contrainte : ruling 11, seule l'action ``acknowledge`` la ferme par code).

    Un code de contrainte répond comme le code normal de la même personne."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    if not peut_commander(hass, connection.user, entree.entry_id):
        _erreur(connection, msg["id"], NON_AUTORISE)
        return
    centrale = entree.runtime_data
    if await centrale.async_acquitter(msg["code"], SOURCE_PANNEAU, publiques=True):
        connection.send_result(msg["id"], {"ok": True})
    elif centrale.dernier_refus is not None:
        _refuser(connection, msg["id"], centrale)
    else:
        connection.send_result(msg["id"], {"ok": False})


@websocket_api.websocket_command(
    {
        vol.Required("type"): f"{DOMAIN}/exclure",
        vol.Required("capteur"): str,
        vol.Required("exclure"): bool,
    }
)
@websocket_api.require_admin
@websocket_api.async_response
async def ws_exclure(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Exclusion manuelle d'un capteur, ou réintégration (administrateur)."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    centrale = entree.runtime_data
    if msg["capteur"] not in centrale.etat_public()["capteurs"]:
        _erreur(connection, msg["id"], CAPTEUR_INCONNU)
        return
    await centrale.async_exclure(msg["capteur"], msg["exclure"])
    connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/essai_sirene"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_essai_sirene(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Essai de sirène de 2 s (administrateur)."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    if await entree.runtime_data.async_essai_sirene():
        connection.send_result(msg["id"])
    else:
        _erreur(connection, msg["id"], ESSAI_REFUSE)


@websocket_api.websocket_command({vol.Required("type"): f"{DOMAIN}/essai_chaine"})
@websocket_api.require_admin
@websocket_api.async_response
async def ws_essai_chaine(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Essai de la chaîne d'alerte vers le premier rang (administrateur)."""
    if (entree := _entree(hass)) is None:
        _erreur(connection, msg["id"], PAS_DE_CENTRALE)
        return
    connection.send_result(msg["id"], {"ok": entree.runtime_data.alerteur.essai(None)})


COMMANDES = (
    ws_etat,
    ws_abonner,
    ws_journal,
    ws_armer,
    ws_desarmer,
    ws_exclure,
    ws_essai_sirene,
    ws_acquitter,
    ws_essai_chaine,
)


@callback
def enregistrer_commandes(hass: HomeAssistant) -> None:
    """Déclare les commandes, une fois par instance (appelé depuis ``async_setup``)."""
    for commande in COMMANDES:
        websocket_api.async_register_command(hass, commande)
