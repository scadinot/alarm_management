"""Tests du calcul du message d'informations (choix 5 du menu entrant)."""
from __future__ import annotations

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import TemplateError

from custom_components.alarm_management.informations import (
    INFORMATIONS_ABSENTES,
    INFORMATIONS_EN_ERREUR,
    SCHEMA_LIGNES,
    RenduLigne,
    composer,
    lecteur_hass,
    rendre_lignes,
    rendre_modele,
)


def lire_depuis(valeurs):  # {(entite, attribut): valeur}
    return lambda e, a: valeurs.get((e, a))


def une_ligne(brut, **champs):
    """Texte composé pour une ligne « {valeur} » sur sensor.x valant brut."""
    ligne = {"entite": "sensor.x", "phrase": "{valeur}", **champs}
    return composer([ligne], lire_depuis({("sensor.x", None): brut}))


def test_trois_lignes_du_message_actuel():
    lignes = [
        {"entite": "sensor.soc", "decimales": 0, "phrase": "Batteries à {valeur} pour cent.",
         "si_inconnu": "Charge des batteries inconnue."},
        {"entite": "sensor.ond", "phrase": "État des onduleurs : {valeur}.",
         "si_inconnu": "État des onduleurs inconnu.",
         "cas": [{"contient": ["Bypass"], "phrase": "Les onduleurs sont sur le réseau EDF."},
                 {"contient": ["Discharg", "Battery"], "phrase": "La maison est sur batterie."}]},
        {"entite": "climate.sejour", "attribut": "current_temperature",
         "phrase": "Il fait {valeur} degrés dans le séjour.",
         "si_inconnu": "Température du séjour inconnue."},
    ]
    lire = lire_depuis({("sensor.soc", None): "87.46", ("sensor.ond", None): "bypass mode",
                        ("climate.sejour", "current_temperature"): 20.5})
    assert composer(lignes, lire) == ("Batteries à 87 pour cent. Les onduleurs sont sur le "
                                      "réseau EDF. Il fait 20,5 degrés dans le séjour.")


@pytest.mark.parametrize(("brut", "decimales", "attendu"), [
    ("87.46", 0, "87"), ("87.46", 1, "87,5"), (20.5, None, "20,5"), ("12", None, "12"),
    ("on", None, "on"), (True, None, "True"), ([1, 2], None, "[1, 2]"),
])
def test_mise_en_forme(brut, decimales, attendu):
    champs = {} if decimales is None else {"decimales": decimales}
    assert une_ligne(brut, **champs) == attendu


@pytest.mark.parametrize("brut", [None, "unknown", "unavailable", "  "])
def test_inconnu_donne_si_inconnu(brut):
    assert une_ligne(brut, si_inconnu="Inconnu.") == "Inconnu."


def test_non_numerique_avec_decimales_est_inconnu():
    assert une_ligne("on", decimales=0, si_inconnu="Inconnu.") == "Inconnu."


def test_inconnu_sans_si_inconnu_omet_la_ligne():
    lignes = [{"entite": "sensor.a", "phrase": "A {valeur}."},
              {"entite": "sensor.b", "phrase": "B {valeur}."}]
    assert composer(lignes, lire_depuis({("sensor.b", None): "1"})) == "B 1."


def test_toutes_omises():
    lignes = [{"entite": "sensor.a", "phrase": "A {valeur}."}]
    assert composer(lignes, lire_depuis({})) == INFORMATIONS_EN_ERREUR == "Informations indisponibles."


def test_aucune_ligne():
    assert composer([], lire_depuis({})) == INFORMATIONS_ABSENTES == "Aucune information configurée."


def test_cas_sans_majuscules_et_premier_gagne():
    cas = [{"contient": ["discharg"], "phrase": "Sur batterie."}]
    assert une_ligne("DISCHARGING", cas=cas) == "Sur batterie."
    deux = [{"contient": ["bat"], "phrase": "Premier."},
            {"contient": ["battery"], "phrase": "Second."}]
    assert une_ligne("battery", cas=deux) == "Premier."


def test_phrase_jamais_rendue():
    assert une_ligne(5, phrase="{{ 1 + 1 }} {valeur}") == "{{ 1 + 1 }} 5"


def test_ligne_en_defaut_n_empeche_pas_les_autres():
    lignes = [{"entite": "pas une entité", "phrase": "Ignorée."},
              {"entite": "sensor.x", "phrase": "Valide {valeur}."}]
    lire = lire_depuis({("sensor.x", None): "1"})
    assert composer(lignes, lire) == "Valide 1."
    assert rendre_lignes(lignes, lire)[0] == RenduLigne(None, None, "entite_invalide")


def test_phrase_vide_signalee():
    rendu = rendre_lignes([{"entite": "sensor.x", "phrase": ""}],
                          lire_depuis({("sensor.x", None): "1"}))
    assert rendu == [RenduLigne(None, None, "phrase_vide")]


def test_rendre_lignes_valeur_et_phrase():
    lignes = [{"entite": "sensor.x", "decimales": 1, "phrase": "V={valeur}"},
              {"entite": "sensor.y", "phrase": "Y", "si_inconnu": "?"}]
    rendu = rendre_lignes(lignes, lire_depuis({("sensor.x", None): "2.34"}))
    assert rendu == [RenduLigne("2,3", "V=2,3"), RenduLigne(None, "?")]


def _ligne(**surcharge):
    return {"entite": "sensor.x", "phrase": "Ok", **surcharge}


def test_schema_strict():
    SCHEMA_LIGNES([])
    assert len(SCHEMA_LIGNES([_ligne()] * 12)) == 12
    SCHEMA_LIGNES([_ligne(entite="sensor.absente_de_ha")])
    SCHEMA_LIGNES([_ligne(decimales=3, attribut="a", si_inconnu="?",
                          cas=[{"contient": ["a"] * 6, "phrase": "p"}] * 6)])
    invalides = [
        [_ligne()] * 13,
        [_ligne(phrase="")],
        [_ligne(decimales=4)],
        [_ligne(phrase="x" * 301)],
        [_ligne(si_inconnu="x" * 301)],
        [_ligne(cas=[{"contient": ["a"], "phrase": "p"}] * 7)],
        [_ligne(cas=[{"contient": ["a"] * 7, "phrase": "p"}])],
        [_ligne(cas=[{"contient": ["x" * 301], "phrase": "p"}])],
        [_ligne(inconnue=1)],
        [_ligne(entite="pas une entité")],
        [{"phrase": "Ok"}],
    ]
    for liste in invalides:
        with pytest.raises(vol.Invalid):
            SCHEMA_LIGNES(liste)


async def test_lecteur_hass_et_rendre_modele(hass: HomeAssistant):
    hass.states.async_set("sensor.x", "42", {"unite": "kg"})
    lire = lecteur_hass(hass)
    assert lire("sensor.x", None) == "42"
    assert lire("sensor.x", "unite") == "kg"
    assert lire("sensor.absente", None) is None
    assert lire("sensor.x", "absent") is None

    assert rendre_modele(hass, "Il fait {{ 19 + 1 }} degrés.") == "Il fait 20 degrés."
    with pytest.raises(TemplateError):
        rendre_modele(hass, "{{ 1 / 0 }}")
    assert rendre_modele(hass, "  ") == INFORMATIONS_ABSENTES
