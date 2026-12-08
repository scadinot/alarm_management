"""Tests de l'assistant de configuration."""
from __future__ import annotations

from homeassistant.data_entry_flow import FlowResultType

from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT


async def test_creation_entree(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Alarme"
    assert result["options"] == OPTIONS_PAR_DEFAUT
    assert result["options"]["rodage"] is True


async def test_une_seule_entree(hass, entree):
    entree.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
