"""Tests des commandes : clavier ZHA, télécommandes, ancienne centrale, panique."""
from __future__ import annotations

import asyncio
import copy

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.alarm_management.codes import hacher
from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT, TITRE
from custom_components.alarm_management.machine import Etat, Mode

CODE_A = "73914862"
CONTRAINTE_A = "91827364"
CODE_ZERO = "0123"
CODE_FAUX = "482916"
MAITRE = "5555"
EMPREINTE_A = hacher(CODE_A)
EMPREINTE_CONTRAINTE_A = hacher(CONTRAINTE_A)
EMPREINTE_ZERO = hacher(CODE_ZERO)

IEEE_CLAVIER = "00:0d:6f:00:0a:bc:de:f1"
IEEE_TELECOMMANDE = "00:15:8d:00:01:02:03:04"
PANNEAU_ZHA = "alarm_control_panel.clavier_entree"
TELECOMMANDE_EVENT = "event.telecommande_portail"
ANCIENNE = "event.alarme_clavier"
REPOS = "2026-01-01T00:00:00.000+00:00"

SERVICES_RETOUR = ("alarm_arm_away", "alarm_arm_night", "alarm_disarm", "alarm_trigger")
MODES_CLAVIER = {
    "Disarm": 0,
    "Arm_Day_Home_Only": 1,
    "Arm_Night_Sleep_Only": 2,
    "Arm_All_Zones": 3,
}


@pytest.fixture(autouse=True)
async def panneau_zha_deja_charge(hass: HomeAssistant):
    """Charge le composant alarm_control_panel avant les faux services du clavier :
    l'intégration le charge elle aussi (ses plateformes) et écraserait sinon les
    faux services enregistrés avant son démarrage."""
    assert await async_setup_component(hass, "alarm_control_panel", {})
    # Panneau ZHA du clavier présent et disponible (sinon aucun renvoi ne part).
    hass.states.async_set(PANNEAU_ZHA, "disarmed")


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    """Décharge les entrées encore chargées : aucune écoute ni minuterie ne reste."""
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


# --- Outils ---------------------------------------------------------------------


def personne(ident: str, nom: str, empreinte: str, contrainte: str | None = None) -> dict:
    return {
        "data": {
            "code": empreinte,
            "contrainte": contrainte,
            "arret_permis": True,
            "entite_personne": None,
            "notify": None,
            "telephone": None,
        },
        "subentry_id": ident,
        "subentry_type": "personne",
        "title": nom,
        "unique_id": None,
    }


def clavier(entite_zha: str | None = None, maitre: str = "") -> dict:
    return {
        "data": {"ieee": IEEE_CLAVIER, "entite_zha": entite_zha, "code_maitre_zha": maitre},
        "subentry_id": "clavier",
        "subentry_type": "clavier",
        "title": "Clavier entrée",
        "unique_id": None,
    }


