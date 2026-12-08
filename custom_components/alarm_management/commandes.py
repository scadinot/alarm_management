"""Commandes : clavier ZHA, télécommandes, ancienne centrale, panique (spec §§ 5.5, 6).

- **Clavier** : commandes ``arm`` (mode demandé, code saisi) et ``panic`` /
  ``emergency`` / ``fire`` reçues en ``zha_event`` ; le code est toujours une
  chaîne et c'est la centrale qui le vérifie (source ``clavier:<ieee>``, jamais
  bloquée). Retour d'état : quand le panneau ZHA et son code maître sont
  renseignés, chaque nouvel état stable de la centrale est renvoyé au panneau.
  ZHA republie ce renvoi comme une commande du clavier portant le code maître :
  cet écho attendu est reconnu et ignoré (pas de boucle, pas de code faux).
- **Télécommande** : bouton d'une entité ``event`` (nouvel horodatage) ou
  commande ``zha_event`` d'un appareil. Marche sans code ; arrêt seulement avec
  « arrêt autorisé » ; panique toujours.
- **Ancienne centrale** : suivie seulement pendant le rodage, l'option de
  l'entrée faisant foi ; son arrêt vaut alors sans code (spec § 6).

Aucun code n'est écrit : ni au journal, ni dans les traces.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigSubentry
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .capteurs import horodatage_event, impulsion
from .codes import SOURCE_CLAVIER
from .config_flow_sousentrees import normaliser_ieee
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

MESSAGE_RODAGE_COUPE = "commande de l'ancienne centrale ignorée, rodage coupé"


class Commandes:
    """Écoute des claviers et télécommandes d'une centrale."""

    def __init__(
        self,
        hass: HomeAssistant,
        centrale: Centrale,
        claviers: Sequence[ConfigSubentry],
        telecommandes: Sequence[ConfigSubentry],
        rodage: Callable[[], bool],
    ) -> None:
        self._hass = hass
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
        self._horodatages: dict[str, str] = {}  # dernier horodatage des entités event
        self._envoye: dict[str, Etat] = {}  # dernier état renvoyé, par clavier
        self._echos: dict[str, list[tuple[str, float]]] = {}  # échos attendus, par clavier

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

    @callback
    def arreter(self) -> None:
        """Ferme toutes les écoutes (sans effet si déjà fait ou jamais démarré)."""
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()

    # ------------------------------------------------------------- réception

    @callback
    def _evenement_zha(self, event: Event) -> None:
        ieee = normaliser_ieee(str(event.data.get("device_ieee", "")))
        if ieee is None:
            return
        commande = event.data.get("command")
        if (clavier := self._claviers.get(ieee)) is not None:
            args = event.data.get("args")
            self._commande_clavier(ieee, clavier, commande, args if isinstance(args, dict) else {})
        for telecommande in self._telecommandes:
            if (
                telecommande.data.get(CONF_SOURCE) == SOURCE_ZHA
                and telecommande.data.get(CONF_IEEE) == ieee
            ):
                self._bouton(telecommande, commande)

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
        nom = clavier.title
        source = f"{SOURCE_CLAVIER}{ieee}"
        brut = args.get("code")
        code = None if brut is None else str(brut)  # chaîne : zéros initiaux gardés
        if commande in COMMANDES_PANIQUE:
            if self._echo(ieee, str(commande), None, clavier):
                return
            self._lancer(self._centrale.async_panique(par=nom), nom)
            return
        if commande != COMMANDE_ARM:
            return
        description = args.get("arm_mode_description")
        if self._echo(ieee, f"{COMMANDE_ARM}:{description}", code, clavier):
            return
        if description == DESARMER:
            if not code:
                self._journaliser(f"Arrêt refusé au clavier {nom} : code absent", nom, code=True)
                return
            self._lancer(self._centrale.async_desarmer(code=code, source=source), nom)
            return
        mode = MODES_CLAVIER.get(description) if isinstance(description, str) else None
        if mode is None:
            self._journaliser(
                f"Commande du clavier {nom} ignorée : mode de clavier inconnu", nom
            )
            return
        self._lancer(
            self._centrale.async_armer(mode, code=code or None, source=source), nom
        )

    def _echo(
        self, ieee: str, cle: str, code: str | None, clavier: ConfigSubentry
    ) -> bool:
        """Vrai (et consommé) si la commande est l'écho d'un renvoi d'état récent.

        Un écho de mise en marche ou d'arrêt porte le code maître : un code
        saisi par une personne n'est jamais pris pour un écho.
        """
        maintenant = dt_util.utcnow().timestamp()
        attendus = [(c, fin) for c, fin in self._echos.get(ieee, []) if fin >= maintenant]
        self._echos[ieee] = attendus
        if cle.startswith(f"{COMMANDE_ARM}:") and code != clavier.data.get(CONF_CODE_MAITRE_ZHA):
            return False
        for i, (attendu, _fin) in enumerate(attendus):
            if attendu == cle:
                del attendus[i]
                return True
        return False

    # ------------------------------------------------------- télécommandes

    @callback
    def _bouton(self, telecommande: ConfigSubentry, bouton: Any) -> None:
        if not isinstance(bouton, str) or not bouton:
            return
        actions = telecommande.data.get(CONF_ACTIONS) or {}
        action = next((a for a in ACTIONS_TELECOMMANDE if actions.get(a) == bouton), None)
        if action is None:
            return
        nom = telecommande.title
        ancienne = bool(telecommande.data.get(CONF_ANCIENNE_CENTRALE))
        if ancienne and not self._rodage():
            self._journaliser(f"{nom} : {MESSAGE_RODAGE_COUPE}", nom)
            return
        if action == ACTION_PANIC:
            self._lancer(self._centrale.async_panique(par=nom), nom)
        elif action == ACTION_DISARM:
            # L'ancienne centrale (en rodage) arrête sans code, comme avant (§ 6).
            if not ancienne and not telecommande.data.get(CONF_ARRET_AUTORISE):
                self._journaliser(
                    f"Arrêt refusé : la télécommande {nom} n'a pas l'arrêt", nom, code=True
                )
                return
            self._lancer(
                self._centrale.async_desarmer(code=None, source=nom, sans_code_par=nom), nom
            )
        else:
            mode = Mode.ABSENT if action == ACTION_ARMED_AWAY else Mode.NUIT
            assert action in (ACTION_ARMED_AWAY, ACTION_ARMED_NIGHT)
            self._lancer(self._centrale.async_armer(mode, code=None, source=nom), nom)

    # ------------------------------------------------------- retour d'état

    @staticmethod
    def _retour(clavier: ConfigSubentry) -> bool:
        return bool(clavier.data.get(CONF_ENTITE_ZHA) and clavier.data.get(CONF_CODE_MAITRE_ZHA))

    @callback
    def _etat_change(self) -> None:
        """Appelé par la centrale (sous son verrou) : jamais d'attente ici."""
        etat = Etat(self._centrale.etat_public()["etat"])
        if (retour := RETOURS.get(etat)) is None:
            return  # mise en marche, délai d'entrée : rien n'est renvoyé
        service, echo = retour
        fin = dt_util.utcnow().timestamp() + DUREE_ECHO
        for ieee, clavier in self._claviers.items():
            if not self._retour(clavier) or self._envoye.get(ieee) is etat:
                continue
            self._envoye[ieee] = etat
            self._echos.setdefault(ieee, []).append((echo, fin))
            self._hass.async_create_task(
                self._async_renvoyer(clavier, service), f"{DOMAIN} retour clavier"
            )

    async def _async_renvoyer(self, clavier: ConfigSubentry, service: str) -> None:
        try:
            await self._hass.services.async_call(
                "alarm_control_panel",
                service,
                {
                    "entity_id": clavier.data[CONF_ENTITE_ZHA],
                    "code": clavier.data[CONF_CODE_MAITRE_ZHA],
                },
                blocking=True,
            )
        except HomeAssistantError as err:
            # Ni code ni données de l'appel dans la trace.
            _LOGGER.warning(
                "Retour d'état vers le clavier %s impossible (%s, %s)",
                clavier.title,
                service,
                type(err).__name__,
            )

    # ------------------------------------------------------------- outils

    def _lancer(self, commande: Any, nom: str) -> None:
        self._hass.async_create_task(commande, f"{DOMAIN} commande {nom}")

    def _journaliser(self, message: str, par: str, *, code: bool = False) -> None:
        """Refus noté au journal, sans autre effet (jamais de code dans ``message``)."""
        from .centrale import J_CODE, J_MODE  # import différé : centrale importe ce module

        self._centrale.journal.ajouter(
            Entree(dt_util.utcnow().isoformat(), J_CODE if code else J_MODE, message, par)
        )
