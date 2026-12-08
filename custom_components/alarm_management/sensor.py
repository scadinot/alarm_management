"""Capteur « Dernier événement »."""
from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AlarmManagementConfigEntry
from .centrale import Centrale
from .entite import EntiteAlarme


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlarmManagementConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    async_add_entities([DernierEvenement(entry.runtime_data, entry.entry_id)])


class DernierEvenement(EntiteAlarme, SensorEntity):
    """Texte du dernier événement public (jamais une alerte de contrainte)."""

    _attr_translation_key = "dernier_evenement"

    def __init__(self, centrale: Centrale, entry_id: str) -> None:
        super().__init__(centrale, entry_id, "dernier_evenement")

    @property
    def native_value(self) -> str | None:
        dernier = self._centrale.etat_public()["dernier_evenement"]
        return None if dernier is None else dernier["message"][:255]

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        dernier = self._centrale.etat_public()["dernier_evenement"] or {}
        return {"type": dernier.get("type"), "horodatage": dernier.get("horodatage")}
