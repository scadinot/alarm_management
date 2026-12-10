"""Tests du calcul du message d'informations (choix 5 du menu entrant)."""
from __future__ import annotations

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import TemplateError

from custom_components.alarm_management.informations import (
    AU_MOINS_UNE_LIGNE,
    INFORMATIONS_ABSENTES,
    INFORMATIONS_EN_ERREUR,
    SCHEMA_LIGNES,
    RenduLigne,
    composer,
    expliquer_refus,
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
    # Relecture finale : jamais de « -0 » lu au téléphone.
    ("-0.3", 0, "0"), (-0.04, 1, "0,0"), ("-0.6", 0, "-1"),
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
        # Relecture finale : booléen, phrases d'espaces, fin de ligne après l'entité.
        [_ligne(decimales=True)],
        [_ligne(phrase="   ")],
        [_ligne(cas=[{"contient": ["a"], "phrase": " \t "}])],
        [_ligne(entite="sensor.x\n")],
    ]
    for liste in invalides:
        with pytest.raises(vol.Invalid):
            SCHEMA_LIGNES(liste)


def test_schema_garde_la_phrase_telle_quelle():
    """La phrase est validée sur ``.strip()`` mais enregistrée sans changement."""
    assert SCHEMA_LIGNES([_ligne(phrase=" Ok ")])[0]["phrase"] == " Ok "


def test_decimales_booleen_traite_comme_absent():
    assert une_ligne("2.5", decimales=True) == "2,5"


def test_entite_suivie_d_un_saut_de_ligne_invalide():
    rendu = rendre_lignes([_ligne(entite="sensor.x\n")], lire_depuis({}))
    assert rendu == [RenduLigne(None, None, "entite_invalide")]


def test_rendu_tolerant_d_une_ligne_aberrante():
    """Une ligne aux types inattendus est signalée ; les autres sont lues."""
    lignes = [
        {"entite": "sensor.x", "phrase": "A {valeur}.", "cas": ["pas un cas"]},
        {"entite": "sensor.x", "phrase": "B {valeur}.", "decimales": "x"},
        {"entite": "sensor.x", "phrase": "C {valeur}.", "decimales": -1},
        "pas une ligne",
        {"entite": "sensor.x", "phrase": "D {valeur}."},
    ]
    lire = lire_depuis({("sensor.x", None): "1.5"})
    rendu = rendre_lignes(lignes, lire)
    invalide = RenduLigne(None, None, "ligne_invalide")
    assert rendu == [
        invalide,
        RenduLigne("1,5", "B 1,5."),
        invalide,
        invalide,
        RenduLigne("1,5", "D 1,5."),
    ]
    assert composer(lignes, lire) == "B 1,5. D 1,5."


@pytest.mark.parametrize(("lignes", "attendu"), [
    ([_ligne(phrase="")], "Ligne 1 : phrase invalide"),
    ([_ligne(), _ligne(si_inconnu=3)], "Ligne 2 : « si inconnu » invalide"),
    ([{"phrase": "Ok"}], "Ligne 1 : entité invalide"),
    ([_ligne(attribut=1)], "Ligne 1 : attribut invalide"),
    ([_ligne(decimales=7)], "Ligne 1 : décimales invalides"),
    # Refus des validateurs propres au schéma (chemin bien préfixé).
    ([_ligne(entite="")], "Ligne 1 : entité invalide"),
    ([_ligne(entite="pas une entité")], "Ligne 1 : entité invalide"),
    ([_ligne(entite="sensor.x\n")], "Ligne 1 : entité invalide"),
    ([_ligne(phrase="   ")], "Ligne 1 : phrase invalide"),
    ([_ligne(cas=[{"contient": ["a"], "phrase": " \t "}])], "Ligne 1, cas 1 : phrase invalide"),
    ([_ligne(decimales=True)], "Ligne 1 : décimales invalides"),
    ([_ligne(cas=[{"contient": ["a"], "phrase": "p"}] * 7)], "Ligne 1 : cas invalide"),
    ([_ligne(), _ligne(), _ligne(cas=[{"contient": ["a"], "phrase": "p"},
                                      {"contient": ["a"], "phrase": ""}])],
     "Ligne 3, cas 2 : phrase invalide"),
    ([_ligne(cas=[{"contient": ["a", "x" * 301], "phrase": "p"}])],
     "Ligne 1, cas 1 : contient invalide"),
    ([_ligne(cas=["x"])], "Ligne 1, cas 1 invalide"),
    (["x"], "Ligne 1 invalide"),
    ([_ligne(inconnue=1)], "Ligne 1 : champ « inconnue » invalide"),
    ([_ligne()] * 13, "12 lignes au plus."),
])
def test_expliquer_refus(lignes, attendu):
    with pytest.raises(vol.Invalid) as refus:
        SCHEMA_LIGNES(lignes)
    assert expliquer_refus(refus.value) == attendu


def test_message_sans_ligne():
    assert AU_MOINS_UNE_LIGNE == "Au moins une ligne est nécessaire en mode Lignes."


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