def telecommande(
    ident: str,
    nom: str,
    *,
    entite_event: str | None = None,
    ieee: str | None = None,
    arret_autorise: bool = False,
    ancienne_centrale: bool = False,
    code_maitre_zha: str = "",
    **actions: str,
) -> dict:
    return {
        "data": {
            "source": "zha" if ieee else "event",
            "entite_event": entite_event,
            "ieee": ieee,
            "actions": {
                "armed_away": "",
                "armed_night": "",
                "disarm": "",
                "panic": "",
                **actions,
            },
            "arret_autorise": arret_autorise,
            "ancienne_centrale": ancienne_centrale,
            "code_maitre_zha": code_maitre_zha,
        },
        "subentry_id": ident,
        "subentry_type": "telecommande",
        "title": nom,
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


async def avancer(hass: HomeAssistant, freezer: FrozenDateTimeFactory, secondes: float) -> None:
    freezer.tick(secondes)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def zha(hass: HomeAssistant, ieee: str, command: str, args=None) -> None:
    """``zha_event`` tel que ZHA 2.5 le publie : un détail nommé est dans ``params``,
    ``args`` est alors vide (``device_ieee`` = ``str(EUI64)``)."""
    hass.bus.async_fire(
        "zha_event",
        {
            "device_ieee": ieee,
            "device_id": "appareil",
            "unique_id": f"{ieee}:1:0x0501",
            "endpoint_id": 1,
            "cluster_id": 0x0501,
            "command": command,
            "args": args if isinstance(args, list) else [],
            "params": args if isinstance(args, dict) else {},
        },
    )
    await hass.async_block_till_done()


async def touche(hass: HomeAssistant, description: str, code=None, *, ieee=IEEE_CLAVIER):
    """Commande ``arm`` du clavier IAS ACE (``code`` absent si ``None``)."""
    args = {"arm_mode": MODES_CLAVIER.get(description, 9), "arm_mode_description": description, "zone_id": 0}
    if code is not None:
        args["code"] = code
    await zha(hass, ieee, "arm", args)


async def appuyer(hass, freezer, entite: str, event_type: str) -> None:
    """Appui sur une télécommande ``event`` : nouvel horodatage."""
    freezer.tick(1)
    hass.states.async_set(entite, dt_util.utcnow().isoformat(), {"event_type": event_type})
    await hass.async_block_till_done()


def capturer_tout(hass: HomeAssistant) -> list:
    evenements: list = []

    def noter(event):
        if event.event_type.startswith("alarm_management_"):
            evenements.append(event)

    hass.bus.async_listen(MATCH_ALL, noter)
    return evenements


def traces(caplog) -> str:
    return "\n".join(
        r.getMessage()
        for r in caplog.records
        if r.name.startswith("custom_components.alarm_management")
    )


def messages(entree: MockConfigEntry) -> list[str]:
    return [e.message for e in entree.runtime_data.journal.lire(avec_masques=True, limite=1000)]


class Retour:
    """Services du panneau ZHA simulés ; appels notés dans l'ordre chronologique."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._appels: list[tuple[str, dict]] = []
        for service in SERVICES_RETOUR:

            async def noter(call, nom=service):
                self._appels.append((nom, dict(call.data)))

            hass.services.async_register("alarm_control_panel", service, noter)

    def appels(self) -> list[tuple[str, dict]]:
        return list(self._appels)

    def total(self) -> int:
        return len(self._appels)

    def dernier(self, service: str) -> dict:
        return [d for s, d in self._appels if s == service][-1]

    def nombre(self, service: str) -> int:
        return sum(1 for s, _ in self._appels if s == service)


def assert_aucun_code(entree, evenements, caplog, *codes: str) -> None:
    textes = "\n".join(messages(entree)) + "\n" + traces(caplog)
    textes += "\n".join(str(e.data) for e in evenements)
    for code in codes:
        assert code not in textes


# --- Clavier --------------------------------------------------------------------


async def test_clavier_arm_all_zones_absent(hass, freezer):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    await touche(hass, "Arm_All_Zones", CODE_A)
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE
    assert centrale.machine.mode is Mode.ABSENT and centrale.machine.par == "Alice"
    await avancer(hass, freezer, 61)
    assert centrale.machine.etat is Etat.ABSENT


@pytest.mark.parametrize("description", ["Arm_Night_Sleep_Only", "Arm_Day_Home_Only"])
async def test_clavier_nuit_et_jour_donnent_nuit(hass, freezer, description):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    await touche(hass, description, CODE_A)
    assert entree.runtime_data.machine.etat is Etat.NUIT


async def test_clavier_disarm_code_zero_initial(hass, freezer):
    entree = await installer(hass, personne("zoe", "Zoé", EMPREINTE_ZERO), clavier())
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    await touche(hass, "Disarm", CODE_ZERO)
    assert centrale.machine.etat is Etat.ARRETEE and centrale.machine.par == "Zoé"


async def test_clavier_mode_inconnu_journalise(hass, freezer, caplog):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    evenements = capturer_tout(hass)
    await touche(hass, "Arm_Mystere", CODE_A)
    assert centrale.machine.etat is Etat.ARRETEE
    assert any("mode de clavier inconnu" in m for m in messages(entree))
    assert evenements == []
    assert_aucun_code(entree, evenements, caplog, CODE_A)


async def test_clavier_code_absent_refuse(hass, freezer):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    await hass.async_block_till_done()
    evenements = capturer_tout(hass)
    await touche(hass, "Disarm")  # aucun code
    await touche(hass, "Disarm", "")  # code vide
    assert centrale.machine.etat is Etat.NUIT
    assert sum("code absent" in m for m in messages(entree)) == 2
    assert evenements == []  # ni wrong_code, ni autre effet


async def test_clavier_code_faux_journalise_sans_code(hass, freezer, caplog):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    evenements = capturer_tout(hass)
    await touche(hass, "Disarm", CODE_FAUX)
    assert centrale.machine.etat is Etat.NUIT
    faux = [e for e in evenements if e.event_type == "alarm_management_wrong_code"]
    assert len(faux) == 1 and faux[0].data == {"source": f"clavier:{IEEE_CLAVIER}"}
    assert_aucun_code(entree, evenements, caplog, CODE_FAUX, CODE_A)


async def test_clavier_auteur_affiche_est_le_nom_du_clavier(hass, freezer):
    """Ruling 32 : une marche au clavier sans code a pour auteur le nom du
    clavier ; un code faux est journalisé avec ce nom, la source de blocage
    (événement wrong_code) reste ``clavier:<ieee>``."""
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    evenements = capturer_tout(hass)
    await touche(hass, "Arm_Night_Sleep_Only")  # sans code
    assert centrale.machine.etat is Etat.NUIT
    assert centrale.machine.par == "Clavier entrée"
    assert centrale.etat_public()["par"] == "Clavier entrée"
    armed = [e for e in evenements if e.event_type == "alarm_management_armed"]
    assert armed[0].data["par"] == "Clavier entrée"
    assert "Marche Nuit" in messages(entree)
    await touche(hass, "Disarm", CODE_FAUX)
    lignes = centrale.journal.lire(types={"code"})
    assert lignes[0].message == "Code erroné (source : Clavier entrée)"
    assert lignes[0].par == "Clavier entrée"
    assert all(IEEE_CLAVIER not in m for m in messages(entree))
    faux = [e for e in evenements if e.event_type == "alarm_management_wrong_code"]
    assert faux[0].data == {"source": f"clavier:{IEEE_CLAVIER}"}


async def test_clavier_ieee_inconnu_ignore(hass, freezer):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    avant = messages(entree)
    evenements = capturer_tout(hass)
    await touche(hass, "Arm_All_Zones", CODE_A, ieee="00:11:22:33:44:55:66:77")
    await zha(hass, "00:11:22:33:44:55:66:77", "panic")
    assert centrale.machine.etat is Etat.ARRETEE
    assert messages(entree) == avant and evenements == []


async def test_clavier_ieee_majuscules_reconnu(hass, freezer):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A, ieee=IEEE_CLAVIER.upper())
    assert entree.runtime_data.machine.etat is Etat.NUIT


@pytest.mark.parametrize("commande", ["panic", "emergency", "fire"])
async def test_clavier_panique(hass, freezer, commande):
    entree = await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier())
    centrale = entree.runtime_data
    await zha(hass, IEEE_CLAVIER, commande)
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert centrale.machine.par == "Clavier entrée"


async def test_clavier_retour_etat_sans_boucle(hass, freezer, caplog):
    retour = Retour(hass)
    entree = await installer(
        hass,
        personne("alice", "Alice", EMPREINTE_A),
        clavier(PANNEAU_ZHA, MAITRE),
        rodage=False,  # alarm_trigger n'est renvoyé que hors rodage
    )
    centrale = entree.runtime_data
    evenements = capturer_tout(hass)
    attendu = {"entity_id": PANNEAU_ZHA, "code": MAITRE}
    # Au démarrage, le clavier est remis à l'état de la centrale.
    assert retour.appels() == [("alarm_disarm", attendu)]

    # Marche Absent au clavier : rien pendant la mise en marche, puis armed_away.
    await touche(hass, "Arm_All_Zones", CODE_A)
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE and retour.total() == 1
    await avancer(hass, freezer, 61)
    assert retour.nombre("alarm_arm_away") == 1
    assert retour.dernier("alarm_arm_away") == attendu

    # Écho de ZHA (notre propre envoi, avec le code maître) : ignoré.
    journal_avant = messages(entree)
    evenements.clear()
    await touche(hass, "Arm_All_Zones", MAITRE)
    assert evenements == [] and messages(entree) == journal_avant
    assert retour.total() == 2

    # Autres notifications de la centrale sans changement d'état : pas de renvoi.
    await centrale.async_exclure("inconnu", True)
    await avancer(hass, freezer, 5)
    assert retour.total() == 2

    # Arrêt au clavier, puis son écho.
    await touche(hass, "Disarm", CODE_A)
    assert centrale.machine.etat is Etat.ARRETEE
    assert retour.nombre("alarm_disarm") == 2 and retour.dernier("alarm_disarm") == attendu
    evenements.clear()
    await touche(hass, "Disarm", MAITRE)
    assert evenements == [] and retour.total() == 3

    # Nuit puis panique : armed_night puis triggered renvoyés.
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    await zha(hass, IEEE_CLAVIER, "panic")
    assert retour.nombre("alarm_arm_night") == 1 and retour.nombre("alarm_trigger") == 1
    assert retour.dernier("alarm_trigger") == attendu

    # Code maître hors fenêtre d'écho : toujours ignoré (Ruling 23).
    await avancer(hass, freezer, 10)
    evenements.clear()
    total = retour.total()
    await touche(hass, "Disarm", MAITRE)
    assert evenements == [] and retour.total() == total
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert_aucun_code(entree, evenements, caplog, CODE_A, MAITRE)


async def test_clavier_retour_vacances_comme_absent(hass, freezer):
    """Ruling 22 : le panneau ZHA n'a pas de mode Vacances, rendu comme Absent."""
    retour = Retour(hass)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.VACANCES, code=None, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE and retour.total() == 1
    await avancer(hass, freezer, 61)
    assert centrale.machine.etat is Etat.VACANCES
    assert retour.appels()[1:] == [
        ("alarm_arm_away", {"entity_id": PANNEAU_ZHA, "code": MAITRE})
    ]
    # Son écho est ignoré comme les autres.
    evenements = capturer_tout(hass)
    await touche(hass, "Arm_All_Zones", MAITRE)
    assert evenements == [] and retour.total() == 2


FENETRE = "binary_sensor.fenetre_cuisine"


def fenetre() -> dict:
    """Capteur fenêtre (sans délai de sortie : ouverte, elle empêche la marche)."""
    return {
        "data": {
            "entite": FENETRE,
            "type": "fenetre",
            "modes": ["armed_away", "armed_night", "armed_vacation"],
            "delai_sortie": False,
            "delai_entree": False,
            "delai_entree_propre": None,
            "toujours_actif": False,
            "ouvert_permis": False,
            "marche_fermeture": False,
            "exclusion_auto": [],
            "si_injoignable": False,
            "groupe": None,
            "entite_pile": None,
            "incendie": False,
        },
        "subentry_id": "fenetre",
        "subentry_type": "capteur",
        "title": "Fenêtre cuisine",
        "unique_id": None,
    }


async def installer_retour(hass, *autres, **options) -> tuple[MockConfigEntry, Retour]:
    retour = Retour(hass)
    entree = await installer(
        hass,
        personne("alice", "Alice", EMPREINTE_A),
        clavier(PANNEAU_ZHA, MAITRE),
        *autres,
        **options,
    )
    assert retour.appels() == [("alarm_disarm", {"entity_id": PANNEAU_ZHA, "code": MAITRE})]
    return entree, retour


async def test_clavier_arret_pendant_delai_resynchronise(hass, freezer):
    """ZHA s'est mis en marche localement : l'arrêt pendant le délai lui est renvoyé."""
    entree, retour = await installer_retour(hass)
    await touche(hass, "Arm_All_Zones", CODE_A)
    assert entree.runtime_data.machine.etat is Etat.MISE_EN_MARCHE
    await avancer(hass, freezer, 10)
    await touche(hass, "Disarm", CODE_A)
    assert entree.runtime_data.machine.etat is Etat.ARRETEE
    assert retour.nombre("alarm_disarm") == 2 and retour.total() == 2


async def test_clavier_marche_refusee_resynchronise(hass, freezer):
    hass.states.async_set(FENETRE, "on")
    entree, retour = await installer_retour(hass, fenetre())
    await avancer(hass, freezer, 10)
    await touche(hass, "Arm_All_Zones", CODE_A)
    assert entree.runtime_data.machine.etat is Etat.ARRETEE
    assert retour.nombre("alarm_disarm") == 2 and retour.total() == 2


async def test_clavier_refus_local_resynchronise(hass, freezer):
    """Mode inconnu ou code absent : refus sans la centrale, état courant renvoyé."""
    entree, retour = await installer_retour(hass)
    assert await entree.runtime_data.async_armer(Mode.NUIT, code=None, source="panneau")
    await hass.async_block_till_done()
    assert retour.nombre("alarm_arm_night") == 1
    await avancer(hass, freezer, 10)
    await touche(hass, "Arm_Mystere", CODE_A)
    assert retour.nombre("alarm_arm_night") == 2
    await avancer(hass, freezer, 10)
    await touche(hass, "Disarm")
    assert retour.nombre("alarm_arm_night") == 3
    assert entree.runtime_data.machine.etat is Etat.NUIT


async def test_clavier_echo_sans_code_maitre_sans_boucle(hass, freezer):
    """Un écho qui reviendrait sans le code maître ne relance pas de renvoi."""
    entree, retour = await installer_retour(hass)
    await avancer(hass, freezer, 10)
    await touche(hass, "Arm_Mystere", CODE_A)  # renvoi de « disarmed »
    assert retour.total() == 2
    await touche(hass, "Disarm")  # écho sans code
    assert retour.total() == 2
    assert sum("code absent" in m for m in messages(entree)) == 1


async def test_clavier_panique_perimee_ne_redeclenche_pas(hass, freezer):
    """Écho « panic » d'un alarm_trigger arrivé après l'arrêt : pas de redéclenchement."""
    entree, retour = await installer_retour(hass, rodage=False)  # alarm_trigger hors rodage
    centrale = entree.runtime_data
    await centrale.async_panique(par="panneau")
    await hass.async_block_till_done()
    assert retour.nombre("alarm_trigger") == 1
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    await zha(hass, IEEE_CLAVIER, "panic")  # écho tardif, dans les 5 s
    assert centrale.machine.etat is Etat.ARRETEE


async def test_clavier_fenetre_echo_depuis_fin_appel(hass, freezer):
    """Appel de service lent : la fenêtre de l'écho part de la fin de l'appel."""
    retour = Retour(hass)

    async def lent(call):
        freezer.tick(10)  # l'appel dure 10 s

    hass.services.async_register("alarm_control_panel", "alarm_trigger", lent)
    entree = await installer(  # alarm_trigger : hors rodage seulement
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE), rodage=False
    )
    centrale = entree.runtime_data
    await centrale.async_panique(par="panneau")
    await hass.async_block_till_done()  # alarm_trigger : 10 s
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert retour.nombre("alarm_disarm") == 2
    await zha(hass, IEEE_CLAVIER, "panic")  # écho : 10 s après la planification
    assert centrale.machine.etat is Etat.ARRETEE


