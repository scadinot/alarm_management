"""Tests de l'assistant de configuration, des options et des sous-entrées."""
from __future__ import annotations

import copy
import json
from types import MappingProxyType

from homeassistant.config_entries import ConfigSubentry
from homeassistant.data_entry_flow import FlowResultType, section
from homeassistant.helpers import device_registry as dr, entity_registry as er
import pytest
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.alarm_management.codes import verifier
from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT

CODE_A = "73914862"
CODE_B = "58206137"
CONTRAINTE_A = "91827364"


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


# --- Outils ---------------------------------------------------------------


def _marqueurs(schema) -> dict:
    """Marqueurs d'un schéma de formulaire, sections comprises, par clé."""
    trouves = {}
    for marqueur, valeur in schema.schema.items():
        trouves[str(marqueur)] = marqueur
        if isinstance(valeur, section):
            trouves.update(_marqueurs(valeur.schema))
    return trouves


def _suggere(schema, cle):
    marqueur = _marqueurs(schema)[cle]
    return (marqueur.description or {}).get("suggested_value")


def _defaut(schema, cle):
    marqueur = _marqueurs(schema)[cle]
    return marqueur.default()


def _structure(valeur):
    """Arbre des clés d'un dictionnaire imbriqué."""
    if isinstance(valeur, dict):
        return {cle: _structure(v) for cle, v in valeur.items()}
    return None


async def _sous_entree(hass, entree, type_, saisie, *, etape2=None):
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, type_), context={"source": "user"}
    )
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], saisie)
    if etape2 is not None:
        assert result["type"] is FlowResultType.FORM, result
        result = await hass.config_entries.subentries.async_configure(
            result["flow_id"], etape2
        )
    return result


def _sous_entrees(entree, type_):
    return [s for s in entree.subentries.values() if s.subentry_type == type_]


async def _page(hass, result, page):
    """Ouvre une page du menu des réglages ; rend son formulaire."""
    assert result["type"] is FlowResultType.MENU, result
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": page}
    )
    assert result["type"] is FlowResultType.FORM, result
    assert result["step_id"] == page
    return result


async def _reglages(hass, entree, pages, *, enregistrer=True):
    """Parcourt le menu des réglages : valide chaque page donnée avec sa saisie,
    puis « Valider et enregistrer ». Rend le formulaire d'une page refusée."""
    result = await hass.config_entries.options.async_init(entree.entry_id)
    for page, saisie in pages.items():
        result = await _page(hass, result, page)
        result = await hass.config_entries.options.async_configure(
            result["flow_id"], saisie
        )
        if result["type"] is not FlowResultType.MENU:
            return result
    if not enregistrer:
        return result
    return await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "enregistrer"}
    )


# --- Options ----------------------------------------------------------------


async def test_options_ecrit_toutes_les_cles(hass, entree):
    entree.add_to_hass(hass)
    result = await _reglages(
        hass,
        entree,
        {
            "modes": {
                "armed_away_actif": True,
                "armed_away_delai_sortie": 45,
                "armed_away_delai_entree": 20,
                "armed_night_actif": True,
                "armed_night_delai_sortie": 0,
                "armed_night_delai_entree": 15,
                "armed_vacation_actif": False,
                "armed_vacation_delai_sortie": 90,
                "armed_vacation_delai_entree": 30,
            },
            "sirene": {
                "sirenes": ["siren.entree"],
                "armed_away_duree_sirene": 120,
                "armed_night_duree_sirene": 180,
                "armed_vacation_duree_sirene": 240,
                "duree_panique": 90,
            },
            "surveillance": {
                "supervision_minutes": 10,
                "seuil_pile": 25,
                "fenetre_groupe": 45,
            },
            "automatismes": {
                "proposer_au_depart": False,
                "marche_auto_minutes": 5,
                "heure_nuit": "22:30:00",
                "action_nuit": "armer",
            },
            "alertes": {},
            "rodage": {"rodage": False},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = dict(entree.options)
    assert _structure(options) == _structure(OPTIONS_PAR_DEFAUT)
    assert options["modes"]["armed_away"] == {
        "actif": True,
        "delai_sortie": 45,
        "delai_entree": 20,
        "duree_sirene": 120,
    }
    assert options["modes"]["armed_vacation"]["actif"] is False
    assert options["modes"]["armed_vacation"]["duree_sirene"] == 240
    assert isinstance(options["modes"]["armed_away"]["delai_sortie"], int)
    assert options["sirenes"] == ["siren.entree"]
    assert options["duree_panique"] == 90
    assert options["supervision_minutes"] == 10
    assert options["seuil_pile"] == 25
    assert options["fenetre_groupe"] == 45
    assert options["proposer_au_depart"] is False
    assert options["marche_auto_minutes"] == 5
    assert options["heure_nuit"] == "22:30"
    assert options["action_nuit"] == "armer"
    assert options["rodage"] is False


async def test_options_heure_nuit_vide(hass, entree):
    entree.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entree.entry_id)
    # Valeurs actuelles en défaut : le formulaire vide garde les réglages.
    formulaire = await _page(hass, result, "modes")
    assert _defaut(formulaire["data_schema"], "armed_away_delai_sortie") == 60
    result = await _reglages(
        hass,
        entree,
        {"modes": {}, "sirene": {}, "surveillance": {}, "automatismes": {}, "alertes": {}, "rodage": {}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entree.options) == OPTIONS_PAR_DEFAUT
    assert entree.options["heure_nuit"] is None


async def test_options_menu_des_reglages(hass, entree):
    entree.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entree.entry_id)
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    assert result["menu_options"] == [
        "modes",
        "sirene",
        "surveillance",
        "automatismes",
        "alertes",
        "rodage",
        "enregistrer",
    ]


async def test_options_page_revient_au_menu_sans_enregistrer(hass, entree):
    entree.add_to_hass(hass)
    avant = copy.deepcopy(dict(entree.options))
    result = await _reglages(
        hass, entree, {"surveillance": {"seuil_pile": 35}}, enregistrer=False
    )
    assert result["type"] is FlowResultType.MENU
    assert result["step_id"] == "init"
    # Rien n'est écrit avant « Valider et enregistrer ».
    assert dict(entree.options) == avant


async def test_options_page_reouverte_montre_la_saisie_en_attente(hass, entree):
    entree.add_to_hass(hass)
    result = await _reglages(
        hass, entree, {"surveillance": {"seuil_pile": 35}}, enregistrer=False
    )
    formulaire = await _page(hass, result, "surveillance")
    assert _defaut(formulaire["data_schema"], "seuil_pile") == 35


async def test_options_enregistrer_ecrit_toutes_les_pages(hass, entree):
    entree.add_to_hass(hass)
    result = await _reglages(
        hass,
        entree,
        {
            "surveillance": {"seuil_pile": 35},
            "rodage": {"rodage": False},
            "alertes": dict(ALERTES),
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    options = dict(entree.options)
    assert _structure(options) == _structure(OPTIONS_PAR_DEFAUT)
    assert options["seuil_pile"] == 35
    assert options["rodage"] is False
    assert options["sip_webhook"] == "ha_sip_abc"
    # Les pages non ouvertes gardent leurs réglages.
    assert options["modes"] == OPTIONS_PAR_DEFAUT["modes"]
    assert options["supervision_minutes"] == OPTIONS_PAR_DEFAUT["supervision_minutes"]


async def test_options_enregistrer_sans_changement(hass, entree):
    entree.add_to_hass(hass)
    avant = copy.deepcopy(dict(entree.options))
    result = await _reglages(hass, entree, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert dict(entree.options) == avant


async def test_options_page_refusee_puis_corrigee(hass, entree):
    entree.add_to_hass(hass)
    result = await hass.config_entries.options.async_init(entree.entry_id)
    result = await _page(hass, result, "alertes")
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {**ALERTES, "sip_webhook": "ha sip!"}
    )
    # Refusée : la page reste ouverte, avec la saisie.
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "alertes"
    assert result["errors"] == {"sip_webhook": "webhook_invalide"}
    assert _suggere(result["data_schema"], "sip_webhook") == "ha sip!"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], dict(ALERTES)
    )
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "enregistrer"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["sip_webhook"] == "ha_sip_abc"


async def test_options_champ_facultatif_vide_retire(hass, entree):
    """Un champ facultatif vidé sur sa page est retiré, pas gardé."""
    entree.add_to_hass(hass)
    hass.config_entries.async_update_entry(
        entree, options={**entree.options, "heure_nuit": "22:30", "sirenes": ["siren.a"]}
    )
    result = await _reglages(hass, entree, {"automatismes": {}, "sirene": {}})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["heure_nuit"] is None
    assert entree.options["sirenes"] == []


# --- Personnes ----------------------------------------------------------------


async def test_personne_code_hache(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass,
        entree,
        "personne",
        {
            "nom": "Stéphane",
            "code": CODE_A,
            "contrainte": CONTRAINTE_A,
            "arret_permis": True,
            "entite_personne": "person.stephane",
            "notify": "notify.mobile_app_iphone",
            "telephone": "06 12 34 56 78",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert CODE_A not in json.dumps(result, default=str)
    assert CONTRAINTE_A not in json.dumps(result, default=str)
    (personne,) = _sous_entrees(entree, "personne")
    assert personne.title == "Stéphane"
    donnees = dict(personne.data)
    assert CODE_A not in json.dumps(donnees)
    assert CONTRAINTE_A not in json.dumps(donnees)
    assert verifier(CODE_A, donnees["code"])
    assert verifier(CONTRAINTE_A, donnees["contrainte"])
    assert donnees["arret_permis"] is True
    assert donnees["entite_personne"] == "person.stephane"
    assert donnees["notify"] == "notify.mobile_app_iphone"
    assert donnees["telephone"] == "0033612345678"


async def test_personne_contact_sans_code(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass,
        entree,
        "personne",
        {"nom": "Voisin", "arret_permis": True, "telephone": "+33 6 98 76 54 32"},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (personne,) = _sous_entrees(entree, "personne")
    assert personne.data["code"] is None
    assert personne.data["contrainte"] is None
    assert personne.data["arret_permis"] is False
    assert personne.data["entite_personne"] is None
    assert personne.data["notify"] is None
    assert personne.data["telephone"] == "0033698765432"


async def test_personne_contrainte_sans_code(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "Voisin", "contrainte": CONTRAINTE_A}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"contrainte": "contrainte_sans_code"}


async def test_personne_code_invalide(hass, entree):
    entree.add_to_hass(hass)
    for mauvais in ("123", "12a4", "1234567890123"):
        result = await _sous_entree(hass, entree, "personne", {"nom": "X", "code": mauvais})
        assert result["type"] is FlowResultType.FORM
        assert result["errors"] == {"code": "code_invalide"}
        # Le formulaire réaffiché ne renvoie jamais le code saisi.
        assert _suggere(result["data_schema"], "code") is None
        assert mauvais not in json.dumps(result, default=str)
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "X", "code": CODE_A, "contrainte": "99"}
    )
    assert result["errors"] == {"contrainte": "code_invalide"}
    assert _suggere(result["data_schema"], "contrainte") is None
    assert _suggere(result["data_schema"], "nom") == "X"


async def test_personne_code_deja_utilise(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    # Code d'une autre personne.
    result = await _sous_entree(hass, entree, "personne", {"nom": "B", "code": CODE_A})
    assert result["errors"] == {"code": "code_deja_utilise"}
    assert CODE_A not in json.dumps(result, default=str)
    # Code égal au code sous contrainte d'une autre personne.
    result = await _sous_entree(hass, entree, "personne", {"nom": "B", "code": CONTRAINTE_A})
    assert result["errors"] == {"code": "code_deja_utilise"}
    # Code sous contrainte égal au code d'une autre personne.
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "B", "code": CODE_B, "contrainte": CODE_A}
    )
    assert result["errors"] == {"contrainte": "code_deja_utilise"}
    assert len(_sous_entrees(entree, "personne")) == 1


