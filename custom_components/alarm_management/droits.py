"""Droit de commander l'alarme (panneau WebSocket et actions)."""
from __future__ import annotations

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN


def peut_commander(hass: HomeAssistant, utilisateur: User, entry_id: str) -> bool:
    """Vrai si ``utilisateur`` peut commander le panneau d'alarme de l'entrée.

    Un administrateur passe toujours ; sinon il faut ``POLICY_CONTROL`` sur
    l'entité ``alarm_control_panel`` de l'intégration (refus si elle est
    introuvable). Le code, quand il est demandé, ne fait que compléter ce droit.
    """
    if utilisateur.is_admin:
        return True
    entite = er.async_get(hass).async_get_entity_id(
        "alarm_control_panel", DOMAIN, f"{entry_id}_alarme"
    )
    return entite is not None and utilisateur.permissions.check_entity(
        entite, POLICY_CONTROL
    )