async def test_clavier_rodage_sans_alarm_trigger(hass, freezer):
    """Ruling 32 : en rodage, pas d'alarm_trigger au clavier (le rodage reste
    silencieux) ; les autres retours d'état continuent."""
    retour = Retour(hass)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE), rodage=True
    )
    centrale = entree.runtime_data
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    assert retour.nombre("alarm_arm_night") == 1
    await centrale.async_panique(par="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert retour.nombre("alarm_trigger") == 0
    await avancer(hass, freezer, 10)
    await zha(hass, IEEE_CLAVIER, "panic")  # panique au clavier : pas de renvoi non plus
    assert retour.nombre("alarm_trigger") == 0
    await touche(hass, "Disarm", CODE_A)
    assert centrale.machine.etat is Etat.ARRETEE
    assert retour.nombre("alarm_disarm") == 2  # démarrage, puis cet arrêt


async def test_clavier_renvoi_borne_echo_oublie(hass, monkeypatch, caplog):
    """Ruling 32 : un renvoi bloqué est abandonné au bout du délai ; l'écho
    attendu est oublié (une vraie trame du clavier est de nouveau suivie d'un
    renvoi) ; trace sans code."""
    from custom_components.alarm_management import commandes as module_commandes

    monkeypatch.setattr(module_commandes, "DELAI_RENVOI", 0.01)
    retour = Retour(hass)
    relache = asyncio.Event()
    nuits: list[dict] = []

    async def bloque(call):
        nuits.append(dict(call.data))
        await relache.wait()

    hass.services.async_register("alarm_control_panel", "alarm_arm_night", bloque)
    try:
        entree = await installer(
            hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
        )
        centrale = entree.runtime_data
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert len(nuits) == 1
        assert "Clavier entrée" in traces(caplog)
        # Trame du clavier qui ressemble à l'écho, sans le code maître : plus
        # attendue, elle est suivie d'un nouveau renvoi.
        await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
        await asyncio.wait_for(hass.async_block_till_done(), 5)
        assert len(nuits) == 2
        assert retour.total() == 1  # alarm_disarm du démarrage
        assert MAITRE not in traces(caplog) and CODE_A not in traces(caplog)
    finally:
        relache.set()
        await hass.async_block_till_done()


async def test_clavier_code_maitre_jamais_verifie(hass, freezer, caplog):
    """Ruling 23 : trame portant le code maître ignorée, jamais comptée ni renvoyée."""
    entree, retour = await installer_retour(hass)
    centrale = entree.runtime_data
    await avancer(hass, freezer, 10)  # hors de toute fenêtre d'écho
    evenements = capturer_tout(hass)
    journal = messages(entree)
    for _ in range(6):
        await touche(hass, "Disarm", MAITRE)
        await touche(hass, "Arm_All_Zones", MAITRE)
    assert evenements == [] and messages(entree) == journal
    assert retour.total() == 1 and centrale.machine.etat is Etat.ARRETEE
    # Aucune erreur comptée : le clavier n'impose pas d'attente.
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    assert centrale.machine.etat is Etat.NUIT
    assert MAITRE not in caplog.text


async def test_clavier_retour_exception_attrapee(hass, freezer, caplog):
    """Un service qui lève autre chose qu'une HomeAssistantError : trace sans code."""

    async def planter(call):
        raise RuntimeError("panne")

    for service in SERVICES_RETOUR:
        hass.services.async_register("alarm_control_panel", service, planter)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    assert entree.runtime_data.machine.etat is Etat.NUIT
    assert "Retour d'état vers le clavier Clavier entrée impossible" in traces(caplog)
    assert "Error doing job" not in caplog.text
    assert MAITRE not in caplog.text and CODE_A not in caplog.text


async def test_clavier_sans_code_maitre_aucun_retour(hass, freezer):
    retour = Retour(hass)
    await installer(hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, ""))
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    assert retour.total() == 0


