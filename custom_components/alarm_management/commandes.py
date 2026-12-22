"""Commandes : clavier ZHA, télécommandes, ancienne centrale, panique (spec §§ 5.5, 6).

- **Clavier** : commandes ``arm`` (mode demandé, code saisi) et ``panic`` /
  ``emergency`` / ``fire`` reçues en ``zha_event`` ; le code est toujours une
  chaîne et c'est la centrale qui le vérifie (source ``clavier:<ieee>``, jamais
  bloquée ; le nom du clavier est l'auteur affiché). Retour d'état : quand le panneau ZHA et son code maître sont
  renseignés, chaque nouvel état stable de la centrale est renvoyé au panneau.
  ZHA republie ce renvoi comme une commande du clavier portant le code maître :
  une trame ``arm`` au code maître est donc toujours ignorée, jamais vérifiée
  ni comptée (pas de boucle, pas de code faux) ; l'écho ``panic`` d'un
  ``alarm_trigger`` est attendu pendant l'appel et 5 s après sa fin. Un appel
  de renvoi est borné à 10 s ; au-delà, l'écho n'est plus attendu. Un renvoi
  en échec (erreur, délai, panneau ZHA absent ou indisponible) n'est pas tenu pour reçu : le même état est renvoyé à la
  notification suivante de la centrale. En rodage,
  le déclenchement n'est pas renvoyé (``alarm_trigger`` ferait sonner le
  clavier) ; les autres états le sont.
  Les renvois vers un même clavier passent l'un après l'autre (dans leur
  tâche) ; un renvoi devenu périmé avant son tour n'est pas envoyé.
  ZHA traitant aussi chaque trame du clavier, toute trame qui n'est pas un
  écho est suivie d'un renvoi de l'état courant, refus compris.
- **Télécommande** : bouton d'une entité ``event`` (nouvel horodatage) ou
  commande ``zha_event`` d'un appareil. Marche sans code ; arrêt seulement avec
  « arrêt autorisé » ; panique toujours. Une télécommande d'alarme (IAS ACE)
  envoie la même commande ``arm`` pour tous ses boutons : le bouton est alors
  ``arm:<mode>`` (``arm:Disarm``). Si aucun bouton n'est associé, ceux d'une
  télécommande d'alarme sont reconnus d'office. ZHA republie aussi en ``arm``
  les commandes données à son propre panneau : une trame dont le code n'est pas
  vide ne vient pas d'un bouton, elle est ignorée.
  Le détail d'une trame est dans ``params`` (ZHA 2.x) ou ``args`` (avant).
  ZHA 2.x ne publie rien pour le SOS : il est vu au passage du panneau ZHA de
  l'appareil à « déclenchée », sauf si ZHA y passe après des arrêts sans son
  code maître. Avec ce code, lu dans ZHA, le panneau est remis à « désarmée » :
  resté déclenché, il cacherait le SOS suivant.
- **Ancienne centrale** : suivie seulement pendant le rodage, l'option de
  l'entrée faisant foi ; son arrêt vaut alors sans code (spec § 6).

Aucun code n'est écrit : ni au journal, ni dans les traces.
"""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Mapping, Sequence
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigSubentry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .capteurs import horodatage_event, impulsion
from .codes import SOURCE_CLAVIER
from .config_flow_sousentrees import appareils_zigbee, normaliser_ieee
from .const import (
    ACTION_ARMED_AWAY,
    ACTION_ARMED_NIGHT,
    ACTION_DISARM,
    ACTION_PANIC,
    ACTIONS_TELECOMMANDE,
    CONF_ACTIONS,
    CONF_ANCIENNE_CENTRALE,
    CONF_ARRET_AUTORISE,
    CONF_CODE_MAITRE_ZHA,
    CONF_ENTITE_EVENT,
    CONF_ENTITE_ZHA,
    CONF_IEEE,
    CONF_SOURCE,
    DOMAIN,
    SOURCE_EVENT,
    SOURCE_ZHA,
)
from .machine import Etat, Mode
from .stockage import Entree

if TYPE_CHECKING:
    from .centrale import Centrale

