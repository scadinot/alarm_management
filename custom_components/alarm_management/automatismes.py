"""Mise en marche automatique : départ de tous, heure de nuit (spec § 5.12).

- **Départ de tous** : quand toutes les ``person.*`` liées sont parties
  et que la centrale est arrêtée, une notification propose la marche Absent
  (bouton ``ALARM_MANAGEMENT_ARM_AWAY``) ; en option, la marche Absent se fait
  d'elle-même après ``marche_auto_minutes`` si personne n'est revenu.
- **Heure de nuit** : à ``heure_nuit``, si la centrale est arrêtée et qu'une
  personne liée est présente, marche Nuit ou simple proposition
  (bouton ``ALARM_MANAGEMENT_ARM_NIGHT``).

Une personne est à la maison si son état est ``home`` ou le nom d'une zone du
domicile : une zone dont le centre est dans le cercle de ``zone.home`` (par
exemple une zone « Domicile » tracée sur la maison, plus petite, que Home
Assistant préfère à ``home``). Elle est partie si son état est ``not_home`` ou
une autre zone ; ``unknown`` et ``unavailable`` sont neutres (ni partie, ni
revenue). Une action de
notification n'est acceptée que tant que sa proposition est en cours ; une
mise en marche refusée n'est ni forcée ni retentée, mais notifiée aux mêmes
cibles que les propositions (tag ``alarm_management_refus``).

**Jamais d'arrêt automatique** (anti-objectif de la spec) : ce module ne
désarme rien, quelle que soit la présence.
"""
from __future__ import annotations

import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, time
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_change,
)
from homeassistant.util.location import distance

from .codes import Personne
from .const import (
    ACTION_NUIT_ARMER,
    CONF_ACTION_NUIT,
    CONF_HEURE_NUIT,
    CONF_MARCHE_AUTO,
    CONF_PROPOSER_DEPART,
)
from .machine import Etat, Mode

if TYPE_CHECKING:
    from .centrale import Centrale

_LOGGER = logging.getLogger(__name__)

EVENEMENT_ACTION = "mobile_app_notification_action"
ACTION_ARMER_ABSENT = "ALARM_MANAGEMENT_ARM_AWAY"
ACTION_ARMER_NUIT = "ALARM_MANAGEMENT_ARM_NIGHT"
TAG_DEPART = "alarm_management_depart"
TAG_NUIT = "alarm_management_nuit"
TAG_REFUS = "alarm_management_refus"
SOURCE_NOTIFICATION = "notification"
SOURCE_AUTOMATISME = "automatisme"

MESSAGE_DEPART = "Tout le monde est parti. Mettre l'alarme en marche ?"
MESSAGE_NUIT = "C'est l'heure de la nuit. Mettre l'alarme en marche (Nuit) ?"

# Raisons de refus d'une marche sans code, en clair (``capteurs_ouverts`` : les noms).
RAISONS_REFUS = {
    "mode_inactif": "mode inactif",
    "etat_incompatible": "centrale déjà en marche",
}


def _heure(texte: Any) -> time | None:
    """``HH:MM`` ou ``HH:MM:SS`` ; vide ou illisible : désactivé."""
    if not texte:
        return None
    try:
        return time.fromisoformat(str(texte))
    except ValueError:
        _LOGGER.warning("Heure de nuit illisible, automatisme désactivé : %s", texte)
        return None


ZONE_MAISON = "zone.home"


def _parti(etat: str | None, domicile: set[str]) -> bool:
    """Absente de la maison : ``not_home`` ou une zone hors du domicile.

    ``unknown`` et ``unavailable`` restent neutres : ni partie, ni revenue.
    """
    return etat is not None and etat not in domicile and etat not in (
        STATE_UNKNOWN,
        STATE_UNAVAILABLE,
    )


