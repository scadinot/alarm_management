"""Moteur d'alertes pur : modèle, ouverture, instantané (lot 2, § 5.1 à 5.3)."""
from __future__ import annotations

import json

from custom_components.alarm_management.alertes import (
    Alertes,
    Appeler,
    Categorie,
    Contact,
    Notifier,
    Publier,
    ReglagesAlertes,
    Secours,
)

A = Contact("a", "Anne", 1, True, True)
B = Contact("b", "Bruno", 2, True, True)
V = Contact("v", "Voisin", 0, True, True)


def fabrique(rodage=False, contacts=None):
    return Alertes(
        ReglagesAlertes(rodage=rodage),
        [A, B, V] if contacts is None else contacts,
        lambda t: "03:12",
    )


def test_notification_seule_premier_rang_et_close():
    al = fabrique()
    effets = al.ouvrir(Categorie.MAINTENANCE, "Pile faible : Porte", 0.0, capteur="porte", repetition="porte")
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]
    assert not [e for e in effets if isinstance(e, (Appeler, Secours))]
    assert al.ouvertes() == []
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_opened", "alert_closed"]


def test_defaut_avec_secours():
    effets = fabrique().ouvrir(Categorie.DEFAUT, "Capteur injoignable : Porte", 0.0, repetition="porte")
    assert [e.message for e in effets if isinstance(e, Secours)] == ["Capteur injoignable : Porte"]


def test_anti_repetition_une_heure():
    al = fabrique()
    al.ouvrir(Categorie.DEFAUT, "x", 0.0, repetition="porte")
    assert al.ouvrir(Categorie.DEFAUT, "x", 3599.0, repetition="porte") == []
    assert al.ouvrir(Categorie.DEFAUT, "x", 3600.0, repetition="porte") != []
    assert al.ouvrir(Categorie.DEFAUT, "y", 10.0, repetition="baie") != []


def test_rodage_prefixe():
    effets = fabrique(rodage=True).ouvrir(Categorie.MAINTENANCE, "Pile faible : Porte", 0.0)
    assert all(e.message.startswith("[Rodage] ") for e in effets if isinstance(e, Notifier))


def test_cascade_ouverte_notifie_rang_1_et_secours():
    al = fabrique()
    effets = al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie Salon à 03:12, alarme en Absent", 0.0, capteur="baie")
    notifs = [e for e in effets if isinstance(e, Notifier)]
    assert [(n.contact, n.critique, n.bouton) for n in notifs] == [("a", True, True)]
    assert [e.message for e in effets if isinstance(e, Secours)] == ["Intrusion : Baie Salon à 03:12, alarme en Absent"]
    assert [o["categorie"] for o in al.ouvertes()] == ["intrusion"]


def test_instantane_restaure_et_contact_inconnu_ignore():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    donnees = json.loads(json.dumps(al.instantane()))
    al2 = Alertes.restaurer(donnees, ReglagesAlertes(), [B], lambda t: "03:12")
    assert [o["categorie"] for o in al2.ouvertes()] == ["intrusion"]
    assert [p["contact"] for p in al2.ouvertes()[0]["prevenus"]] == ["a"]  # l'historique reste
    assert Alertes.restaurer({"alertes": "illisible"}, ReglagesAlertes(), [A], str).ouvertes() == []


def test_contrainte_sans_auteur_ni_secours_ni_evenement():
    al = fabrique()
    effets = al.ouvrir(Categorie.CONTRAINTE, "Alerte silencieuse", 0.0, auteur="a")
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["b"]  # l'auteur est retiré
    assert not [e for e in effets if isinstance(e, (Secours, Publier))]
    assert al.ouvertes() == []  # non publique
    assert [o["categorie"] for o in al.ouvertes(publiques=False)] == ["contrainte"]


def test_contrainte_sans_personne_reste_ouverte():
    al = fabrique(contacts=[A])
    effets = al.ouvrir(Categorie.CONTRAINTE, "x", 0.0, auteur="a")
    assert not [e for e in effets if isinstance(e, Notifier)]
    assert len(al.ouvertes(publiques=False)) == 1


def test_ouvertes_triees_par_priorite():
    al = fabrique()
    al.ouvrir(Categorie.FUITE, "f", 0.0)
    al.ouvrir(Categorie.PANIQUE, "p", 1.0)
    al.ouvrir(Categorie.INTRUSION, "i", 2.0)
    assert [o["categorie"] for o in al.ouvertes()] == ["panique", "intrusion", "fuite"]


def test_prevenus_notes_dans_l_alerte():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 5.0)
    (o,) = al.ouvertes()
    assert o["libelle"] == "Intrusion" and o["tour"] == 1 and o["terminee"] is False
    assert o["prevenus"] == [{"contact": "a", "nom": "Anne", "canal": "notification", "a": 5.0, "issue": None}]


def test_rodage_cascade_premier_rang_seul_et_secours_prefixe():
    effets = fabrique(rodage=True).ouvrir(Categorie.INCENDIE, "x", 0.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]
    assert [e.message for e in effets if isinstance(e, Secours)] == ["[Rodage] x"]
