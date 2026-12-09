"""Capteurs « Prête » : la marche d'un mode serait-elle acceptée maintenant ?"""
from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import AlarmManagementConfigEntry
from .centrale import Centrale
from .const import CONF_ACTIF, CONF_MODES
from .entite import EntiteAlarme
from .machine import Mode


async def async_setup_entry(
    hass: HomeAssistant,
    entry: AlarmManagementConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Un capteur par mode actif (un changement d'options recharge l'entrée)."""
    modes = entry.options[CONF_MODES]
    async_add_entities(
        [
            *(
                PreteMode(entry.runtime_data, entry.entry_id, mode)
                for mode in Mode
                if modes.get(mode.value, {}).get(CONF_ACTIF)
            ),
            ChaineOperationnelle(entry.runtime_data, entry.entry_id),
        ]
    )


class PreteMode(EntiteAlarme, BinarySensorEntity):
    def __init__(self, centrale: Centrale, entry_id: str, mode: Mode) -> None:
        super().__init__(centrale, entry_id, f"prete_{mode.value}")
        self._mode = mode
        self._attr_translation_key = f"prete_{mode.value}"

    @property
    def is_on(self) -> bool:
        return not self._centrale.machine.pret(self._mode)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        noms = self._centrale.etat_public()["capteurs"]
        return {"capteurs_bloquants": [noms[i] for i in self._centrale.machine.pret(self._mode)]}


class ChaineOperationnelle(EntiteAlarme, BinarySensorEntity):
    """La chaîne d'alerte (app ha-sip-ng, ligne SIP) fonctionne-t-elle ? Indisponible
    quand elle n'est pas surveillée (pas d'app) ou que son état est illisible."""

    _attr_translation_key = "chaine"

    def __init__(self, centrale: Centrale, entry_id: str) -> None:
        super().__init__(centrale, entry_id, "chaine")

    @property
    def _operationnelle(self) -> bool | None:
        return self._centrale.etat_public()["chaine"]["operationnelle"]

    @property
    def available(self) -> bool:
        return self._operationnelle is not None

    @property
    def is_on(self) -> bool | None:
        return self._operationnelle