MAITRE = "48151623"


async def test_personne_code_egal_code_maitre_clavier(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass,
        entree,
        "clavier",
        {"nom": "Clavier", "ieee": "000d6f000a9069e7", "code_maitre_zha": MAITRE},
    )
    result = await _sous_entree(hass, entree, "personne", {"nom": "B", "code": MAITRE})
    assert result["errors"] == {"code": "code_deja_utilise"}
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "B", "code": CODE_B, "contrainte": MAITRE}
    )
    assert result["errors"] == {"contrainte": "code_deja_utilise"}
    assert MAITRE not in json.dumps(result, default=str)
    assert _sous_entrees(entree, "personne") == []


async def test_clavier_code_maitre_egal_code_personne(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    for code in (CODE_A, CONTRAINTE_A):
        result = await _sous_entree(
            hass,
            entree,
            "clavier",
            {"nom": "Clavier", "ieee": "000d6f000a9069e7", "code_maitre_zha": code},
        )
        assert result["errors"] == {"code_maitre_zha": "code_deja_utilise"}
        assert code not in json.dumps(result, default=str)
    assert _sous_entrees(entree, "clavier") == []
    result = await _sous_entree(
        hass,
        entree,
        "clavier",
        {"nom": "Clavier", "ieee": "000d6f000a9069e7", "code_maitre_zha": MAITRE},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_personne_contrainte_egale_code(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CODE_A}
    )
    assert result["errors"] == {"contrainte": "contrainte_egale_code"}
    assert CODE_A not in json.dumps(result, default=str)


async def _reconfigurer(hass, entree, sous_entree, saisie):
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, sous_entree.subentry_type),
        context={"source": "reconfigure", "subentry_id": sous_entree.subentry_id},
    )
    assert result["type"] is FlowResultType.FORM
    formulaire = result
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], saisie)
    return formulaire, result


async def test_personne_reconfigure_code_vide_inchange(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass,
        entree,
        "personne",
        {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A, "telephone": "0612345678"},
    )
    (personne,) = _sous_entrees(entree, "personne")
    avant = dict(personne.data)
    formulaire, result = await _reconfigurer(
        hass, entree, personne, {"nom": "Alice", "code": "", "arret_permis": False}
    )
    # Le formulaire n'est jamais pré-rempli avec une empreinte.
    schema = formulaire["data_schema"]
    assert _suggere(schema, "code") is None
    assert _suggere(schema, "contrainte") is None
    assert avant["code"] not in json.dumps(formulaire, default=str)
    assert _suggere(schema, "nom") == "A"
    assert _suggere(schema, "telephone") == "0033612345678"
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    personne = entree.subentries[personne.subentry_id]
    assert personne.title == "Alice"
    assert personne.data["code"] == avant["code"]
    assert personne.data["contrainte"] == avant["contrainte"]
    assert personne.data["arret_permis"] is False
    # Champ vidé : le téléphone est retiré.
    assert personne.data["telephone"] is None