async def test_clavier_contrainte_rendue_comme_un_arret(hass, freezer, caplog):
    retour = Retour(hass)
    entree = await installer(
        hass,
        personne("alice", "Alice", EMPREINTE_A, EMPREINTE_CONTRAINTE_A),
        clavier(PANNEAU_ZHA, MAITRE),
    )
    centrale = entree.runtime_data
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    evenements = capturer_tout(hass)
    await touche(hass, "Disarm", CONTRAINTE_A)
    assert centrale.machine.etat is Etat.ARRETEE
    assert retour.nombre("alarm_disarm") == 2  # démarrage, puis cet arrêt
    assert retour.dernier("alarm_disarm") == {"entity_id": PANNEAU_ZHA, "code": MAITRE}
    assert [e.event_type for e in evenements] == ["alarm_management_disarmed"]
    assert "contrainte" not in traces(caplog).lower()
    assert_aucun_code(entree, evenements, caplog, CODE_A, CONTRAINTE_A)


async def test_clavier_retour_en_echec_ne_bloque_pas(hass, freezer, caplog):
    """Service en erreur (ZHA indisponible) : trace sans code, centrale intacte."""

    async def echec(call):
        raise HomeAssistantError("panneau ZHA indisponible")

    for service in SERVICES_RETOUR:
        hass.services.async_register("alarm_control_panel", service, echec)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    assert entree.runtime_data.machine.etat is Etat.NUIT
    assert "Clavier entrée" in traces(caplog)
    assert MAITRE not in traces(caplog) and CODE_A not in traces(caplog)


async def test_clavier_renvoi_en_echec_retente_au_meme_etat(hass, freezer):
    """Copilot 4841974511 : un renvoi en échec (ZHA indisponible) n'est pas
    mémorisé comme envoyé ; le même état, renotifié une fois ZHA revenu, est
    renvoyé."""

    async def echec(call):
        raise HomeAssistantError("panneau ZHA indisponible")

    for service in SERVICES_RETOUR:
        hass.services.async_register("alarm_control_panel", service, echec)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    retour = Retour(hass)  # ZHA revenu
    await centrale.async_exclure("inconnu", True)  # notification, même état
    await hass.async_block_till_done()
    assert retour.appels() == [("alarm_disarm", {"entity_id": PANNEAU_ZHA, "code": MAITRE})]
    # Confirmé : une nouvelle notification du même état ne renvoie plus rien.
    await centrale.async_exclure("inconnu", True)
    await hass.async_block_till_done()
    assert retour.total() == 1


async def test_clavier_entite_zha_indisponible_renvoi_retente(hass, freezer):
    """Revue I1 : panneau ZHA indisponible (HA saute alors l'appel sans lever) :
    le renvoi n'est pas tenu pour reçu ; ZHA revenu, le même état renotifié est
    renvoyé."""
    hass.states.async_set(PANNEAU_ZHA, "unavailable")
    retour = Retour(hass)  # le service ne lève rien
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    assert retour.total() == 0  # rien d'envoyé à une entité indisponible
    await centrale.async_exclure("inconnu", True)  # même état, ZHA toujours absent
    assert retour.total() == 0
    hass.states.async_set(PANNEAU_ZHA, "disarmed")  # ZHA revenu
    await centrale.async_exclure("inconnu", True)  # même état renotifié
    await hass.async_block_till_done()
    assert retour.appels() == [("alarm_disarm", {"entity_id": PANNEAU_ZHA, "code": MAITRE})]
    await centrale.async_exclure("inconnu", True)  # reçu : plus de renvoi
    await hass.async_block_till_done()
    assert retour.total() == 1


async def test_clavier_entite_zha_tombee_pendant_le_renvoi_retente(hass, freezer):
    """Revue I1 : panneau ZHA indisponible juste après l'appel : échec, retenté."""
    appels: list[str] = []

    async def disarm_puis_indisponible(call):
        appels.append("alarm_disarm")
        hass.states.async_set(PANNEAU_ZHA, "unavailable")

    hass.services.async_register(
        "alarm_control_panel", "alarm_disarm", disarm_puis_indisponible
    )
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    assert appels == ["alarm_disarm"]
    hass.states.async_set(PANNEAU_ZHA, "disarmed")
    retour = Retour(hass)
    await entree.runtime_data.async_exclure("inconnu", True)
    await hass.async_block_till_done()
    assert retour.nombre("alarm_disarm") == 1


