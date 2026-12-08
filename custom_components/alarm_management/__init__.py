"""Alarm Management : centrale d'alarme pour Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .centrale import Centrale
from .const import DOMAIN
from .services import enregistrer_actions

PLATFORMS = ["alarm_control_panel", "binary_sensor", "button", "sensor"]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type AlarmManagementConfigEntry = ConfigEntry[Centrale]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Déclare les actions une fois par instance ; elles retrouvent l'entrée à l'appel."""
    enregistrer_actions(hass)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> bool:
    """Met en place la centrale ; toute modification de l'entrée la recharge."""
    centrale = Centrale(hass, entry)
    try:
        await centrale.async_demarrer()
    except Exception:
        await centrale.async_arreter()
        raise
    entry.runtime_data = centrale
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_async_recharger))
    return True


async def _async_recharger(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> None:
    """Options ou sous-entrées modifiées : rechargement."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> bool:
    """Décharge l'entrée : la centrale écrit son état et annule ses minuteries."""
    if not await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        return False
    await entry.runtime_data.async_arreter()
    return True
