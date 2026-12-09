"""Actions ``alarm_management.*`` et refus levés vers l'utilisateur.

Aucun message d'erreur ne contient de code : seule la raison du refus est traduite.
Un appel fait par un utilisateur demande le droit de contrôle sur le panneau
d'alarme (un administrateur l'a toujours) ; un appel sans utilisateur
(automatisation, script, système) passe.
"""
from __future__ import annotations

from typing import NoReturn

import voluptuous as vol
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import config_validation as cv

from .centrale import Centrale
from .const import DOMAIN
from .droits import peut_commander
from .machine import Mode

SOURCE_SERVICE = "service"

MODES_ACTION = {
    "away": Mode.ABSENT,
    "night": Mode.NUIT,
    "vacation": Mode.VACANCES,
}

SCHEMA_ARM = vol.Schema(
    {
        vol.Required("mode"): vol.In(list(MODES_ACTION)),
        vol.Optional("code"): cv.string,
        vol.Optional("force", default=False): cv.boolean,
        vol.Optional("skip_delay", default=False): cv.boolean,
    }
)
SCHEMA_DISARM = vol.Schema({vol.Required("code"): cv.string})
SCHEMA_ACKNOWLEDGE = vol.Schema({vol.Required("code"): cv.string})
SCHEMA_TEST_ALERT_CHAIN = vol.Schema({vol.Optional("personne"): cv.string})
SCHEMA_VIDE = vol.Schema({})

_RAISONS = frozenset(
    {
        "code_faux",
        "bloque",
        "not_allowed",
        "code_requis",
        "capteurs_ouverts",
        "mode_inactif",
        "etat_incompatible",
        "passer_delai",
    }
)


def lever_refus(centrale: Centrale) -> NoReturn:
    """Lève le refus de la dernière commande (``centrale.dernier_refus``)."""
    refus = centrale.dernier_refus or {}
    raison = refus.get("raison")
    noms = centrale.etat_public()["capteurs"]
    capteurs = ", ".join(noms.get(i, i) for i in refus.get("capteurs", []))
    raise ServiceValidationError(
        translation_domain=DOMAIN,
        translation_key=f"refus_{raison}" if raison in _RAISONS else "refus_inconnu",
        translation_placeholders={"capteurs": capteurs},
    )


def lever_essai_refuse() -> NoReturn:
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="essai_refuse")


def _lever(cle: str) -> NoReturn:
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key=cle)


async def _centrale(hass: HomeAssistant, appel: ServiceCall) -> Centrale:
    """Centrale de l'entrée unique, chargée au moment de l'appel, après le
    contrôle du droit de l'utilisateur appelant (s'il y en a un)."""
    for entree in hass.config_entries.async_loaded_entries(DOMAIN):
        if (user_id := appel.context.user_id) is not None:
            utilisateur = await hass.auth.async_get_user(user_id)
            if utilisateur is None:
                raise UnknownUser(context=appel.context, permission=POLICY_CONTROL)
            if not peut_commander(hass, utilisateur, entree.entry_id):
                raise Unauthorized(context=appel.context, permission=POLICY_CONTROL)
        return entree.runtime_data
    raise ServiceValidationError(translation_domain=DOMAIN, translation_key="pas_de_centrale")


def enregistrer_actions(hass: HomeAssistant) -> None:
    """Déclare les actions, une fois par instance (appelé depuis ``async_setup``)."""

    async def armer(appel: ServiceCall) -> None:
        centrale = await _centrale(hass, appel)
        ok = await centrale.async_armer(
            MODES_ACTION[appel.data["mode"]],
            code=appel.data.get("code"),
            source=SOURCE_SERVICE,
            forcer=appel.data["force"],
            sans_delai=appel.data["skip_delay"],
        )
        if not ok:
            lever_refus(centrale)

    async def desarmer(appel: ServiceCall) -> None:
        centrale = await _centrale(hass, appel)
        if not await centrale.async_desarmer(code=appel.data["code"], source=SOURCE_SERVICE):
            lever_refus(centrale)

    async def passer_delai(appel: ServiceCall) -> None:
        centrale = await _centrale(hass, appel)
        if not await centrale.async_passer_delai():
            lever_refus(centrale)

    async def essai_sirene(appel: ServiceCall) -> None:
        if not await (await _centrale(hass, appel)).async_essai_sirene():
            lever_essai_refuse()

    async def acquitter(appel: ServiceCall) -> None:
        centrale = await _centrale(hass, appel)
        if await centrale.async_acquitter(appel.data["code"], SOURCE_SERVICE):
            return
        if centrale.dernier_refus:
            lever_refus(centrale)
        _lever("rien_a_acquitter")

    async def essai_chaine(appel: ServiceCall) -> None:
        centrale = await _centrale(hass, appel)
        cible = None
        if (nom := appel.data.get("personne", "").strip()):
            cible = next((p for p in centrale.personnes if p.nom == nom), None)
            if cible is None:
                _lever("personne_inconnue")
        if not centrale.alerteur.essai(cible):
            _lever("essai_impossible")

    hass.services.async_register(DOMAIN, "arm", armer, schema=SCHEMA_ARM)
    hass.services.async_register(DOMAIN, "disarm", desarmer, schema=SCHEMA_DISARM)
    hass.services.async_register(DOMAIN, "skip_delay", passer_delai, schema=SCHEMA_VIDE)
    hass.services.async_register(DOMAIN, "test_siren", essai_sirene, schema=SCHEMA_VIDE)
    hass.services.async_register(DOMAIN, "acknowledge", acquitter, schema=SCHEMA_ACKNOWLEDGE)
    hass.services.async_register(
        DOMAIN, "test_alert_chain", essai_chaine, schema=SCHEMA_TEST_ALERT_CHAIN
    )
