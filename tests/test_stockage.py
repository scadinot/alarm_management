"""Tests du stockage de l'état et du journal (spec § 5.11)."""
from __future__ import annotations

import json
import pytest
from datetime import datetime, timedelta, timezone

from freezegun.api import FrozenDateTimeFactory
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.alarm_management.centrale import message_code_faux
from custom_components.alarm_management.stockage import (
    CLE_ETAT,
    CLE_JOURNAL,
    Entree,
    EtatIllisible,
    Journal,
    Stockage,
)

DEBUT = datetime(2026, 12, 1, 12, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def maintenant_fige(freezer: FrozenDateTimeFactory):
    """Horloge figée à DEBUT : la purge de 90 jours se calcule par rapport à maintenant."""
    freezer.move_to(DEBUT)


def entree(delta_s: float = 0, *, base: datetime = DEBUT, **kw) -> Entree:
    kw.setdefault("type", "mode")
    kw.setdefault("message", "x")
    return Entree(horodatage=(base + timedelta(seconds=delta_s)).isoformat(), **kw)


async def test_etat_aller_retour(hass, hass_storage):
    instantane = {"machine": {"etat": "armed_away"}, "verificateur": {"essais": {"a": 2}}}
    stockage = Stockage(hass)
    await stockage.async_ecrire_maintenant(instantane)
    assert hass_storage[CLE_ETAT]["version"] == 1
    assert await Stockage(hass).async_charger() == instantane


async def test_etat_planifie_ecrit_apres_une_seconde(hass, hass_storage, freezer: FrozenDateTimeFactory):
    Stockage(hass).planifier({"machine": {"a": 1}})
    assert CLE_ETAT not in hass_storage
    freezer.tick(1.5)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert hass_storage[CLE_ETAT]["data"] == {"machine": {"a": 1}}


async def test_etat_absent_donne_vide(hass, hass_storage):
    assert await Stockage(hass).async_charger() == {}


async def test_etat_pas_un_dict_est_illisible(hass, hass_storage):
    """Copilot 4841974184 : un contenu qui n'est pas un dict n'est pas un premier
    démarrage ; la centrale doit le savoir."""
    hass_storage[CLE_ETAT] = {"version": 1, "data": "pas un dictionnaire"}
    with pytest.raises(EtatIllisible):
        await Stockage(hass).async_charger()


async def test_etat_exception_de_lecture_est_illisible(hass, hass_storage, monkeypatch):
    stockage = Stockage(hass)

    async def casse():
        raise ValueError("fichier corrompu")

    monkeypatch.setattr(stockage._store, "async_load", casse)
    with pytest.raises(EtatIllisible) as erreur:
        await stockage.async_charger()
    assert "corrompu" not in str(erreur.value)


async def test_journal_lire_purge_les_entrees_expirees(
    hass, hass_storage, freezer: FrozenDateTimeFactory
):
    """Copilot 4845385651 : sans nouvel ajout ni rechargement, une entrée qui
    dépasse 90 jours n'est plus renvoyée par lire(), et la purge est enregistrée."""
    j = Journal(hass)
    j.ajouter(entree(-89 * 86400, message="ancienne"))
    j.ajouter(entree(0, message="recente"))
    await j.async_ecrire_maintenant()
    assert [e.message for e in j.lire()] == ["recente", "ancienne"]
    freezer.tick(timedelta(days=2))
    assert [e.message for e in j.lire()] == ["recente"]
    freezer.tick(timedelta(seconds=2))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    messages = [e["message"] for e in hass_storage[CLE_JOURNAL]["data"]["entrees"]]
    assert messages == ["recente"]


async def test_journal_ordre_et_filtre(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, type="mode", message="a"))
    j.ajouter(entree(10, type="alerte", message="b"))
    j.ajouter(entree(20, type="mode", message="c"))
    assert [e.message for e in j.lire()] == ["c", "b", "a"]
    assert [e.message for e in j.lire(types={"mode"})] == ["c", "a"]
    assert [e.message for e in j.lire(limite=2)] == ["c", "b"]


async def test_journal_purge_90_jours(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="vieille", base=DEBUT - timedelta(days=91)))
    j.ajouter(entree(0, message="limite", base=DEBUT - timedelta(days=90)))
    j.ajouter(entree(0, message="recente"))
    assert [e.message for e in j.lire()] == ["recente", "limite"]


async def test_journal_purge_5000(hass, hass_storage):
    j = Journal(hass)
    for i in range(5003):
        j.ajouter(entree(i, message=str(i)))
    lues = j.lire(limite=10000)
    assert len(lues) == 5000
    assert lues[0].message == "5002"
    assert lues[-1].message == "3"


async def test_journal_masque_invisible_puis_demasque(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="visible"))
    j.ajouter(entree(1, message="contrainte", masque=True, alerte="A1"))
    j.ajouter(entree(2, message="autre", masque=True, alerte="A2"))
    assert [e.message for e in j.lire()] == ["visible"]
    assert len(j.lire(avec_masques=True)) == 3
    j.demasquer("A1")
    assert [e.message for e in j.lire()] == ["contrainte", "visible"]
    assert [e.message for e in j.lire(avec_masques=True)][0] == "autre"


