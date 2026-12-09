"""Tests de la surveillance de la chaîne d'alerte (``chaine.py``) : partie pure
(``EtatChaine``) puis branchement sur la centrale et l'Alerteur. La lecture de
l'app est patchée (``etat_app``) : aucun Supervisor."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from aiohasupervisor import SupervisorError, SupervisorNotFoundError
from aiohasupervisor.models import AddonState
from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.alarm_management.chaine import EtatChaine, etat_app
from custom_components.alarm_management.const import DOMAIN
from test_alerteur import contact
from test_centrale import BAIE, avancer, capteur, installer, stabiliser

APP = "ha-sip-ng est arrêtée"
MSG_APP = "Chaîne d'alerte : app ha-sip-ng arrêtée"
MSG_ILLISIBLE = "Chaîne d'alerte : enregistrement SIP illisible"
MSG_RETABLIE = "Chaîne d'alerte rétablie"
SLUG = "abcd1234_ha-sip-ng"
ENREGISTREMENT = "sensor.ha_sip_registration_1"
LECTURE = "custom_components.alarm_management.chaine.etat_app"


def msg_ligne(etat: str) -> str:
    return f"Chaîne d'alerte : ligne SIP non enregistrée ({etat})"


# --- Partie pure ----------------------------------------------------------------


def test_defaut_ligne_apres_5_min():
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, "unregistered", 0) == []
    assert chaine.operationnelle is False
    assert chaine.evaluer(True, "unregistered", 299) == []
    assert chaine.evaluer(True, "unregistered", 300) == [msg_ligne("unregistered")]
    # Une seule fois par défaut.
    assert chaine.evaluer(True, "unregistered", 900) == []
    assert chaine.evaluer(True, "failed", 1000) == []


def test_defaut_app_apres_5_min():
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(False, "registered", 10) == []
    assert chaine.evaluer(False, "registered", 309) == []
    assert chaine.evaluer(False, "registered", 310) == [MSG_APP]
    assert chaine.operationnelle is False


def test_compte_depuis_debut():
    """Avant la fin de la stabilisation, rien ne compte."""
    chaine = EtatChaine(debut=1000)
    assert chaine.evaluer(False, "registered", 0) == []
    assert chaine.evaluer(False, "registered", 1200) == []
    assert chaine.evaluer(False, "registered", 1299) == []
    assert chaine.evaluer(False, "registered", 1300) == [MSG_APP]


def test_illisible_apres_15_min_pas_avant():
    # Capteur absent au démarrage, puis « registered » à 10 min : aucune alerte.
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, None, 0) == []
    assert chaine.operationnelle is None
    assert chaine.evaluer(True, None, 600) == []
    assert chaine.evaluer(True, "registered", 600) == []
    assert chaine.operationnelle is True
    assert chaine.evaluer(True, "registered", 5000) == []
    # Illisible 15 min d'affilée : alerte.
    autre = EtatChaine(debut=0)
    assert autre.evaluer(None, "registered", 0) == []
    assert autre.evaluer(None, "registered", 899) == []
    assert autre.evaluer(None, "registered", 900) == [MSG_ILLISIBLE]
    assert autre.evaluer(None, "registered", 2000) == []


def test_retablie_une_fois():
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, "failed", 0) == []
    assert chaine.evaluer(True, "failed", 300) == [msg_ligne("failed")]
    assert chaine.evaluer(True, "registered", 400) == [MSG_RETABLIE]
    assert chaine.evaluer(True, "registered", 460) == []
    assert chaine.operationnelle is True


def test_pas_de_retablie_sans_alerte():
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, "unregistered", 0) == []
    assert chaine.evaluer(True, "registered", 100) == []
    # Le décompte repart à zéro après le retour.
    assert chaine.evaluer(True, "unregistered", 200) == []
    assert chaine.evaluer(True, "unregistered", 450) == []
    assert chaine.evaluer(True, "unregistered", 500) == [msg_ligne("unregistered")]


def test_oscillation_ligne_illisible_alerte_a_5_min():
    """unregistered ↔ unavailable toutes les 2 min : le compte n'est pas remis
    à zéro au changement de genre ; un défaut franc lu fixe le délai à 5 min."""
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, "unregistered", 0) == []
    assert chaine.evaluer(True, None, 120) == []
    assert chaine.evaluer(True, "unregistered", 240) == []
    assert chaine.evaluer(True, None, 300) == [MSG_ILLISIBLE]
    assert chaine.evaluer(True, "unregistered", 360) == []
    assert chaine.evaluer(True, None, 480) == []
    assert chaine.evaluer(True, "registered", 600) == [MSG_RETABLIE]


def test_illisible_puis_defaut_franc_alerte_a_5_min_du_debut():
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(True, None, 0) == []
    assert chaine.evaluer(True, None, 200) == []
    assert chaine.evaluer(True, "failed", 299) == []
    assert chaine.evaluer(True, "failed", 300) == [msg_ligne("failed")]


def test_app_arretee_puis_illisible_une_seule_alerte():
    """Une alerte par période de défaut, quel qu'en soit le genre, puis
    « rétablie » une seule fois."""
    chaine = EtatChaine(debut=0)
    assert chaine.evaluer(False, "registered", 0) == []
    assert chaine.evaluer(False, "registered", 300) == [MSG_APP]
    for t in range(360, 3000, 60):
        assert chaine.evaluer(None, "registered", t) == []
    assert chaine.evaluer(True, "failed", 3000) == []
    assert chaine.evaluer(True, "registered", 3060) == [MSG_RETABLIE]
    assert chaine.evaluer(True, "registered", 3120) == []


# --- Branchement ----------------------------------------------------------------


async def minutes(hass, freezer, secondes: int) -> None:
    """Avance par pas de 60 s : chaque pas déclenche une lecture."""
    for _ in range(secondes // 60):
        await avancer(hass, freezer, 60)


async def installer_chaine(hass, freezer, *, app: bool | None = True, **options):
    services = {
        nom: async_mock_service(hass, "notify", nom)
        for nom in ("mobile_app_a", "secours")
    }
    hass.states.async_set(BAIE, "off")
    if options.get("sip_app"):
        # Chaîne surveillée seulement si le téléphone est configuré (ruling 13).
        options = {"sip_domaine": "sip.example.net", "sip_webhook": "ha_sip_global", **options}
    lecture = AsyncMock(return_value=app)
    with patch(LECTURE, lecture):
        entree = await installer(
            hass,
            capteur("baie", BAIE, "fenetre"),
            contact("a", "A", rang=1, notify="notify.mobile_app_a"),
            secours="notify.secours",
            rodage=False,
            **options,
        )
        await stabiliser(hass, freezer)
    return entree, services, lecture


def entite(hass, entree) -> str:
    ident = er.async_get(hass).async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entree.entry_id}_chaine"
    )
    assert ident is not None
    return ident


async def test_entite_chaine_indisponible_puis_on(hass, freezer):
    entree, _, lecture = await installer_chaine(
        hass, freezer, sip_app=SLUG, sip_enregistrement=ENREGISTREMENT
    )
    ident = entite(hass, entree)
    # Capteur absent (après un redémarrage) : illisible.
    assert hass.states.get(ident).state == "unavailable"
    assert entree.runtime_data.etat_public()["chaine"] == {"operationnelle": None}

    with patch(LECTURE, lecture):
        hass.states.async_set(ENREGISTREMENT, "registered")
        await hass.async_block_till_done()
        assert hass.states.get(ident).state == "on"
        assert entree.runtime_data.etat_public()["chaine"] == {"operationnelle": True}

        hass.states.async_set(ENREGISTREMENT, "unregistered")
        await hass.async_block_till_done()
        assert hass.states.get(ident).state == "off"
        assert entree.runtime_data.etat_public()["chaine"] == {"operationnelle": False}

    assert entree.state is ConfigEntryState.LOADED


async def test_alerte_chaine_vers_secours(hass, freezer):
    entree, services, lecture = await installer_chaine(
        hass, freezer, sip_app=SLUG, sip_enregistrement=ENREGISTREMENT
    )
    hass.states.async_set(ENREGISTREMENT, "unregistered")
    with patch(LECTURE, lecture):
        await hass.async_block_till_done()
        await minutes(hass, freezer, 240)
        assert [a.data["message"] for a in services["secours"]] == []
        await minutes(hass, freezer, 60)
        await minutes(hass, freezer, 60)
        texte = msg_ligne("unregistered")
        assert [a.data["message"] for a in services["mobile_app_a"]] == [texte]
        assert [a.data["message"] for a in services["secours"]] == [texte]

        # Rétablissement : une notification, une seule.
        hass.states.async_set(ENREGISTREMENT, "registered")
        await hass.async_block_till_done()
        await minutes(hass, freezer, 120)
        assert [a.data["message"] for a in services["secours"]] == [texte, MSG_RETABLIE]
        assert [a.data["message"] for a in services["mobile_app_a"]] == [texte, MSG_RETABLIE]


async def test_app_arretee_alerte(hass, freezer):
    entree, services, lecture = await installer_chaine(
        hass, freezer, app=False, sip_app=SLUG
    )
    # Sans capteur d'enregistrement, l'app arrêtée reste un défaut franc.
    assert hass.states.get(entite(hass, entree)).state == "off"
    with patch(LECTURE, lecture):
        for _ in range(6):
            await avancer(hass, freezer, 60)
    assert [a.data["message"] for a in services["secours"]] == [MSG_APP]


async def test_sans_capteur_enregistrement_illisible(hass, freezer):
    """App démarrée mais aucun capteur d'enregistrement choisi : rien ne prouve
    que la ligne est enregistrée ; entité indisponible, alerte après 15 min."""
    entree, services, lecture = await installer_chaine(hass, freezer, sip_app=SLUG)
    assert hass.states.get(entite(hass, entree)).state == "unavailable"
    assert entree.runtime_data.etat_public()["chaine"] == {"operationnelle": None}
    with patch(LECTURE, lecture):
        await minutes(hass, freezer, 840)
        assert services["secours"] == []
        await minutes(hass, freezer, 120)
    assert [a.data["message"] for a in services["secours"]] == [MSG_ILLISIBLE]
    assert hass.states.get(entite(hass, entree)).state == "unavailable"


async def test_sans_app_entite_indisponible_et_aucune_alerte(hass, freezer):
    entree, services, lecture = await installer_chaine(hass, freezer, app=False)
    assert hass.states.get(entite(hass, entree)).state == "unavailable"
    assert entree.runtime_data.etat_public()["chaine"] == {"operationnelle": None}
    for _ in range(40):
        await avancer(hass, freezer, 60)
    lecture.assert_not_called()
    assert services["secours"] == []
    assert services["mobile_app_a"] == []


async def test_telephone_incomplet_chaine_non_surveillee(hass, freezer):
    """Ruling 13 : sans domaine ou webhook, les appels sont désactivés et la
    chaîne n'est pas surveillée (entité indisponible, aucune alerte)."""
    for options in (
        {"sip_app": SLUG, "sip_domaine": "", "sip_webhook": "w"},
        {"sip_app": SLUG, "sip_domaine": "d", "sip_webhook": ""},
    ):
        entree, services, lecture = await installer_chaine(hass, freezer, app=False, **options)
        assert hass.states.get(entite(hass, entree)).state == "unavailable"
        with patch(LECTURE, lecture):
            for _ in range(10):
                await avancer(hass, freezer, 60)
        lecture.assert_not_called()
        assert services["secours"] == []
        assert await hass.config_entries.async_remove(entree.entry_id)
        await hass.async_block_till_done()


