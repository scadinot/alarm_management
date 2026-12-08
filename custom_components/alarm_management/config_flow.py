"""Assistant de configuration d'Alarm Management : entrée unique sans champ.

Tout le reste (modes, sirènes, personnes, capteurs…) se règle ensuite dans les
options et les sous-entrées.
"""
from __future__ import annotations

import copy
from typing import Any

from homeassistant.config_entries import ConfigFlow, ConfigFlowResult

from .const import DOMAIN, OPTIONS_PAR_DEFAUT, TITRE


class AlarmManagementConfigFlow(ConfigFlow, domain=DOMAIN):
    """Crée l'unique entrée avec les options par défaut."""

    VERSION = 1

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Étape unique, sans champ."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(
            title=TITRE, data={}, options=copy.deepcopy(OPTIONS_PAR_DEFAUT)
        )
