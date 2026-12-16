"""Tests des automatismes : départ de tous, heure de nuit, jamais d'arrêt automatique."""
from __future__ import annotations

import copy
import inspect
from datetime import datetime

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.alarm_management import automatismes
from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT, TITRE
from custom_components.alarm_management.machine import Etat, Mode
from test_centrale import BAIE, capteur

ABSENT = "ALARM_MANAGEMENT_ARM_AWAY"
NUIT = "ALARM_MANAGEMENT_ARM_NIGHT"


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    """Décharge les entrées encore chargées : aucune minuterie ne reste."""
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


def personne(ident: str, entite: str | None, notify: str | None) -> dict:
    return {
        "data": {
            "code": None,
            "contrainte": None,
            "arret_permis": True,
            "entite_personne": entite,
            "notify": notify,
            "telephone": None,
        },
        "subentry_id": ident,
        "subentry_type": "personne",
        "title": ident,
        "unique_id": None,
    }


async def installer(hass: HomeAssistant, *sous_entrees: dict, **options) -> MockConfigEntry:
    opts = copy.deepcopy(OPTIONS_PAR_DEFAUT)
    opts.update(options)
    entree = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=opts,
        unique_id=DOMAIN,
        title=TITRE,
        subentries_data=list(sous_entrees),
    )
    entree.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    return entree


async def deux_personnes(
    hass: HomeAssistant, etat_a="home", etat_b="home", *, capteurs=(), **options
):
    hass.states.async_set("person.a", etat_a)
    hass.states.async_set("person.b", etat_b)
    envois = async_mock_service(hass, "notify", "mobile_app_a")
    envois_b = async_mock_service(hass, "notify", "mobile_app_b")
    entree = await installer(
        hass,
        personne("a", "person.a", "notify.mobile_app_a"),
        personne("b", "person.b", "mobile_app_b"),
        *capteurs,
        **options,
    )
    return entree, envois, envois_b


async def etat(hass: HomeAssistant, entite: str, valeur: str) -> None:
    hass.states.async_set(entite, valeur)
    await hass.async_block_till_done()


async def action(hass: HomeAssistant, nom: str) -> None:
    hass.bus.async_fire("mobile_app_notification_action", {"action": nom})
    await hass.async_block_till_done()


async def avancer(hass: HomeAssistant, freezer: FrozenDateTimeFactory, secondes: float) -> None:
    freezer.tick(secondes)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def centrale(entree: MockConfigEntry):
    return entree.runtime_data


async def tous_partent(hass: HomeAssistant) -> None:
    await etat(hass, "person.a", "not_home")
    await etat(hass, "person.b", "not_home")


def propositions(appels) -> list:
    return [a for a in appels if a.data["message"] != "clear_notification"]


def retraits(appels) -> list:
    return [a for a in appels if a.data["message"] == "clear_notification"]


def refus(appels) -> list:
    """Notifications de marche refusée (tag propre)."""
    return [a for a in appels if a.data["data"]["tag"] == automatismes.TAG_REFUS]


async def baie_ouverte(hass: HomeAssistant, **options):
    """Deux personnes à la maison et une fenêtre « Baie » ouverte."""
    hass.states.async_set(BAIE, "on")
    return await deux_personnes(hass, capteurs=[capteur("baie", BAIE, "fenetre")], **options)


# --- Départ de tous ---------------------------------------------------------------


async def test_depart_de_tous_propose(hass: HomeAssistant) -> None:
    _, a, b = await deux_personnes(hass)
    await tous_partent(hass)
    for envois in (a, b):
        assert len(envois) == 1
        assert envois[0].data["message"] == "Tout le monde est parti. Mettre l'alarme en marche ?"
        assert envois[0].data["data"]["actions"][0]["action"] == ABSENT
        assert envois[0].data["data"]["tag"]


async def test_depart_partiel_ne_propose_pas(hass: HomeAssistant) -> None:
    _, a, b = await deux_personnes(hass)
    await etat(hass, "person.a", "not_home")
    assert not a and not b