async def test_supervisor_indisponible_alerte_apres_15_min(hass, freezer):
    entree, services, lecture = await installer_chaine(
        hass, freezer, app=None, sip_app=SLUG, sip_enregistrement=ENREGISTREMENT
    )
    hass.states.async_set(ENREGISTREMENT, "registered")
    with patch(LECTURE, lecture):
        await hass.async_block_till_done()
        await minutes(hass, freezer, 600)
        assert services["secours"] == []
        await minutes(hass, freezer, 420)
    assert [a.data["message"] for a in services["secours"]] == [MSG_ILLISIBLE]
    assert hass.states.get(entite(hass, entree)).state == "unavailable"


# --- Lecture de l'app au Supervisor ----------------------------------------------

CLIENT = "homeassistant.components.hassio.get_supervisor_client"


def client_supervisor(**addon_info) -> MagicMock:
    client = MagicMock()
    client.addons.addon_info = AsyncMock(**addon_info)
    return client


@pytest.mark.parametrize(
    ("etat", "attendu"),
    [
        (AddonState.STARTED, True),
        (AddonState.STOPPED, False),
        (AddonState.STARTUP, False),
        (AddonState.ERROR, False),
    ],
)
async def test_etat_app_demande_au_supervisor(hass, etat, attendu):
    """L'état vient d'``addon_info`` à chaque lecture, jamais du cache de
    ``get_addons_info`` (qui peut garder « started »)."""
    client = client_supervisor(return_value=SimpleNamespace(state=etat))
    with (
        patch(CLIENT, return_value=client),
        patch(
            "homeassistant.components.hassio.get_addons_info",
            return_value={SLUG: {"state": "started"}},
        ),
    ):
        assert await etat_app(hass, SLUG) is attendu
        assert await etat_app(hass, SLUG) is attendu
    assert client.addons.addon_info.await_count == 2
    client.addons.addon_info.assert_awaited_with(SLUG)


@pytest.mark.parametrize(
    "erreur", [SupervisorError("indisponible"), SupervisorNotFoundError("inconnue")]
)
async def test_etat_app_supervisor_en_erreur_illisible(hass, erreur):
    with patch(CLIENT, return_value=client_supervisor(side_effect=erreur)):
        assert await etat_app(hass, SLUG) is None


async def test_etat_app_sans_supervisor_illisible(hass):
    """Composant hassio absent : illisible, sans exception."""
    assert await etat_app(hass, SLUG) is None


async def test_etat_app_supervisor_trop_lent_illisible(hass):
    async def lent(_slug):
        await asyncio.sleep(3600)

    with (
        patch(CLIENT, return_value=client_supervisor(side_effect=lent)),
        patch("custom_components.alarm_management.chaine.DELAI_LECTURE_APP", 0.01),
    ):
        assert await etat_app(hass, SLUG) is None