def services_lents(hass: HomeAssistant, relache: asyncio.Event) -> list[str]:
    """Services du panneau ZHA : alarm_arm_night attend ``relache`` ; chaque
    appel est noté à sa fin (ordre dans lequel le clavier les applique)."""
    finis: list[str] = []
    for service in SERVICES_RETOUR:

        async def noter(call, nom=service):
            if nom == "alarm_arm_night":
                await relache.wait()
            finis.append(nom)

        hass.services.async_register("alarm_control_panel", service, noter)
    return finis


async def test_clavier_renvois_serialises_le_plus_recent_gagne(hass, freezer):
    """Copilot 4845385368 : un alarm_arm_night lent suivi d'un alarm_disarm : les
    renvois d'un même clavier passent l'un après l'autre ; le clavier finit
    sur l'arrêt, qui est bien envoyé."""
    relache = asyncio.Event()
    finis = services_lents(hass, relache)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    assert finis == ["alarm_disarm"]  # démarrage
    try:
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        for _ in range(5):
            await asyncio.sleep(0)  # alarm_arm_night en cours
        assert await centrale.async_desarmer(code=CODE_A, source="panneau")
        for _ in range(5):
            await asyncio.sleep(0)
        assert finis == ["alarm_disarm"]  # l'arrêt attend la fin du renvoi Nuit
    finally:
        relache.set()
        await hass.async_block_till_done()
    assert finis == ["alarm_disarm", "alarm_arm_night", "alarm_disarm"]


async def test_clavier_renvoi_perime_ecarte(hass, freezer):
    """Un renvoi en attente dont l'état n'est plus le dernier demandé n'est pas
    envoyé : seul le plus récent part."""
    relache = asyncio.Event()
    finis = services_lents(hass, relache)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    try:
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        for _ in range(5):
            await asyncio.sleep(0)  # alarm_arm_night en cours
        assert await centrale.async_desarmer(code=CODE_A, source="panneau")
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    finally:
        relache.set()
        await hass.async_block_till_done()
    # L'arrêt intermédiaire, périmé, n'est pas envoyé ; la Nuit finale l'est.
    assert finis == ["alarm_disarm", "alarm_arm_night", "alarm_arm_night"]
    assert centrale.machine.etat is Etat.NUIT


async def test_clavier_renvoi_en_attente_ne_part_pas_apres_l_arret(hass, freezer):
    """Revue s1 : un renvoi en attente derrière un appel ZHA lent ne part plus
    une fois les commandes arrêtées (déchargement) ; l'appel en cours se termine."""
    relache = asyncio.Event()
    finis = services_lents(hass, relache)
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    try:
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        for _ in range(5):
            await asyncio.sleep(0)  # alarm_arm_night en cours
        assert await centrale.async_desarmer(code=CODE_A, source="panneau")  # en attente
        centrale._commandes.arreter()
    finally:
        relache.set()
        await hass.async_block_till_done()
    assert finis == ["alarm_disarm", "alarm_arm_night"]  # l'arrêt en attente n'est pas parti


async def test_clavier_renvoi_ancien_en_echec_garde_le_plus_recent(hass, freezer):
    """Un renvoi qui échoue alors qu'un renvoi plus récent attend son tour
    n'efface pas la mémoire de ce dernier, qui part ensuite."""
    retour = Retour(hass)
    relache = asyncio.Event()

    async def nuit_lente_puis_echec(call):
        await relache.wait()
        raise HomeAssistantError("panneau ZHA indisponible")

    hass.services.async_register(
        "alarm_control_panel", "alarm_arm_night", nuit_lente_puis_echec
    )
    entree = await installer(
        hass, personne("alice", "Alice", EMPREINTE_A), clavier(PANNEAU_ZHA, MAITRE)
    )
    centrale = entree.runtime_data
    try:
        assert retour.nombre("alarm_disarm") == 1  # démarrage
        assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
        for _ in range(5):
            await asyncio.sleep(0)  # renvoi Nuit en cours
        assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    finally:
        relache.set()
        await hass.async_block_till_done()
    # Le renvoi Nuit échoue après la demande d'arrêt : l'arrêt, plus récent,
    # passe ensuite (renvois sérialisés) et reste mémorisé.
    assert retour.nombre("alarm_disarm") == 2
    await centrale.async_exclure("inconnu", True)  # notification, même état
    await hass.async_block_till_done()
    assert retour.nombre("alarm_disarm") == 2


# --- Télécommandes --------------------------------------------------------------


async def test_telecommande_event_marche_nuit(hass, freezer):
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "bouton_2"})
    entree = await installer(
        hass,
        telecommande(
            "porte_cles", "Porte-clés", entite_event=TELECOMMANDE_EVENT, armed_night="bouton_2"
        ),
    )
    centrale = entree.runtime_data
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "bouton_1")  # bouton non associé
    assert centrale.machine.etat is Etat.ARRETEE
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "bouton_2")
    assert centrale.machine.etat is Etat.NUIT and centrale.machine.par == "Porte-clés"


async def test_telecommande_event_retour_de_service_ignore(hass, freezer):
    """Un horodatage restauré ou revenu d'``unavailable`` n'est pas un appui."""
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "bouton_4"})
    entree = await installer(
        hass,
        telecommande(
            "porte_cles", "Porte-clés", entite_event=TELECOMMANDE_EVENT, panic="bouton_4"
        ),
    )
    centrale = entree.runtime_data
    hass.states.async_set(TELECOMMANDE_EVENT, "unavailable", {})
    await hass.async_block_till_done()
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "bouton_4"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    # Deux appuis successifs sur le même bouton : chacun compte.
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "bouton_4")
    assert centrale.machine.etat is Etat.DECLENCHEE


async def test_telecommande_arret_interdit_par_defaut(hass, freezer):
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "b"})
    entree = await installer(
        hass,
        telecommande(
            "porte_cles",
            "Porte-clés",
            entite_event=TELECOMMANDE_EVENT,
            armed_night="nuit",
            disarm="arret",
        ),
    )
    centrale = entree.runtime_data
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "nuit")
    evenements = capturer_tout(hass)
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "arret")
    assert centrale.machine.etat is Etat.NUIT
    assert evenements == []
    assert any("Porte-clés" in m and "arrêt" in m.lower() for m in messages(entree))