async def test_inconnu_ne_compte_pas_comme_parti(hass: HomeAssistant) -> None:
    _, a, _b = await deux_personnes(hass)
    await etat(hass, "person.a", "not_home")
    await etat(hass, "person.b", "unavailable")
    assert not a


async def test_aucune_personne_liee_inactif(hass: HomeAssistant) -> None:
    envois = async_mock_service(hass, "notify", "mobile_app_a")
    entree = await installer(hass, personne("a", None, "mobile_app_a"), marche_auto_minutes=1)
    hass.states.async_set("person.a", "not_home")
    await hass.async_block_till_done()
    assert not envois
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_centrale_deja_armee_ne_propose_pas(hass: HomeAssistant) -> None:
    entree, a, _b = await deux_personnes(hass)
    assert await centrale(entree).async_armer(Mode.NUIT, code=None, source="test")
    await tous_partent(hass)
    assert not a


async def test_action_notification_arme(hass: HomeAssistant) -> None:
    entree, _a, _b = await deux_personnes(hass)
    await tous_partent(hass)
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is not Etat.ARRETEE
    assert centrale(entree).machine.mode is Mode.ABSENT
    assert centrale(entree).machine.par == "notification"


async def test_action_tardive_ou_inconnue_ignoree(hass: HomeAssistant) -> None:
    entree, _a, _b = await deux_personnes(hass)
    await action(hass, ABSENT)  # aucune proposition
    await action(hass, "AUTRE")
    assert centrale(entree).machine.etat is Etat.ARRETEE
    await tous_partent(hass)
    await etat(hass, "person.a", "home")  # retour : proposition annulée
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_action_acceptee_une_seule_fois(hass: HomeAssistant) -> None:
    entree, _a, _b = await deux_personnes(hass)
    c = centrale(entree)
    appels: list = []
    vrai = c.async_armer

    async def espion(mode, **kwargs):
        appels.append(mode)
        return await vrai(mode, **kwargs)

    c.async_armer = espion  # type: ignore[method-assign]
    await tous_partent(hass)
    await action(hass, ABSENT)
    await action(hass, ABSENT)
    assert appels == [Mode.ABSENT]