async def test_personne_reconfigure_nouveau_code(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    await _sous_entree(hass, entree, "personne", {"nom": "B", "code": CODE_B})
    personne_a = next(s for s in _sous_entrees(entree, "personne") if s.title == "A")
    # Son propre code n'est pas « déjà utilisé ».
    _, result = await _reconfigurer(hass, entree, personne_a, {"nom": "A", "code": CODE_A})
    assert result["type"] is FlowResultType.ABORT
    # Le code de B est refusé.
    _, result = await _reconfigurer(hass, entree, personne_a, {"nom": "A", "code": CODE_B})
    assert result["errors"] == {"code": "code_deja_utilise"}
    # Nouveau code égal à la contrainte conservée.
    _, result = await _reconfigurer(
        hass, entree, personne_a, {"nom": "A", "code": CONTRAINTE_A}
    )
    assert result["errors"] == {"contrainte": "contrainte_egale_code"}
    # Nouvelle contrainte égale au code conservé.
    _, result = await _reconfigurer(
        hass, entree, personne_a, {"nom": "A", "contrainte": CODE_A}
    )
    assert result["errors"] == {"contrainte": "contrainte_egale_code"}
    # Code et contrainte échangés dans la même saisie : l'état final est valide.
    _, result = await _reconfigurer(
        hass,
        entree,
        personne_a,
        {"nom": "A", "code": CONTRAINTE_A, "contrainte": CODE_A},
    )
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    personne_a = entree.subentries[personne_a.subentry_id]
    assert verifier(CONTRAINTE_A, personne_a.data["code"])
    assert verifier(CODE_A, personne_a.data["contrainte"])
    _, result = await _reconfigurer(
        hass,
        entree,
        personne_a,
        {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A},
    )
    assert result["type"] is FlowResultType.ABORT
    # Suppression du code sous contrainte.
    _, result = await _reconfigurer(
        hass, entree, personne_a, {"nom": "A", "supprimer_contrainte": True}
    )
    assert result["type"] is FlowResultType.ABORT
    personne_a = entree.subentries[personne_a.subentry_id]
    assert personne_a.data["contrainte"] is None
    assert verifier(CODE_A, personne_a.data["code"])


async def test_personne_fiche_dit_si_un_code_existe(hass, entree):
    """La page de modification diffère selon qu'un code est enregistré ou non."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "A", "code": CODE_A})
    await _sous_entree(hass, entree, "personne", {"nom": "B"})
    a, b = _sous_entrees(entree, "personne")
    formulaire, _ = await _reconfigurer(hass, entree, a, {"nom": "A"})
    assert formulaire["step_id"] == "reconfigure_sans_contrainte"
    formulaire, result = await _reconfigurer(hass, entree, b, {"nom": "B", "code": CODE_B})
    assert formulaire["step_id"] == "reconfigure_sans_code"
    # Sans code, il n'y a pas de code sous contrainte à supprimer.
    assert "supprimer_contrainte" not in _marqueurs(formulaire["data_schema"])
    assert result["reason"] == "reconfigure_successful"
    b = entree.subentries[b.subentry_id]
    assert verifier(CODE_B, b.data["code"])
    # Le code donné, la fiche le dit à l'ouverture suivante.
    formulaire, _ = await _reconfigurer(hass, entree, b, {"nom": "B"})
    assert formulaire["step_id"] == "reconfigure_sans_contrainte"


async def test_personne_fiche_dit_si_un_code_sous_contrainte_existe(hass, entree):
    """Page à part sans code sous contrainte, et case de suppression absente."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "A", "code": CODE_A})
    (a,) = _sous_entrees(entree, "personne")
    formulaire, result = await _reconfigurer(
        hass, entree, a, {"nom": "A", "contrainte": CONTRAINTE_A}
    )
    assert formulaire["step_id"] == "reconfigure_sans_contrainte"
    assert "supprimer_contrainte" not in _marqueurs(formulaire["data_schema"])
    assert result["reason"] == "reconfigure_successful"
    a = entree.subentries[a.subentry_id]
    assert verifier(CONTRAINTE_A, a.data["contrainte"])
    assert verifier(CODE_A, a.data["code"])
    # Le code sous contrainte donné, la fiche le dit et propose de le supprimer.
    formulaire, result = await _reconfigurer(
        hass, entree, a, {"nom": "A", "supprimer_contrainte": True}
    )
    assert formulaire["step_id"] == "reconfigure"
    assert "supprimer_contrainte" in _marqueurs(formulaire["data_schema"])
    assert result["reason"] == "contrainte_supprimee"
    # Supprimé, la fiche le dit et la case disparaît.
    a = entree.subentries[a.subentry_id]
    formulaire, result = await _reconfigurer(hass, entree, a, {"nom": "A"})
    assert formulaire["step_id"] == "reconfigure_sans_contrainte"
    assert "supprimer_contrainte" not in _marqueurs(formulaire["data_schema"])
    assert result["reason"] == "reconfigure_successful"


async def test_personne_sans_contrainte_erreur_reaffichee(hass, entree):
    """Une erreur garde la même page, sans renvoyer le code saisi."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "A", "code": CODE_A})
    (a,) = _sous_entrees(entree, "personne")
    _, result = await _reconfigurer(hass, entree, a, {"nom": "A", "contrainte": CODE_A})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_sans_contrainte"
    assert result["errors"] == {"contrainte": "contrainte_egale_code"}
    assert CODE_A not in json.dumps(result, default=str)


async def test_personne_suppression_contrainte_confirmee(hass, entree):
    """La fin de la modification dit qu'il n'y a plus de code sous contrainte."""
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    (a,) = _sous_entrees(entree, "personne")
    saisie = {"nom": "A", "supprimer_contrainte": True}
    _, premiere = await _reconfigurer(hass, entree, a, saisie)
    assert premiere["type"] is FlowResultType.ABORT
    assert premiere["reason"] == "contrainte_supprimee"
    a = entree.subentries[a.subentry_id]
    assert a.data["contrainte"] is None
    assert verifier(CODE_A, a.data["code"])
    # Sans la case, message habituel.
    _, result = await _reconfigurer(hass, entree, a, {"nom": "A"})
    assert result["reason"] == "reconfigure_successful"


async def test_personne_contrainte_saisie_et_supprimee_refusee(hass, entree):
    """Nouveau code sous contrainte et suppression cochée : rien n'est jeté en silence."""
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    (a,) = _sous_entrees(entree, "personne")
    avant = dict(a.data)
    _, result = await _reconfigurer(
        hass, entree, a, {"nom": "A", "contrainte": CODE_B, "supprimer_contrainte": True}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"contrainte": "contrainte_et_suppression"}
    assert CODE_B not in json.dumps(result, default=str)
    assert dict(entree.subentries[a.subentry_id].data) == avant
    # La case décochée, le nouveau code est gardé.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {"nom": "A", "contrainte": CODE_B, "supprimer_contrainte": False},
    )
    assert result["reason"] == "reconfigure_successful"
    assert verifier(CODE_B, entree.subentries[a.subentry_id].data["contrainte"])


def test_textes_suppression_contrainte():
    from pathlib import Path

    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    for fichier, texte in (
        ("strings.json", "no longer has a duress code"),
        ("translations/en.json", "no longer has a duress code"),
        ("translations/fr.json", "n'a plus de code sous contrainte"),
    ):
        personne = json.loads((racine / fichier).read_text(encoding="utf-8"))[
            "config_subentries"
        ]["personne"]
        assert texte in personne["abort"]["contrainte_supprimee"], fichier
        assert personne["error"]["contrainte_et_suppression"], fichier
        etapes = personne["step"]
        avec, sans = etapes["reconfigure"], etapes["reconfigure_sans_contrainte"]
        assert sans["title"] == avec["title"], fichier
        assert set(avec["data"]) - set(sans["data"]) == {"supprimer_contrainte"}, fichier
        aides = [page["data_description"]["contrainte"] for page in (avec, sans)]
        assert aides[0] != aides[1], fichier
        assert sans["data_description"]["code"] == avec["data_description"]["code"]


async def test_personne_droit_d_arret_refuse_sans_code(hass, entree):
    """La case cochée sans code est refusée, pas décochée en silence."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "B", "telephone": "0612345678"})
    (b,) = _sous_entrees(entree, "personne")
    saisie = {"nom": "B", "arret_permis": True, "telephone": "0612345678"}
    _, result = await _reconfigurer(hass, entree, b, saisie)
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure_sans_code"
    assert result["errors"] == {"arret_permis": "arret_sans_code"}
    # La case reste comme elle a été saisie.
    assert _suggere(result["data_schema"], "arret_permis") is True
    assert entree.subentries[b.subentry_id].data["arret_permis"] is False
    # Un code refusé puis oublié à la validation suivante ne passe plus inaperçu.
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**saisie, "code": "12"}
    )
    assert result["errors"] == {"code": "code_invalide"}
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], saisie)
    assert result["errors"] == {"arret_permis": "arret_sans_code"}
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**saisie, "code": CODE_B}
    )
    assert result["reason"] == "reconfigure_successful"
    b = entree.subentries[b.subentry_id]
    assert b.data["arret_permis"] is True
    assert verifier(CODE_B, b.data["code"])


async def test_personne_sans_code_modifiable(hass, entree):
    """Un contact sans code se modifie sans avoir à saisir un code."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "B"})
    (b,) = _sous_entrees(entree, "personne")
    _, result = await _reconfigurer(hass, entree, b, {"nom": "B", "rang": 2})
    assert result["reason"] == "reconfigure_successful"
    b = entree.subentries[b.subentry_id]
    assert b.data["rang"] == 2
    assert b.data["code"] is None
    assert b.data["arret_permis"] is False


