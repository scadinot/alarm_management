"""Tests de la centrale : liaison HA, capteurs, sirène, piles, redémarrage, rodage."""
from __future__ import annotations

import asyncio
import copy
import json
from datetime import timedelta
from types import MappingProxyType

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState, ConfigSubentry
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, MATCH_ALL
from homeassistant.core import CoreState, HomeAssistant, State
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.alarm_management.capteurs import normaliser
from custom_components.alarm_management.codes import hacher
from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT, TITRE
from custom_components.alarm_management.machine import (
    DEFAUTS_PAR_TYPE,
    Etat,
    EtatCapteur,
    Mode,
    TypeCapteur,
)
from custom_components.alarm_management.sirene import Sirenes
from custom_components.alarm_management.stockage import CLE_ETAT

CODE_A = "73914862"
CONTRAINTE_A = "91827364"
CODE_B = "58206137"
CODE_FAUX = "482916"
EMPREINTE_A = hacher(CODE_A)
EMPREINTE_CONTRAINTE_A = hacher(CONTRAINTE_A)
EMPREINTE_B = hacher(CODE_B)

PORTE = "binary_sensor.porte_entree"
BAIE = "binary_sensor.baie_salon"
SIRENE = "siren.exterieure"
# TURN_ON | TURN_OFF | DURATION
AVEC_DUREE = 1 | 2 | 16


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    """Décharge les entrées encore chargées : aucune minuterie ne reste."""
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


# --- Outils ---------------------------------------------------------------------


def capteur(ident: str, entite: str, type_: str = "porte", **options) -> dict:
    """Sous-entrée capteur aux défauts de son type (données du T6)."""
    defauts = DEFAUTS_PAR_TYPE[TypeCapteur(type_)]
    donnees = {
        "entite": entite,
        "type": type_,
        "modes": sorted(m.value for m in defauts["modes"]),
        "delai_sortie": defauts["delai_sortie"],
        "delai_entree": defauts["delai_entree"],
        "delai_entree_propre": None,
        "toujours_actif": defauts["toujours_actif"],
        "ouvert_permis": False,
        "marche_fermeture": defauts["marche_fermeture"],
        "exclusion_auto": [],
        "si_injoignable": False,
        "groupe": None,
        "entite_pile": None,
        "incendie": False,
        **options,
    }
    return {
        "data": donnees,
        "subentry_id": ident,
        "subentry_type": "capteur",
        "title": ident.capitalize(),
        "unique_id": None,
    }


def telecommande(ident: str, entite_event: str, **data) -> dict:
    """Sous-entrée télécommande (données comme ``TelecommandeFlow``)."""
    return {
        "data": {
            "source": "event",
            "entite_event": entite_event,
            "ieee": None,
            "actions": {"armed_away": "", "armed_night": "", "disarm": "disarm", "panic": ""},
            "arret_autorise": False,
            "ancienne_centrale": False,
            "entite_pile": None,
            **data,
        },
        "subentry_id": ident,
        "subentry_type": "telecommande",
        "title": ident.capitalize(),
        "unique_id": None,
    }


def personne(
    ident: str,
    nom: str,
    empreinte: str | None,
    contrainte: str | None = None,
    *,
    arret_permis: bool = True,
) -> dict:
    return {
        "data": {
            "code": empreinte,
            "contrainte": contrainte,
            "arret_permis": arret_permis,
            "entite_personne": None,
            "notify": None,
            "telephone": None,
        },
        "subentry_id": ident,
        "subentry_type": "personne",
        "title": nom,
        "unique_id": None,
    }


async def installer(
    hass: HomeAssistant, *sous_entrees: dict, **options
) -> MockConfigEntry:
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


async def avancer(hass: HomeAssistant, freezer: FrozenDateTimeFactory, secondes: float) -> None:
    freezer.tick(secondes)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def stabiliser(hass, freezer) -> None:
    """Fin de la stabilisation (HA déjà démarré : mise en place + 30 s)."""
    await avancer(hass, freezer, 31)


def capturer_tout(hass: HomeAssistant) -> list:
    """Tous les événements alarm_management_* publiés sur le bus."""
    evenements: list = []

    def noter(event):
        if event.event_type.startswith("alarm_management_"):
            evenements.append(event)

    hass.bus.async_listen(MATCH_ALL, noter)
    return evenements


def services_sirene(hass: HomeAssistant) -> list[tuple[str, dict]]:
    """Services siren/switch simulés ; appels notés dans l'ordre chronologique."""
    appels: list[tuple[str, dict]] = []
    for domaine in ("siren", "switch"):
        for service in ("turn_on", "turn_off"):

            async def noter(call, nom=f"{domaine}.{service}"):
                appels.append((nom, dict(call.data)))

            hass.services.async_register(domaine, service, noter)
    return appels


def appels(services: list[tuple[str, dict]]) -> list[tuple[str, dict]]:
    return list(services)


def traces(caplog) -> str:
    """Traces de l'intégration seulement (pas celles du banc de test)."""
    return "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.alarm_management")
    )


def compter(services: list[tuple[str, dict]], nom: str) -> int:
    return sum(1 for n, _ in services if n == nom)


# --- Normalisation des états ----------------------------------------------------


async def test_entite_absente_est_injoignable(hass, freezer):
    assert normaliser(None) is EtatCapteur.INJOIGNABLE
    assert normaliser(State(PORTE, "unavailable")) is EtatCapteur.INJOIGNABLE
    assert normaliser(State(PORTE, "unknown")) is EtatCapteur.INCONNU
    assert normaliser(State(PORTE, "on")) is EtatCapteur.OUVERT
    assert normaliser(State(PORTE, "off")) is EtatCapteur.FERME
    # Entité event : un horodatage déjà là est l'état de repos.
    assert normaliser(State("event.bouton", "2026-12-08T19:00:00+00:00")) is EtatCapteur.FERME
    assert normaliser(State("event.bouton", "unavailable")) is EtatCapteur.INJOIGNABLE

    # Dans la centrale : le capteur d'une entité absente est injoignable.
    entree = await installer(hass, capteur("porte", PORTE))
    centrale = entree.runtime_data
    assert centrale.machine.etats["porte"] is EtatCapteur.INJOIGNABLE
    assert centrale.etat_public()["capteurs_injoignables"] == ["porte"]


# --- Marche, intrusion, sirène ----------------------------------------------------


