"""Appels d'alerte et menu entrant par l'app ha-sip-ng (spec § 6, § 8, § 11).

Les commandes partent par ``hassio.addon_stdin`` (``dial``, ``hangup``), en
tâches suivies de l'entrée et dans l'ordre d'envoi (un ``hangup`` précède
toujours l'appel suivant, qui peut viser le même numéro). Un seul appel à la
fois (ha-sip-ng ignore un ``dial`` vers un numéro déjà en appel) : les autres
attendent dans une file triée par priorité de l'alerte puis par ordre
d'arrivée.

Chaque appel reçoit son webhook (``webhook_to_call``), enregistré pour sa
durée ; ses événements arrivent aussi sur le webhook global (configuration,
``call_direction == "outgoing"``), routés vers l'appel en cours. Les appels
sont corrélés par leur ``call_id`` (Call-ID SIP, propre à chaque appel) :
l'``internal_id`` de ha-sip-ng est l'URI appelée, la même d'un appel à
l'autre vers un même numéro, et ne sert qu'aux commandes. L'appel est lié au
``call_id`` de son premier événement (sur le global, seulement si son numéro
distant est celui de l'appel : 9 derniers chiffres ; un événement global sans
``call_id`` est ignoré) ; chaque événement (``call_id``, nom, touche) n'est
traité qu'une fois et ceux d'un appel terminé sont ignorés.

Issues rendues à l'Alerteur : touche 1 → ``sur_touche`` puis ``acquitte`` ;
``ring_timeout`` → ``sans_reponse`` ; ``call_disconnected`` sans touche 1 →
``sans_touche`` ; commande refusée ou app non configurée → ``echec``.
Raccrochage de sécurité à *sonnerie* + *durée maximale* (le ``timeout`` du
menu ne se déclenche jamais avec ``repeat_message``) : ``sans_touche`` si
l'appel a été décroché, ``sans_reponse`` sinon. Un raccrochage (sécurité,
annulation) ne libère la ligne qu'une fois le ``hangup`` accepté ou la fin
de l'appel reçue ; refusé, il est retenté (3 essais à 15 s) ; après le
dernier refus, la ligne est libérée, le journal dit « raccrochage
impossible » et l'appel reste dans l'instantané (``restes``), raccroché au
démarrage suivant. Aucun rappel n'est fait
pendant ``appeler`` ou ``annuler`` (l'Alerteur est alors en plein lot
d'effets). Le journal ne cite jamais un numéro en clair.

Appels entrants (``incoming_call`` sur le webhook global, § 8) : un appelant
connu (numéro d'une personne, 9 derniers chiffres) est décroché (``answer``,
``number`` = ``internal_id`` ; événements corrélés par son ``call_id``) sur un
menu en lecture seule (1 état, 5 informations, 0 raccrocher) dont les textes
sont lus au décroché ; un inconnu
n'est pas décroché (journal : ses 2 derniers chiffres seulement). Rien n'est
décroché pendant un appel d'alerte ni pendant un autre appel entrant. L'appel
entrant décroché retient la file jusqu'à sa fin (``call_disconnected``, sur
son webhook ou sur le global avec son ``call_id``, prise une seule fois) ou
jusqu'à son raccrochage de sécurité (*durée maximale d'appel entrant*).

Au déchargement (rechargement, désactivation, suppression), l'appel en cours
reçoit un ``hangup`` attendu, et un ``dial`` ou ``answer`` pas encore parti ne
part plus. Si ce raccrochage échoue, l'appel reste dans l'instantané (appel
d'alerte : son numéro ; appel entrant : son ``internal_id``) et reçoit un
``hangup`` au démarrage suivant, avant que la file parte (la ligne n'est
jamais tenue indéfiniment).
"""
from __future__ import annotations

import asyncio
import logging
import re
from collections import deque
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from functools import partial
from typing import Any
from uuid import uuid4

from aiohttp.web import Request

from homeassistant.components import webhook
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

