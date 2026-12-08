"""Panneau d'alarme « Alarme »."""
from __future__ import annotations

from typing import Any

from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelEntity,
    AlarmControlPanelEntityFeature,
    AlarmControlPanelState,
    CodeFormat,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AlarmManagementConfigEntry
from .centrale import Centrale
from .entite import EntiteAlarme
from .machine import Mode
from .services import SOURCE_SERVICE, lever_refus
from .stockage import Entree


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlarmManagementConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([PanneauAlarme(entry.runtime_data, entry.entry_id)])


class PanneauAlarme(EntiteAlarme, AlarmControlPanelEntity):
    """Reflète la machine d'états ; les ordres passent par la centrale (source « service »)."""

    _attr_name = None  # porte le nom de l'appareil : « Alarme »
    _attr_supported_features = (
        AlarmControlPanelEntityFeature.ARM_AWAY
        | AlarmControlPanelEntityFeature.ARM_NIGHT
        | AlarmControlPanelEntityFeature.ARM_VACATION
        | AlarmControlPanelEntityFeature.TRIGGER
    )
    _attr_code_format = CodeFormat.NUMBER
    _attr_code_arm_required = False

    def __init__(self, centrale: Centrale, entry_id: str) -> None:
        super().__init__(centrale, entry_id, "alarme")

    @property
    def alarm_state(self) -> AlarmControlPanelState:
        return AlarmControlPanelState(self._centrale.etat_public()["etat"])

    @property
    def changed_by(self) -> str | None:
        return self._centrale.etat_public()["par"]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        public = self._centrale.etat_public()
        noms = public["capteurs"]
        declenchements: list[Entree] = self._centrale.journal.lire(types={"alerte"}, limite=1)
        return {
            "capteurs_ouverts": [noms[i] for i in public["capteurs_ouverts"]],
            "capteurs_exclus": [noms[i] for i in public["capteurs_exclus"]],
            "par": public["par"],
            "delai": public["delai_restant"],
            "dernier_declenchement": declenchements[0].horodatage if declenchements else None,
        }

    async def _armer(self, mode: Mode, code: str | None) -> None:
        if not await self._centrale.async_armer(mode, code=code, source=SOURCE_SERVICE):
            lever_refus(self._centrale)

    async def async_alarm_arm_away(self, code: str | None = None) -> None:
        await self._armer(Mode.ABSENT, code)

    async def async_alarm_arm_night(self, code: str | None = None) -> None:
        await self._armer(Mode.NUIT, code)

    async def async_alarm_arm_vacation(self, code: str | None = None) -> None:
        await self._armer(Mode.VACANCES, code)

    async def async_alarm_disarm(self, code: str | None = None) -> None:
        if not await self._centrale.async_desarmer(code=code, source=SOURCE_SERVICE):
            lever_refus(self._centrale)

    async def async_alarm_trigger(self, code: str | None = None) -> None:
        await self._centrale.async_panique(par=SOURCE_SERVICE)