async def test_telecommande_arret_autorise(hass, freezer):
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "b"})
    entree = await installer(
        hass,
        telecommande(
            "porte_cles",
            "Porte-clés",
            entite_event=TELECOMMANDE_EVENT,
            arret_autorise=True,
            armed_away="absent",
            disarm="arret",
        ),
    )
    centrale = entree.runtime_data
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "absent")
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE and centrale.machine.mode is Mode.ABSENT
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "arret")
    assert centrale.machine.etat is Etat.ARRETEE and centrale.machine.par == "Porte-clés"


async def test_telecommande_zha_panique(hass, freezer):
    entree = await installer(
        hass,
        telecommande(
            "bouton", "Bouton chambre", ieee=IEEE_TELECOMMANDE, panic="long_press", disarm=""
        ),
    )
    centrale = entree.runtime_data
    await zha(hass, IEEE_TELECOMMANDE, "single")  # bouton non associé
    await zha(hass, "00:15:8d:00:01:02:03:05", "long_press")  # autre appareil
    assert centrale.machine.etat is Etat.ARRETEE
    await zha(hass, IEEE_TELECOMMANDE, "long_press", [1, 2])
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert centrale.machine.par == "Bouton chambre"


# --- Télécommande d'alarme Zigbee (IAS ACE : ADEO ZB-Keyfob-D0000) ---------------


def porte_cles_alarme(**options) -> dict:
    """Aucun bouton associé : ceux d'une télécommande d'alarme sont reconnus d'office."""
    return telecommande("adeo", "Porte-clés Zigbee", ieee=IEEE_TELECOMMANDE, **options)


@pytest.mark.parametrize(
    ("description", "mode"),
    [
        ("Arm_All_Zones", Mode.ABSENT),
        ("Arm_Day_Home_Only", Mode.NUIT),
        ("Arm_Night_Sleep_Only", Mode.NUIT),
    ],
)
async def test_telecommande_alarme_marche_et_arret(hass, freezer, description, mode):
    entree = await installer(hass, porte_cles_alarme(arret_autorise=True))
    machine = entree.runtime_data.machine
    await touche(hass, description, "", ieee=IEEE_TELECOMMANDE)
    assert machine.mode is mode and machine.etat is not Etat.ARRETEE
    assert machine.par == "Porte-clés Zigbee"
    await touche(hass, "Disarm", "", ieee=IEEE_TELECOMMANDE)
    assert machine.etat is Etat.ARRETEE and machine.par == "Porte-clés Zigbee"


async def test_telecommande_alarme_arret_interdit_par_defaut(hass, freezer):
    entree = await installer(hass, porte_cles_alarme())
    await touche(hass, "Arm_Day_Home_Only", "", ieee=IEEE_TELECOMMANDE)
    await touche(hass, "Disarm", "", ieee=IEEE_TELECOMMANDE)
    assert entree.runtime_data.machine.etat is Etat.NUIT
    assert any("n'a pas l'arrêt" in m for m in messages(entree))


@pytest.mark.parametrize("commande", ["panic", "emergency", "fire"])
async def test_telecommande_alarme_sos(hass, freezer, commande):
    entree = await installer(hass, porte_cles_alarme())
    await zha(hass, IEEE_TELECOMMANDE, commande)
    assert entree.runtime_data.machine.etat is Etat.DECLENCHEE


async def test_telecommande_alarme_appui_double(hass, freezer):
    """Deux trames identiques à 0,2 s (relevé réel) : une marche, aucun refus alerté."""
    entree = await installer(hass, porte_cles_alarme(arret_autorise=True))
    centrale = entree.runtime_data
    await touche(hass, "Arm_All_Zones", "", ieee=IEEE_TELECOMMANDE)
    echeance = centrale.machine.echeance
    freezer.tick(0.2)
    await touche(hass, "Arm_All_Zones", "", ieee=IEEE_TELECOMMANDE)
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE
    assert centrale.machine.echeance == echeance
    assert not any("impossible" in m.lower() for m in messages(entree))


@pytest.mark.parametrize("code", ["4826", None])
async def test_telecommande_alarme_panneau_zha_ignore(hass, freezer, caplog, code):
    """Commande donnée au panneau ZHA de l'appareil : jamais un arrêt sans code."""
    caplog.set_level("DEBUG")
    entree = await installer(hass, porte_cles_alarme(arret_autorise=True))
    await touche(hass, "Arm_Day_Home_Only", "", ieee=IEEE_TELECOMMANDE)
    await zha(
        hass,
        IEEE_TELECOMMANDE,
        "arm",
        {"arm_mode": 0, "arm_mode_description": "Disarm", "code": code, "zone_id": 0},
    )
    assert entree.runtime_data.machine.etat is Etat.NUIT
    assert not any("4826" in m for m in messages(entree))
    assert not any(
        "4826" in r.getMessage() for r in caplog.records if "alarm_management" in r.name
    )


async def test_telecommande_alarme_trames_inconnues_ignorees(hass, freezer):
    entree = await installer(hass, porte_cles_alarme(arret_autorise=True))
    await touche(hass, "Autre", "", ieee=IEEE_TELECOMMANDE)
    await zha(hass, IEEE_TELECOMMANDE, "arm", [3, "", 0])
    await zha(hass, IEEE_TELECOMMANDE, "armed_triggered", {})
    assert entree.runtime_data.machine.etat is Etat.ARRETEE


async def test_telecommande_alarme_boutons_choisis(hass, freezer):
    """Un bouton associé suffit : les autres ne sont plus reconnus d'office."""
    entree = await installer(hass, porte_cles_alarme(armed_away="arm:Arm_Day_Home_Only"))
    machine = entree.runtime_data.machine
    await touche(hass, "Arm_All_Zones", "", ieee=IEEE_TELECOMMANDE)
    await zha(hass, IEEE_TELECOMMANDE, "panic")
    assert machine.etat is Etat.ARRETEE
    await touche(hass, "Arm_Day_Home_Only", "", ieee=IEEE_TELECOMMANDE)
    assert machine.etat is Etat.MISE_EN_MARCHE and machine.mode is Mode.ABSENT


async def test_trame_ancien_zha(hass, freezer):
    """ZHA d'avant ``params`` : le détail nommé était dans ``args``."""
    entree = await installer(hass, porte_cles_alarme())
    hass.bus.async_fire(
        "zha_event",
        {
            "device_ieee": IEEE_TELECOMMANDE,
            "command": "arm",
            "args": {"arm_mode": 3, "arm_mode_description": "Arm_All_Zones", "code": ""},
        },
    )
    await hass.async_block_till_done()
    assert entree.runtime_data.machine.mode is Mode.ABSENT


def options_zha(code: str) -> dict:
    """Options de l'entrée ZHA quand son code maître a été changé."""
    return {"custom_configuration": {"zha_alarm_options": {"alarm_master_code": code}}}


# Réglages de ZHA rangés autrement qu'en 2026.12 : le code n'est pas lisible.
OPTIONS_ZHA_ILLISIBLES = {"custom_configuration": {"zha_alarm_options": "autre format"}}