PREFIXE_WEBHOOK = f"{DOMAIN}_appel_"
EVENEMENTS_APPEL = ("ring_timeout", "call_established", "dtmf_digit", "call_disconnected")
TOUCHE_ACQUITTER = "1"
MENU_TIMEOUT = 60
MESSAGE_ACQUITTE = "Alerte acquittée. Au revoir."
MESSAGE_ACCUEIL = (
    "Bonjour. Tapez 1 pour l'état de l'alarme, 5 pour les informations, 0 pour raccrocher."
)
MESSAGE_FIN = "Au revoir."
# Mémoire des appels terminés (leurs doublons tardifs sur le webhook global).
MEMOIRE = 200
# Après le raccrochage d'un appel dont l'identifiant est inconnu (aucun
# événement reçu), ses derniers événements peuvent encore arriver sur le
# webhook global : l'appel suivant n'y adopte aucun identifiant pendant ce
# délai (son propre webhook le lie quand même).
DELAI_ORPHELIN = 15
# Un ``incoming_call`` déjà vu (même ``call_id`` : doublon, fin tardive) est
# ignoré pendant ce délai ; au-delà, il est oublié.
DELAI_DOUBLON = 60
# Raccrochage de l'appel en cours au déchargement : attendu au plus ce délai.
DELAI_RACCROCHAGE_ARRET = 10
# Commandes qui ouvrent un appel : plus envoyées après l'arrêt.
COMMANDES_OUVRANTES = ("dial", "answer")
# Raccrochage refusé par l'app : essais au plus, et délai entre deux essais.
ESSAIS_RACCROCHAGE = 3
DELAI_NOUVEL_ESSAI = 15
# Appels restés ouverts (raccrochage impossible) gardés pour le démarrage suivant.
RESTES_MAX = 10
# Numéro distant d'un événement (webhook global), par ordre de préférence ;
# comparé au numéro composé sur ses derniers chiffres (0033…, +33…, 0…).
CHAMPS_NUMERO = ("parsed_remote_uri", "parsed_caller", "remote_uri")
CHIFFRES_COMPARES = 9


def _valide(ident: Any) -> Any:
    return ident if isinstance(ident, str | int) and not isinstance(ident, bool) else None


def _dialogue(donnees: Mapping[str, Any]) -> Any:
    """Identifiant de l'appel d'un événement : son ``call_id`` (Call-ID SIP,
    propre à chaque appel). L'``internal_id`` n'en est pas un : c'est l'URI de
    l'appel, réutilisée par les appels suivants vers le même numéro."""
    return _valide(donnees.get("call_id"))


def _chiffres(valeur: Any) -> str:
    """Chiffres d'un numéro ou de la partie utilisateur d'une URI SIP
    (``<sip:0033…@hôte:port>`` : l'hôte est écarté)."""
    if not isinstance(valeur, str | int) or isinstance(valeur, bool):
        return ""
    texte = str(valeur).partition("@")[0]
    return re.sub(r"\D", "", texte)


def numero_distant(donnees: Mapping[str, Any]) -> str:
    """Chiffres du premier champ de numéro distant renseigné ; vide sinon."""
    for champ in CHAMPS_NUMERO:
        if chiffres := _chiffres(donnees.get(champ)):
            return chiffres
    return ""


def meme_numero(distant: str, numero: str) -> bool:
    """Vrai si les 9 derniers chiffres de ``distant`` sont ceux de ``numero``."""
    compose = re.sub(r"\D", "", numero)
    return (
        len(distant) >= CHIFFRES_COMPARES
        and len(compose) >= CHIFFRES_COMPARES
        and distant[-CHIFFRES_COMPARES:] == compose[-CHIFFRES_COMPARES:]
    )


def masquer(numero: str) -> str:
    """Numéro masqué sauf ses 2 derniers chiffres (``••••••••01``)."""
    return "•" * max(len(numero) - 2, 0) + numero[-2:]


@dataclass(eq=False)
class _Appel:
    cle: str
    contact: str
    numero: str
    message: str
    priorite: int
    ordre: int
    webhook: str | None = None
    call_id: Any = None
    tentative: int | None = None  # rendue avec l'issue (spec : entrée des prévenus)
    raccrochage: bool = False  # hangup demandé : seule sa fin compte encore
    decroche: bool = False
    acquitte: bool = False
    issue: bool = False  # issue rendue à l'Alerteur
    vus: set[tuple[Any, Any, Any]] = field(default_factory=set)  # événements traités


@dataclass(eq=False)
class _Entrant:
    """Appel entrant décroché (menu en lecture seule)."""

    internal_id: Any  # pour ``answer`` et ``hangup``
    call_id: Any  # pour la corrélation des événements
    nom: str
    webhook: str
    raccrochage: bool = False  # hangup de sécurité demandé