async def test_marche_puis_intrusion_sirene(hass, freezer):
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(BAIE, "off")
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(
        hass,
        capteur("porte", PORTE),
        capteur("baie", BAIE, "fenetre"),
        personne("marie", "Marie", EMPREINTE_A),
        rodage=False,
        sirenes=[SIRENE],
    )
    panneau = er.async_get(hass).async_get_or_create(
        "alarm_control_panel", DOMAIN, f"{entree.entry_id}_alarme", suggested_object_id="alarme"
    ).entity_id
    centrale = entree.runtime_data
    evenements = capturer_tout(hass)
    await stabiliser(hass, freezer)

    assert await centrale.async_armer(Mode.ABSENT, code=None, source="panneau")
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE
    assert centrale.etat_public()["delai_restant"] == 60
    await avancer(hass, freezer, 61)
    assert centrale.machine.etat is Etat.ABSENT

    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert appels(services) == [("siren.turn_on", {"entity_id": SIRENE, "duration": 180})]
    declenche = [e for e in evenements if e.event_type == "alarm_management_triggered"]
    assert declenche[0].data == {
        "mode": "armed_away",
        "categorie": "intrusion",
        "capteur": "baie",
        "entity_id": panneau,
    }
    assert [e.event_type for e in evenements] == [
        "alarm_management_arming",
        "alarm_management_armed",
        "alarm_management_triggered",
        "alarm_management_alert_opened",  # l'alerte d'intrusion (lot 2)
    ]
    assert centrale.etat_public()["dernier_evenement"]["type"] == "triggered"

    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    assert ("siren.turn_off", {"entity_id": SIRENE}) in appels(services)
    arrets = [e for e in evenements if e.event_type == "alarm_management_disarmed"]
    assert arrets[-1].data == {"par": "Marie", "entity_id": panneau}
    # L'arrêt avec code acquitte l'alerte d'intrusion.
    assert [e.event_type for e in evenements[-2:]] == [
        "alarm_management_alert_acknowledged",
        "alarm_management_alert_closed",
    ]


async def test_rodage_aucun_appel_sirene(hass, freezer):
    hass.states.async_set(BAIE, "off")
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(hass, capteur("baie", BAIE, "fenetre"), sirenes=[SIRENE])
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)

    assert await centrale.async_essai_sirene()  # essai inhibé lui aussi
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE  # tout le reste fonctionne
    await avancer(hass, freezer, 200)  # fin de sirène, retour en marche
    assert centrale.machine.etat is Etat.NUIT
    assert appels(services) == []
    inhibees = [e for e in centrale.journal.lire() if e.message == "Sirène inhibée (rodage)"]
    assert len(inhibees) == 2
    assert {e.type for e in inhibees} == {"sirene"}


async def test_panique_et_passer_delai(hass, freezer):
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(hass, rodage=False, sirenes=[SIRENE])
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.ABSENT, code=None, source="panneau")
    await centrale.async_passer_delai()
    assert centrale.machine.etat is Etat.ABSENT
    await centrale.async_panique(par="télécommande")
    await hass.async_block_till_done()
    assert appels(services) == [("siren.turn_on", {"entity_id": SIRENE, "duration": 180})]
    await avancer(hass, freezer, 181)
    assert centrale.machine.etat is Etat.ABSENT
    assert appels(services)[-1] == ("siren.turn_off", {"entity_id": SIRENE})


async def test_second_arret_recoupe_la_sirene(hass, freezer):
    """Ruling 32 : un second arrêt appelle de nouveau turn_off (sirène restée
    allumée après un premier arrêt dont l'appel a échoué, par exemple)."""
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A), rodage=False, sirenes=[SIRENE]
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    await centrale.async_panique(par="test")
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert compter(services, "siren.turn_off") == 1
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert compter(services, "siren.turn_off") == 2


# --- Codes ----------------------------------------------------------------------


async def test_arret_code_faux_emet_wrong_code_sans_code(hass, freezer, caplog, hass_storage):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    faux = async_capture_events(hass, "alarm_management_wrong_code")
    tous = capturer_tout(hass)

    assert not await centrale.async_desarmer(code=CODE_FAUX, source="panneau")
    await hass.async_block_till_done()
    assert centrale.dernier_refus == {"raison": "code_faux", "capteurs": []}
    assert [e.data for e in faux] == [{"source": "panneau"}]
    assert centrale.machine.etat is Etat.NUIT
    assert centrale.journal.lire()[0].message == "Code erroné (source : panneau)"

    # Sans code : refus, sans compter d'erreur.
    assert not await centrale.async_desarmer(code=None, source="panneau")
    assert centrale.dernier_refus["raison"] == "code_requis"

    # 5 erreurs : source bloquée ; un bon code est alors refusé sans le révéler.
    for _ in range(4):
        assert not await centrale.async_desarmer(code=CODE_FAUX, source="panneau")
    await hass.async_block_till_done()
    assert len(faux) == 5
    assert not await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.dernier_refus["raison"] == "bloque"
    assert len(faux) == 5 and centrale.machine.etat is Etat.NUIT
    # Une autre source n'est pas bloquée.
    assert await centrale.async_desarmer(code=CODE_A, source="service")

    # Le code faux n'est écrit nulle part.
    await hass.config_entries.async_unload(entree.entry_id)
    assert CODE_FAUX not in json.dumps(hass_storage)
    assert all(CODE_FAUX not in json.dumps(dict(e.data)) for e in tous)
    assert CODE_FAUX not in caplog.text and CODE_A not in caplog.text