async def test_journal_ne_contient_jamais_de_code(hass, hass_storage):
    j = Journal(hass)
    # Contrat avec centrale.message_code_faux() : le message ne porte que la
    # source et l'effet, jamais le code saisi (la fonction ne le reçoit pas).
    source = "clavier:00:11:22:33:44:55:66:77"
    message = message_code_faux(source)
    assert message == f"Code erroné (source : {source})"
    j.ajouter(entree(0, type="code", message=message, par=source))
    await j.async_ecrire_maintenant()
    assert "482916" not in json.dumps(hass_storage[CLE_JOURNAL])


async def test_journal_rechargement_apres_ecriture(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="a", par="Marie", capteur="binary_sensor.porte"))
    j.ajouter(entree(1, message="b", masque=True, alerte="A1"))
    await j.async_ecrire_maintenant()
    neuf = Journal(hass)
    await neuf.async_charger()
    assert neuf.lire(avec_masques=True) == j.lire(avec_masques=True)
    assert neuf.lire()[0].par == "Marie"


async def test_journal_ecriture_differee(hass, hass_storage, freezer: FrozenDateTimeFactory):
    j = Journal(hass)
    j.ajouter(entree(0))
    assert CLE_JOURNAL not in hass_storage
    freezer.tick(1.5)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert len(hass_storage[CLE_JOURNAL]["data"]["entrees"]) == 1


async def test_journal_lignes_malformees_ignorees(hass, hass_storage):
    bonne = {"horodatage": DEBUT.isoformat(), "type": "mode", "message": "ok"}
    hass_storage[CLE_JOURNAL] = {
        "version": 1,
        "data": {"entrees": [bonne, 42, {"type": "x"}, {**bonne, "horodatage": "n'importe quoi"}, {**bonne, "message": 3}]},
    }
    j = Journal(hass)
    await j.async_charger()
    assert [e.message for e in j.lire()] == ["ok"]


async def test_journal_illisible_donne_vide(hass, hass_storage):
    hass_storage[CLE_JOURNAL] = {"version": 1, "data": ["pas", "un", "dict"]}
    j = Journal(hass)
    await j.async_charger()
    assert j.lire() == []


async def test_journal_horodatage_naif_ignore_au_chargement(hass, hass_storage):
    bonne = {"horodatage": DEBUT.isoformat(), "type": "mode", "message": "ok"}
    hass_storage[CLE_JOURNAL] = {
        "version": 1,
        "data": {"entrees": [bonne, {**bonne, "horodatage": "2026-12-01T12:00:00", "message": "naif"}]},
    }
    j = Journal(hass)
    await j.async_charger()
    assert [e.message for e in j.lire()] == ["ok"]


async def test_journal_masque_non_booleen_ignore(hass, hass_storage):
    bonne = {"horodatage": DEBUT.isoformat(), "type": "mode", "message": "ok"}
    hass_storage[CLE_JOURNAL] = {
        "version": 1,
        "data": {"entrees": [bonne, {**bonne, "masque": "false", "message": "texte"}]},
    }
    j = Journal(hass)
    await j.async_charger()
    assert [e.message for e in j.lire(avec_masques=True)] == ["ok"]


async def test_journal_ajout_entree_naive_ou_illisible_rejetee(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="ok"))
    j.ajouter(Entree(horodatage="2026-12-01T12:00:00", type="mode", message="naif"))
    j.ajouter(Entree(horodatage="n'importe quoi", type="mode", message="illisible"))
    assert [e.message for e in j.lire(avec_masques=True)] == ["ok"]


async def test_journal_ajout_entree_ancienne_purgee(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="recente"))
    j.ajouter(entree(0, message="vieille", base=DEBUT - timedelta(days=91)))
    assert [e.message for e in j.lire()] == ["recente"]


async def test_journal_entree_future_n_efface_pas_le_reste(hass, hass_storage):
    j = Journal(hass)
    j.ajouter(entree(0, message="avant", base=DEBUT - timedelta(days=80)))
    j.ajouter(entree(0, message="futur", base=DEBUT + timedelta(days=400)))
    assert [e.message for e in j.lire()] == ["futur", "avant"]


async def test_journal_purge_au_chargement(hass, hass_storage):
    def brute(base, message):
        return {"horodatage": base.isoformat(), "type": "mode", "message": message}

    hass_storage[CLE_JOURNAL] = {
        "version": 1,
        "data": {"entrees": [brute(DEBUT - timedelta(days=100), "vieille"), brute(DEBUT, "recente")]},
    }
    j = Journal(hass)
    await j.async_charger()
    assert [e.message for e in j.lire()] == ["recente"]


async def test_journal_rejet_a_l_ajout_journalise_sans_message(hass, hass_storage, caplog):
    j = Journal(hass)
    with caplog.at_level("WARNING"):
        j.ajouter(Entree(horodatage="2026-12-01T12:00:00", type="code", message="secret 482916"))
    assert "code" in caplog.text
    assert "secret" not in caplog.text
    assert "482916" not in caplog.text
    assert j.lire(avec_masques=True) == []


async def test_journal_chargement_un_seul_warning_pour_les_lignes_ecartees(hass, hass_storage, caplog):
    bonne = {"horodatage": DEBUT.isoformat(), "type": "mode", "message": "ok"}
    hass_storage[CLE_JOURNAL] = {
        "version": 1,
        "data": {"entrees": [bonne, 42, {"type": "x"}, {**bonne, "masque": "false"}]},
    }
    j = Journal(hass)
    with caplog.at_level("WARNING"):
        await j.async_charger()
    avertissements = [r for r in caplog.records if r.levelname == "WARNING"]
    assert len(avertissements) == 1
    assert "3" in avertissements[0].getMessage()