_LOGGER = logging.getLogger(__name__)

EVENEMENT_ZHA = "zha_event"
COMMANDE_ARM = "arm"
COMMANDES_PANIQUE = frozenset({"panic", "emergency", "fire"})

# Modes du clavier IAS ACE (``args.arm_mode_description``).
DESARMER = "Disarm"
MODES_CLAVIER = {
    "Arm_All_Zones": Mode.ABSENT,
    "Arm_Night_Sleep_Only": Mode.NUIT,
    "Arm_Day_Home_Only": Mode.NUIT,
}

# Boutons d'une télécommande d'alarme (IAS ACE), reconnus sans réglage.
BOUTONS_ALARME = {
    f"{COMMANDE_ARM}:{DESARMER}": ACTION_DISARM,
    f"{COMMANDE_ARM}:Arm_All_Zones": ACTION_ARMED_AWAY,
    f"{COMMANDE_ARM}:Arm_Night_Sleep_Only": ACTION_ARMED_NIGHT,
    f"{COMMANDE_ARM}:Arm_Day_Home_Only": ACTION_ARMED_NIGHT,
    **dict.fromkeys(COMMANDES_PANIQUE, ACTION_PANIC),
}

# Code maître dans les options de l'entrée ZHA (Home Assistant 2026.12). ZHA
# n'enregistre pas une valeur égale à sa valeur d'usine.
OPTIONS_CODE_MAITRE_ZHA = ("custom_configuration", "zha_alarm_options", "alarm_master_code")
CODE_MAITRE_ZHA_USINE = "1234"

# Retour d'état : état stable de la centrale → (service du panneau, écho de ZHA).
# Le panneau ZHA n'a pas de mode Vacances : il est rendu comme Absent (Ruling 22).
RETOURS = {
    Etat.ABSENT: ("alarm_arm_away", f"{COMMANDE_ARM}:Arm_All_Zones"),
    Etat.VACANCES: ("alarm_arm_away", f"{COMMANDE_ARM}:Arm_All_Zones"),
    Etat.NUIT: ("alarm_arm_night", f"{COMMANDE_ARM}:Arm_Night_Sleep_Only"),
    Etat.ARRETEE: ("alarm_disarm", f"{COMMANDE_ARM}:{DESARMER}"),
    Etat.DECLENCHEE: ("alarm_trigger", "panic"),
}
DUREE_ECHO = 5.0  # secondes pendant lesquelles l'écho d'un renvoi est attendu
# Fin de la commande que ZHA publie quand trop d'arrêts sans son code maître
# mettent son panneau en « déclenchée » (juste avant le changement d'état).
SUFFIXE_ESSAIS_RATES = "_zha_armed_triggered"
DUREE_SOS = 2.0  # secondes : même appui vu par l'événement et par le panneau
PANNEAU_DESARME = "disarmed"
PANNEAU_DECLENCHE = "triggered"
DELAI_RENVOI = 10.0  # secondes au plus pour un appel de renvoi vers le clavier

# Commande de la centrale, appelée dans la tâche (la coroutine n'existe qu'alors).
type Action = Callable[[], Coroutine[Any, Any, Any]]

MESSAGE_RODAGE_COUPE = "commande de l'ancienne centrale ignorée, rodage coupé"


class _Renvoi:
    """Renvoi d'un état à un clavier, gardé tant qu'il attend ou court, puis
    s'il a réussi. Son identité sert de jeton : seul le renvoi le plus récent
    d'un clavier est envoyé et peut, en échec, effacer la mémoire."""

    __slots__ = ("etat",)

    def __init__(self, etat: Etat) -> None:
        self.etat = etat


