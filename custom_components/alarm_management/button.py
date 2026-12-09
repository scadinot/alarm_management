"""Bouton « Essai de sirène »."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AlarmManagementConfigEntry
from .centrale import Centrale
from .entite import EntiteAlarme
from .services import lever_essai_refuse


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlarmManagementConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities(
        [
            EssaiSirene(entry.runtime_data, entry.entry_id),
            EssaiChaine(entry.runtime_data, entry.entry_id),
        ]
    )


class EssaiSirene(EntiteAlarme, ButtonEntity):
    _attr_translation_key = "essai_sirene"

    def __init__(self, centrale: Centrale, entry_id: str) -> None:
        super().__init__(centrale, entry_id, "essai_sirene")

    async def async_press(self) -> None:
        if not await self._centrale.async_essai_sirene():
            lever_essai_refuse()


class EssaiChaine(EntiteAlarme, ButtonEntity):
    _attr_translation_key = "essai_chaine"

    def __init__(self, centrale: Centrale, entry_id: str) -> None:
        super().__init__(centrale, entry_id, "essai_chaine")

    async def async_press(self) -> None:
        if not self._centrale.alerteur.essai(None):
            lever_essai_refuse()