class PanneauZha:
    """Panneau ZHA d'une télécommande, avec les règles de ZHA 2.5.2 : un arrêt sans
    code maître est compté s'il est en marche, et le 3e le met en « déclenchée ».

    ZHA n'annonce un état que s'il diffère du dernier annoncé, qu'il ne retient
    qu'**après** avoir prévenu Home Assistant : désarmé pendant cette annonce, il
    garde l'état d'avant pour dernier annoncé, et tait le même changement ensuite."""

    def __init__(
        self, hass, etat: str = "disarmed", *, options: dict | None = None, maitre: str = MAITRE
    ) -> None:
        self.hass, self.essais, self.appels, self.maitre = hass, 0, [], maitre
        self.entree_zha = entree_zha = MockConfigEntry(
            domain="zha", options=options_zha(maitre) if options is None else options
        )
        entree_zha.add_to_hass(hass)
        appareil = dr.async_get(hass).async_get_or_create(
            config_entry_id=entree_zha.entry_id,
            connections={(dr.CONNECTION_ZIGBEE, IEEE_TELECOMMANDE)},
        )
        self.entite = er.async_get(hass).async_get_or_create(
            "alarm_control_panel",
            "zha",
            f"{IEEE_TELECOMMANDE}-1-1281",
            device_id=appareil.id,
            config_entry=entree_zha,
        ).entity_id
        self.reel, self.annonce = "disarmed", None  # état dans ZHA, dernier annoncé
        self.etat(etat)
        hass.services.async_register("alarm_control_panel", "alarm_disarm", self._service)

    def etat(self, etat: str) -> None:
        if etat != "unavailable":
            self.reel = etat
        if etat != self.annonce:
            self.hass.states.async_set(self.entite, etat)
            self.annonce = etat

    async def _service(self, appel) -> None:
        self.appels.append(dict(appel.data))
        self.trame("Disarm", appel.data.get("code"))

    def trame(self, description: str, code: str | None = "") -> None:
        self._evenement(
            "arm", {"arm_mode_description": description, "code": code, "zone_id": 0}
        )
        if description != "Disarm":
            self.etat("armed_away" if description == "Arm_All_Zones" else "armed_home")
            return
        if code == self.maitre or self.reel == "disarmed":
            self.essais = 0
            self.etat("disarmed")
            return
        self.essais += 1
        if self.essais >= 3:
            self._evenement(f"{IEEE_TELECOMMANDE}:1:0x0501_zha_armed_triggered", {})
            self.etat("triggered")

    def sos(self) -> None:
        self.etat("triggered")  # aucun événement

    def _evenement(self, commande: str, params: dict) -> None:
        self.hass.bus.async_fire(
            "zha_event",
            {
                "device_ieee": IEEE_TELECOMMANDE,
                "command": commande,
                "args": [],
                "params": params,
            },
        )


def paniques(entree, monkeypatch) -> list[str]:
    appels: list[str] = []

    async def panique(*, par):
        appels.append(par)

    monkeypatch.setattr(entree.runtime_data, "async_panique", panique)
    return appels


@pytest.mark.parametrize(
    ("options", "maitre", "saisi"),
    [
        (options_zha(MAITRE), MAITRE, ""),  # lu dans ZHA
        ({}, "1234", ""),  # jamais changé : ZHA n'enregistre pas sa valeur d'usine
        ({"custom_configuration": {"zha_options": {}}}, "1234", ""),
        (options_zha(MAITRE), MAITRE, "9999"),  # le code enregistré dans ZHA prime sur le code saisi
        (OPTIONS_ZHA_ILLISIBLES, MAITRE, MAITRE),  # secours : code saisi
        ({}, MAITRE, MAITRE),
    ],
)
async def test_sos_vu_par_le_panneau_zha(
    hass, freezer, monkeypatch, caplog, options, maitre, saisi
):
    """Chaque SOS compte : le panneau ZHA est remis à « désarmée » après chacun."""
    panneau = PanneauZha(hass, options=options, maitre=maitre)
    entree = await installer(hass, porte_cles_alarme(code_maitre_zha=saisi))
    appels = paniques(entree, monkeypatch)
    for _ in range(3):
        panneau.sos()
        await hass.async_block_till_done()
        assert hass.states.get(panneau.entite).state == panneau.reel == "disarmed"
        freezer.tick(10)
    assert appels == ["Porte-clés Zigbee"] * 3
    assert [a["code"] for a in panneau.appels] == [maitre] * 3
    assert not any(maitre in m for m in messages(entree))
    assert not any(
        maitre in e.getMessage() for e in caplog.records if "alarm_management" in e.name
    )


@pytest.mark.parametrize("ancien_ha", [False, True])
async def test_panneau_zha_trouve_sans_fonction_depreciee(hass, monkeypatch, ancien_ha):
    """``async_get_device`` disparaît en 2027.8 ; un Home Assistant plus ancien n'a qu'elle."""
    panneau = PanneauZha(hass)
    if ancien_ha:
        monkeypatch.delattr(dr.DeviceRegistry, "async_get_devices")
    else:
        monkeypatch.delattr(dr.DeviceRegistry, "async_get_device")
    entree = await installer(hass, porte_cles_alarme())
    appels = paniques(entree, monkeypatch)
    panneau.sos()
    await hass.async_block_till_done()
    assert appels == ["Porte-clés Zigbee"]
    assert hass.states.get(panneau.entite).state == "disarmed"


async def test_code_maitre_zha_relu_a_chaque_fois(hass, freezer, monkeypatch):
    """Changé dans ZHA après le démarrage : le nouveau code sert aussitôt."""
    panneau = PanneauZha(hass)
    entree = await installer(hass, porte_cles_alarme())
    appels = paniques(entree, monkeypatch)
    panneau.maitre = "8642"
    hass.config_entries.async_update_entry(panneau.entree_zha, options=options_zha("8642"))
    panneau.sos()
    await hass.async_block_till_done()
    assert appels == ["Porte-clés Zigbee"]
    assert hass.states.get(panneau.entite).state == "disarmed"


async def test_sos_apres_des_arrets_sans_code(hass, freezer, monkeypatch):
    """Marches et arrêts répétés : ni faux SOS, ni panneau ZHA bloqué."""
    panneau = PanneauZha(hass)
    entree = await installer(
        hass, porte_cles_alarme(arret_autorise=True)
    )
    appels = paniques(entree, monkeypatch)
    machine = entree.runtime_data.machine
    for _ in range(4):
        panneau.trame("Arm_Day_Home_Only")
        await hass.async_block_till_done()
        assert machine.etat is Etat.NUIT
        assert panneau.reel == "disarmed"  # pas seulement affiché ainsi
        panneau.trame("Disarm")
        await hass.async_block_till_done()
        assert machine.etat is Etat.ARRETEE
    assert appels == []
    panneau.sos()
    await hass.async_block_till_done()
    assert appels == ["Porte-clés Zigbee"]