class TelephoneSip:
    """Appels sortants d'alerte et appels entrants (menu) par ha-sip-ng."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        *,
        slug: str,
        domaine: str,
        compte: int,
        webhook_global: str,
        sonnerie: int,
        duree_max: int,
        duree_entrant: int,
        sur_touche: Callable[[str, str], None],
        sur_issue: Callable[[str, str, str, int | None], None],
        journaliser: Callable[[str, str | None], None],
        appelants: Callable[[], Mapping[str, str]],
        texte_etat: Callable[[], str],
        texte_informations: Callable[[], str],
        sur_changement: Callable[[], None] | None = None,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._slug = slug
        self._domaine = domaine
        self._compte = compte
        self._webhook_global = webhook_global
        self._sonnerie = sonnerie
        self._duree_max = duree_max
        self._duree_entrant = duree_entrant
        self._sur_touche = sur_touche
        self._sur_issue = sur_issue
        self._journaliser = journaliser
        self._sur_changement = sur_changement
        self._appelants = appelants
        self._texte_etat = texte_etat
        self._texte_informations = texte_informations
        self._entrant: _Entrant | None = None
        self._securite_entrant: CALLBACK_TYPE | None = None
        self._entrants_vus: dict[Any, float] = {}  # call_id → instant (DELAI_DOUBLON)
        self._file: list[_Appel] = []
        self._en_cours: _Appel | None = None
        self._ordre = 0
        self._securite: CALLBACK_TYPE | None = None
        self._webhooks: set[str] = set()
        self._termines: deque[Any] = deque(maxlen=MEMOIRE)
        self._orphelin_jusqu_a = 0.0  # voir DELAI_ORPHELIN
        # Appels dont le raccrochage a échoué : raccrochés au démarrage suivant.
        self._restes: deque[dict[str, Any]] = deque(maxlen=RESTES_MAX)
        # Les commandes partent une à une, dans l'ordre.
        self._verrou = asyncio.Lock()
        self._demarre = False
        self._arrete = False

    # ------------------------------------------------------ démarrage, arrêt

    async def async_demarrer(self, appel_en_cours: Mapping[str, Any] | None) -> None:
        """Webhook global ; un appel noté en cours avant l'arrêt est raccroché
        (la ligne est libre) ; puis la file part."""
        if self._webhook_global:
            self._enregistrer(self._webhook_global, "ha-sip-ng", self._async_webhook_global)
        try:
            if isinstance(appel_en_cours, Mapping):
                await self._async_raccrocher_restaure(appel_en_cours)
                restes = appel_en_cours.get("restes")
                for reste in restes if isinstance(restes, list) else []:
                    if isinstance(reste, Mapping):
                        await self._async_raccrocher_restaure(reste)
        finally:
            # Même si le journal échoue, la file part.
            self._demarre = True
            self._suivant()

    async def _async_raccrocher_restaure(self, appel_en_cours: Mapping[str, Any]) -> None:
        """``hangup`` de l'appel noté en cours avant l'arrêt ; « raccroché »
        seulement si la commande est passée (jamais de numéro en clair)."""
        if (entrant := _valide(appel_en_cours.get("entrant"))) is not None:
            if (dialogue := _valide(appel_en_cours.get("dialogue"))) is not None:
                # Un incoming_call tardif de cet appel ne sera pas décroché.
                self._noter_vu(dialogue)
            reussi = await self._async_commande(self._commande_entrante("hangup", entrant))
            self._journaliser(
                "Appel entrant interrompu par le redémarrage, "
                + ("raccroché" if reussi else "raccrochage impossible"),
                None,
            )
            return
        numero = appel_en_cours.get("numero")
        cle = appel_en_cours.get("cle")
        if not isinstance(numero, str) or not numero:
            return
        self._noter_orphelin()
        reussi = await self._async_commande(self._commande("hangup", numero))
        if isinstance(cle, str) and cle:
            issue = "raccroché" if reussi else "raccrochage impossible"
            self._journaliser(
                f"Appel interrompu par le redémarrage, {issue} ({masquer(numero)})", cle
            )

    async def async_arreter(self) -> None:
        """Webhooks désenregistrés, minuteries annulées, puis l'appel en cours
        raccroché : une désactivation ou une suppression n'a pas de démarrage
        suivant pour le faire, et le menu (``repeat_message``) n'expire jamais.
        Un ``dial`` ou ``answer`` pas encore parti ne part plus. Si le
        raccrochage échoue, l'appel reste dans l'instantané (raccroché au
        prochain démarrage)."""
        if self._arrete:
            return
        self._arrete = True
        self._annuler_securite()
        self._annuler_securite_entrant()
        for ident in self._webhooks:
            webhook.async_unregister(self._hass, ident)
        self._webhooks.clear()
        await self._async_raccrocher_a_l_arret()

    async def _async_raccrocher_a_l_arret(self) -> None:
        appel, entrant = self._en_cours, self._entrant
        if appel is not None:
            commande = self._commande("hangup", appel.numero)
        elif entrant is not None:
            commande = self._commande_entrante("hangup", entrant.internal_id)
        else:
            return
        try:
            async with asyncio.timeout(DELAI_RACCROCHAGE_ARRET):
                reussi = await self._async_commande(commande)
        except TimeoutError:
            reussi = False
        if not reussi:
            return  # gardé dans l'instantané : raccroché au prochain démarrage
        self._en_cours = None
        self._entrant = None
        if appel is not None:
            message = (
                "Appel interrompu par l'arrêt de l'intégration, raccroché "
                f"({masquer(appel.numero)})"
            )
            cle: str | None = appel.cle
        else:
            message = "Appel entrant interrompu par l'arrêt de l'intégration, raccroché"
            cle = None
        try:
            self._journaliser(message, cle)
        except Exception:  # noqa: BLE001 - le déchargement va au bout
            _LOGGER.exception("Journal du raccrochage à l'arrêt en échec")

    # ------------------------------------------------------------- lecture

    @property
    def occupe(self) -> bool:
        return self._en_cours is not None

    def instantane(self) -> dict[str, Any] | None:
        """Appel en cours, raccroché au prochain démarrage : l'appel d'alerte
        (``numero``, ``cle``, ``contact``, forme inchangée depuis la 0.2.0) ou
        l'appel entrant décroché (``entrant`` : son ``internal_id``, ``dialogue`` :
        son ``call_id``) ; ``restes`` : les appels dont le raccrochage a échoué,
        sous la même forme."""
        instantane: dict[str, Any] = {}
        appel = self._en_cours
        if appel is not None:
            instantane = {"numero": appel.numero, "cle": appel.cle, "contact": appel.contact}
        elif self._entrant is not None:
            instantane = {"entrant": self._entrant.internal_id, "dialogue": self._entrant.call_id}
        if self._restes:
            instantane["restes"] = [dict(r) for r in self._restes]
        return instantane or None

    # ------------------------------------------------------------- file

    @callback
    def appeler(
        self,
        cle: str,
        contact: str,
        numero: str,
        message: str,
        priorite: int,
        tentative: int | None = None,
    ) -> None:
        if self._arrete:
            return
        self._ordre += 1
        self._file.append(
            _Appel(cle, contact, numero, message, priorite, self._ordre, tentative=tentative)
        )
        self._file.sort(key=lambda a: (a.priorite, a.ordre))
        self._suivant()

    @callback
    def annuler(self, cle: str, contact: str | None = None) -> None:
        """Retire de la file les appels de l'alerte (d'un contact, ou de tous) ;
        l'appel en cours est raccroché, sauf s'il vient d'acquitter (son au
        revoir n'est pas coupé). Aucune issue rendue."""

        def vise(appel: _Appel) -> bool:
            return appel.cle == cle and (contact is None or appel.contact == contact)

        self._file = [a for a in self._file if not vise(a)]
        appel = self._en_cours
        if (
            appel is not None
            and vise(appel)
            and not appel.acquitte
            and not appel.raccrochage
            and not self._arrete
        ):
            self._raccrocher(appel)
            self._journaliser(f"Appel vers {masquer(appel.numero)} raccroché : annulé", cle)

    def _suivant(self) -> None:
        """Compose l'appel suivant si la ligne est libre (ni appel d'alerte,
        ni appel entrant décroché)."""
        if (
            not self._demarre
            or self._arrete
            or self._en_cours is not None
            or self._entrant is not None
            or not self._file
        ):
            return
        appel = self._file.pop(0)
        self._en_cours = appel
        if self._slug:
            appel.webhook = f"{PREFIXE_WEBHOOK}{uuid4().hex}"
            self._enregistrer(appel.webhook, "Appel d'alerte", self._async_webhook_appel)
            self._securite = async_call_later(
                self._hass, self._sonnerie + self._duree_max, self._raccrochage_securite
            )
        self._entry.async_create_task(
            self._hass, self._async_composer(appel), f"{DOMAIN} appel", eager_start=False
        )
        self._changement()

    def _liberer(self, appel: _Appel) -> None:
        """Ligne libre : webhook de l'appel retiré, appel suivant."""
        self._annuler_securite()
        if appel.webhook is not None:
            webhook.async_unregister(self._hass, appel.webhook)
            self._webhooks.discard(appel.webhook)
        if appel.call_id is not None:
            self._termines.append(appel.call_id)
        if self._en_cours is appel:
            self._en_cours = None
        self._suivant()
        self._changement()

    def _raccrocher(self, appel: _Appel) -> None:
        """``hangup`` ; la ligne n'est libérée qu'une fois la commande acceptée
        (ou la fin de l'appel reçue). Ses autres événements ne comptent plus."""
        appel.raccrochage = True
        self._annuler_securite()
        self._essai_raccrochage(appel, 1)
        self._changement()

    @callback
    def _essai_raccrochage(self, appel: _Appel, essai: int, _instant: Any = None) -> None:
        self._securite = None
        if self._arrete or self._en_cours is not appel:
            return  # fin reçue entre-temps, ou arrêt (qui raccroche lui-même)
        self._entry.async_create_task(
            self._hass,
            self._async_raccrocher(appel, essai),
            f"{DOMAIN} raccrochage",
            eager_start=False,
        )

    async def _async_raccrocher(self, appel: _Appel, essai: int) -> None:
        reussi = await self._async_commande(self._commande("hangup", appel.numero))
        if self._arrete or self._en_cours is not appel:
            return
        if not reussi and essai < ESSAIS_RACCROCHAGE:
            self._securite = async_call_later(
                self._hass, DELAI_NOUVEL_ESSAI, partial(self._essai_raccrochage, appel, essai + 1)
            )
            return
        if not reussi:
            self._restes.append({"numero": appel.numero, "cle": appel.cle})
            self._journaliser(
                f"Raccrochage impossible de l'appel vers {masquer(appel.numero)}", appel.cle
            )
        if appel.call_id is None:
            self._noter_orphelin()
        self._liberer(appel)

    def _issue(self, appel: _Appel, issue: str) -> None:
        """Une seule issue par appel, rendue après la libération de la ligne."""
        if appel.issue:
            return
        appel.issue = True
        self._sur_issue(appel.cle, appel.contact, issue, appel.tentative)

    # ------------------------------------------------------------ commandes

    def _sip(self, numero: str) -> str:
        return f"sip:{numero}@{self._domaine}"

    def _commande(self, commande: str, numero: str) -> dict[str, Any]:
        return {"addon": self._slug, "input": {"command": commande, "number": self._sip(numero)}}

    def _dial(self, appel: _Appel) -> dict[str, Any]:
        donnees = self._commande("dial", appel.numero)
        donnees["input"].update(
            {
                "ring_timeout": self._sonnerie,
                "sip_account": self._compte,
                "webhook_to_call": {nom: appel.webhook for nom in EVENEMENTS_APPEL},
                "menu": {
                    "id": "alerte",
                    "message": appel.message,
                    "language": "fr-FR",
                    "timeout": MENU_TIMEOUT,
                    "post_action": "repeat_message",
                    "choices": {
                        TOUCHE_ACQUITTER: {
                            "id": "acquitte",
                            "message": MESSAGE_ACQUITTE,
                            "post_action": "hangup",
                        }
                    },
                },
            }
        )
        return donnees

    def _commande_entrante(self, commande: str, internal_id: Any) -> dict[str, Any]:
        """Commande sur un appel entrant : ``number`` = son ``internal_id``."""
        return {"addon": self._slug, "input": {"command": commande, "number": internal_id}}

    def _answer(self, entrant: _Entrant) -> dict[str, Any]:
        """Décroché sur le menu en lecture seule (textes lus maintenant)."""
        donnees = self._commande_entrante("answer", entrant.internal_id)
        donnees["input"].update(
            {
                "webhook_to_call": {"call_disconnected": entrant.webhook},
                "menu": {
                    "id": "accueil",
                    "message": MESSAGE_ACCUEIL,
                    "language": "fr-FR",
                    "timeout": MENU_TIMEOUT,
                    "post_action": "repeat_message",
                    "choices": {
                        "1": {
                            "id": "etat",
                            "message": self._texte_etat(),
                            "post_action": "return",
                        },
                        "5": {
                            "id": "informations",
                            "message": self._texte_informations(),
                            "post_action": "return",
                        },
                        "0": {"id": "fin", "message": MESSAGE_FIN, "post_action": "hangup"},
                    },
                },
            }
        )
        return donnees

    async def _async_commande(self, donnees: dict[str, Any]) -> bool:
        """Envoi à l'app (dans l'ordre) ; faux si l'app n'est pas configurée
        ou si le service est absent ou en erreur. La trace ne cite ni le
        numéro ni l'alerte."""
        if not self._slug:
            _LOGGER.warning("Appel d'alerte impossible : app ha-sip-ng non configurée")
            return False
        async with self._verrou:
            if self._arrete and donnees["input"]["command"] in COMMANDES_OUVRANTES:
                return False  # déchargée pendant l'attente : aucun appel ouvert
            try:
                await self._hass.services.async_call(
                    "hassio", "addon_stdin", donnees, blocking=True
                )
            except Exception as err:  # noqa: BLE001 - service absent ou en erreur
                _LOGGER.warning(
                    "Commande %s à ha-sip-ng en échec (%s)",
                    donnees["input"]["command"],
                    type(err).__name__,
                )
                return False
        return True

    async def _async_composer(self, appel: _Appel) -> None:
        if await self._async_commande(self._dial(appel)):
            return
        if self._arrete or self._en_cours is not appel:
            return
        self._liberer(appel)
        self._issue(appel, "echec")

    # ------------------------------------------------------------ minuterie

    @callback
    def _raccrochage_securite(self, _instant: datetime) -> None:
        self._securite = None
        appel = self._en_cours
        if appel is None or self._arrete:
            return
        self._raccrocher(appel)
        self._journaliser(
            f"Raccrochage de sécurité de l'appel vers {masquer(appel.numero)}", appel.cle
        )
        self._issue(appel, "sans_touche" if appel.decroche else "sans_reponse")

    def _annuler_securite(self) -> None:
        if self._securite is not None:
            self._securite()
            self._securite = None

    @callback
    def _raccrochage_securite_entrant(self, _instant: datetime) -> None:
        self._securite_entrant = None
        entrant = self._entrant
        if entrant is None or self._arrete or entrant.raccrochage:
            return
        entrant.raccrochage = True
        self._journaliser(f"Raccrochage de sécurité de l'appel entrant de {entrant.nom}", None)
        self._essai_raccrochage_entrant(entrant, 1)

    @callback
    def _essai_raccrochage_entrant(
        self, entrant: _Entrant, essai: int, _instant: Any = None
    ) -> None:
        self._securite_entrant = None
        if self._arrete or self._entrant is not entrant:
            return
        # La ligne reste prise jusqu'au hangup accepté : il part avant l'appel
        # d'alerte qui l'attendait.
        self._entry.async_create_task(
            self._hass,
            self._async_raccrocher_entrant(entrant, essai),
            f"{DOMAIN} raccrochage",
            eager_start=False,
        )

    async def _async_raccrocher_entrant(self, entrant: _Entrant, essai: int) -> None:
        reussi = await self._async_commande(
            self._commande_entrante("hangup", entrant.internal_id)
        )
        if self._arrete or self._entrant is not entrant:
            return
        if not reussi and essai < ESSAIS_RACCROCHAGE:
            self._securite_entrant = async_call_later(
                self._hass,
                DELAI_NOUVEL_ESSAI,
                partial(self._essai_raccrochage_entrant, entrant, essai + 1),
            )
            return
        if not reussi:
            self._restes.append({"entrant": entrant.internal_id, "dialogue": entrant.call_id})
            self._journaliser(
                f"Raccrochage impossible de l'appel entrant de {entrant.nom}", None
            )
        self._liberer_entrant(entrant)

    def _annuler_securite_entrant(self) -> None:
        if self._securite_entrant is not None:
            self._securite_entrant()
            self._securite_entrant = None

    # ------------------------------------------------------------ webhooks

    def _enregistrer(self, ident: str, nom: str, gestionnaire: Any) -> None:
        try:
            webhook.async_register(
                self._hass,
                DOMAIN,
                nom,
                ident,
                gestionnaire,
                local_only=True,
                allowed_methods=["POST"],
            )
        except ValueError:
            _LOGGER.error("Webhook déjà utilisé par ailleurs : %s", nom)
            return
        self._webhooks.add(ident)

    @staticmethod
    async def _async_lire(request: Request) -> dict[str, Any] | None:
        try:
            donnees = await request.json()
        except ValueError:
            return None
        return donnees if isinstance(donnees, dict) else None

    async def _async_webhook_appel(
        self, _hass: HomeAssistant, ident: str, request: Request
    ) -> None:
        """Webhook d'un appel : tout ce qu'il reçoit appartient à cet appel."""
        donnees = await self._async_lire(request)
        appel = self._en_cours
        if donnees is None or appel is None or appel.webhook != ident or self._arrete:
            return
        if (dialogue := _dialogue(donnees)) is not None:
            appel.call_id = dialogue  # ce webhook fait foi
        self._traiter(appel, donnees)

    async def _async_webhook_entrant(
        self, _hass: HomeAssistant, ident: str, request: Request
    ) -> None:
        """Webhook d'un appel entrant décroché : sa fin libère la ligne."""
        donnees = await self._async_lire(request)
        entrant = self._entrant
        if donnees is None or entrant is None or entrant.webhook != ident or self._arrete:
            return
        if donnees.get("event") == "call_disconnected":
            self._liberer_entrant(entrant)

    async def _async_webhook_global(
        self, _hass: HomeAssistant, _ident: str, request: Request
    ) -> None:
        """Webhook global : appels sortants routés vers l'appel en cours,
        appels entrants vers le menu."""
        donnees = await self._async_lire(request)
        if donnees is None or self._arrete:
            return
        direction = donnees.get("call_direction")
        if direction == "outgoing":
            appel = self._en_cours
            dialogue = _dialogue(donnees)
            if appel is None or dialogue is None:
                return  # sans call_id, rien ne le rattache à l'appel en cours
            if appel.call_id is None:
                if dialogue in self._termines:
                    return  # doublon tardif d'un appel terminé
                if self._maintenant() < self._orphelin_jusqu_a:
                    return  # peut-être l'appel raccroché sans identifiant connu
                if not meme_numero(numero_distant(donnees), appel.numero):
                    # Un autre appel sortant (autre automatisation, ancien
                    # appel resté actif), ou sans numéro lisible : au pire,
                    # l'appel finit par le raccrochage de sécurité.
                    return
                appel.call_id = dialogue  # premier événement de l'appel
            elif appel.call_id != dialogue:
                return  # un autre appel (ou un appel précédent vers le même numéro)
            self._traiter(appel, donnees)
        elif direction == "incoming":
            self._evenement_entrant(donnees)

    # ------------------------------------------------------ appels entrants

    def _evenement_entrant(self, donnees: dict[str, Any]) -> None:
        """Événement d'un appel entrant reçu sur le webhook global : corrélé
        par son ``call_id`` ; l'``internal_id`` sert aux commandes (``answer``
        et ``hangup``)."""
        dialogue = _dialogue(donnees)
        if dialogue is None:
            return  # sans call_id, rien ne le distingue d'un autre appel
        if donnees.get("event") == "incoming_call":
            ident = _valide(donnees.get("internal_id"))
            if ident is not None:  # sans lui, ni décroché ni raccrochage possibles
                self._appel_entrant(ident, dialogue, donnees)
            return
        entrant = self._entrant
        if (
            donnees.get("event") == "call_disconnected"
            and entrant is not None
            and entrant.call_id == dialogue
        ):
            self._liberer_entrant(entrant)

    def _appel_entrant(self, ident: Any, dialogue: Any, donnees: dict[str, Any]) -> None:
        """Décroche un appelant connu si la ligne est libre ; un inconnu est
        refusé (inscrit une fois)."""
        if self._deja_vu(dialogue) or (
            self._entrant is not None and self._entrant.call_id == dialogue
        ):
            return  # doublon, ou appel déjà traité
        numero = numero_distant(donnees)
        nom = self._appelant(numero)
        if nom is None:
            self._noter_vu(dialogue)
            fin = f"…{numero[-2:]}" if len(numero) >= 2 else "numéro masqué"
            self._journaliser(f"Appel entrant refusé ({fin})", None)
            return
        if self._en_cours is not None or self._entrant is not None or not self._slug:
            # Ligne prise : pas de décroché, ni plus tard (un doublon arrivé
            # après la libération viserait un appel peut-être fini).
            self._noter_vu(dialogue)
            return
        entrant = _Entrant(ident, dialogue, nom, f"{PREFIXE_WEBHOOK}{uuid4().hex}")
        commande = self._answer(entrant)  # textes lus avant de prendre la ligne
        self._entrant = entrant
        self._enregistrer(entrant.webhook, "Appel entrant", self._async_webhook_entrant)
        self._securite_entrant = async_call_later(
            self._hass, self._duree_entrant, self._raccrochage_securite_entrant
        )
        self._entry.async_create_task(
            self._hass,
            self._async_decrocher(entrant, commande),
            f"{DOMAIN} décroché",
            eager_start=False,
        )
        self._journaliser(f"Appel entrant de {nom}", None)
        self._changement()  # persisté : raccroché au prochain démarrage

    def _appelant(self, numero: str) -> str | None:
        """Nom de la personne dont le numéro est ``numero`` (9 derniers chiffres)."""
        for telephone, nom in self._appelants().items():
            if meme_numero(numero, telephone):
                return nom
        return None

    async def _async_decrocher(self, entrant: _Entrant, commande: dict[str, Any]) -> None:
        if await self._async_commande(commande):
            return
        # Décroché impossible : la file n'attend pas le raccrochage de sécurité.
        if not self._arrete and self._entrant is entrant:
            self._liberer_entrant(entrant)

    def _liberer_entrant(self, entrant: _Entrant) -> None:
        """Fin de l'appel entrant (une seule fois) : webhook retiré, minuterie
        annulée, la file reprend."""
        if self._entrant is not entrant:
            return
        self._annuler_securite_entrant()
        webhook.async_unregister(self._hass, entrant.webhook)
        self._webhooks.discard(entrant.webhook)
        self._noter_vu(entrant.call_id)
        self._entrant = None
        self._suivant()
        self._changement()

    # ----------------------------------------------------------- événements

    def _traiter(self, appel: _Appel, donnees: dict[str, Any]) -> None:
        """Événement de l'appel en cours, traité une seule fois (le même arrive
        sur son webhook et sur le global, ou réessayé par ha-sip-ng)."""
        nom = donnees.get("event")
        touche = donnees.get("digit")
        cle_evenement = (_dialogue(donnees), nom, touche)
        if cle_evenement in appel.vus:
            return
        appel.vus.add(cle_evenement)
        if appel.raccrochage:
            # Raccrochage demandé (issue déjà rendue, ou appel annulé) : seule
            # la fin de l'appel compte, elle libère la ligne.
            if nom in ("ring_timeout", "call_disconnected"):
                self._liberer(appel)
            return
        match nom:
            case "call_established":
                appel.decroche = True
            case "dtmf_digit":
                appel.decroche = True
                if str(touche) == TOUCHE_ACQUITTER and not appel.acquitte:
                    # Noté avant le rappel : l'acquittement annule les appels
                    # de l'alerte, sans couper ce message d'au revoir.
                    appel.acquitte = True
                    self._sur_touche(appel.cle, appel.contact)
                    self._issue(appel, "acquitte")
            case "ring_timeout":
                self._liberer(appel)
                self._issue(appel, "sans_reponse")
            case "call_disconnected":
                self._liberer(appel)
                self._issue(appel, "sans_touche")

    def _deja_vu(self, dialogue: Any) -> bool:
        instant = self._entrants_vus.get(dialogue)
        return instant is not None and self._maintenant() - instant < DELAI_DOUBLON

    def _noter_vu(self, dialogue: Any) -> None:
        """Appel entrant traité (refusé, ignoré ou fini) ; les anciens sont oubliés."""
        maintenant = self._maintenant()
        self._entrants_vus = {
            i: t for i, t in self._entrants_vus.items() if maintenant - t < DELAI_DOUBLON
        }
        self._entrants_vus[dialogue] = maintenant

    def _noter_orphelin(self) -> None:
        self._orphelin_jusqu_a = self._maintenant() + DELAI_ORPHELIN

    @staticmethod
    def _maintenant() -> float:
        return dt_util.utcnow().timestamp()

    def _changement(self) -> None:
        if self._sur_changement is not None:
            self._sur_changement()
