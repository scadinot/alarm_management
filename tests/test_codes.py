"""Tests des codes : hachage, vérification, blocage par source, contrainte."""
from __future__ import annotations

import json

import pytest

from custom_components.alarm_management.codes import (
    Personne,
    Verificateur,
    code_valide,
    hacher,
    verifier,
)


def personne(ident="p1", code="1111", contrainte=None, **kw) -> Personne:
    """Personne de test ; ``code=None`` : contact sans code."""
    return Personne(
        ident=ident,
        nom=kw.pop("nom", ident),
        empreinte=hacher(code) if code is not None else None,
        empreinte_contrainte=hacher(contrainte) if contrainte is not None else None,
        arret_permis=kw.pop("arret_permis", True),
        entite_personne=kw.pop("entite_personne", None),
        notify=kw.pop("notify", None),
        telephone=kw.pop("telephone", None),
    )


def test_hachage_ne_contient_pas_le_code():
    e = hacher("4821")
    # Le code n'est aucun des champs ; sel et empreinte sont de l'hexadécimal
    # (qui peut contenir « 4821 » par hasard : pas de recherche de sous-chaîne).
    champs = e.split("$")
    assert champs[:4] == ["scrypt", "16384", "8", "1"] and len(champs) == 6
    assert "4821" not in champs
    assert all(int(c, 16) >= 0 for c in champs[4:])
    assert verifier("4821", e) and not verifier("4822", e)
    assert hacher("4821") != e  # sel aléatoire


def test_code_zero_initial():
    assert verifier("0123", hacher("0123")) and not verifier("123", hacher("0123"))


def test_empreinte_illisible_refusee():
    assert verifier("1111", "n'importe quoi") is False


def test_code_valide():
    assert not code_valide("123")
    assert code_valide("1234")
    assert not code_valide("12a4")
    assert code_valide("123456789012")
    assert not code_valide("1234567890123")


def test_contrainte_reconnue():
    p = personne(code="1111", contrainte="9999")
    r = Verificateur([p]).verifier("panneau", "9999", 0.0)
    assert r.personne == p and r.contrainte is True
    r = Verificateur([p]).verifier("panneau", "1111", 0.0)
    assert r.personne == p and r.contrainte is False


def test_nombre_de_calculs_independant_du_code(monkeypatch):
    """Copilot 4841974405 : code normal, code sous contrainte et code faux font
    le même nombre de calculs scrypt (les deux empreintes sont toujours essayées)."""
    from custom_components.alarm_management import codes as module_codes

    personnes = [
        personne("p1", code="1111", contrainte="9999"),
        personne("p2", code="2222", contrainte="8888"),
        personne("p3", code="3333"),
        personne("p4", code=None),
    ]
    appels: list[int] = []
    vrai_verifier = module_codes.verifier

    def compter(code, empreinte):
        appels.append(1)
        return vrai_verifier(code, empreinte)

    monkeypatch.setattr(module_codes, "verifier", compter)
    nombres = {}
    for code in ("1111", "9999", "8888", "3333", "4567"):
        appels.clear()
        resultat = Verificateur(personnes).verifier("panneau", code, 0.0)
        nombres[code] = len(appels)
        if code == "9999":
            assert resultat.personne is personnes[0] and resultat.contrainte
        if code == "1111":
            assert resultat.personne is personnes[0] and not resultat.contrainte
    assert set(nombres.values()) == {5}


def test_blocage_par_source_isolee():
    v = Verificateur([personne(code="1111")])
    for i in range(5):
        assert v.verifier("sms:0033600000000", "0000", float(i)).personne is None
    assert v.verifier("sms:0033600000000", "1111", 10.0).bloque is True
    assert v.verifier("panneau", "1111", 10.0).personne is not None
    assert v.verifier("sms:0033600000000", "1111", 611.0).personne is not None


def test_vient_de_bloquer_au_cinquieme_essai_seulement():
    v = Verificateur([personne(code="1111")])
    drapeaux = [v.verifier("service", "0000", float(i)).vient_de_bloquer for i in range(6)]
    assert drapeaux == [False, False, False, False, True, False]
    s = "clavier:00:11"  # jamais bloqué
    assert not any(v.verifier(s, "0000", float(i)).vient_de_bloquer for i in range(6))


def test_blocage_ne_revele_pas_le_code():
    v = Verificateur([personne(code="1111")])
    for i in range(5):
        v.verifier("panneau", "0000", float(i))
    bon = v.verifier("panneau", "1111", 10.0)
    faux = v.verifier("panneau", "0000", 10.0)
    assert bon.personne is None and bon.bloque and faux.bloque


def test_clavier_jamais_bloque_mais_ralenti():
    v = Verificateur([personne(code="1111")])
    s = "clavier:00:11"
    for i in range(5):
        v.verifier(s, "0000", float(i))
    r = v.verifier(s, "1111", 10.0)
    assert r.personne is None and r.attente == pytest.approx(24.0)
    assert r.bloque is False
    assert v.verifier(s, "1111", 34.0).personne is not None


def test_clavier_essai_en_attente_non_compte():
    v = Verificateur([personne(code="1111")])
    s = "clavier:00:11"
    for i in range(5):
        v.verifier(s, "0000", float(i))
    for t in (5.0, 10.0, 20.0):  # en attente : ignorés, ne repoussent pas l'attente
        assert v.verifier(s, "0000", t).attente > 0
    assert v.verifier(s, "1111", 34.0).personne is not None


def test_bon_code_remet_le_compteur_a_zero():
    v = Verificateur([personne(code="1111")])
    for i in range(4):
        v.verifier("panneau", "0000", float(i))
    assert v.verifier("panneau", "1111", 5.0).personne is not None
    for i in range(4):
        v.verifier("panneau", "0000", 6.0 + i)
    assert v.verifier("panneau", "1111", 11.0).personne is not None  # 4 erreurs : pas bloqué


def test_fenetre_glissante_de_dix_minutes():
    v = Verificateur([personne(code="1111")])
    for i in range(4):
        v.verifier("panneau", "0000", float(i))
    v.verifier("panneau", "0000", 700.0)  # les 4 premières sont sorties de la fenêtre
    assert v.verifier("panneau", "1111", 701.0).personne is not None


def test_personne_sans_code_jamais_reconnue():
    v = Verificateur([personne(ident="voisin", code=None), personne(code="1111")])
    assert v.verifier("panneau", "", 0.0).personne is None
    assert v.verifier("panneau", "1111", 1.0).personne.ident == "p1"


def test_verificateur_instantane():
    v = Verificateur([personne(code="1111", contrainte="9999")])
    for i in range(5):
        v.verifier("sms:0033600000000", "7777", float(i))
    d = v.instantane()
    texte = json.dumps(d)
    assert "7777" not in texte and "1111" not in texte and "scrypt" not in texte
    v2 = Verificateur([personne(code="1111")])
    v2.restaurer(json.loads(texte))
    assert v2.verifier("sms:0033600000000", "1111", 10.0).bloque is True
    assert v2.verifier("sms:0033600000000", "1111", 611.0).personne is not None


def test_restaurer_tolere_donnees_incompletes():
    v = Verificateur([personne(code="1111")])
    for donnees in ({}, {"sources": None}, {"sources": {"panneau": {}}}, {"sources": {"x": 3}}):
        v.restaurer(donnees)
        assert v.verifier("panneau", "1111", 0.0).personne is not None