async def test_armer_avec_code_faux_refuse(hass, freezer):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    faux = async_capture_events(hass, "alarm_management_wrong_code")
    assert not await centrale.async_armer(Mode.NUIT, code=CODE_FAUX, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE and len(faux) == 1
    assert await centrale.async_armer(Mode.NUIT, code=CODE_A, source="panneau")
    assert centrale.machine.par == "Marie"


async def test_arret_personne_sans_droit_refuse(hass, freezer):
    entree = await installer(
        hass,
        personne("marie", "Marie", EMPREINTE_A),
        personne("invite", "Invité", EMPREINTE_B, arret_permis=False),
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    faux = async_capture_events(hass, "alarm_management_wrong_code")
    assert await centrale.async_armer(Mode.NUIT, code=CODE_B, source="panneau")
    assert centrale.machine.par == "Invité"
    assert not await centrale.async_desarmer(code=CODE_B, source="panneau")
    assert centrale.dernier_refus == {"raison": "not_allowed", "capteurs": []}
    assert centrale.machine.etat is Etat.NUIT
    await hass.async_block_till_done()
    assert faux == []


async def test_arret_sans_code_par_telecommande(hass, freezer):
    entree = await installer(hass)
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert await centrale.async_desarmer(code=None, source="telecommande", sans_code_par="Clé SC")
    assert centrale.machine.etat is Etat.ARRETEE and centrale.machine.par == "Clé SC"


async def test_contrainte_invisible_bus_et_etat_public(hass, freezer, caplog):
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A)
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    contrainte = async_capture_events(hass, "alarm_management_duress")
    tous = capturer_tout(hass)

    async def scenario(code: str):
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        await hass.async_block_till_done()
        tous.clear()
        ok = await centrale.async_desarmer(code=code, source="panneau")
        await hass.async_block_till_done()
        etat = centrale.etat_public()
        dernier = dict(etat.pop("dernier_evenement"))
        dernier.pop("horodatage")
        visibles = [(e.type, e.message, e.par, e.masque) for e in centrale.journal.lire(limite=1)]
        bus = [(e.event_type, dict(e.data)) for e in tous]
        return ok, bus, etat, dernier, visibles

    normal = await scenario(CODE_A)
    sous_contrainte = await scenario(CONTRAINTE_A)
    assert normal == sous_contrainte
    assert normal[0] is True and normal[2]["etat"] == "disarmed"
    assert contrainte == []

    # Journal : l'alerte silencieuse (et, sans personne dans la cascade, son
    # entrée « Aucune personne ») masquées, sous sa clé d'alerte, invisibles à lire().
    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert sorted(e.message.split(" :")[0] for e in masquees) == [
        "Alerte silencieuse",
        "Aucune personne dans la cascade",
    ]
    assert len({e.alerte for e in masquees}) == 1 and masquees[0].alerte
    assert all(not e.masque for e in centrale.journal.lire())
    assert "duress" not in traces(caplog) and "contrainte" not in traces(caplog).lower()


# --- Redémarrage ----------------------------------------------------------------


async def test_redemarrage_restaure_le_mode(hass, freezer):
    entree = await installer(hass, capteur("porte", PORTE))
    hass.states.async_set(PORTE, "off")
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau", sans_delai=True)
    await hass.config_entries.async_unload(entree.entry_id)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    assert centrale.machine.etat is Etat.NUIT
    assert centrale.machine.mode is Mode.NUIT
    assert centrale.machine.par == "panneau"


async def test_redemarrage_porte_ouverte_declenche(hass, freezer):
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(hass, capteur("porte", PORTE), rodage=False, sirenes=[SIRENE])
    await stabiliser(hass, freezer)
    assert await entree.runtime_data.async_armer(
        Mode.ABSENT, code=None, source="panneau", sans_delai=True
    )
    await hass.config_entries.async_unload(entree.entry_id)
    hass.states.async_set(PORTE, "on")  # forcée pendant l'arrêt
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    # HA déjà en route (rechargement) : réévaluation immédiate, sans stabilisation.
    assert centrale.machine.etat is Etat.EN_ATTENTE
    await avancer(hass, freezer, 31)
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert appels(services) == [("siren.turn_on", {"entity_id": SIRENE, "duration": 180})]


async def _armee_puis_dechargee(hass, freezer) -> MockConfigEntry:
    hass.states.async_set(PORTE, "off")
    entree = await installer(hass, capteur("porte", PORTE))
    await stabiliser(hass, freezer)
    assert await entree.runtime_data.async_armer(
        Mode.ABSENT, code=None, source="panneau", sans_delai=True
    )
    await hass.config_entries.async_unload(entree.entry_id)
    hass.states.async_set(PORTE, "on")
    return entree


async def test_stabilisation_jusqu_au_demarrage_de_ha_plus_30_s(hass, freezer):
    entree = await _armee_puis_dechargee(hass, freezer)
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    await avancer(hass, freezer, 40)
    assert centrale.machine.etat is Etat.ABSENT
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    await avancer(hass, freezer, 29)
    assert centrale.machine.etat is Etat.ABSENT
    await avancer(hass, freezer, 2)
    assert centrale.machine.etat is Etat.EN_ATTENTE


async def test_stabilisation_bornee_a_120_s(hass, freezer):
    entree = await _armee_puis_dechargee(hass, freezer)
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    await avancer(hass, freezer, 119)
    assert centrale.machine.etat is Etat.ABSENT
    await avancer(hass, freezer, 2)
    assert centrale.machine.etat is Etat.EN_ATTENTE
    # HA finit de démarrer ensuite : la machine n'est pas redémarrée.
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.EN_ATTENTE


async def test_restauration_illisible_machine_neuve(hass, freezer, caplog, hass_storage):
    hass_storage[CLE_ETAT] = {
        "version": 1,
        "minor_version": 1,
        "key": CLE_ETAT,
        "data": {"machine": {"etat": "etat_inconnu_xyz"}, "verificateur": {"sources": 3}},
    }
    entree = await installer(hass)
    centrale = entree.runtime_data
    assert centrale.machine.etat is Etat.ARRETEE
    assert [e.type for e in centrale.journal.lire()] == ["systeme"]
    assert "illisible" in traces(caplog)
    assert "etat_inconnu_xyz" not in traces(caplog)


async def test_restauration_illisible_notification_persistante(hass, freezer, hass_storage):
    """Ruling 32 : un état illisible au démarrage ouvre une notification."""
    from homeassistant.components import persistent_notification

    hass_storage[CLE_ETAT] = {
        "version": 1,
        "minor_version": 1,
        "key": CLE_ETAT,
        "data": {"machine": {"etat": "etat_inconnu_xyz"}},
    }
    await installer(hass)
    notifications = persistent_notification._async_get_or_create_notifications(hass)
    alarme = [n for n in notifications.values() if n["title"] == "Alarme"]
    assert len(alarme) == 1
    assert "illisible" in alarme[0]["message"] and "arrêt" in alarme[0]["message"]
    assert "etat_inconnu_xyz" not in alarme[0]["message"]


@pytest.mark.parametrize("illisible", ["exception", "pas_un_dict"])
async def test_etat_enregistre_illisible_centrale_a_l_arret_et_notifiee(
    hass, freezer, hass_storage, monkeypatch, caplog, illisible
):
    """Copilot 4841974184 : une lecture en échec ou un contenu qui n'est pas un
    dict n'est pas un premier démarrage : centrale à l'arrêt, journal et
    notification persistante (la même que pour une machine illisible)."""
    from homeassistant.components import persistent_notification

    from custom_components.alarm_management import stockage as module_stockage
    from custom_components.alarm_management.centrale import MESSAGE_RESTAURATION

    if illisible == "exception":
        original = module_stockage.Store.async_load

        async def load(self):
            if self.key == CLE_ETAT:
                raise ValueError("contenu_secret_xyz")
            return await original(self)

        monkeypatch.setattr(module_stockage.Store, "async_load", load)
    else:
        hass_storage[CLE_ETAT] = {
            "version": 1,
            "minor_version": 1,
            "key": CLE_ETAT,
            "data": ["contenu_secret_xyz"],
        }
    entree = await installer(hass)
    centrale = entree.runtime_data
    assert entree.state is ConfigEntryState.LOADED
    assert centrale.machine.etat is Etat.ARRETEE
    assert [e.type for e in centrale.journal.lire()] == ["systeme"]
    notifications = persistent_notification._async_get_or_create_notifications(hass)
    alarme = [n for n in notifications.values() if n["title"] == "Alarme"]
    assert len(alarme) == 1 and alarme[0]["message"] == MESSAGE_RESTAURATION
    assert "illisible" in traces(caplog)
    assert "contenu_secret_xyz" not in traces(caplog)


async def test_etat_absent_premier_demarrage_sans_notification(hass, freezer):
    """Pas de fichier : premier démarrage, ni journal ni notification."""
    from homeassistant.components import persistent_notification

    entree = await installer(hass)
    assert entree.runtime_data.journal.lire() == []
    notifications = persistent_notification._async_get_or_create_notifications(hass)
    assert [n for n in notifications.values() if n["title"] == "Alarme"] == []


async def test_plateforme_en_echec_arrete_la_centrale(hass, freezer, monkeypatch):
    """Ruling 32 : si la mise en place des plateformes lève, la centrale est
    arrêtée avant que l'erreur remonte (aucune écoute ni minuterie laissée)."""
    from custom_components.alarm_management.centrale import Centrale

    arretees: list = []
    arreter = Centrale.async_arreter

    async def espion(self):
        arretees.append(self)
        await arreter(self)

    async def echec(entry, platforms):
        raise RuntimeError("plateforme en panne")

    monkeypatch.setattr(Centrale, "async_arreter", espion)
    monkeypatch.setattr(hass.config_entries, "async_forward_entry_setups", echec)
    entree = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options=copy.deepcopy(OPTIONS_PAR_DEFAUT),
        unique_id=DOMAIN,
        title=TITRE,
    )
    entree.add_to_hass(hass)
    assert not await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.state is ConfigEntryState.SETUP_ERROR
    assert len(arretees) == 1 and arretees[0]._arretee


