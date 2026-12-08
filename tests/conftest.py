"""Fixtures communes de la suite de tests Alarm Management."""
from __future__ import annotations

import copy

import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.alarm_management.const import (
    DOMAIN,
    OPTIONS_PAR_DEFAUT,
    TITRE,
)


@pytest.fixture(autouse=True)
def enable_custom_integrations_auto(enable_custom_integrations):
    """Autorise le chargement des extensions personnalisées dans les tests."""
    yield


@pytest.fixture
def entree() -> MockConfigEntry:
    """Entrée unique, avec les options par défaut."""
    return MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=copy.deepcopy(OPTIONS_PAR_DEFAUT),
        unique_id=DOMAIN,
        title=TITRE,
    )