class Commandes:
    """Écoute des claviers et télécommandes d'une centrale."""

    def __init__(
        self,
        hass: HomeAssistant,
        centrale: Centrale,
        claviers: Sequence[ConfigSubentry],
        telecommandes: Sequence[ConfigSubentry],
        rodage: Callable[[], bool],
        *,
        entry: ConfigEntry,
    ) -> None:
        self._hass = hass
        self._entry = entry
        self._centrale = centrale
        self._claviers = {
            ieee: sous
            for sous in claviers
            if (ieee := normaliser_ieee(sous.data.get(CONF_IEEE))) is not None
        }
        self._telecommandes = list(telecommandes)
        self._rodage = rodage
        self._desabonnements: list[CALLBACK_TYPE] = []
        self._debut = 0.0
        # Panneau ZHA des télécommandes d'alarme : entité → adresse IEEE.
        self._panneaux: dict[str, str] = {}
        self._etats_panneaux: dict[str, str] = {}  # dernier état réel, par entité
        self._essais_rates: dict[str, float] = {}  # par adresse IEEE
        self._sos: dict[str, float] = {}  # dernier SOS par télécommande
        self._horodatages: dict[str, str] = {}  # dernier horodatage des entités event
        # Dernier renvoi demandé par clavier (en attente, en cours ou réussi) ;
        # absent : rien de sûr.
        self._envoye: dict[str, _Renvoi] = {}
        # Un verrou par clavier : ses renvois passent l'un après l'autre.
        self._verrous: dict[str, asyncio.Lock] = {}
        self._arrete = False  # commandes arrêtées (déchargement) : plus de renvoi
        # Échos attendus par clavier : [clé, fin] ; fin None tant que l'appel court.
        self._echos: dict[str, list[list[Any]]] = {}

    # ------------------------------------------------------ démarrage, arrêt

    async def async_demarrer(self) -> None:
        """Ouvre les écoutes ; le premier état notifié est renvoyé aux claviers."""
        self._debut = dt_util.utcnow().timestamp()
        if self._claviers or any(
            t.data.get(CONF_SOURCE) == SOURCE_ZHA for t in self._telecommandes
        ):
            self._desabonnements.append(
                self._hass.bus.async_listen(EVENEMENT_ZHA, self._evenement_zha)
            )
        entites = sorted(
            {
                entite
                for t in self._telecommandes
                if t.data.get(CONF_SOURCE) == SOURCE_EVENT
                and (entite := t.data.get(CONF_ENTITE_EVENT))
            }
        )
        for entite in entites:
            if (horodatage := horodatage_event(self._hass.states.get(entite))) is not None:
                self._horodatages[entite] = horodatage
        if entites:
            self._desabonnements.append(
                async_track_state_change_event(self._hass, entites, self._changement_event)
            )
        if any(self._retour(sous) for sous in self._claviers.values()):
            self._desabonnements.append(self._centrale.ecouter(self._etat_change))
        self._suivre_panneaux()

    @callback
    def arreter(self) -> None:
        """Ferme toutes les écoutes (sans effet si déjà fait ou jamais démarré).

        Les renvois au clavier en attente deviennent périmés : ils ne partent
        plus (un appel déjà en cours se termine, il n'est pas annulé)."""
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()
        self._arrete = True
        self._envoye.clear()

    # ------------------------------------------------------------- réception

    @callback
    def _evenement_zha(self, event: Event) -> None:
        ieee = normaliser_ieee(str(event.data.get("device_ieee", "")))
        if ieee is None:
            return
        commande = event.data.get("command")
        args = next(
            (d for cle in ("params", "args") if (d := event.data.get(cle)) and isinstance(d, dict)),
            {},
        )
        if isinstance(commande, str) and commande.endswith(SUFFIXE_ESSAIS_RATES):
            self._essais_rates[ieee] = dt_util.utcnow().timestamp()
        if (clavier := self._claviers.get(ieee)) is not None:
            self._commande_clavier(ieee, clavier, commande, args)
        for telecommande in self._telecommandes:
            if (
                telecommande.data.get(CONF_SOURCE) == SOURCE_ZHA
                and telecommande.data.get(CONF_IEEE) == ieee
            ):
                self._bouton_zha(telecommande, commande, args)

    @callback
    def _changement_event(self, event: Event[EventStateChangedData]) -> None:
        entite = event.data["entity_id"]
        nouveau = event.data["new_state"]
        appui = impulsion(nouveau, self._horodatages.get(entite), apres=self._debut)
        if (horodatage := horodatage_event(nouveau)) is not None:
            self._horodatages[entite] = horodatage
        if not appui or nouveau is None:
            return
        bouton = nouveau.attributes.get("event_type")
        for telecommande in self._telecommandes:
            if (
                telecommande.data.get(CONF_SOURCE) == SOURCE_EVENT
                and telecommande.data.get(CONF_ENTITE_EVENT) == entite
            ):
                self._bouton(telecommande, bouton)

    # ------------------------------------------------------------- clavier

    @callback
    def _commande_clavier(
        self, ieee: str, clavier: ConfigSubentry, commande: Any, args: dict[str, Any]
    ) -> None:
        """Trame du clavier ; hors écho, l'état courant lui est renvoyé ensuite.

        ZHA traite aussi la trame de son côté (il peut s'être mis en marche
        localement) : après la commande, acceptée ou refusée, le clavier est
        resynchronisé sur la centrale.
        """
        brut = args.get("code")
        code = None if brut is None else str(brut)  # chaîne : zéros initiaux gardés
        if commande in COMMANDES_PANIQUE:
            if self._echo_attendu(ieee, str(commande), consommer=True):
                return  # notre alarm_trigger, republié par ZHA
            resynchroniser = True
        elif commande == COMMANDE_ARM:
            cle = f"{COMMANDE_ARM}:{args.get('arm_mode_description')}"
            maitre = clavier.data.get(CONF_CODE_MAITRE_ZHA)
            if maitre and code == maitre:
                # Ruling 23 : le code maître n'est jamais vérifié, compté ni
                # suivi d'un renvoi (écho attendu ou tardif) : jamais de boucle.
                self._echo_attendu(ieee, cle, consommer=True)
                _LOGGER.debug("Trame du clavier %s au code maître ignorée", clavier.title)
                return
            # Une trame qui ressemble à l'écho attendu, sans le code maître, est
            # traitée sans nouveau renvoi (garde-fou) ; elle ne consomme rien.
            resynchroniser = not self._echo_attendu(ieee, cle, consommer=False)
        else:
            return
        action = self._action_clavier(ieee, clavier, commande, args.get("arm_mode_description"), code)
        self._entry.async_create_task(
            self._hass,
            self._async_clavier(ieee, action, resynchroniser=resynchroniser),
            f"{DOMAIN} commande {clavier.title}",
        )

    def _action_clavier(
        self,
        ieee: str,
        clavier: ConfigSubentry,
        commande: Any,
        description: Any,
        code: str | None,
    ) -> Action | None:
        """Commande de la centrale à lancer ; ``None`` si refusée sur place (journal)."""
        nom = clavier.title
        source = f"{SOURCE_CLAVIER}{ieee}"
        if commande in COMMANDES_PANIQUE:
            return partial(self._centrale.async_panique, par=nom)
        if description == DESARMER:
            if not code:
                self._journaliser(f"Arrêt refusé au clavier {nom} : code absent", nom, code=True)
                return None
            return partial(
                self._centrale.async_desarmer, code=code, source=source, nom_source=nom
            )
        mode = MODES_CLAVIER.get(description) if isinstance(description, str) else None
        if mode is None:
            self._journaliser(
                f"Commande du clavier {nom} ignorée : mode de clavier inconnu", nom
            )
            return None
        return partial(
            self._centrale.async_armer, mode, code=code or None, source=source, nom_source=nom
        )

    async def _async_clavier(
        self, ieee: str, action: Action | None, *, resynchroniser: bool
    ) -> None:
        if resynchroniser:
            self._envoye.pop(ieee, None)  # le prochain état stable sera renvoyé
        if action is not None:
            await action()  # coroutine créée ici, dans la tâche
        if resynchroniser and ieee not in self._envoye:
            # Rien de renvoyé pendant la commande (refus, aucun changement) : maintenant.
            self._renvoyer(self._etat_courant(), [ieee])

    def _echo_attendu(self, ieee: str, cle: str, *, consommer: bool) -> bool:
        """Vrai si ``cle`` est l'écho attendu d'un renvoi (en cours, ou fini depuis
        moins de ``DUREE_ECHO``) ; consommé si ``consommer``."""
        maintenant = dt_util.utcnow().timestamp()
        attendus = [
            e for e in self._echos.get(ieee, []) if e[1] is None or e[1] >= maintenant
        ]
        self._echos[ieee] = attendus
        for echo in attendus:
            if echo[0] == cle:
                if consommer:
                    attendus.remove(echo)
                return True
        return False

    # ------------------------------------------------------- télécommandes

    @callback
    def _bouton_zha(
        self, telecommande: ConfigSubentry, commande: Any, args: dict[str, Any]
    ) -> None:
        """Commande ZHA d'une télécommande ; ``arm`` est précisé par son mode."""
        bouton = commande
        if commande in COMMANDES_PANIQUE:
            maintenant = dt_util.utcnow().timestamp()
            dernier = self._sos.get(telecommande.subentry_id)
            if dernier is not None and maintenant - dernier < DUREE_SOS:
                return  # même appui, déjà vu
            self._sos[telecommande.subentry_id] = maintenant
        elif commande == COMMANDE_ARM:
            if args.get("code", "") != "":
                # Une télécommande n'a pas de touches : un code (ou ``None``) vient
                # du panneau ZHA de l'appareil, commandé depuis Home Assistant.
                _LOGGER.debug("Trame du panneau ZHA de %s ignorée", telecommande.title)
                return
            if isinstance(mode := args.get("arm_mode_description"), str):
                bouton = f"{COMMANDE_ARM}:{mode}"
        if any((telecommande.data.get(CONF_ACTIONS) or {}).values()):
            self._bouton(telecommande, bouton)
        elif isinstance(bouton, str) and (action := BOUTONS_ALARME.get(bouton)) is not None:
            self._agir(telecommande, action)

    @callback
    def _bouton(self, telecommande: ConfigSubentry, bouton: Any) -> None:
        if not isinstance(bouton, str) or not bouton:
            return
        actions = telecommande.data.get(CONF_ACTIONS) or {}
        action = next((a for a in ACTIONS_TELECOMMANDE if actions.get(a) == bouton), None)
        if action is not None:
            self._agir(telecommande, action)

    @callback
    def _agir(self, telecommande: ConfigSubentry, action: str) -> None:
        nom = telecommande.title
        ancienne = bool(telecommande.data.get(CONF_ANCIENNE_CENTRALE))
        if ancienne and not self._rodage():
            self._journaliser(f"{nom} : {MESSAGE_RODAGE_COUPE}", nom)
            return
        if action == ACTION_PANIC:
            self._lancer(partial(self._centrale.async_panique, par=nom), nom)
        elif action == ACTION_DISARM:
            # L'ancienne centrale (en rodage) arrête sans code, comme avant (§ 6).
            if not ancienne and not telecommande.data.get(CONF_ARRET_AUTORISE):
                self._journaliser(
                    f"Arrêt refusé : la télécommande {nom} n'a pas l'arrêt", nom, code=True
                )
                return
            self._lancer(
                partial(self._centrale.async_desarmer, code=None, source=nom, sans_code_par=nom),
                nom,
            )
        else:
            mode = Mode.ABSENT if action == ACTION_ARMED_AWAY else Mode.NUIT
            assert action in (ACTION_ARMED_AWAY, ACTION_ARMED_NIGHT)
            # Une télécommande ne voit pas un refus : il est alerté (distante).
            self._lancer(
                partial(self._centrale.async_armer, mode, code=None, source=nom, distante=True),
                nom,
            )

    # --------------------------------- panneau ZHA des télécommandes d'alarme

    def _suivre_panneaux(self) -> None:
        """Suit le panneau ZHA de chaque télécommande ZHA qui en a un."""
        entites = er.async_get(self._hass)
        for telecommande in self._telecommandes:
            ieee = telecommande.data.get(CONF_IEEE)
            if telecommande.data.get(CONF_SOURCE) != SOURCE_ZHA or not ieee:
                continue
            for appareil in appareils_zigbee(self._hass, ieee):
                for entite in er.async_entries_for_device(entites, appareil):
                    if entite.domain == "alarm_control_panel" and entite.platform == "zha":
                        self._panneaux[entite.entity_id] = ieee
        if not self._panneaux:
            return
        self._desabonnements.append(
            async_track_state_change_event(
                self._hass, sorted(self._panneaux), self._changement_panneau
            )
        )
        for panneau in self._panneaux:
            etat = self._hass.states.get(panneau)
            if etat is not None and etat.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN):
                self._etats_panneaux[panneau] = etat.state
                self._remettre_panneau(panneau, etat.state)  # resté déclenché avant nous

    @callback
    def _changement_panneau(self, event: Event[EventStateChangedData]) -> None:
        """SOS : le panneau ZHA passe à « déclenchée » ; il est ensuite désarmé.

        Une télécommande muette devient indisponible (6 h pour ZHA) : son SOS fait
        alors passer le panneau d'« indisponible » à « déclenchée ». L'appui se juge
        donc sur le dernier état réel. S'il est inconnu, il compte comme un SOS
        quand le code maître est connu : le panneau n'est alors jamais laissé déclenché.
        """
        panneau = event.data["entity_id"]
        nouveau = event.data["new_state"]
        if nouveau is None or nouveau.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        ancien = self._etats_panneaux.get(panneau)
        self._etats_panneaux[panneau] = nouveau.state
        if nouveau.state == ancien and event.data["old_state"] is not None and (
            event.data["old_state"].state == ancien
        ):
            return  # attributs seuls
        ieee = self._panneaux[panneau]
        if nouveau.state == PANNEAU_DECLENCHE and (
            ancien != PANNEAU_DECLENCHE
            if ancien is not None
            else self._code_maitre(panneau) is not None
        ):
            rate = self._essais_rates.get(ieee)
            if rate is not None and dt_util.utcnow().timestamp() - rate < DUREE_SOS:
                _LOGGER.debug("%s : déclenché par ZHA (arrêts sans code), pas un SOS", panneau)
            else:
                for telecommande in self._telecommandes_zha(ieee):
                    # ZHA ne dit pas laquelle des trois commandes a été reçue.
                    choisi = (telecommande.data.get(CONF_ACTIONS) or {}).get(ACTION_PANIC)
                    self._bouton_zha(
                        telecommande, choisi if choisi in COMMANDES_PANIQUE else "panic", {}
                    )
        self._remettre_panneau(panneau, nouveau.state)

    def _telecommandes_zha(self, ieee: str) -> list[ConfigSubentry]:
        return [
            t
            for t in self._telecommandes
            if t.data.get(CONF_SOURCE) == SOURCE_ZHA and t.data.get(CONF_IEEE) == ieee
        ]

    def _code_maitre(self, panneau: str) -> str | None:
        """Code maître de ZHA, relu à chaque fois ; ``None`` s'il est illisible.

        Dans l'ordre : celui enregistré dans ZHA, celui saisi dans la télécommande,
        la valeur d'usine de ZHA (réglage absent, donc jamais changé).
        """
        saisi = next(
            (
                code
                for t in self._telecommandes_zha(self._panneaux[panneau])
                if (code := t.data.get(CONF_CODE_MAITRE_ZHA))
            ),
            None,
        )
        entite = er.async_get(self._hass).async_get(panneau)
        entree_zha = (
            self._hass.config_entries.async_get_entry(entite.config_entry_id)
            if entite is not None and entite.config_entry_id
            else None
        )
        if entree_zha is None:
            return saisi
        valeur: Any = entree_zha.options
        for cle in OPTIONS_CODE_MAITRE_ZHA:
            if not isinstance(valeur, Mapping):
                return saisi
            if cle not in valeur:
                return saisi or CODE_MAITRE_ZHA_USINE
            valeur = valeur[cle]
        return valeur if isinstance(valeur, str) and valeur else saisi

    @callback
    def _remettre_panneau(self, panneau: str, etat: str) -> None:
        """Désarme le panneau ZHA d'une télécommande, avec le code maître de ZHA.

        Toujours désarmé, il ne compte pas d'arrêts ratés et montre chaque SOS.
        """
        if etat in (PANNEAU_DESARME, STATE_UNAVAILABLE, STATE_UNKNOWN):
            return
        nom = self._telecommandes_zha(self._panneaux[panneau])[0].title
        maitre = self._code_maitre(panneau)
        if maitre is None:
            if etat == PANNEAU_DECLENCHE:
                self._journaliser(
                    f"{nom} : prochain SOS non reçu tant que son panneau ZHA reste déclenché "
                    "(code maître ZHA illisible : le saisir dans la télécommande)",
                    nom,
                )
            return
        self._lancer(partial(self._async_desarmer_panneau, panneau, maitre, nom), nom)

    async def _async_desarmer_panneau(self, panneau: str, maitre: str, nom: str) -> None:
        # La tâche démarre pendant que ZHA annonce le changement, qu'il ne retient
        # qu'ensuite. Désarmé sans attendre, il garderait « déclenchée » pour dernier
        # état annoncé, et n'annoncerait pas le SOS suivant.
        await asyncio.sleep(0)
        try:
            async with asyncio.timeout(DELAI_RENVOI):
                await self._hass.services.async_call(
                    "alarm_control_panel",
                    "alarm_disarm",
                    {"entity_id": panneau, "code": maitre},
                    blocking=True,
                )
        except Exception as erreur:  # noqa: BLE001 - jamais bloquant ; type seul, sans code
            _LOGGER.warning("Panneau ZHA de %s non désarmé (%s)", nom, type(erreur).__name__)
            return
        etat = self._hass.states.get(panneau)
        if etat is not None and etat.state == PANNEAU_DECLENCHE:
            self._journaliser(
                f"{nom} : prochain SOS non reçu, panneau ZHA resté déclenché "
                "(code maître ZHA refusé : le saisir dans la télécommande)",
                nom,
            )

    # ------------------------------------------------------- retour d'état

    @staticmethod
    def _retour(clavier: ConfigSubentry) -> bool:
        return bool(clavier.data.get(CONF_ENTITE_ZHA) and clavier.data.get(CONF_CODE_MAITRE_ZHA))

    def _etat_courant(self) -> Etat:
        return Etat(self._centrale.etat_public()["etat"])

    @callback
    def _etat_change(self) -> None:
        """Appelé par la centrale (sous son verrou) : jamais d'attente ici."""
        self._renvoyer(self._etat_courant(), list(self._claviers))

    @callback
    def _renvoyer(self, etat: Etat, ieees: list[str]) -> None:
        """Renvoie ``etat`` aux claviers qui ne l'ont pas déjà reçu (ou en cours)."""
        if (retour := RETOURS.get(etat)) is None:
            return  # mise en marche, délai d'entrée : rien n'est renvoyé
        if etat is Etat.DECLENCHEE and self._rodage():
            return  # rodage : le clavier ne sonne pas (option lue en direct)
        service, cle = retour
        for ieee in ieees:
            clavier = self._claviers[ieee]
            if not self._retour(clavier):
                continue
            if (precedent := self._envoye.get(ieee)) is not None and precedent.etat is etat:
                continue
            renvoi = _Renvoi(etat)
            self._envoye[ieee] = renvoi
            self._entry.async_create_task(
                self._hass,
                self._async_renvoyer(ieee, clavier, service, cle, renvoi),
                f"{DOMAIN} retour clavier",
            )

    async def _async_renvoyer(
        self,
        ieee: str,
        clavier: ConfigSubentry,
        service: str,
        cle: str,
        renvoi: _Renvoi,
    ) -> None:
        """Renvoi dans sa tâche, après ceux déjà lancés vers ce clavier (la
        centrale n'attend jamais). Un renvoi devenu périmé pendant l'attente
        (un autre a été demandé depuis) n'est pas envoyé."""
        verrou = self._verrous.setdefault(ieee, asyncio.Lock())
        async with verrou:
            if self._arrete or self._envoye.get(ieee) is not renvoi:
                return  # périmé (ou centrale déchargée) : seul le dernier état compte
            echo: list[Any] = [cle, None]  # attendu tant que l'appel court
            self._echos.setdefault(ieee, []).append(echo)
            await self._async_appeler(ieee, clavier, service, echo, renvoi)

    async def _async_appeler(
        self,
        ieee: str,
        clavier: ConfigSubentry,
        service: str,
        echo: list[Any],
        renvoi: _Renvoi,
    ) -> None:
        """Appel du service ; gardé s'il réussit, oublié s'il échoue (le même
        état sera renvoyé à la prochaine notification), sauf renvoi plus récent.

        Le panneau ZHA absent ou indisponible, avant ou juste après l'appel,
        vaut un échec : HA saute alors l'appel sans lever d'erreur.
        """
        entite = clavier.data[CONF_ENTITE_ZHA]
        if not self._disponible(entite):
            self._oublier(ieee, renvoi)
            self._retirer_echo(ieee, echo)
            _LOGGER.warning(
                "Retour d'état vers le clavier %s impossible (%s, panneau ZHA indisponible)",
                clavier.title,
                service,
            )
            return
        try:
            async with asyncio.timeout(DELAI_RENVOI):
                await self._hass.services.async_call(
                    "alarm_control_panel",
                    service,
                    {
                        "entity_id": entite,
                        "code": clavier.data[CONF_CODE_MAITRE_ZHA],
                    },
                    blocking=True,
                )
        except TimeoutError:
            # Appel abandonné : son écho n'est plus attendu (pas de fenêtre ouverte).
            self._oublier(ieee, renvoi)
            self._retirer_echo(ieee, echo)
            _LOGGER.warning(
                "Retour d'état vers le clavier %s sans réponse après %s s (%s)",
                clavier.title,
                DELAI_RENVOI,
                service,
            )
        except Exception as err:  # noqa: BLE001 - le retour ne bloque jamais la centrale
            self._oublier(ieee, renvoi)
            # Ni code ni données de l'appel dans la trace.
            _LOGGER.warning(
                "Retour d'état vers le clavier %s impossible (%s, %s)",
                clavier.title,
                service,
                type(err).__name__,
            )
        else:
            if not self._disponible(entite):
                # Appel sauté par HA : rien n'est parvenu au clavier, pas d'écho.
                self._oublier(ieee, renvoi)
                self._retirer_echo(ieee, echo)
                _LOGGER.warning(
                    "Retour d'état vers le clavier %s impossible (%s, panneau ZHA indisponible)",
                    clavier.title,
                    service,
                )
        finally:
            # La fenêtre de l'écho court depuis la fin de l'appel.
            echo[1] = dt_util.utcnow().timestamp() + DUREE_ECHO

    def _disponible(self, entite: str) -> bool:
        state = self._hass.states.get(entite)
        return state is not None and state.state != STATE_UNAVAILABLE

    def _retirer_echo(self, ieee: str, echo: list[Any]) -> None:
        attendus = self._echos.get(ieee, [])
        if echo in attendus:
            attendus.remove(echo)

    def _oublier(self, ieee: str, renvoi: _Renvoi) -> None:
        """Renvoi en échec : l'état du clavier n'est plus connu, sauf si un
        renvoi plus récent a pris la place (il décide alors seul)."""
        if self._envoye.get(ieee) is renvoi:
            del self._envoye[ieee]

    # ------------------------------------------------------------- outils

    def _lancer(self, action: Action, nom: str) -> None:
        self._entry.async_create_task(
            self._hass, self._async_executer(action), f"{DOMAIN} commande {nom}"
        )

    @staticmethod
    async def _async_executer(action: Action) -> None:
        await action()  # coroutine de la centrale créée dans la tâche

    def _journaliser(self, message: str, par: str, *, code: bool = False) -> None:
        """Refus noté au journal, sans autre effet (jamais de code dans ``message``)."""
        from .centrale import J_CODE, J_MODE  # import différé : centrale importe ce module

        self._centrale.journal.ajouter(
            Entree(dt_util.utcnow().isoformat(), J_CODE if code else J_MODE, message, par)
        )
