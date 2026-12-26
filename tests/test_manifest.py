"""Tests du manifeste et de hacs.json."""
from __future__ import annotations

import json
from pathlib import Path

RACINE = Path(__file__).parent.parent
MANIFEST = RACINE / "custom_components" / "alarm_management" / "manifest.json"


def test_manifest():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["domain"] == "alarm_management"
    assert data["name"] == "Alarm Management"
    assert data["version"] == "0.2.10"
    assert data["single_config_entry"] is True and data["config_flow"] is True
    assert data["requirements"] == []
    assert {"http", "frontend", "panel_custom", "webhook", "websocket_api"} <= set(
        data["dependencies"]
    )
    assert "hassio" in data["after_dependencies"]


def test_hacs():
    data = json.loads((RACINE / "hacs.json").read_text(encoding="utf-8"))
    assert data == {
        "name": "Alarm Management",
        "content_in_root": False,
        "render_readme": True,
        "homeassistant": "2026.3.0",
    }
