"""Base commune des entités : un appareil « Alarme », mise à jour par la centrale."""
from __future__ import annotations

from homeassistant.core import callback
from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .centrale import Centrale
from .const import DOMAIN, TITRE


class EntiteAlarme(Entity):
    """Entité de l'appareil unique de l'entrée, rafraîchie par ``Centrale.ecouter``."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(self, centrale: Centrale, entry_id: str, cle: str) -> None:
        self._centrale = centrale
        self._attr_unique_id = f"{entry_id}_{cle}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry_id)}, name=TITRE, manufacturer="Alarm Management"
        )

    async def async_added_to_hass(self) -> None:
        # Abonnement défait à la suppression de l'entité.
        self.async_on_remove(self._centrale.ecouter(self._rafraichir))

    @callback
    def _rafraichir(self) -> None:
        self.async_write_ha_state()