def test_textes_presence_du_code():
    from pathlib import Path

    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    for fichier, avec, sans in (
        ("strings.json", "A code is stored.", "No code stored."),
        ("translations/en.json", "A code is stored.", "No code stored."),
        ("translations/fr.json", "Un code est enregistré.", "Aucun code enregistré."),
    ):
        personne = json.loads((racine / fichier).read_text(encoding="utf-8"))[
            "config_subentries"
        ]["personne"]
        etapes = personne["step"]
        assert etapes["reconfigure"]["data_description"]["code"].startswith(avec), fichier
        page = etapes["reconfigure_sans_code"]
        assert page["data_description"]["code"].startswith(sans), fichier
        # Mêmes champs, sauf la suppression du code sous contrainte.
        assert set(page["data"]) == set(etapes["reconfigure"]["data"]) - {
            "supprimer_contrainte"
        }, fichier
        assert personne["error"]["arret_sans_code"], fichier


async def test_personne_telephone_invalide(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "telephone": "12ab"}
    )
    assert result["errors"] == {"telephone": "telephone_invalide"}


# --- Capteurs -----------------------------------------------------------------


def _appareil_porte(hass, *, avec_pile=True):
    """Détecteur d'ouverture ZHA, avec ou sans entité de pile."""
    origine = MockConfigEntry(domain="zha")
    origine.add_to_hass(hass)
    appareil = dr.async_get(hass).async_get_or_create(
        config_entry_id=origine.entry_id,
        identifiers={("zha", "00:11:22:33:44:55:66:77")},
        name="Porte d'entrée",
    )
    registre = er.async_get(hass)
    porte = registre.async_get_or_create(
        "binary_sensor",
        "zha",
        "porte-ouverture",
        device_id=appareil.id,
        original_device_class="door",
        suggested_object_id="porte_entree",
    )
    registre.async_get_or_create(
        "sensor",
        "zha",
        "porte-temperature",
        device_id=appareil.id,
        original_device_class="temperature",
        suggested_object_id="porte_entree_temperature",
    )
    pile = None
    if avec_pile:
        pile = registre.async_get_or_create(
            "sensor",
            "zha",
            "porte-pile",
            device_id=appareil.id,
            original_device_class="battery",
            suggested_object_id="porte_entree_pile",
        ).entity_id
    hass.states.async_set(
        porte.entity_id, "off", {"friendly_name": "Porte d'entrée", "device_class": "door"}
    )
    return porte.entity_id, pile


async def test_capteur_defauts_par_type(hass, entree):
    entree.add_to_hass(hass)
    porte, _ = _appareil_porte(hass)
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, "capteur"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entite": porte, "type": "porte"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "options"
    schema = result["data_schema"]
    assert _defaut(schema, "delai_entree") is True
    assert _defaut(schema, "marche_fermeture") is True
    assert _defaut(schema, "delai_sortie") is False
    assert sorted(_defaut(schema, "modes")) == ["armed_away", "armed_night", "armed_vacation"]
    result = await hass.config_entries.subentries.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (capteur,) = _sous_entrees(entree, "capteur")
    assert capteur.title == "Porte d'entrée"
    assert dict(capteur.data) == {
        "entite": porte,
        "type": "porte",
        "modes": ["armed_away", "armed_night", "armed_vacation"],
        "delai_sortie": False,
        "delai_entree": True,
        "delai_entree_propre": None,
        "toujours_actif": False,
        "ouvert_permis": False,
        "marche_fermeture": True,
        "exclusion_auto": [],
        "si_injoignable": False,
        "groupe": None,
        "entite_pile": None,
        "incendie": False,
    }


async def test_capteur_mouvement_et_saisies(hass, entree):
    entree.add_to_hass(hass)
    hass.states.async_set("binary_sensor.salon", "off", {"device_class": "motion"})
    result = await _sous_entree(
        hass,
        entree,
        "capteur",
        {"entite": "binary_sensor.salon", "type": "mouvement"},
        etape2={
            "modes": ["armed_away"],
            "delai_sortie": True,
            "delai_entree": True,
            "delai_entree_propre": 45.0,
            "exclusion_auto": ["armed_night"],
            "si_injoignable": True,
            "groupe": "rez",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (capteur,) = _sous_entrees(entree, "capteur")
    assert capteur.title == "salon"
    assert capteur.data["modes"] == ["armed_away"]
    assert capteur.data["delai_entree_propre"] == 45
    assert isinstance(capteur.data["delai_entree_propre"], int)
    assert capteur.data["exclusion_auto"] == ["armed_night"]
    assert capteur.data["si_injoignable"] is True
    assert capteur.data["groupe"] == "rez"


async def test_capteur_pile_proposee(hass, entree):
    entree.add_to_hass(hass)
    porte, pile = _appareil_porte(hass)
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, "capteur"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entite": porte, "type": "porte"}
    )
    assert _suggere(result["data_schema"], "entite_pile") == pile
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entite_pile": pile}
    )
    (capteur,) = _sous_entrees(entree, "capteur")
    assert capteur.data["entite_pile"] == pile


async def test_capteur_sans_pile(hass, entree):
    entree.add_to_hass(hass)
    porte, _ = _appareil_porte(hass, avec_pile=False)
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, "capteur"), context={"source": "user"}
    )
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {"entite": porte, "type": "porte"}
    )
    assert _suggere(result["data_schema"], "entite_pile") is None


async def test_capteur_incendie_deduit(hass, entree):
    entree.add_to_hass(hass)
    hass.states.async_set(
        "binary_sensor.fumee", "off", {"device_class": "smoke", "friendly_name": "Fumée"}
    )
    hass.states.async_set("binary_sensor.fuite", "off", {"device_class": "moisture"})
    await _sous_entree(
        hass,
        entree,
        "capteur",
        {"entite": "binary_sensor.fumee", "type": "environnement"},
        etape2={},
    )
    await _sous_entree(
        hass,
        entree,
        "capteur",
        {"entite": "binary_sensor.fuite", "type": "environnement"},
        etape2={},
    )
    capteurs = {s.data["entite"]: s for s in _sous_entrees(entree, "capteur")}
    assert capteurs["binary_sensor.fumee"].data["incendie"] is True
    assert capteurs["binary_sensor.fumee"].data["toujours_actif"] is True
    assert capteurs["binary_sensor.fumee"].data["modes"] == []
    assert capteurs["binary_sensor.fuite"].data["incendie"] is False


async def test_capteur_deja_configure(hass, entree):
    entree.add_to_hass(hass)
    hass.states.async_set("binary_sensor.salon", "off", {"device_class": "motion"})
    saisie = {"entite": "binary_sensor.salon", "type": "mouvement"}
    await _sous_entree(hass, entree, "capteur", saisie, etape2={})
    result = await _sous_entree(hass, entree, "capteur", saisie)
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "already_configured"
    assert len(_sous_entrees(entree, "capteur")) == 1


async def test_capteur_reconfigure(hass, entree):
    entree.add_to_hass(hass)
    porte, _ = _appareil_porte(hass)
    await _sous_entree(hass, entree, "capteur", {"entite": porte, "type": "porte"}, etape2={})
    (capteur,) = _sous_entrees(entree, "capteur")
    formulaire, result = await _reconfigurer(
        hass, entree, capteur, {"modes": ["armed_away"], "marche_fermeture": False}
    )
    assert formulaire["step_id"] == "options"
    assert _defaut(formulaire["data_schema"], "marche_fermeture") is True
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    capteur = entree.subentries[capteur.subentry_id]
    assert capteur.data["entite"] == porte
    assert capteur.data["type"] == "porte"
    assert capteur.data["modes"] == ["armed_away"]
    assert capteur.data["marche_fermeture"] is False
    assert capteur.data["delai_entree"] is True