async def test_premier_demarrage_silencieux(hass, freezer, caplog):
    entree = await installer(hass)
    assert entree.runtime_data.journal.lire() == []
    assert "illisible" not in caplog.text


# --- Entités event ----------------------------------------------------------------


async def test_entite_event_impulsion(hass, freezer):
    bouton = "event.detecteur_salon"
    hass.states.async_set(bouton, "2026-12-08T19:00:00.000+00:00", {"event_type": "alarme"})
    entree = await installer(hass, capteur("detecteur", bouton, "fenetre"))
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert centrale.machine.etat is Etat.NUIT  # horodatage ancien : au repos
    # Injoignable puis retour au même horodatage : pas une détection.
    hass.states.async_set(bouton, "unavailable")
    await hass.async_block_till_done()
    hass.states.async_set(bouton, "2026-12-08T19:00:00.000+00:00", {"event_type": "alarme"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.NUIT
    hass.states.async_set(bouton, "2026-12-08T20:00:31.000+00:00", {"event_type": "alarme"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert centrale.machine.etats["detecteur"] is EtatCapteur.FERME


# --- Piles ----------------------------------------------------------------------


async def test_pile_faible_une_fois(hass, freezer):
    pile = "sensor.porte_entree_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "50")
    entree = await installer(hass, capteur("porte", PORTE, entite_pile=pile))
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    for valeur in ("15", "12", "unavailable", "14"):
        hass.states.async_set(pile, valeur)
        await hass.async_block_till_done()
    panneau = er.async_get(hass).async_get_entity_id(
        "alarm_control_panel", DOMAIN, f"{entree.entry_id}_alarme"
    )
    assert panneau
    assert [e.data for e in faibles] == [
        {"capteur": "porte", "appareil": "porte", "nom": "Porte", "niveau": 15.0, "entity_id": panneau}
    ]
    assert entree.runtime_data.etat_public()["piles_faibles"] == ["porte"]
    # Retour au-dessus du seuil puis nouveau franchissement : un second signal.
    hass.states.async_set(pile, "60")
    await hass.async_block_till_done()
    assert entree.runtime_data.etat_public()["piles_faibles"] == []
    hass.states.async_set(pile, "10")
    await hass.async_block_till_done()
    assert len(faibles) == 2
    maintenance = entree.runtime_data.journal.lire(types={"maintenance"})
    assert len(maintenance) == 2
    # Un rechargement ne répète pas le signal d'une pile déjà faible.
    await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    assert len(faibles) == 2
    assert entree.runtime_data.etat_public()["piles_faibles"] == ["porte"]


@pytest.mark.parametrize("ligne", [{}, [], None, 3])
async def test_piles_malformees_ignorees_a_la_restauration(hass, freezer, hass_storage, ligne):
    """Copilot 4841973875 : une ligne de pile qui n'est pas un identifiant
    (dictionnaire, liste…) est ignorée ; la centrale démarre quand même."""
    pile = "sensor.porte_entree_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "10")
    hass_storage[CLE_ETAT] = {
        "version": 1,
        "minor_version": 1,
        "key": CLE_ETAT,
        "data": {"piles": [ligne, "porte", "inconnu"]},
    }
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    entree = await installer(hass, capteur("porte", PORTE, entite_pile=pile))
    assert entree.state is ConfigEntryState.LOADED
    assert entree.runtime_data.etat_public()["piles_faibles"] == ["porte"]
    assert faibles == []  # pile déjà faible avant : pas de nouveau signal


# --- Sirène ---------------------------------------------------------------------


async def test_essai_sirene_2_secondes(hass, freezer):
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    hass.states.async_set("siren.simple", "off", {"supported_features": 3})
    hass.states.async_set("switch.sirene_garage", "off")
    services = services_sirene(hass)
    entree = await installer(
        hass, rodage=False, sirenes=[SIRENE, "siren.simple", "switch.sirene_garage"]
    )
    centrale = entree.runtime_data
    assert await centrale.async_essai_sirene()
    await hass.async_block_till_done()
    assert appels(services) == [
        ("siren.turn_on", {"entity_id": SIRENE, "duration": 2}),
        ("siren.turn_on", {"entity_id": "siren.simple"}),
        ("switch.turn_on", {"entity_id": "switch.sirene_garage"}),
    ]
    await avancer(hass, freezer, 1)
    assert len(appels(services)) == 3
    await avancer(hass, freezer, 1.5)
    assert appels(services)[3:] == [
        ("siren.turn_off", {"entity_id": "siren.simple"}),
        ("switch.turn_off", {"entity_id": "switch.sirene_garage"}),
    ]
    assert centrale.journal.lire()[0].message == "Essai de sirène (2 s)"


async def test_essai_refuse_pendant_une_vraie_sirene(hass, freezer):
    hass.states.async_set(BAIE, "off")
    hass.states.async_set("switch.sirene_garage", "off")
    services = services_sirene(hass)
    entree = await installer(
        hass, capteur("baie", BAIE, "fenetre"), rodage=False, sirenes=["switch.sirene_garage"]
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()
    assert not await centrale.async_essai_sirene()
    await avancer(hass, freezer, 3)
    assert appels(services) == [("switch.turn_on", {"entity_id": "switch.sirene_garage"})]


async def test_sirene_nouvelle_duree_remplace_l_arret_programme(hass, freezer):
    hass.states.async_set("switch.sirene_garage", "off")
    services = services_sirene(hass)
    sirenes = Sirenes(hass, ["switch.sirene_garage"], False)
    await sirenes.async_marche(10)
    await avancer(hass, freezer, 5)
    await sirenes.async_marche(60)
    await avancer(hass, freezer, 10)
    assert compter(services, "switch.turn_off") == 0
    await avancer(hass, freezer, 51)
    assert compter(services, "switch.turn_off") == 1
    # Arrêt deux fois de suite : sans effet indésirable.
    await sirenes.async_arret()
    await sirenes.async_arret()
    await hass.async_block_till_done()
    assert compter(services, "switch.turn_off") == 3
    assert compter(services, "switch.turn_on") == 2
    await sirenes.async_arreter()


async def test_sirene_en_echec_n_empeche_pas_la_suite(hass, freezer):
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass, capteur("baie", BAIE, "fenetre"), rodage=False, sirenes=["siren.absente"]
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    vus = []
    centrale.ecouter(lambda: vus.append(centrale.machine.etat))
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    hass.states.async_set(BAIE, "on")  # service siren.turn_on inexistant
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert vus[-1] is Etat.DECLENCHEE
    assert centrale.machine.prochaine_echeance() is not None


# --- Exclusion, écoute, rechargement --------------------------------------------


async def test_exclusion_manuelle(hass, freezer):
    hass.states.async_set(BAIE, "on")
    entree = await installer(hass, capteur("baie", BAIE, "fenetre"))
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert not await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert centrale.dernier_refus == {"raison": "capteurs_ouverts", "capteurs": ["baie"]}
    await centrale.async_exclure("baie", True)
    assert centrale.etat_public()["capteurs_exclus"] == ["baie"]
    assert centrale.journal.lire()[0].message == "Baie exclu"
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert centrale.etat_public()["capteurs_ouverts"] == ["baie"]


async def test_ecouter_et_desabonner(hass, freezer):
    entree = await installer(hass)
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    vus = []
    arret = centrale.ecouter(lambda: vus.append(1))
    await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert vus
    arret()
    vus.clear()
    await centrale.async_desarmer(code=None, source="telecommande", sans_code_par="SC")
    assert vus == []


async def test_rechargement_sur_modification_sous_entree(hass, freezer):
    entree = await installer(hass, capteur("porte", PORTE))
    avant = entree.runtime_data
    hass.config_entries.async_add_subentry(
        entree,
        ConfigSubentry(
            data=MappingProxyType(capteur("baie", BAIE, "fenetre")["data"]),
            subentry_type="capteur",
            title="Baie",
            unique_id=None,
        ),
    )
    await hass.async_block_till_done()
    apres = entree.runtime_data
    assert apres is not avant
    assert len(apres.machine.capteurs) == 2
    # Modification des options : nouveau rechargement.
    hass.config_entries.async_update_entry(
        entree, options={**entree.options, "rodage": False}
    )
    await hass.async_block_till_done()
    assert entree.runtime_data is not apres
    assert entree.runtime_data.machine.reglages.rodage is False


async def test_verrou_capteur_traite_apres_la_verification_du_code(hass, freezer):
    """Un capteur qui change pendant la vérification d'un code attend la fin de
    l'arrêt : les deux appels à la machine ne s'entremêlent pas."""
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass, capteur("baie", BAIE, "fenetre"), personne("marie", "Marie", EMPREINTE_A)
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    declenche = async_capture_events(hass, "alarm_management_triggered")
    # La tâche démarre aussitôt et attend scrypt dans l'exécuteur, verrou tenu.
    arret = hass.async_create_task(centrale.async_desarmer(code=CODE_A, source="panneau"))
    hass.states.async_set(BAIE, "on")
    assert await arret
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    assert declenche == []
    assert centrale.machine.etats["baie"] is EtatCapteur.OUVERT


async def test_commande_avant_le_demarrage_de_ha(hass, freezer):
    """Une commande reçue avant la fin du démarrage de HA démarre d'abord la
    machine restaurée (fin de stabilisation à mise en place + 120 s)."""
    hass.states.async_set(PORTE, "off")
    entree = await installer(
        hass, capteur("porte", PORTE), personne("marie", "Marie", EMPREINTE_A)
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.ABSENT, code=None, source="panneau", sans_delai=True)
    hass.states.async_set(PORTE, "on")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.EN_ATTENTE
    await hass.config_entries.async_unload(entree.entry_id)

    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    # Les capteurs sont suivis.
    hass.states.async_set(PORTE, "off")
    await hass.async_block_till_done()
    assert centrale.machine.etats["porte"] is EtatCapteur.FERME
    await avancer(hass, freezer, 121)
    assert centrale.machine.etat is Etat.ARRETEE


async def test_contrainte_arrete_meme_sans_droit_d_arret(hass, freezer):
    """Ruling 19 : un code sous contrainte arrête toujours (comme un arrêt normal
    localement), même pour une personne « marche seule » ; son code normal
    reste refusé."""
    entree = await installer(
        hass,
        personne(
            "invite", "Invité", EMPREINTE_B, EMPREINTE_CONTRAINTE_A, arret_permis=False
        ),
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    contrainte = async_capture_events(hass, "alarm_management_duress")
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert not await centrale.async_desarmer(code=CODE_B, source="panneau")
    assert centrale.dernier_refus["raison"] == "not_allowed"

    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    assert centrale.dernier_refus is None
    assert contrainte == []
    dernier = centrale.etat_public()["dernier_evenement"]
    assert dernier["type"] == "disarmed" and dernier["message"] == "Arrêt par Invité"
    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert len(masquees) == 2 and len({e.alerte for e in masquees}) == 1 and masquees[0].alerte
    assert all(not e.masque for e in centrale.journal.lire())


# --- Tour de correction 1 (Ruling 20) --------------------------------------------


async def test_rechargement_en_marche_ouverture_breve_non_perdue(hass, freezer):
    hass.states.async_set(PORTE, "off")
    entree = await installer(hass, capteur("porte", PORTE))
    await stabiliser(hass, freezer)
    assert await entree.runtime_data.async_armer(
        Mode.ABSENT, code=None, source="panneau", sans_delai=True
    )
    hass.config_entries.async_update_entry(entree, options={**entree.options, "seuil_pile": 25})
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    assert centrale.machine.etat is Etat.ABSENT
    hass.states.async_set(PORTE, "on")
    hass.states.async_set(PORTE, "off")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.EN_ATTENTE


async def test_entite_event_revenue_avec_un_ancien_horodatage(hass, freezer):
    bouton = "event.detecteur_salon"
    hass.states.async_set(bouton, "unavailable")
    entree = await installer(hass, capteur("detecteur", bouton, "fenetre"))
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    ancien = (dt_util.utcnow() - timedelta(hours=3)).isoformat()
    hass.states.async_set(bouton, ancien, {"event_type": "alarme"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.NUIT  # horodatage restauré, pas une détection
    await avancer(hass, freezer, 5)
    hass.states.async_set(bouton, dt_util.utcnow().isoformat(), {"event_type": "alarme"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE


async def test_sirene_en_erreur_n_empeche_pas_les_autres(hass, freezer):
    allumees = []

    async def turn_on(call):
        if call.data["entity_id"] == "siren.cassee":
            raise ValueError("panne")
        allumees.append(call.data["entity_id"])

    hass.services.async_register("siren", "turn_on", turn_on)
    sirenes = Sirenes(hass, ["siren.cassee", SIRENE], False)
    await sirenes.async_marche(None)
    assert allumees == [SIRENE]
    await sirenes.async_arreter()


async def test_sirene_en_echec_inscrite_au_journal(hass, freezer):
    """Ruling 32 : un appel de sirène en échec est inscrit au journal (type
    sirene), sans le texte de l'erreur."""

    async def turn_on(call):
        raise ValueError("panne interne")

    async def turn_off(call):
        raise ValueError("panne interne")

    hass.services.async_register("siren", "turn_on", turn_on)
    hass.services.async_register("siren", "turn_off", turn_off)
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A), rodage=False, sirenes=[SIRENE]
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    await centrale.async_panique(par="test")
    await hass.async_block_till_done()
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    messages = [e.message for e in centrale.journal.lire(types={"sirene"})]
    assert sorted(messages) == [
        f"Sirène {SIRENE} : l'arrêt a échoué",
        f"Sirène {SIRENE} : la mise en marche a échoué",
    ]


async def test_sirene_sans_reponse_inscrite_au_journal(hass, monkeypatch):
    from custom_components.alarm_management import sirene as module_sirene

    monkeypatch.setattr(module_sirene, "DELAI_APPEL", 0.01)
    relache = asyncio.Event()

    async def turn_on(call):
        await relache.wait()

    hass.services.async_register("siren", "turn_on", turn_on)
    journal: list[str] = []
    sirenes = Sirenes(hass, [SIRENE], False, journaliser=journal.append)
    await sirenes.async_marche(None)
    assert journal == [f"Sirène {SIRENE} : la mise en marche est restée sans réponse"]
    relache.set()
    await hass.async_block_till_done()
    await sirenes.async_arreter()


async def test_publication_en_echec_n_empeche_pas_la_sirene(hass, freezer, caplog):
    """Ruling 32 : une exception à la publication (journal, bus) n'empêche ni
    la sirène ni le changement d'état ; la trace ne nomme pas l'événement."""
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    services = services_sirene(hass)
    entree = await installer(hass, rodage=False, sirenes=[SIRENE])
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)

    def casse(_evenement):
        raise RuntimeError("publication impossible")

    centrale._publier = casse  # type: ignore[method-assign]
    await centrale.async_panique(par="test")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert appels(services) == [("siren.turn_on", {"entity_id": SIRENE, "duration": 180})]
    assert "Publication" in traces(caplog) and "panic" not in traces(caplog)


def _erreurs_publication(caplog) -> list:
    return [
        r
        for r in caplog.records
        if r.name.startswith("custom_components.alarm_management")
        and "Publication" in r.getMessage()
    ]


async def test_publication_en_echec_tracee_avec_pile(hass, freezer, caplog):
    """M2 : une publication en échec est tracée avec sa pile d'appels, une seule
    ligne par lot d'effets ; un arrêt normal et un arrêt sous contrainte en
    échec donnent le même nombre de lignes."""
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A)
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)

    def casse(_evenement):
        raise RuntimeError("publication impossible")

    centrale._publier = casse  # type: ignore[method-assign]
    lignes = []
    for code in (CODE_A, CONTRAINTE_A):
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        caplog.clear()
        assert await centrale.async_desarmer(code=code, source="panneau")
        erreurs = _erreurs_publication(caplog)
        lignes.append(len(erreurs))
        assert erreurs[0].exc_info is not None  # pile de l'événement disarmed
    assert lignes == [1, 1]


async def test_publication_contrainte_en_echec_sans_pile(hass, freezer, caplog):
    """M2 : l'échec de la seule publication de contrainte est tracé sans pile
    d'appels ni détail (le code sous contrainte reste invisible)."""
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A)
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    publier = centrale._publier

    def casse_contrainte(evenement):
        if evenement.nom == "duress":
            raise RuntimeError("detail_secret_xyz")
        publier(evenement)

    centrale._publier = casse_contrainte  # type: ignore[method-assign]
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    caplog.clear()
    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    erreurs = _erreurs_publication(caplog)
    assert len(erreurs) == 1 and erreurs[0].exc_info is None
    assert "detail_secret_xyz" not in caplog.text
    assert "duress" not in caplog.text and "contrainte" not in caplog.text.lower()


async def test_sirene_lente_ne_bloque_pas_l_arret(hass, freezer):
    relache = asyncio.Event()
    appels_vus = []

    async def turn_on(call):
        appels_vus.append("on")
        await relache.wait()

    async def turn_off(call):
        appels_vus.append("off")

    hass.services.async_register("siren", "turn_on", turn_on)
    hass.services.async_register("siren", "turn_off", turn_off)
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A), rodage=False, sirenes=[SIRENE]
    )
    centrale = entree.runtime_data
    await stabiliser(hass, freezer)
    await asyncio.wait_for(centrale.async_panique(par="test"), 5)
    for _ in range(20):  # la sirène démarre en tâche suivie
        await asyncio.sleep(0)
    assert appels_vus == ["on"]  # et reste bloquée
    assert await asyncio.wait_for(
        centrale.async_desarmer(code=CODE_A, source="panneau"), 5
    )
    assert centrale.machine.etat is Etat.ARRETEE
    relache.set()
    await hass.async_block_till_done()
    assert appels_vus == ["on", "off"]


async def test_nouvelle_marche_pendant_l_arret_programme_reste_allumee(hass, freezer):
    relache = asyncio.Event()
    appels_vus = []

    async def turn_on(call):
        appels_vus.append("on")

    async def turn_off(call):
        await relache.wait()
        appels_vus.append("off")

    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    sirenes = Sirenes(hass, ["switch.sirene_garage"], False)
    await sirenes.async_marche(2)
    freezer.tick(2.5)
    async_fire_time_changed(hass)
    for _ in range(5):
        await asyncio.sleep(0)  # l'arrêt programmé est en cours
    sirenes.marche(60)
    relache.set()
    await hass.async_block_till_done()
    assert appels_vus == ["on", "off", "on"]
    await avancer(hass, freezer, 10)
    assert appels_vus == ["on", "off", "on"]
    await sirenes.async_arreter()


async def test_dechargement_coupe_un_essai_en_cours(hass, freezer):
    hass.states.async_set("switch.sirene_garage", "off")
    services = services_sirene(hass)
    entree = await installer(hass, rodage=False, sirenes=["switch.sirene_garage"])
    assert await entree.runtime_data.async_essai_sirene()
    await hass.async_block_till_done()
    await hass.config_entries.async_unload(entree.entry_id)
    assert appels(services) == [
        ("switch.turn_on", {"entity_id": "switch.sirene_garage"}),
        ("switch.turn_off", {"entity_id": "switch.sirene_garage"}),
    ]


async def test_dechargement_pendant_le_turn_on_lent_d_un_essai_coupe(hass, freezer):
    """Copilot 4841974003 : un switch déjà allumé dont le turn_on n'a pas encore
    répondu est coupé au déchargement (le drapeau d'essai est posé avant l'appel)."""
    relache = asyncio.Event()
    appels_vus: list[str] = []

    async def turn_on(call):
        appels_vus.append("on")
        await relache.wait()

    async def turn_off(call):
        appels_vus.append("off")

    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    sirenes = Sirenes(hass, ["switch.sirene_garage"], False)
    try:
        sirenes.essai()
        for _ in range(5):
            await asyncio.sleep(0)  # le turn_on attend sa réponse
        assert appels_vus == ["on"]
        await sirenes.async_arreter()
        assert appels_vus == ["on", "off"]
    finally:
        relache.set()
        await hass.async_block_till_done()


async def test_essai_sans_rien_a_couper_drapeau_baisse_apres_turn_on(hass, freezer):
    """Revue m6 : sirène qui gère seule sa durée (rien à couper ici) : le drapeau
    d'essai reste vrai pendant le turn_on, puis retombe ; un déchargement
    ultérieur n'envoie pas de turn_off."""
    hass.states.async_set(SIRENE, "off", {"supported_features": AVEC_DUREE})
    relache = asyncio.Event()
    appels_vus: list[str] = []

    async def turn_on(call):
        appels_vus.append("on")
        await relache.wait()

    async def turn_off(call):
        appels_vus.append("off")

    hass.services.async_register("siren", "turn_on", turn_on)
    hass.services.async_register("siren", "turn_off", turn_off)
    sirenes = Sirenes(hass, [SIRENE], False)
    try:
        sirenes.essai()
        for _ in range(5):
            await asyncio.sleep(0)  # le turn_on attend sa réponse
        assert appels_vus == ["on"] and sirenes._essai_en_cours
    finally:
        relache.set()
        await hass.async_block_till_done()
    assert not sirenes._essai_en_cours
    await sirenes.async_arreter()
    assert appels_vus == ["on"]


async def test_desarmement_pendant_un_essai_puis_dechargement_recoupe(hass, freezer):
    """Copilot 4845385533 : un arrêt qui interrompt un essai garde le drapeau
    d'essai jusqu'à la fin de son turn_off ; un déchargement pendant ce
    turn_off lent recoupe donc la sirène."""
    relache = asyncio.Event()
    appels_vus: list[str] = []

    async def turn_on(call):
        appels_vus.append("on")

    async def turn_off(call):
        appels_vus.append("off")
        if appels_vus.count("off") == 1:
            await relache.wait()  # seul le turn_off de l'arrêt est lent

    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    sirenes = Sirenes(hass, ["switch.sirene_garage"], False)
    try:
        await sirenes.async_essai()
        sirenes.arret()  # désarmement pendant l'essai
        for _ in range(5):
            await asyncio.sleep(0)  # le turn_off de l'arrêt attend sa réponse
        assert appels_vus == ["on", "off"]
        await sirenes.async_arreter()
        assert appels_vus == ["on", "off", "off"]  # l'essai est recoupé
    finally:
        relache.set()
        await hass.async_block_till_done()


async def test_coupure_programmee_suivie_et_reprise_au_dechargement(hass, freezer):
    """Copilot 4841974098 : la coupure programmée d'un essai est une tâche suivie ;
    le déchargement l'annule et l'attend, puis recoupe (essai pas encore fini)."""
    relache = asyncio.Event()
    appels_vus: list[str] = []

    async def turn_on(call):
        appels_vus.append("on")

    async def turn_off(call):
        appels_vus.append("off")
        if appels_vus.count("off") == 1:
            await relache.wait()  # seule la coupure programmée est lente

    hass.services.async_register("switch", "turn_on", turn_on)
    hass.services.async_register("switch", "turn_off", turn_off)
    sirenes = Sirenes(hass, ["switch.sirene_garage"], False)
    try:
        await sirenes.async_essai()
        assert sirenes._taches == set()
        freezer.tick(2.5)
        async_fire_time_changed(hass)
        for _ in range(5):
            await asyncio.sleep(0)  # la coupure programmée attend sa réponse
        assert appels_vus == ["on", "off"]
        assert len(sirenes._taches) == 1
        await sirenes.async_arreter()
        assert sirenes._taches == set()
        assert appels_vus == ["on", "off", "off"]  # l'essai est recoupé
    finally:
        relache.set()
        await hass.async_block_till_done()


async def test_niveaux_publies_et_notifies(hass, freezer):
    pile = "sensor.porte_entree_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "80")
    entree = await installer(hass, capteur("porte", PORTE, entite_pile=pile), capteur("baie", BAIE))
    centrale = entree.runtime_data
    assert centrale.etat_public()["piles"] == {"porte": {"niveau": 80.0, "faible": False}}
    appels = []
    centrale.ecouter(lambda: appels.append(1))
    hass.states.async_set(pile, "70")  # changement sans franchir le seuil
    await hass.async_block_till_done()
    assert appels and centrale.etat_public()["piles"]["porte"] == {"niveau": 70.0, "faible": False}
    hass.states.async_set(pile, "unavailable")  # pas lisible : dernier niveau gardé
    await hass.async_block_till_done()
    assert centrale.etat_public()["piles"]["porte"] == {"niveau": 70.0, "faible": False}


@pytest.mark.parametrize("valeur", ["nan", "inf", "-inf"])
async def test_niveau_non_fini_ignore(hass, freezer, valeur):
    """Copilot 4847932375 : ``nan`` / ``inf`` sont illisibles (dernier niveau gardé,
    aucun signal) et ne fuient pas dans l'état publié, qui reste du JSON valide."""
    pile = "sensor.porte_entree_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "70")
    entree = await installer(hass, capteur("porte", PORTE, entite_pile=pile))
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    hass.states.async_set(pile, valeur)
    await hass.async_block_till_done()
    etat = entree.runtime_data.etat_public()
    assert etat["piles"]["porte"] == {"niveau": 70.0, "faible": False}
    assert etat["piles_faibles"] == [] and faibles == []
    json.dumps(etat, allow_nan=False)


async def test_pile_telecommande_suivie(hass, freezer):
    pile = "sensor.alarme_sc_batterie"
    hass.states.async_set("event.alarme_sc", "2026-12-08T19:00:00.000+00:00", {"event_type": "disarm"})
    hass.states.async_set(pile, "100")
    entree = await installer(hass, telecommande("sc", "event.alarme_sc", entite_pile=pile))
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    hass.states.async_set(pile, "10")
    await hass.async_block_till_done()
    etat = entree.runtime_data.etat_public()
    assert etat["telecommandes"] == {"sc": "Sc"}
    assert etat["piles"] == {"sc": {"niveau": 10.0, "faible": True}}
    assert etat["piles_faibles"] == ["sc"]
    assert [(e.data["appareil"], e.data["nom"]) for e in faibles] == [("sc", "Sc")]
    assert entree.runtime_data.journal.lire(types={"maintenance"})[0].message == "Pile faible (10 %) : Sc"


async def test_pile_binaire_sans_pourcentage(hass, freezer):
    pile = "binary_sensor.clavier_batterie"
    hass.states.async_set(pile, "on")
    entree = await installer(hass, telecommande("t", "event.t", entite_pile=pile))
    assert entree.runtime_data.etat_public()["piles"] == {"t": {"niveau": None, "faible": True}}


async def test_meme_pile_deux_appareils(hass, freezer):
    pile = "sensor.commune_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "50")
    entree = await installer(
        hass, capteur("porte", PORTE, entite_pile=pile), telecommande("t", "event.t", entite_pile=pile)
    )
    hass.states.async_set(pile, "40")
    await hass.async_block_till_done()
    piles = entree.runtime_data.etat_public()["piles"]
    assert piles["porte"]["niveau"] == piles["t"]["niveau"] == 40.0


async def test_pile_telecommande_restauree_sans_nouveau_signal(hass, freezer, hass_storage):
    pile = "sensor.alarme_sc_batterie"
    hass.states.async_set(pile, "10")
    hass_storage[CLE_ETAT] = {"version": 1, "minor_version": 1, "key": CLE_ETAT, "data": {"piles": ["sc"]}}
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    entree = await installer(hass, telecommande("sc", "event.alarme_sc", entite_pile=pile))
    assert entree.runtime_data.etat_public()["piles_faibles"] == ["sc"]
    assert faibles == []


async def test_pile_faible_restauree_entite_illisible_reste_faible(hass, freezer, hass_storage):
    """Pile faible avant l'arrêt, entité indisponible au redémarrage : « faible » sans niveau."""
    pile = "sensor.alarme_sc_batterie"
    hass.states.async_set(pile, "unavailable")
    hass_storage[CLE_ETAT] = {"version": 1, "minor_version": 1, "key": CLE_ETAT, "data": {"piles": ["sc"]}}
    entree = await installer(hass, telecommande("sc", "event.alarme_sc", entite_pile=pile))
    etat = entree.runtime_data.etat_public()
    assert etat["piles_faibles"] == ["sc"]
    assert etat["piles"]["sc"] == {"niveau": None, "faible": True}


async def test_telecommande_sans_pile_absente_des_piles(hass, freezer):
    entree = await installer(hass, telecommande("t", "event.t"))
    etat = entree.runtime_data.etat_public()
    assert etat["telecommandes"] == {"t": "T"} and etat["piles"] == {}
