"""Pilotage des sirènes : entités ``siren.*`` ou ``switch.*`` (spec § 5.6)."""
from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from datetime import datetime
from typing import Any

from homeassistant.components.siren import SirenEntityFeature
from homeassistant.const import ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback, split_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_call_later

_LOGGER = logging.getLogger(__name__)

DUREE_ESSAI = 2
MESSAGE_RODAGE = "Sirène inhibée (rodage)"


class Sirenes:
    """Met en marche et coupe les sirènes configurées.

    ``siren.*`` reçoit ``duration`` si l'entité le permet ; sinon (et pour
    ``switch.*``) l'arrêt est programmé ici. Chaque mise en marche remplace la
    précédente : l'arrêt programmé en cours est annulé. En rodage, aucun appel :
    une mise en marche est seulement inscrite au journal (« sirène inhibée »).
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entites: Sequence[str],
        rodage: bool,
        *,
        journaliser: Callable[[str], None] | None = None,
    ) -> None:
        self._hass = hass
        self._entites = list(entites)
        self._rodage = rodage
        self._journaliser = journaliser
        self._arret_programme: CALLBACK_TYPE | None = None

    async def async_marche(self, duree: int | None) -> None:
        """Met en marche, pour ``duree`` secondes si elle est donnée."""
        self._annuler_arret()
        if self._rodage:
            if self._journaliser is not None:
                self._journaliser(MESSAGE_RODAGE)
            return
        a_couper: list[str] = []
        for entite in self._entites:
            domaine = split_entity_id(entite)[0]
            donnees: dict[str, Any] = {ATTR_ENTITY_ID: entite}
            if domaine == "siren" and duree is not None and self._avec_duree(entite):
                donnees["duration"] = duree
            else:
                a_couper.append(entite)
            await self._appeler(domaine, "turn_on", donnees)
        if duree is not None and a_couper:

            async def _couper(_maintenant: datetime) -> None:
                self._arret_programme = None
                for entite in a_couper:
                    await self._appeler(
                        split_entity_id(entite)[0], "turn_off", {ATTR_ENTITY_ID: entite}
                    )

            self._arret_programme = async_call_later(self._hass, duree, _couper)

    async def async_arret(self) -> None:
        """Coupe toutes les sirènes (sans effet indésirable si elles le sont déjà)."""
        self._annuler_arret()
        if self._rodage:
            return
        for entite in self._entites:
            await self._appeler(split_entity_id(entite)[0], "turn_off", {ATTR_ENTITY_ID: entite})

    async def async_essai(self) -> None:
        """Essai de sirène : 2 secondes."""
        await self.async_marche(DUREE_ESSAI)

    @callback
    def arreter(self) -> None:
        """Déchargement : annule l'arrêt programmé (les sirènes restent en l'état)."""
        self._annuler_arret()

    def _annuler_arret(self) -> None:
        if self._arret_programme is not None:
            self._arret_programme()
            self._arret_programme = None

    def _avec_duree(self, entite: str) -> bool:
        state = self._hass.states.get(entite)
        if state is None:
            return False
        fonctions = state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) or 0
        return bool(fonctions & SirenEntityFeature.DURATION)

    async def _appeler(self, domaine: str, service: str, donnees: dict[str, Any]) -> None:
        """Appel de service ; un échec est tracé sans interrompre la centrale."""
        try:
            await self._hass.services.async_call(domaine, service, donnees, blocking=True)
        except HomeAssistantError as err:
            _LOGGER.warning(
                "Sirène %s : %s.%s en échec (%s)",
                donnees[ATTR_ENTITY_ID],
                domaine,
                service,
                err,
            )