# --- Télécommandes et claviers ----------------------------------------------------


async def test_telecommande_ancienne_centrale_par_defaut_faux(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass,
        entree,
        "telecommande",
        {
            "nom": "Porte-clés",
            "source": "event",
            "entite_event": "event.porte_cles",
            "actions": {"armed_away": "press_1", "disarm": "press_2"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (telecommande,) = _sous_entrees(entree, "telecommande")
    assert telecommande.title == "Porte-clés"
    assert dict(telecommande.data) == {
        "source": "event",
        "entite_event": "event.porte_cles",
        "ieee": None,
        "actions": {
            "armed_away": "press_1",
            "armed_night": "",
            "disarm": "press_2",
            "panic": "",
        },
        "arret_autorise": False,
        "ancienne_centrale": False,
        "code_maitre_zha": "",
        "entite_pile": None,
    }


async def test_telecommande_code_maitre_zha(hass, entree):
    """Refusé s'il est à une personne, jamais réaffiché, gardé si laissé vide."""
    entree.add_to_hass(hass)
    await _sous_entree(hass, entree, "personne", {"nom": "A", "code": CODE_B})
    saisie = {"nom": "SOS", "source": "zha", "ieee": "00158d0001a2b3c4", "actions": {}}
    result = await _sous_entree(
        hass, entree, "telecommande", {**saisie, "code_maitre_zha": CODE_B}
    )
    assert result["errors"] == {"code_maitre_zha": "code_deja_utilise"}
    assert _suggere(result["data_schema"], "code_maitre_zha") is None
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**saisie, "code_maitre_zha": MAITRE}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["code_maitre_zha"] == MAITRE
    formulaire, result = await _reconfigurer(hass, entree, t, saisie)
    assert _suggere(formulaire["data_schema"], "code_maitre_zha") is None
    assert result["reason"] == "reconfigure_successful"
    assert entree.subentries[t.subentry_id].data["code_maitre_zha"] == MAITRE


def _telecommande_avec_pile(hass, *, ieee=None):
    """Télécommande avec un événement et une pile (ou une connexion Zigbee)."""
    origine = MockConfigEntry(domain="zha")
    origine.add_to_hass(hass)
    appareil = dr.async_get(hass).async_get_or_create(
        config_entry_id=origine.entry_id,
        identifiers={("zha", "00:11:22:33:44:55:66:88")},
        connections={(dr.CONNECTION_ZIGBEE, ieee)} if ieee else None,
        name="Télécommande",
    )
    registre = er.async_get(hass)
    registre.async_get_or_create(
        "event", "zha", "tc-event", device_id=appareil.id,
        suggested_object_id="porte_cles",
    )
    return registre.async_get_or_create(
        "sensor", "zha", "tc-pile", device_id=appareil.id,
        original_device_class="battery", suggested_object_id="telecommande_batterie",
    ).entity_id


async def test_telecommande_pile_proposee_a_la_creation(hass, entree):
    entree.add_to_hass(hass)
    pile = _telecommande_avec_pile(hass)
    await _sous_entree(
        hass, entree, "telecommande",
        {"nom": "Porte-clés", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["entite_pile"] == pile


@pytest.mark.parametrize("absente", ["async_get_device", "async_get_devices"])
async def test_telecommande_zha_pile_proposee_par_ieee(hass, entree, monkeypatch, absente):
    """Avec ou sans la fonction que Home Assistant retire en 2027.8."""
    entree.add_to_hass(hass)
    pile = _telecommande_avec_pile(hass, ieee="00:15:8d:00:01:a2:b3:c4")
    monkeypatch.delattr(dr.DeviceRegistry, absente)
    await _sous_entree(
        hass, entree, "telecommande",
        {"nom": "T", "source": "zha", "ieee": "00158D0001A2B3C4", "actions": {}},
    )
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["entite_pile"] == pile


async def test_telecommande_pile_choisie_gardee(hass, entree):
    entree.add_to_hass(hass)
    _telecommande_avec_pile(hass)
    hass.states.async_set("sensor.autre_pile", "50", {"device_class": "battery"})
    await _sous_entree(
        hass, entree, "telecommande",
        {
            "nom": "Porte-clés", "source": "event", "entite_event": "event.porte_cles",
            "actions": {}, "entite_pile": "sensor.autre_pile",
        },
    )
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["entite_pile"] == "sensor.autre_pile"


async def test_telecommande_reconfigure(hass, entree):
    entree.add_to_hass(hass)
    _telecommande_avec_pile(hass)
    hass.states.async_set("sensor.autre_pile", "50", {"device_class": "battery"})
    await _sous_entree(
        hass, entree, "telecommande",
        {
            "nom": "Porte-clés", "source": "event", "entite_event": "event.porte_cles",
            "actions": {"disarm": "press_2"},
        },
    )
    (t,) = _sous_entrees(entree, "telecommande")
    formulaire, result = await _reconfigurer(
        hass, entree, t,
        {
            "nom": "Clés", "source": "event", "entite_event": "event.porte_cles",
            "actions": {"disarm": "press_3"}, "entite_pile": "sensor.autre_pile",
            "arret_autorise": True,
        },
    )
    assert formulaire["step_id"] == "reconfigure"
    schema = formulaire["data_schema"]
    assert _suggere(schema, "nom") == "Porte-clés"
    assert _suggere(schema, "entite_event") == "event.porte_cles"
    assert _suggere(schema, "disarm") == "press_2"
    assert _suggere(schema, "entite_pile") == "sensor.telecommande_batterie"
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    t = entree.subentries[t.subentry_id]
    assert t.title == "Clés"
    assert t.data["entite_pile"] == "sensor.autre_pile"
    assert t.data["actions"]["disarm"] == "press_3"
    assert t.data["arret_autorise"] is True
    assert t.data["ancienne_centrale"] is False


async def test_telecommande_reconfigure_pile_videe(hass, entree):
    entree.add_to_hass(hass)
    _telecommande_avec_pile(hass)
    await _sous_entree(
        hass, entree, "telecommande",
        {"nom": "T", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["entite_pile"] == "sensor.telecommande_batterie"
    _, result = await _reconfigurer(
        hass, entree, t,
        {"nom": "T", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    assert result["reason"] == "reconfigure_successful"
    assert entree.subentries[t.subentry_id].data["entite_pile"] is None


async def test_telecommande_reconfigure_hors_rodage_garde_ancienne_centrale(hass, entree):
    """Reconfigurer hors rodage ne fait pas d'une ancienne centrale une télécommande active."""
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "telecommande",
        {
            "nom": "Meiantech", "source": "event", "entite_event": "event.porte_cles",
            "actions": {}, "ancienne_centrale": True,
        },
    )
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["ancienne_centrale"] is True
    hass.config_entries.async_update_entry(
        entree, options={**entree.options, "rodage": False}
    )
    _, result = await _reconfigurer(
        hass, entree, t,
        {"nom": "Meiantech", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    assert result["reason"] == "reconfigure_successful"
    assert entree.subentries[t.subentry_id].data["ancienne_centrale"] is True


async def test_telecommande_reconfigure_erreur_reaffiche_le_formulaire(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "telecommande",
        {"nom": "T", "source": "zha", "ieee": "00158D0001A2B3C4", "actions": {}},
    )
    (t,) = _sous_entrees(entree, "telecommande")
    _, result = await _reconfigurer(
        hass, entree, t, {"nom": "T", "source": "zha", "ieee": "zz", "actions": {}}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"ieee": "ieee_invalide"}
    assert entree.subentries[t.subentry_id].data["ieee"] == "00:15:8d:00:01:a2:b3:c4"


def _ancienne_sous_entree(hass, entree, type_, donnees):
    """Sous-entrée d'avant la 0.1.1 : sans la clé ``entite_pile``."""
    hass.config_entries.async_add_subentry(
        entree,
        ConfigSubentry(
            data=MappingProxyType(donnees), subentry_type=type_,
            title="Ancienne", unique_id=None,
        ),
    )
    return _sous_entrees(entree, type_)[0]


async def test_telecommande_ancienne_sans_cle_pile_suggeree_a_la_reconfiguration(hass, entree):
    entree.add_to_hass(hass)
    pile = _telecommande_avec_pile(hass)
    t = _ancienne_sous_entree(
        hass, entree, "telecommande",
        {
            "source": "event", "entite_event": "event.porte_cles", "ieee": None,
            "actions": {}, "arret_autorise": False, "ancienne_centrale": False,
        },
    )
    formulaire, _ = await _reconfigurer(
        hass, entree, t,
        {"nom": "T", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    assert _suggere(formulaire["data_schema"], "entite_pile") == pile


async def test_telecommande_pile_none_rien_suggere_a_la_reconfiguration(hass, entree):
    entree.add_to_hass(hass)
    _telecommande_avec_pile(hass)
    t = _ancienne_sous_entree(
        hass, entree, "telecommande",
        {
            "source": "event", "entite_event": "event.porte_cles", "ieee": None,
            "actions": {}, "arret_autorise": False, "ancienne_centrale": False,
            "entite_pile": None,
        },
    )
    formulaire, _ = await _reconfigurer(
        hass, entree, t,
        {"nom": "T", "source": "event", "entite_event": "event.porte_cles", "actions": {}},
    )
    assert _suggere(formulaire["data_schema"], "entite_pile") is None


async def test_clavier_ancien_sans_cle_pile_suggeree_a_la_reconfiguration(hass, entree):
    entree.add_to_hass(hass)
    pile = _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7")
    c = _ancienne_sous_entree(
        hass, entree, "clavier",
        {"ieee": "00:0d:6f:00:0a:90:69:e7", "entite_zha": None, "code_maitre_zha": "4321"},
    )
    formulaire, _ = await _reconfigurer(
        hass, entree, c, {"nom": "C", "ieee": "000D6F000A9069E7"}
    )
    schema = formulaire["data_schema"]
    assert _suggere(schema, "entite_pile") == pile
    assert _suggere(schema, "code_maitre_zha") is None
    assert "4321" not in json.dumps(formulaire, default=str)


async def test_clavier_pile_none_rien_suggere_a_la_reconfiguration(hass, entree):
    entree.add_to_hass(hass)
    _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7")
    c = _ancienne_sous_entree(
        hass, entree, "clavier",
        {
            "ieee": "00:0d:6f:00:0a:90:69:e7", "entite_zha": None,
            "code_maitre_zha": "", "entite_pile": None,
        },
    )
    formulaire, _ = await _reconfigurer(
        hass, entree, c, {"nom": "C", "ieee": "000D6F000A9069E7"}
    )
    assert _suggere(formulaire["data_schema"], "entite_pile") is None


async def test_telecommande_source_incomplete(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass, entree, "telecommande", {"nom": "T", "source": "event", "actions": {}}
    )
    assert result["errors"] == {"entite_event": "entite_event_requise"}
    result = await _sous_entree(
        hass, entree, "telecommande", {"nom": "T", "source": "zha", "actions": {}}
    )
    assert result["errors"] == {"ieee": "ieee_invalide"}
    result = await _sous_entree(
        hass,
        entree,
        "telecommande",
        {"nom": "T", "source": "zha", "ieee": "00158D0001A2B3C4", "actions": {}},
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (telecommande,) = _sous_entrees(entree, "telecommande")
    assert telecommande.data["ieee"] == "00:15:8d:00:01:a2:b3:c4"
    assert telecommande.data["entite_event"] is None


async def test_clavier_cree(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass,
        entree,
        "clavier",
        {
            "nom": "Clavier entrée",
            "ieee": "00:0D:6F:00:0A:90:69:E7",
            "entite_zha": "alarm_control_panel.clavier",
            "code_maitre_zha": "4321",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (clavier,) = _sous_entrees(entree, "clavier")
    assert clavier.title == "Clavier entrée"
    assert dict(clavier.data) == {
        "ieee": "00:0d:6f:00:0a:90:69:e7",
        "entite_zha": "alarm_control_panel.clavier",
        "code_maitre_zha": "4321",
        "entite_pile": None,
    }
    result = await _sous_entree(hass, entree, "clavier", {"nom": "X", "ieee": "zz"})
    assert result["errors"] == {"ieee": "ieee_invalide"}


def _clavier_avec_pile(hass, *, ieee=None, identifiant="aa", avec_alarme=True):
    """Clavier ZHA : panneau d'alarme (option) et pile, sur un même appareil."""
    origine = MockConfigEntry(domain="zha")
    origine.add_to_hass(hass)
    appareil = dr.async_get(hass).async_get_or_create(
        config_entry_id=origine.entry_id,
        identifiers={("zha", f"00:11:22:33:44:55:66:{identifiant}")},
        connections={(dr.CONNECTION_ZIGBEE, ieee)} if ieee else None,
        name="Clavier",
    )
    registre = er.async_get(hass)
    if avec_alarme:
        registre.async_get_or_create(
            "alarm_control_panel", "zha", f"cl-alarme-{identifiant}",
            device_id=appareil.id, suggested_object_id=f"clavier_{identifiant}",
        )
    return registre.async_get_or_create(
        "sensor", "zha", f"cl-pile-{identifiant}", device_id=appareil.id,
        original_device_class="battery", suggested_object_id=f"clavier_pile_{identifiant}",
    ).entity_id


async def test_clavier_pile_proposee(hass, entree):
    entree.add_to_hass(hass)
    pile = _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7", identifiant="aa")
    await _sous_entree(
        hass, entree, "clavier", {"nom": "C", "ieee": "000D6F000A9069E7"}
    )
    (c,) = _sous_entrees(entree, "clavier")
    assert c.data["entite_pile"] == pile


async def test_clavier_pile_proposee_par_entite_zha(hass, entree):
    entree.add_to_hass(hass)
    pile = _clavier_avec_pile(hass, identifiant="bb")
    await _sous_entree(
        hass, entree, "clavier",
        {"nom": "C", "ieee": "000D6F000A9069E7", "entite_zha": "alarm_control_panel.clavier_bb"},
    )
    (c,) = _sous_entrees(entree, "clavier")
    assert c.data["entite_pile"] == pile


async def test_clavier_pile_choisie_gardee(hass, entree):
    entree.add_to_hass(hass)
    _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7")
    hass.states.async_set("sensor.autre_pile", "50", {"device_class": "battery"})
    await _sous_entree(
        hass, entree, "clavier",
        {"nom": "C", "ieee": "000D6F000A9069E7", "entite_pile": "sensor.autre_pile"},
    )
    (c,) = _sous_entrees(entree, "clavier")
    assert c.data["entite_pile"] == "sensor.autre_pile"


async def test_clavier_reconfigure_code_maitre_vide_inchange(hass, entree):
    entree.add_to_hass(hass)
    pile = _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7")
    hass.states.async_set("sensor.autre_pile", "50", {"device_class": "battery"})
    await _sous_entree(
        hass, entree, "clavier",
        {"nom": "C", "ieee": "000D6F000A9069E7", "code_maitre_zha": "4321"},
    )
    (c,) = _sous_entrees(entree, "clavier")
    formulaire, result = await _reconfigurer(
        hass, entree, c,
        {"nom": "Clavier", "ieee": "000D6F000A9069E7", "entite_pile": "sensor.autre_pile"},
    )
    assert formulaire["step_id"] == "reconfigure"
    schema = formulaire["data_schema"]
    assert _suggere(schema, "code_maitre_zha") is None
    assert "4321" not in json.dumps(formulaire, default=str)
    assert _suggere(schema, "nom") == "C"
    assert _suggere(schema, "ieee") == "00:0d:6f:00:0a:90:69:e7"
    assert _suggere(schema, "entite_pile") == pile
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "reconfigure_successful"
    c = entree.subentries[c.subentry_id]
    assert c.title == "Clavier"
    assert c.data["code_maitre_zha"] == "4321"
    assert c.data["entite_pile"] == "sensor.autre_pile"


async def test_clavier_reconfigure_pile_videe(hass, entree):
    entree.add_to_hass(hass)
    _clavier_avec_pile(hass, ieee="00:0d:6f:00:0a:90:69:e7")
    await _sous_entree(hass, entree, "clavier", {"nom": "C", "ieee": "000D6F000A9069E7"})
    (c,) = _sous_entrees(entree, "clavier")
    assert c.data["entite_pile"] is not None
    _, result = await _reconfigurer(
        hass, entree, c, {"nom": "C", "ieee": "000D6F000A9069E7"}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entree.subentries[c.subentry_id].data["entite_pile"] is None


async def test_clavier_reconfigure_nouveau_code_controle(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "personne", {"nom": "A", "code": CODE_A, "contrainte": CONTRAINTE_A}
    )
    await _sous_entree(
        hass, entree, "clavier",
        {"nom": "C", "ieee": "000D6F000A9069E7", "code_maitre_zha": "4321"},
    )
    (c,) = _sous_entrees(entree, "clavier")
    saisie = {"nom": "C", "ieee": "000D6F000A9069E7"}
    _, result = await _reconfigurer(hass, entree, c, {**saisie, "code_maitre_zha": CODE_A})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"code_maitre_zha": "code_deja_utilise"}
    assert _suggere(result["data_schema"], "code_maitre_zha") is None
    assert CODE_A not in json.dumps(result, default=str)
    assert entree.subentries[c.subentry_id].data["code_maitre_zha"] == "4321"
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"], {**saisie, "code_maitre_zha": MAITRE}
    )
    assert result["reason"] == "reconfigure_successful"
    assert entree.subentries[c.subentry_id].data["code_maitre_zha"] == MAITRE


async def test_clavier_reconfigure_erreur_reaffiche_sans_code(hass, entree):
    entree.add_to_hass(hass)
    await _sous_entree(
        hass, entree, "clavier",
        {"nom": "C", "ieee": "000D6F000A9069E7", "code_maitre_zha": "4321"},
    )
    (c,) = _sous_entrees(entree, "clavier")
    _, result = await _reconfigurer(
        hass, entree, c, {"nom": "C", "ieee": "zz", "code_maitre_zha": "9876"}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "reconfigure"
    assert result["errors"] == {"ieee": "ieee_invalide"}
    assert _suggere(result["data_schema"], "code_maitre_zha") is None
    assert "9876" not in json.dumps(result, default=str)
    assert "4321" not in json.dumps(result, default=str)


async def test_formulaires_serialisables(hass, entree):
    """Chaque formulaire se sérialise comme pour l'interface (sections comprises)."""
    import probatio
    from homeassistant.helpers import config_validation as cv

    entree.add_to_hass(hass)
    hass.states.async_set("binary_sensor.salon", "off", {"device_class": "motion"})
    formulaires = []
    for page in ("modes", "sirene", "surveillance", "automatismes", "alertes", "rodage"):
        menu = await hass.config_entries.options.async_init(entree.entry_id)
        formulaires.append(await _page(hass, menu, page))
    for type_ in ("personne", "capteur", "telecommande", "clavier"):
        formulaires.append(
            await hass.config_entries.subentries.async_init(
                (entree.entry_id, type_), context={"source": "user"}
            )
        )
    formulaires.append(
        await hass.config_entries.subentries.async_configure(
            formulaires[7]["flow_id"], {"entite": "binary_sensor.salon", "type": "porte"}
        )
    )
    for formulaire in formulaires:
        assert formulaire["type"] is FlowResultType.FORM
        champs = probatio.to_field_list(
            formulaire["data_schema"], custom_serializer=cv.custom_serializer
        )
        assert champs


async def test_options_sirene_switch_acceptee(hass, entree):
    """Spec § 5.6 : une sirène peut être une entité siren ou, à défaut, switch."""
    entree.add_to_hass(hass)
    result = await _reglages(
        hass, entree, {"sirene": {"sirenes": ["siren.entree", "switch.sirene_garage"]}}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["sirenes"] == ["siren.entree", "switch.sirene_garage"]


async def test_telecommande_ancienne_centrale_presente_en_rodage(hass, entree):
    entree.add_to_hass(hass)
    assert entree.options["rodage"] is True
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, "telecommande"), context={"source": "user"}
    )
    assert "ancienne_centrale" in _marqueurs(result["data_schema"])
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "nom": "Clavier Meiantech",
            "source": "event",
            "entite_event": "event.alarme_clavier",
            "actions": {"armed_away": "arm", "disarm": "disarm"},
            "ancienne_centrale": True,
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (telecommande,) = _sous_entrees(entree, "telecommande")
    assert telecommande.data["ancienne_centrale"] is True


async def test_telecommande_ancienne_centrale_absente_hors_rodage(hass):
    entree = MockConfigEntry(
        domain=DOMAIN,
        data={},
        options={**OPTIONS_PAR_DEFAUT, "rodage": False},
        unique_id=DOMAIN,
        title="Alarme",
    )
    entree.add_to_hass(hass)
    result = await hass.config_entries.subentries.async_init(
        (entree.entry_id, "telecommande"), context={"source": "user"}
    )
    assert "ancienne_centrale" not in _marqueurs(result["data_schema"])
    result = await hass.config_entries.subentries.async_configure(
        result["flow_id"],
        {
            "nom": "Porte-clés",
            "source": "event",
            "entite_event": "event.porte_cles",
            "actions": {"armed_away": "press_1"},
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (telecommande,) = _sous_entrees(entree, "telecommande")
    assert telecommande.data["ancienne_centrale"] is False


def _arbre_cles(noeud, prefixe=""):
    cles = set()
    for cle, valeur in noeud.items():
        cles.add(prefixe + cle)
        if isinstance(valeur, dict):
            cles |= _arbre_cles(valeur, f"{prefixe}{cle}.")
    return cles


def test_traductions_completes():
    """Mêmes clés dans les trois fichiers, textes écrits pour les fins de flux."""
    from pathlib import Path

    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    fichiers = [
        racine / "strings.json",
        racine / "translations" / "en.json",
        racine / "translations" / "fr.json",
    ]
    contenus = [json.loads(f.read_text(encoding="utf-8")) for f in fichiers]
    arbres = [_arbre_cles(contenu) for contenu in contenus]
    assert arbres[0] == arbres[1] == arbres[2]
    for contenu in contenus:
        sous_entrees = contenu["config_subentries"]
        for type_ in ("personne", "capteur"):
            texte = sous_entrees[type_]["abort"]["reconfigure_successful"]
            assert texte and "[%key:" not in texte
        for type_ in ("personne", "telecommande", "clavier"):
            assert sous_entrees[type_]["error"]["nom_requis"]


async def test_nom_requis(hass, entree):
    entree.add_to_hass(hass)
    saisies = {
        "personne": {"nom": "   ", "code": CODE_A},
        "telecommande": {
            "nom": " ",
            "source": "event",
            "entite_event": "event.porte_cles",
            "actions": {},
        },
        "clavier": {"nom": "", "ieee": "000d6f000a9069e7"},
    }
    for type_, saisie in saisies.items():
        result = await _sous_entree(hass, entree, type_, saisie)
        assert result["type"] is FlowResultType.FORM, type_
        assert result["errors"] == {"nom": "nom_requis"}, type_
    assert not entree.subentries


# --- Alertes et téléphone (lot 2) ------------------------------------------------

ALERTES = {
    "sip_app": "c7744bff_ha-sip-ng",
    "sip_domaine": "sip-domain.io",
    "sip_compte": 1,
    "sip_webhook": "ha_sip_abc",
    "sip_enregistrement": "sensor.ha_sip_registration_1",
    "secours": "notify.notification_free",
    "delai_appel": 120,
    "delai_suivant": 180,
    "sonnerie": 30,
    "duree_appel": 60,
    "duree_entrant": 300,
    "informations": "Il fait {{ 20 }} degrés.",
}


async def _options_alertes(hass, entree, alertes):
    entree.add_to_hass(hass)
    return await _reglages(hass, entree, {"alertes": alertes})


async def test_options_alertes_enregistrees(hass, entree):
    result = await _options_alertes(hass, entree, dict(ALERTES))
    assert result["type"] is FlowResultType.CREATE_ENTRY
    for cle, valeur in ALERTES.items():
        assert entree.options[cle] == valeur, cle
    assert isinstance(entree.options["sip_compte"], int)


async def test_options_webhook_invalide(hass, entree):
    result = await _options_alertes(hass, entree, {**ALERTES, "sip_webhook": "ha sip!"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"sip_webhook": "webhook_invalide"}
    assert entree.options["sip_webhook"] == ""


async def test_options_modele_invalide(hass, entree):
    result = await _options_alertes(hass, entree, {**ALERTES, "informations": "{{ 1 +"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"informations": "modele_invalide"}
    assert entree.options["informations"] == ""


async def test_personne_rang_et_canaux(hass, entree):
    entree.add_to_hass(hass)
    result = await _sous_entree(
        hass, entree, "personne", {"nom": "A", "rang": 1, "canaux": ["appel"]}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    (personne,) = _sous_entrees(entree, "personne")
    assert personne.data["rang"] == 1
    assert personne.data["canaux"] == ["appel"]
    formulaire, result = await _reconfigurer(hass, entree, personne, {"nom": "A"})
    schema = formulaire["data_schema"]
    assert _suggere(schema, "rang") == 1
    assert _suggere(schema, "canaux") == ["appel"]
    # Défauts : hors cascade, les deux canaux.
    assert result["type"] is FlowResultType.ABORT
    personne = entree.subentries[personne.subentry_id]
    assert personne.data["rang"] == 0
    assert personne.data["canaux"] == ["notification", "appel"]


async def test_migration_complete_les_options(hass):
    nouvelles = {
        "sip_app", "sip_domaine", "sip_compte", "sip_webhook", "sip_enregistrement",
        "secours", "delai_appel", "delai_suivant", "sonnerie", "duree_appel",
        "duree_entrant", "informations",
    }
    anciennes = {
        cle: valeur
        for cle, valeur in copy.deepcopy(OPTIONS_PAR_DEFAUT).items()
        if cle not in nouvelles
    }
    anciennes["seuil_pile"] = 33
    entree = MockConfigEntry(
        domain=DOMAIN, data={}, options=anciennes, unique_id=DOMAIN,
        version=1, minor_version=1,
    )
    entree.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.minor_version == 3
    assert entree.options["informations_mode"] == "lignes"
    assert entree.options["informations_lignes"] == []
    assert entree.options["delai_appel"] == 120
    assert entree.options["seuil_pile"] == 33
    assert set(OPTIONS_PAR_DEFAUT) <= set(entree.options)


async def test_migration_garde_le_modele_en_expert(hass):
    options = copy.deepcopy(OPTIONS_PAR_DEFAUT)
    options.pop("informations_mode", None)
    options.pop("informations_lignes", None)
    options["informations"] = "Il fait {{ 1 }}."
    entree = MockConfigEntry(
        domain=DOMAIN, data={}, options=options, unique_id=DOMAIN,
        version=1, minor_version=2,
    )
    entree.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.minor_version == 3
    assert entree.options["informations_mode"] == "expert"
    assert entree.options["informations_lignes"] == []
    assert entree.options["informations"] == "Il fait {{ 1 }}."


async def test_options_enregistrer_garde_les_lignes_du_panneau(hass, entree):
    entree.add_to_hass(hass)
    ligne = {"entite": "sensor.soc", "phrase": "Batteries à {valeur} pour cent."}
    result = await _reglages(hass, entree, {"alertes": dict(ALERTES)}, enregistrer=False)
    hass.config_entries.async_update_entry(
        entree,
        options={
            **entree.options,
            "informations_mode": "lignes",
            "informations_lignes": [ligne],
        },
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "enregistrer"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["informations_mode"] == "lignes"
    assert entree.options["informations_lignes"] == [ligne]


async def test_options_enregistrer_garde_le_modele_du_panneau(hass, entree):
    """Relecture finale : « Valider et enregistrer » n'écrit le Jinja que s'il a
    été changé pendant ce flux ; sinon celui que le panneau vient d'enregistrer
    reste."""
    entree.add_to_hass(hass)
    alertes = {**ALERTES, "informations": entree.options["informations"]}
    result = await _reglages(hass, entree, {"alertes": alertes}, enregistrer=False)
    hass.config_entries.async_update_entry(
        entree,
        options={
            **entree.options,
            "informations_mode": "expert",
            "informations": "Il fait {{ 1 }}.",
        },
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "enregistrer"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["informations"] == "Il fait {{ 1 }}."
    assert entree.options["informations_mode"] == "expert"
    assert entree.options["sip_app"] == ALERTES["sip_app"]


async def test_options_enregistrer_ecrit_le_modele_change_dans_le_flux(hass, entree):
    """Changé pendant le flux, le Jinja du flux l'emporte sur celui de l'entrée."""
    entree.add_to_hass(hass)
    result = await _reglages(hass, entree, {"alertes": dict(ALERTES)}, enregistrer=False)
    hass.config_entries.async_update_entry(
        entree, options={**entree.options, "informations": "Panneau {{ 1 }}."}
    )
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"next_step_id": "enregistrer"}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entree.options["informations"] == ALERTES["informations"]


def test_libelle_informations_mode_expert():
    from pathlib import Path

    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    attendus = {
        "strings.json": "Information message (expert mode)",
        "translations/en.json": "Information message (expert mode)",
        "translations/fr.json": "Message d'informations (mode expert)",
    }
    for fichier, libelle in attendus.items():
        etapes = json.loads((racine / fichier).read_text(encoding="utf-8"))["options"]["step"]
        assert etapes["alertes"]["data"]["informations"] == libelle, fichier
    assert (racine / "strings.json").read_text(encoding="utf-8") == (
        racine / "translations/en.json"
    ).read_text(encoding="utf-8")


def test_libelle_duree_maximale_appel_entrant():
    """Relecture finale : ``duree_entrant`` est la durée maximale d'un appel
    entrant (raccrochage de sécurité), pas une fenêtre après une alerte."""
    from pathlib import Path

    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    attendus = {
        "strings.json": ("Maximum incoming call duration", "hung up"),
        "translations/en.json": ("Maximum incoming call duration", "hung up"),
        "translations/fr.json": ("Durée maximale d'un appel entrant", "raccroch"),
    }
    for fichier, (libelle, aide) in attendus.items():
        alertes = json.loads((racine / fichier).read_text(encoding="utf-8"))["options"][
            "step"
        ]["alertes"]
        assert alertes["data"]["duree_entrant"] == libelle, fichier
        texte = alertes["data_description"]["duree_entrant"]
        assert aide in texte and "alert" not in texte.lower(), fichier


async def test_libelles_du_menu_et_des_pages(hass, entree):
    """Chaque entrée du menu et chaque champ de chaque page a son libellé,
    dans les trois fichiers de traduction ; le rodage ne parle plus de 0.1.0."""
    from pathlib import Path

    entree.add_to_hass(hass)
    racine = Path(__file__).parents[1] / "custom_components" / DOMAIN
    menu = await hass.config_entries.options.async_init(entree.entry_id)
    champs = {}
    for page in menu["menu_options"]:
        if page == "enregistrer":
            continue
        ouverte = await hass.config_entries.options.async_init(entree.entry_id)
        formulaire = await _page(hass, ouverte, page)
        champs[page] = set(_marqueurs(formulaire["data_schema"]))
    for fichier in ("strings.json", "translations/en.json", "translations/fr.json"):
        etapes = json.loads((racine / fichier).read_text(encoding="utf-8"))["options"]["step"]
        assert set(etapes["init"]["menu_options"]) == set(menu["menu_options"]), fichier
        assert etapes["init"]["title"], fichier
        for page, cles in champs.items():
            assert etapes[page]["title"], (fichier, page)
            assert set(etapes[page]["data"]) == cles, (fichier, page)
        assert "0.1.0" not in etapes["rodage"]["data_description"]["rodage"], fichier
