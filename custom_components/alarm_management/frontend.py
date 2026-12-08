"""Panneau latéral « Alarme ».

Sert le fichier JS du panneau via l'URL statique `/alarm_management_static` et
déclare une entrée dans la barre latérale. Le panneau ne reçoit aucun
identifiant d'entité : il interroge les commandes WebSocket de l'intégration.
"""
from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend, panel_custom
from homeassistant.components.http import StaticPathConfig
from homeassistant.core import HomeAssistant, callback
from homeassistant.loader import async_get_integration

from .const import DOMAIN

PANEL_URL_PATH = "alarme"
PANEL_TITLE = "Alarme"
PANEL_ICON = "mdi:shield-home"
PANEL_NAME = "alarm-management-panel"  # nom du Web Component

STATIC_PATH = "/alarm_management_static"
JS_FILENAME = "alarm_management_panel.js"

_STATIC_KEY = f"{DOMAIN}_static_registered"
# Vrai seulement si le panneau « alarme » en place a été créé par nous.
_PANEL_KEY = f"{DOMAIN}_panel_registered"


async def async_register_panel(hass: HomeAssistant) -> None:
    """Enregistre le panneau, une fois par instance (un rechargement n'y touche pas)."""
    if not hass.data.get(_STATIC_KEY):
        dossier = Path(__file__).parent / "frontend"
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_PATH, str(dossier), cache_headers=False)]
        )
        hass.data[_STATIC_KEY] = True

    if PANEL_URL_PATH in hass.data.get(frontend.DATA_PANELS, {}):
        return  # le nôtre (rechargement) ou celui d'un autre : on n'y touche pas

    # Version dans l'adresse : chaque mise à jour a sa propre adresse, le
    # navigateur ne peut pas ressortir l'ancien fichier de son cache.
    integration = await async_get_integration(hass, DOMAIN)
    await panel_custom.async_register_panel(
        hass=hass,
        webcomponent_name=PANEL_NAME,
        frontend_url_path=PANEL_URL_PATH,
        module_url=f"{STATIC_PATH}/{JS_FILENAME}?v={integration.version}",
        sidebar_title=PANEL_TITLE,
        sidebar_icon=PANEL_ICON,
        config={},
        require_admin=False,
        embed_iframe=False,
    )
    hass.data[_PANEL_KEY] = True


@callback
def async_unregister_panel(hass: HomeAssistant) -> None:
    """Retire le panneau, seulement s'il a été créé par Alarm Management."""
    if hass.data.pop(_PANEL_KEY, False) and PANEL_URL_PATH in hass.data.get(
        frontend.DATA_PANELS, {}
    ):
        frontend.async_remove_panel(hass, PANEL_URL_PATH)