class Automatismes:
    """Propositions et mises en marche automatiques ; n'arrête jamais la centrale."""

    def __init__(
        self,
        hass: HomeAssistant,
        centrale: Centrale,
        personnes: Sequence[Personne],
        options: Mapping[str, Any],
    ) -> None:
        self._hass = hass
        self._centrale = centrale
        self._personnes = list(personnes)
        self._entites = sorted({p.entite_personne for p in personnes if p.entite_personne})
        self._proposer_depart = bool(options.get(CONF_PROPOSER_DEPART, True))
        self._minutes_auto = int(options.get(CONF_MARCHE_AUTO) or 0)
        self._heure_nuit = _heure(options.get(CONF_HEURE_NUIT))
        self._armer_la_nuit = options.get(CONF_ACTION_NUIT) == ACTION_NUIT_ARMER
        self._desabonnements: list[CALLBACK_TYPE] = []
        self._minuterie: CALLBACK_TYPE | None = None
        # Propositions en cours : tag -> cibles notifiées (pour les retirer).
        self._propositions: dict[str, list[str]] = {}
        self._depart_en_cours = False  # départ de tous constaté, centrale arrêtée

    # ------------------------------------------------------ démarrage, arrêt

    async def async_demarrer(self) -> None:
        if not self._entites:
            return  # aucune personne liée : automatismes inactifs
        self._desabonnements.append(
            async_track_state_change_event(self._hass, self._entites, self._changement_personne)
        )
        self._desabonnements.append(self._centrale.ecouter(self._changement_centrale))
        self._desabonnements.append(
            self._hass.bus.async_listen(EVENEMENT_ACTION, self._action_notification)
        )
        if self._heure_nuit is not None:
            h = self._heure_nuit
            self._desabonnements.append(
                async_track_time_change(
                    self._hass, self._heure_de_nuit, hour=h.hour, minute=h.minute, second=h.second
                )
            )

    def arreter(self) -> None:
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()
        self._annuler_minuterie()
        for tag in list(self._propositions):
            self._retirer(tag)  # le téléphone ne garde pas un bouton mort
        self._depart_en_cours = False

    # ------------------------------------------------------------- présence

    def _etat(self, entite: str) -> str | None:
        state = self._hass.states.get(entite)
        return None if state is None else state.state

    def _domicile(self) -> set[str]:
        """États qui valent « à la maison » : ``home`` et le nom de chaque zone
        dont le centre est dans le cercle de ``zone.home``. Relu à chaque fois :
        les zones se modifient sans recharger l'intégration."""
        noms = {STATE_HOME}
        maison = self._hass.states.get(ZONE_MAISON)
        if maison is None:
            return noms
        lat, lon = maison.attributes.get("latitude"), maison.attributes.get("longitude")
        rayon = maison.attributes.get("radius")
        if lat is None or lon is None or rayon is None:
            return noms
        for zone in self._hass.states.async_all("zone"):
            if zone.entity_id == ZONE_MAISON:
                continue
            zlat, zlon = zone.attributes.get("latitude"), zone.attributes.get("longitude")
            if zlat is None or zlon is None:
                continue
            ecart = distance(lat, lon, zlat, zlon)
            if ecart is not None and ecart <= rayon:
                noms.add(zone.name)  # l'état d'une personne dans une zone : son nom
        return noms

    def _tous_partis(self, domicile: set[str]) -> bool:
        return all(_parti(self._etat(e), domicile) for e in self._entites)

    def _quelqu_un_chez_soi(self) -> bool:
        domicile = self._domicile()
        return any(self._etat(e) in domicile for e in self._entites)

    @callback
    def _changement_personne(self, event: Event[EventStateChangedData]) -> None:
        nouveau = event.data["new_state"]
        if nouveau is None:
            return
        domicile = self._domicile()
        if nouveau.state in domicile:
            self._annuler_depart()  # une personne est revenue (ou passe d'une zone du domicile à l'autre)
            return
        ancien = event.data["old_state"]
        if (
            _parti(nouveau.state, domicile)
            and ancien is not None
            and ancien.state in domicile  # vrai départ : démarrage et états neutres exclus
            and not self._depart_en_cours
            and self._tous_partis(domicile)
            and self._centrale.machine.etat is Etat.ARRETEE
        ):
            self._depart_de_tous()

    # --------------------------------------------------------------- départ

    def _depart_de_tous(self) -> None:
        self._depart_en_cours = True
        if self._proposer_depart:
            self._proposer(TAG_DEPART, MESSAGE_DEPART, ACTION_ARMER_ABSENT, "Mettre en marche")
        if self._minutes_auto > 0:
            self._minuterie = async_call_later(
                self._hass, self._minutes_auto * 60, self._echeance_marche_auto
            )

    async def _echeance_marche_auto(self, _instant: datetime) -> None:
        self._minuterie = None
        if (
            self._depart_en_cours
            and not self._quelqu_un_chez_soi()  # les états neutres ne bloquent pas
            and self._centrale.machine.etat is Etat.ARRETEE
        ):
            self._finir_depart()
            await self._armer(Mode.ABSENT, SOURCE_AUTOMATISME)

    def _annuler_depart(self) -> None:
        if self._depart_en_cours:
            self._finir_depart()

    def _finir_depart(self) -> None:
        self._depart_en_cours = False
        self._annuler_minuterie()
        self._retirer(TAG_DEPART)

    def _annuler_minuterie(self) -> None:
        if self._minuterie is not None:
            self._minuterie()
            self._minuterie = None

    # ---------------------------------------------------------------- nuit

    async def _heure_de_nuit(self, _instant: datetime) -> None:
        self._retirer(TAG_NUIT)  # la proposition de la veille est périmée
        if self._centrale.machine.etat is not Etat.ARRETEE or not self._quelqu_un_chez_soi():
            return
        if self._armer_la_nuit:
            await self._armer(Mode.NUIT, SOURCE_AUTOMATISME)
        else:
            self._proposer(TAG_NUIT, MESSAGE_NUIT, ACTION_ARMER_NUIT, "Mettre en marche")

    # ------------------------------------------------- centrale, notification

    @callback
    def _changement_centrale(self) -> None:
        """Mise en marche par n'importe quel moyen : plus rien à proposer."""
        if self._centrale.machine.etat is Etat.ARRETEE:
            return
        self._annuler_depart()
        self._retirer(TAG_NUIT)

    async def _action_notification(self, event: Event) -> None:
        action = event.data.get("action")
        if action == ACTION_ARMER_ABSENT and self._depart_en_cours:
            self._finir_depart()
            await self._armer(Mode.ABSENT, SOURCE_NOTIFICATION)
        elif action == ACTION_ARMER_NUIT and TAG_NUIT in self._propositions:
            self._retirer(TAG_NUIT)
            await self._armer(Mode.NUIT, SOURCE_NOTIFICATION)
        # Toute autre action, ou une action tardive, est ignorée.

    async def _armer(self, mode: Mode, source: str) -> None:
        """Marche sans code ; un refus est notifié, jamais forcé ni retenté."""
        if await self._centrale.async_armer(mode, code=None, source=source):
            return
        # Lu aussitôt, sans attente entre la commande et la lecture.
        refus = self._centrale.dernier_refus or {}
        self._notifier_refus(mode, refus.get("raison"), refus.get("capteurs") or [])

    def _notifier_refus(self, mode: Mode, raison: str | None, capteurs: list[str]) -> None:
        from .centrale import NOMS_MODES  # import différé : centrale importe ce module

        if raison == "capteurs_ouverts" and capteurs:
            noms = self._centrale.etat_public()["capteurs"]
            detail = ", ".join(noms.get(i, i) for i in capteurs)
        else:
            detail = RAISONS_REFUS.get(raison or "", "commande refusée")
        message = f"Mise en marche {NOMS_MODES[mode]} impossible : {detail}"
        for cible in self._cibles():
            self._envoyer(cible, {"message": message, "data": {"tag": TAG_REFUS}})

    # -------------------------------------------------------- notifications

    def _cibles(self) -> list[str]:
        return [
            p.notify.removeprefix("notify.") for p in self._personnes if p.notify
        ]

    def _proposer(self, tag: str, message: str, action: str, titre: str) -> None:
        cibles = self._cibles()
        self._propositions[tag] = cibles
        data = {"tag": tag, "actions": [{"action": action, "title": titre}]}
        for cible in cibles:
            self._envoyer(cible, {"message": message, "data": data})

    def _retirer(self, tag: str) -> None:
        cibles = self._propositions.pop(tag, None)
        for cible in cibles or ():
            self._envoyer(cible, {"message": "clear_notification", "data": {"tag": tag}})

    def _envoyer(self, cible: str, donnees: dict[str, Any]) -> None:
        self._hass.async_create_task(self._async_envoyer(cible, donnees))

    async def _async_envoyer(self, cible: str, donnees: dict[str, Any]) -> None:
        try:
            await self._hass.services.async_call("notify", cible, donnees, blocking=True)
        except HomeAssistantError as err:
            _LOGGER.warning("Notification %s impossible : %s", cible, err)