@pytest.mark.parametrize(
    "options",
    [
        OPTIONS_ZHA_ILLISIBLES,
        {"custom_configuration": ["autre format"]},
        options_zha(""),
        options_zha(None),
    ],
)
async def test_sos_sans_code_maitre(hass, freezer, monkeypatch, options):
    """Code maître illisible : le 3e arrêt déclenche ZHA (pas un SOS), et c'est signalé."""
    panneau = PanneauZha(hass, options=options)
    entree = await installer(hass, porte_cles_alarme(arret_autorise=True))
    appels = paniques(entree, monkeypatch)
    panneau.trame("Arm_All_Zones")
    for _ in range(3):
        panneau.trame("Disarm")
        await hass.async_block_till_done()
    assert hass.states.get(panneau.entite).state == "triggered"
    assert appels == [] and panneau.appels == []
    assert any("prochain SOS non reçu" in m for m in messages(entree))


async def test_panneau_retrouve_declenche_pas_un_sos(hass, freezer):
    """Déjà déclenché au démarrage : remis en état, sans panique."""
    panneau = PanneauZha(hass, "triggered")
    entree = await installer(hass, porte_cles_alarme())
    assert entree.runtime_data.machine.etat is Etat.ARRETEE
    assert hass.states.get(panneau.entite).state == "disarmed"


@pytest.mark.parametrize("depart", ["disarmed", "unavailable"])
async def test_sos_d_une_telecommande_devenue_indisponible(hass, freezer, monkeypatch, depart):
    """ZHA la dit indisponible après 6 h de silence : son SOS doit passer quand même."""
    panneau = PanneauZha(hass, depart)
    entree = await installer(hass, porte_cles_alarme())
    appels = paniques(entree, monkeypatch)
    panneau.etat("unavailable")
    await hass.async_block_till_done()
    assert appels == []
    panneau.sos()
    await hass.async_block_till_done()
    assert appels == ["Porte-clés Zigbee"]
    assert hass.states.get(panneau.entite).state == "disarmed"


@pytest.mark.parametrize("depart", ["triggered", "unavailable"])
async def test_retour_d_un_panneau_reste_declenche_pas_un_sos(hass, freezer, monkeypatch, depart):
    """Sans code maître, un panneau laissé déclenché peut revenir tel quel."""
    panneau = PanneauZha(hass, depart, options=OPTIONS_ZHA_ILLISIBLES)
    entree = await installer(hass, porte_cles_alarme())
    appels = paniques(entree, monkeypatch)
    for etat in ("unavailable", "triggered"):
        panneau.etat(etat)
        await hass.async_block_till_done()
    assert appels == []


@pytest.mark.parametrize("saisi", ["", "9999"])
async def test_sos_code_maitre_faux_signale(hass, freezer, saisi):
    """Ni le code d'usine supposé, ni le code saisi ne conviennent à ZHA."""
    panneau = PanneauZha(hass, options={})
    entree = await installer(hass, porte_cles_alarme(code_maitre_zha=saisi))
    panneau.sos()
    await hass.async_block_till_done()
    assert entree.runtime_data.machine.etat is Etat.DECLENCHEE
    assert len(panneau.appels) == 1  # pas de boucle
    assert any("code maître ZHA refusé" in m for m in messages(entree))


async def test_sos_evenement_et_panneau_une_seule_panique(hass, freezer, monkeypatch):
    """Ancien ZHA : l'événement ``panic`` puis le panneau, pour un seul appui."""
    panneau = PanneauZha(hass)
    entree = await installer(hass, porte_cles_alarme())
    appels = paniques(entree, monkeypatch)
    await zha(hass, IEEE_TELECOMMANDE, "panic")
    panneau.sos()
    await hass.async_block_till_done()
    assert appels == ["Porte-clés Zigbee"]


# --- Ancienne centrale ----------------------------------------------------------


def ancienne_centrale() -> dict:
    return telecommande(
        "ancienne",
        "Ancienne centrale",
        entite_event=ANCIENNE,
        ancienne_centrale=True,
        armed_away="arm_away",
        disarm="disarm",
        panic="panic",
    )


async def test_ancienne_centrale_suivie_en_rodage(hass, freezer):
    hass.states.async_set(ANCIENNE, REPOS, {"event_type": "disarm"})
    entree = await installer(hass, ancienne_centrale(), rodage=True)
    centrale = entree.runtime_data
    await appuyer(hass, freezer, ANCIENNE, "arm_away")
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE and centrale.machine.mode is Mode.ABSENT
    await avancer(hass, freezer, 61)
    assert centrale.machine.etat is Etat.ABSENT
    # Arrêt sans code, bien que « arrêt autorisé » soit décoché (spec § 6).
    await appuyer(hass, freezer, ANCIENNE, "disarm")
    assert centrale.machine.etat is Etat.ARRETEE
    assert centrale.machine.par == "Ancienne centrale"


async def test_ancienne_centrale_ignoree_hors_rodage(hass, freezer):
    hass.states.async_set(ANCIENNE, REPOS, {"event_type": "disarm"})
    # Drapeau enregistré à vrai, rodage coupé ensuite : l'option fait foi.
    entree = await installer(hass, ancienne_centrale(), rodage=False)
    centrale = entree.runtime_data
    evenements = capturer_tout(hass)
    await appuyer(hass, freezer, ANCIENNE, "arm_away")
    await appuyer(hass, freezer, ANCIENNE, "panic")
    assert centrale.machine.etat is Etat.ARRETEE
    assert evenements == []
    ignorees = [
        m for m in messages(entree)
        if "commande de l'ancienne centrale ignorée, rodage coupé" in m
    ]
    assert len(ignorees) == 2
    # Même en marche, l'arrêt sans code de l'ancienne centrale est refusé.
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    await appuyer(hass, freezer, ANCIENNE, "disarm")
    assert centrale.machine.etat is Etat.NUIT


# --- Déchargement ---------------------------------------------------------------


async def test_dechargement_retire_les_ecoutes(hass, freezer):
    hass.states.async_set(TELECOMMANDE_EVENT, REPOS, {"event_type": "b"})
    avant = hass.bus.async_listeners().get("zha_event", 0)
    entree = await installer(
        hass,
        personne("alice", "Alice", EMPREINTE_A),
        clavier(),
        telecommande("porte_cles", "Porte-clés", entite_event=TELECOMMANDE_EVENT, panic="p"),
    )
    assert hass.bus.async_listeners().get("zha_event", 0) == avant + 1
    centrale = entree.runtime_data
    await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()
    assert hass.bus.async_listeners().get("zha_event", 0) == avant
    await touche(hass, "Arm_Night_Sleep_Only", CODE_A)
    await appuyer(hass, freezer, TELECOMMANDE_EVENT, "p")
    assert centrale.machine.etat is Etat.ARRETEE
