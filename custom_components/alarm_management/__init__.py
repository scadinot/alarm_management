"""Alarm Management : centrale d'alarme pour Home Assistant."""
from __future__ import annotations

import copy

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .centrale import Centrale
from .const import (
    CONF_INFORMATIONS,
    CONF_INFORMATIONS_LIGNES,
    CONF_INFORMATIONS_MODE,
    DOMAIN,
    MODE_EXPERT,
    MODE_LIGNES,
    OPTIONS_PAR_DEFAUT,
)
from .frontend import async_register_panel, async_unregister_panel
from .services import enregistrer_actions
from .websocket import enregistrer_commandes

PLATFORMS = ["alarm_control_panel", "binary_sensor", "button", "sensor"]
CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

type AlarmManagementConfigEntry = ConfigEntry[Centrale]


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Déclare les actions et les commandes du panneau une fois par instance ;
    elles retrouvent l'entrée à l'appel."""
    enregistrer_actions(hass)
    enregistrer_commandes(hass)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """1.1 -> 1.2 : complète les options des alertes (0.2.0) sans toucher aux présentes ;
    1.2 -> 1.3 : ajoute le mode et les lignes du message d'informations."""
    if entry.version > 1:
        return False
    if entry.version == 1 and entry.minor_version < 2:
        hass.config_entries.async_update_entry(
            entry,
            options={**copy.deepcopy(OPTIONS_PAR_DEFAUT), **entry.options},
            minor_version=2,
        )
    if entry.version == 1 and entry.minor_version < 3:
        # 1.2 -> 1.3 : le message d'informations en lignes ; un modèle déjà
        # écrit reste lu tel quel (mode expert).
        options = dict(entry.options)
        if CONF_INFORMATIONS_MODE not in options:
            options[CONF_INFORMATIONS_MODE] = (
                MODE_EXPERT if str(options.get(CONF_INFORMATIONS) or "").strip() else MODE_LIGNES
            )
        if CONF_INFORMATIONS_LIGNES not in options:
            options[CONF_INFORMATIONS_LIGNES] = []
        hass.config_entries.async_update_entry(entry, options=options, minor_version=3)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> bool:
    """Met en place le panneau puis la centrale ; toute modification de l'entrée
    la recharge (le panneau reste enregistré)."""
    await async_register_panel(hass)
    centrale = Centrale(hass, entry)
    try:
        await centrale.async_demarrer()
    except Exception:
        await centrale.async_arreter()
        raise
    entry.runtime_data = centrale
    try:
        await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    except Exception:
        # Pas de centrale démarrée sans entrée chargée (écoutes, minuteries).
        await centrale.async_arreter()
        raise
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


async def async_remove_entry(hass: HomeAssistant, entry: AlarmManagementConfigEntry) -> None:
    """Entrée supprimée : le panneau quitte la barre latérale."""
    async_unregister_panel(hass)
