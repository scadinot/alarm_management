"""Alarm Management : centrale d'alarme pour Home Assistant."""
from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .centrale import Centrale

type AlarmManagementConfigEntry = ConfigEntry[Centrale]


async def async_setup_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> bool:
    """Met en place la centrale ; toute modification de l'entrée la recharge."""
    centrale = Centrale(hass, entry)
    try:
        await centrale.async_demarrer()
    except Exception:
        await centrale.async_arreter()
        raise
    entry.runtime_data = centrale
    entry.async_on_unload(entry.add_update_listener(_async_recharger))
    return True


async def _async_recharger(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> None:
    """Options ou sous-entrées modifiées : rechargement."""
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> bool:
    """Décharge l'entrée : la centrale écrit son état et annule ses minuteries."""
    await entry.runtime_data.async_arreter()
    return True