async def test_marche_auto_apres_delai(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    entree, _a, _b = await deux_personnes(hass, marche_auto_minutes=5)
    await tous_partent(hass)
    await avancer(hass, freezer, 299)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    await avancer(hass, freezer, 2)
    assert centrale(entree).machine.mode is Mode.ABSENT
    assert centrale(entree).machine.etat is not Etat.ARRETEE


async def test_marche_auto_sans_proposition(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await deux_personnes(hass, marche_auto_minutes=1, proposer_au_depart=False)
    await tous_partent(hass)
    assert not a and not b
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.mode is Mode.ABSENT


async def test_pas_de_proposition_si_desactivee_sans_delai(hass: HomeAssistant) -> None:
    entree, a, _b = await deux_personnes(hass, proposer_au_depart=False)
    await tous_partent(hass)
    assert not a
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_retour_annule_la_marche_auto(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await deux_personnes(hass, marche_auto_minutes=5)
    await tous_partent(hass)
    await etat(hass, "person.b", "home")
    # Proposition retirée, avec le même tag, chez les mêmes cibles.
    for envois in (a, b):
        assert len(retraits(envois)) == 1
        assert retraits(envois)[0].data["data"] == {"tag": propositions(envois)[0].data["data"]["tag"]}
    await avancer(hass, freezer, 600)
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_armement_par_un_autre_moyen_annule_la_proposition(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await deux_personnes(hass, marche_auto_minutes=5)
    await tous_partent(hass)
    assert await centrale(entree).async_armer(Mode.ABSENT, code=None, source="panneau")
    assert len(retraits(a)) == 1 and len(retraits(b)) == 1
    await action(hass, ABSENT)  # tardive
    await avancer(hass, freezer, 600)
    assert centrale(entree).machine.par == "panneau"


async def test_marche_refusee_ni_forcee_ni_retentee(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, _a, _b = await deux_personnes(hass)
    c = centrale(entree)
    appels: list = []

    async def refuse(mode, **kwargs):
        appels.append(kwargs)
        return False

    c.async_armer = refuse  # type: ignore[method-assign]
    await tous_partent(hass)
    await action(hass, ABSENT)
    assert len(appels) == 1
    assert not appels[0].get("forcer", False)
    await action(hass, ABSENT)
    assert len(appels) == 1  # pas de nouvel essai


async def test_marche_auto_refusee_notifiee(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Ruling 32 : une marche auto refusée est notifiée, jamais forcée."""
    entree, a, b = await baie_ouverte(hass, marche_auto_minutes=1, proposer_au_depart=False)
    await tous_partent(hass)
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    for envois in (a, b):
        assert [n.data["message"] for n in refus(envois)] == [
            "Mise en marche Absent impossible : Baie"
        ]


async def test_bouton_de_notification_refuse_notifie(hass: HomeAssistant) -> None:
    entree, a, b = await baie_ouverte(hass)
    await tous_partent(hass)
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    for envois in (a, b):
        assert [n.data["message"] for n in refus(envois)] == [
            "Mise en marche Absent impossible : Baie"
        ]
        assert refus(envois)[0].data["data"] == {"tag": automatismes.TAG_REFUS}


async def test_refus_autre_raison_en_francais(hass: HomeAssistant) -> None:
    modes = copy.deepcopy(OPTIONS_PAR_DEFAUT["modes"])
    modes["armed_away"]["actif"] = False
    entree, a, _b = await deux_personnes(hass, modes=modes)
    await tous_partent(hass)
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    assert [n.data["message"] for n in refus(a)] == [
        "Mise en marche Absent impossible : mode inactif"
    ]


# --- Heure de nuit ----------------------------------------------------------------


async def installer_la_nuit(hass, freezer, etat_a="home", etat_b="not_home", **options):
    local = dt_util.now().replace(hour=22, minute=29, second=0, microsecond=0)
    freezer.move_to(dt_util.as_utc(local))
    return await deux_personnes(hass, etat_a, etat_b, heure_nuit="22:30", **options)


async def test_heure_nuit_armer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    entree, a, _b = await installer_la_nuit(hass, freezer, action_nuit="armer")
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.mode is Mode.NUIT
    assert not a


async def test_heure_nuit_armer_refusee_notifiee(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    local = dt_util.now().replace(hour=22, minute=29, second=0, microsecond=0)
    freezer.move_to(dt_util.as_utc(local))
    entree, a, _b = await baie_ouverte(hass, heure_nuit="22:30", action_nuit="armer")
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    assert [n.data["message"] for n in refus(a)] == ["Mise en marche Nuit impossible : Baie"]


async def test_heure_nuit_proposer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    entree, a, b = await installer_la_nuit(hass, freezer, action_nuit="proposer")
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    for envois in (a, b):
        assert envois[0].data["data"]["actions"][0]["action"] == NUIT
    await action(hass, NUIT)
    assert centrale(entree).machine.mode is Mode.NUIT
    assert centrale(entree).machine.par == "notification"


async def test_heure_nuit_personne_absente_rien(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await installer_la_nuit(
        hass, freezer, etat_a="not_home", etat_b="not_home", action_nuit="armer"
    )
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.etat is Etat.ARRETEE
    assert not a and not b


async def test_heure_nuit_deja_armee_rien(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, _b = await installer_la_nuit(hass, freezer)
    assert await centrale(entree).async_armer(Mode.ABSENT, code=None, source="test")
    await avancer(hass, freezer, 61)
    assert not a
    assert centrale(entree).machine.mode is Mode.ABSENT


async def test_heure_nuit_vide_desactivee(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    local = dt_util.now().replace(hour=22, minute=29, second=0, microsecond=0)
    freezer.move_to(dt_util.as_utc(local))
    entree, a, _b = await deux_personnes(hass, action_nuit="armer")
    await avancer(hass, freezer, 3600 * 24)
    assert not a
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_proposition_de_nuit_perimee_le_lendemain(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, _b = await installer_la_nuit(hass, freezer)
    await avancer(hass, freezer, 61)
    assert len(propositions(a)) == 1
    await avancer(hass, freezer, 3600 * 24)
    assert len(retraits(a)) == 1  # la veille est retirée, une nouvelle part
    assert len(propositions(a)) == 2


async def test_proposition_de_nuit_annulee_par_la_marche(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, _b = await installer_la_nuit(hass, freezer)
    await avancer(hass, freezer, 61)
    assert await centrale(entree).async_armer(Mode.ABSENT, code=None, source="panneau")
    assert len(retraits(a)) == 1
    await action(hass, NUIT)
    assert centrale(entree).machine.mode is Mode.ABSENT


# --- Jamais d'arrêt automatique ---------------------------------------------------


async def test_jamais_d_arret_automatique(hass: HomeAssistant) -> None:
    entree, _a, _b = await deux_personnes(hass, "not_home", "not_home")
    assert await centrale(entree).async_armer(Mode.ABSENT, code=None, source="test")
    etat_avant = centrale(entree).machine.etat
    await etat(hass, "person.a", "home")
    await etat(hass, "person.b", "home")
    assert centrale(entree).machine.etat is etat_avant
    assert centrale(entree).machine.mode is Mode.ABSENT


def test_le_module_n_appelle_jamais_desarmer() -> None:
    source = inspect.getsource(automatismes)
    assert "desarmer" not in source.replace("Jamais d'arrêt", "")


# --- Ruling 26 : une zone autre que la maison vaut absence ----------------------------


async def test_tous_en_zone_ou_not_home_propose(hass: HomeAssistant) -> None:
    _, a, b = await deux_personnes(hass)
    await etat(hass, "person.a", "Travail")
    assert not a
    await etat(hass, "person.b", "not_home")
    assert len(propositions(a)) == 1 and len(propositions(b)) == 1


async def test_passage_a_une_zone_garde_la_proposition(hass: HomeAssistant) -> None:
    entree, a, b = await deux_personnes(hass)
    await tous_partent(hass)
    await etat(hass, "person.a", "Travail")
    assert not retraits(a) and not retraits(b)
    assert len(propositions(a)) == 1  # pas de seconde proposition non plus
    await action(hass, ABSENT)
    assert centrale(entree).machine.mode is Mode.ABSENT


async def test_retour_a_la_maison_annule_depuis_une_zone(hass: HomeAssistant) -> None:
    entree, a, b = await deux_personnes(hass)
    await etat(hass, "person.a", "Travail")
    await etat(hass, "person.b", "Travail")
    assert len(propositions(a)) == 1
    await etat(hass, "person.a", "home")
    assert len(retraits(a)) == 1 and len(retraits(b)) == 1
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is Etat.ARRETEE


# --- Ruling 27 : seul un vrai départ depuis la maison compte ----------------------------


async def test_tous_deja_absents_a_l_installation_rien(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await deux_personnes(hass, "not_home", "not_home", marche_auto_minutes=1)
    await hass.async_block_till_done()
    await avancer(hass, freezer, 120)
    assert not a and not b
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_inconnu_vers_not_home_rien(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, a, b = await deux_personnes(hass, "unknown", "unknown", marche_auto_minutes=1)
    await etat(hass, "person.a", "not_home")
    await etat(hass, "person.b", "not_home")
    await avancer(hass, freezer, 120)
    assert not a and not b
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_home_vers_not_home_pour_le_dernier_propose(hass: HomeAssistant) -> None:
    _, a, b = await deux_personnes(hass, "not_home", "home")
    assert not a
    await etat(hass, "person.b", "not_home")
    assert len(propositions(a)) == 1 and len(propositions(b)) == 1


async def test_marche_auto_avec_une_personne_indisponible_arme(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    entree, _a, _b = await deux_personnes(hass, marche_auto_minutes=1)
    await tous_partent(hass)
    await etat(hass, "person.b", "unavailable")
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.mode is Mode.ABSENT


async def test_dechargement_retire_les_propositions(hass: HomeAssistant) -> None:
    entree, a, b = await deux_personnes(hass)
    await tous_partent(hass)
    assert not retraits(a)
    await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()
    for envois in (a, b):
        assert len(retraits(envois)) == 1
        assert retraits(envois)[0].data["data"]["tag"] == propositions(envois)[0].data["data"]["tag"]


# --- Zones du domicile : une zone tracée sur la maison vaut « home » -----------------


def zones_de_la_maison(hass: HomeAssistant) -> None:
    """``zone.home`` (100 m), une zone « Domicile » plus petite au même endroit,
    une zone « Travail » à 5 km."""
    hass.states.async_set(
        "zone.home", "0", {"latitude": 48.0, "longitude": 2.0, "radius": 100, "friendly_name": "Maison"}
    )
    hass.states.async_set(
        "zone.domicile", "0", {"latitude": 48.0002, "longitude": 2.0, "radius": 69, "friendly_name": "Domicile"}
    )
    hass.states.async_set(
        "zone.travail", "0", {"latitude": 48.045, "longitude": 2.0, "radius": 200, "friendly_name": "Travail"}
    )


async def test_retour_par_home_puis_domicile_ne_propose_pas(hass: HomeAssistant) -> None:
    """Le cas réel : en rentrant, l'état passe à ``home`` puis, 4 s plus tard, à la
    zone « Domicile » ; l'autre personne est déjà en « Domicile »."""
    zones_de_la_maison(hass)
    _, a, b = await deux_personnes(hass, "not_home", "Domicile")
    await etat(hass, "person.a", "home")
    await etat(hass, "person.a", "Domicile")
    assert not a and not b


async def test_depart_depuis_la_zone_domicile_propose(hass: HomeAssistant) -> None:
    zones_de_la_maison(hass)
    _, a, b = await deux_personnes(hass, "Domicile", "Domicile")
    await etat(hass, "person.a", "not_home")
    assert not a
    await etat(hass, "person.b", "Travail")
    assert len(propositions(a)) == 1 and len(propositions(b)) == 1


async def test_retour_dans_la_zone_domicile_annule(hass: HomeAssistant) -> None:
    zones_de_la_maison(hass)
    entree, a, b = await deux_personnes(hass, "Domicile", "Domicile")
    await etat(hass, "person.a", "not_home")
    await etat(hass, "person.b", "not_home")
    assert len(propositions(a)) == 1
    await etat(hass, "person.a", "Domicile")
    assert len(retraits(a)) == 1 and len(retraits(b)) == 1
    await action(hass, ABSENT)
    assert centrale(entree).machine.etat is Etat.ARRETEE


async def test_zone_lointaine_reste_une_absence(hass: HomeAssistant) -> None:
    zones_de_la_maison(hass)
    _, a, _b = await deux_personnes(hass)
    await etat(hass, "person.a", "Travail")
    await etat(hass, "person.b", "not_home")
    assert len(propositions(a)) == 1


async def test_heure_nuit_personne_dans_la_zone_domicile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    zones_de_la_maison(hass)
    entree, _a, _b = await installer_la_nuit(
        hass, freezer, etat_a="Domicile", etat_b="not_home", action_nuit="armer"
    )
    await avancer(hass, freezer, 61)
    assert centrale(entree).machine.mode is Mode.NUIT


async def test_marche_auto_annulee_par_la_zone_domicile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Personne revenue dans « Domicile » avant l'échéance : pas de marche."""
    zones_de_la_maison(hass)
    entree, _a, _b = await deux_personnes(hass, "Domicile", "Domicile", marche_auto_minutes=1)
    await etat(hass, "person.a", "not_home")
    await etat(hass, "person.b", "not_home")
    await etat(hass, "person.b", "Domicile")
    await avancer(hass, freezer, 120)
    assert centrale(entree).machine.etat is Etat.ARRETEE
