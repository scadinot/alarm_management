"""Moteur d'alertes pur : modèle, ouverture, cascade, acquittement (lot 2, § 5.1 à 5.5)."""
from __future__ import annotations

import json

from custom_components.alarm_management.alertes import (
    Alertes,
    AnnulerAppels,
    Appeler,
    Avertir,
    Categorie,
    Contact,
    Inscrire,
    Moyen,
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
    assert [e.message for e in effets if isinstance(e, Notifier)] == ["[Rodage] Pile faible : Porte"]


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


# ------------------------------------------------------------------ cascade


def test_cascade_temps():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    assert al.prochaine_echeance() == 120.0
    assert [(type(e).__name__, e.contact) for e in al.tic(120.0) if isinstance(e, Appeler)] == [("Appeler", "a")]
    effets = al.tic(180.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["b"]
    al.tic(300.0); al.tic(360.0)  # appel b, puis tour 2 rang 1
    assert al.ouvertes()[0]["tour"] == 2


def test_cascade_terminee_reste_ouverte_puis_relancee():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    for t in range(0, 2000, 30):
        al.tic(float(t))
    assert al.ouvertes()[0]["terminee"] is True and al.prochaine_echeance() is None
    effets = al.ouvrir(Categorie.INTRUSION, "y", 2000.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]


def test_fusion_pendant_cascade():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    effets = al.ouvrir(Categorie.INTRUSION, "y", 10.0)
    assert not [e for e in effets if isinstance(e, (Notifier, Appeler))]
    assert len(al.ouvertes()) == 1


def test_contact_sans_notification_appele_tout_de_suite():
    al = fabrique(contacts=[Contact("a", "Anne", 1, False, True)])
    effets = al.ouvrir(Categorie.PANIQUE, "x", 0.0)
    assert [e.contact for e in effets if isinstance(e, Appeler)] == ["a"]


def test_acquittement_touche_fin_d_alerte_idempotent():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    effets = al.acquitter(cle, 130.0, par="Anne", contact="a", moyen=Moyen.TOUCHE)
    assert AnnulerAppels(cle) in effets
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]
    assert [e.contact for e in effets if isinstance(e, Notifier) and not e.critique] == ["a"]
    assert al.acquitter(cle, 131.0, par="Anne", contact="a", moyen=Moyen.BOUTON) == []
    assert al.ouvertes() == [] and al.prochaine_echeance() is None


def test_arret_acquitte_sauf_contrainte():
    al = fabrique()
    al.contrainte(0.0, contact="b", par="Bruno", texte="Alerte silencieuse")
    al.ouvrir(Categorie.FUITE, "x", 5.0)
    al.arret(10.0, par="Télécommande SC")
    assert [o["categorie"] for o in al.ouvertes(publiques=False)] == ["contrainte"]


def test_contrainte_fusionne_et_reste_invisible():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
    effets = al.contrainte(30.0, contact="a", par="Anne", texte="Alerte silencieuse : code sous contrainte saisi par Anne à 03:12")
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]  # l'intrusion, vue de l'extérieur
    assert not [e for e in effets if isinstance(e, Secours)]
    assert all(e.contact != "a" for e in effets if isinstance(e, Appeler))
    assert all(e.contact != "a" for e in effets if isinstance(e, Notifier) and e.critique)
    # Fin d'alerte de l'intrusion à son auteur seulement (ruling 12), pas à b.
    assert [e.contact for e in effets if isinstance(e, Notifier) and not e.critique] == ["a"]
    assert [e.contact for e in effets if isinstance(e, Notifier) and e.critique] == ["b"]
    assert "Intrusion : Baie" in next(e.message for e in effets if isinstance(e, Notifier) and e.critique)
    assert al.ouvertes() == [] and [o["categorie"] for o in al.ouvertes(publiques=False)] == ["contrainte"]
    assert all(e.masque for e in effets if isinstance(e, Inscrire) and e.cle == al.ouvertes(publiques=False)[0]["cle"])


def test_contrainte_par_le_code_d_acquittement_parait_un_acquittement_par_code():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
    effets = al.contrainte(30.0, contact="a", par="Anne", texte="t", moyen=Moyen.CODE)
    (acquittee,) = [e for e in effets if isinstance(e, Publier) and e.nom == "alert_acknowledged"]
    assert acquittee.donnees["moyen"] == "code"
    assert any(isinstance(e, Inscrire) and "(code)" in e.message for e in effets)


def test_contrainte_pas_acquittee_par_son_auteur():
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    assert al.acquitter(cle, 1.0, par="Anne", contact="a", moyen=Moyen.CODE) == []
    assert [e.nom for e in al.acquitter(cle, 2.0, par="Bruno", contact="b", moyen=Moyen.TOUCHE) if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]


def test_rodage_cascade_premier_rang_seulement():
    al = fabrique(rodage=True)
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    contactes = {e.contact for t in range(0, 2000, 30) for e in al.tic(float(t)) if isinstance(e, (Notifier, Appeler))}
    assert contactes <= {"a"}


def test_essai_ferme_sans_acquittement():
    al = fabrique()
    effets = al.essai(0.0)
    assert [type(e).__name__ for e in effets if isinstance(e, (Notifier, Appeler))] == ["Notifier", "Appeler"]
    al.tic(180.0)
    assert al.ouvertes() == []


def test_restauration_personne_retiree_continue():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    al2 = Alertes.restaurer(json.loads(json.dumps(al.instantane())), ReglagesAlertes(), [B], lambda t: "03:12")
    contactes = {e.contact for t in range(0, 2000, 30) for e in al2.tic(float(t)) if isinstance(e, (Notifier, Appeler))}
    assert contactes == {"b"}


# ------------------------------------------------- compléments (tâche 2)


def test_echeance_passee_pendant_un_arret_un_seul_pas():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    effets = al.tic(10_000.0)  # HA arrêté longtemps : appel de a, puis rang 2
    assert [(type(e).__name__, e.contact) for e in effets if isinstance(e, (Notifier, Appeler))] == [
        ("Appeler", "a"),
        ("Notifier", "b"),
    ]
    assert al.prochaine_echeance() > 10_000.0
    assert al.ouvertes()[0]["tour"] == 1


def test_appel_voix_et_priorite():
    al = fabrique()
    al.ouvrir(Categorie.PANIQUE, "Panique (Anne) à 03:12", 0.0)
    (appel,) = [e for e in al.tic(120.0) if isinstance(e, Appeler)]
    assert appel.message == "Panique (Anne) à 03:12. Appuyez sur 1 pour acquitter."
    assert appel.priorite == 1


def test_cascade_terminee_inscrite():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    messages = [e.message for t in range(0, 2000, 30) for e in al.tic(float(t)) if isinstance(e, Inscrire)]
    assert messages == ["Cascade terminée sans acquittement"]


def test_relance_complete_sur_la_meme_alerte():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    for t in range(0, 2000, 30):
        al.tic(float(t))
    effets = al.ouvrir(Categorie.INTRUSION, "y", 2000.0)
    assert Inscrire(cle, "y", False) in effets
    assert [e.message for e in effets if isinstance(e, Secours)] == ["y"]
    assert not [e for e in effets if isinstance(e, Publier)]
    (o,) = al.ouvertes()
    assert (o["cle"], o["tour"], o["rang"], o["terminee"], o["message"]) == (cle, 1, 1, False, "y")
    assert al.prochaine_echeance() == 2120.0


def test_fusion_inscrite_sans_relancer():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    assert al.ouvrir(Categorie.INTRUSION, "y", 10.0) == [Inscrire(cle, "y", False)]
    assert al.prochaine_echeance() == 120.0
    assert al.ouvertes()[0]["message"] == "x"


def test_autre_categorie_sa_propre_cascade():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    effets = al.ouvrir(Categorie.INCENDIE, "f", 10.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]
    assert len(al.ouvertes()) == 2


def test_acquittement_textes_et_secours():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    al.tic(180.0)  # b notifié
    al.tic(360.0)  # tour 2 : a notifié de nouveau
    cle = al.ouvertes()[0]["cle"]
    effets = al.acquitter(cle, 400.0, par="Bruno", contact="b", moyen=Moyen.BOUTON)
    assert Inscrire(cle, "Intrusion acquittée par Bruno (bouton) à 03:12", False) in effets
    assert [e.donnees for e in effets if isinstance(e, Publier)] == [
        {"cle": cle, "categorie": "intrusion", "par": "Bruno", "moyen": "bouton"},
        {"cle": cle, "categorie": "intrusion"},
    ]
    fins = [e for e in effets if isinstance(e, Notifier)]
    assert [(n.contact, n.critique, n.bouton) for n in fins] == [("a", False, False), ("b", False, False)]
    assert {n.message for n in fins} == {"Alerte Intrusion acquittée par Bruno à 03:12"}
    assert [e.message for e in effets if isinstance(e, Secours)] == ["Alerte Intrusion acquittée par Bruno à 03:12"]


def test_acquittement_alerte_inconnue():
    assert fabrique().acquitter("inconnue", 0.0, par="Anne", contact="a", moyen=Moyen.CODE) == []


def test_contrainte_pas_fermee_par_arret_ni_par_moyen_arret():
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    assert al.arret(1.0, par="Bruno") == []
    assert al.acquitter(cle, 2.0, par="Bruno", contact="b", moyen=Moyen.ARRET) == []
    assert len(al.ouvertes(publiques=False)) == 1


def test_contrainte_close_demasquee_et_fin_d_alerte_sans_secours():
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    effets = al.acquitter(cle, 2.0, par="Bruno", contact="b", moyen=Moyen.TOUCHE)
    assert all(not e.masque for e in effets if isinstance(e, Inscrire))
    assert not [e for e in effets if isinstance(e, Secours)]
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["b"]


def test_contrainte_message_cite_les_alertes_fondues():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
    al.ouvrir(Categorie.INCENDIE, "Incendie : Cuisine", 1.0)
    effets = al.contrainte(30.0, contact="a", par="Anne", texte="Alerte silencieuse")
    (notif,) = [e for e in effets if isinstance(e, Notifier) and e.critique]
    assert notif.message == "Alerte silencieuse, après Intrusion : Baie, après Incendie : Cuisine"
    # Fins d'alerte (ruling 12) : à l'auteur seulement, une par alerte fondue.
    assert [e.contact for e in effets if isinstance(e, Notifier) and not e.critique] == ["a", "a"]
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"] * 2
    acquittees = [e.donnees for e in effets if isinstance(e, Publier) and e.nom == "alert_acknowledged"]
    assert {(d["par"], d["moyen"]) for d in acquittees} == {("Anne", "arret")}
    assert {e.cle for e in effets if isinstance(e, AnnulerAppels)} == {d["cle"] for d in acquittees}


def test_contrainte_sans_alerte_ouverte_texte_inchange():
    al = fabrique()
    effets = al.contrainte(0.0, contact="a", par="Anne", texte="Alerte silencieuse")
    assert [e.message for e in effets if isinstance(e, Notifier)] == ["Alerte silencieuse"]
    assert not [e for e in effets if isinstance(e, Publier)]


def test_essai_voix_contact_choisi_et_refus():
    al = fabrique()
    effets = al.essai(0.0, contact="b")
    assert [e.contact for e in effets if isinstance(e, (Notifier, Appeler))] == ["b", "b"]
    (appel,) = [e for e in effets if isinstance(e, Appeler)]
    assert appel.message == "Essai de la chaîne d'alerte. Appuyez sur 1 pour acquitter."
    assert appel.priorite == 5
    assert al.essai(1.0) == []  # un essai à la fois
    assert fabrique().essai(0.0, contact="inconnu") == []
    assert fabrique(contacts=[V]).essai(0.0) == []  # personne au rang 1 ou plus


def test_essai_sans_acquittement_inscrit_et_publie():
    al = fabrique()
    al.essai(0.0)
    cle = al.ouvertes()[0]["cle"]
    assert al.prochaine_echeance() == 180.0
    effets = al.tic(180.0)
    assert AnnulerAppels(cle) in effets
    assert Inscrire(cle, "Essai sans acquittement", False) in effets
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_closed"]
    assert not [e for e in effets if isinstance(e, (Notifier, Appeler))]
    assert al.prochaine_echeance() is None


def test_essai_acquitte():
    al = fabrique()
    al.essai(0.0)
    cle = al.ouvertes()[0]["cle"]
    effets = al.acquitter(cle, 20.0, par="Anne", contact="a", moyen=Moyen.TOUCHE)
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]
    assert al.ouvertes() == []


def test_issue_appel_notee():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    al.tic(120.0)
    effets = al.issue_appel(cle, "a", "sans_reponse", 150.0)
    assert [e.cle for e in effets if isinstance(e, Inscrire)] == [cle]
    prevenus = al.ouvertes()[0]["prevenus"]
    assert [(p["canal"], p["issue"]) for p in prevenus] == [("notification", None), ("appel", "sans_reponse")]
    assert al.ouvertes()  # l'issue ne ferme pas l'alerte
    assert al.issue_appel("inconnue", "a", "acquitte", 151.0) == []


def test_issue_acquitte_apres_fermeture_ignoree():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    al.tic(120.0)
    al.acquitter(cle, 130.0, par="Anne", contact="a", moyen=Moyen.TOUCHE)
    assert al.issue_appel(cle, "a", "acquitte", 131.0) == []


def test_acquittables_sans_rien_changer():
    """Ce qu'un code de la personne acquitterait : jamais une contrainte dont
    elle est l'auteur, aucune contrainte en public ; rien n'est fermé."""
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    (cle,) = [o["cle"] for o in al.ouvertes(publiques=False)]
    assert al.acquittables("a") == []
    assert al.acquittables("b") == [cle]
    assert al.acquittables("b", publiques=True) == []
    al.ouvrir(Categorie.INTRUSION, "x", 10.0)
    (intrusion,) = [o["cle"] for o in al.ouvertes()]
    assert al.acquittables("a") == [intrusion]
    assert sorted(al.acquittables("b")) == sorted([cle, intrusion])
    assert len(al.ouvertes(publiques=False)) == 2


def test_issue_contrainte_masquee():
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    al.tic(120.0)
    effets = al.issue_appel(cle, "b", "sans_touche", 150.0)
    assert effets and all(e.masque for e in effets if isinstance(e, Inscrire))


def test_restauration_echeances_illisibles():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    donnees = json.loads(json.dumps(al.instantane()))
    donnees["alertes"][0]["appel_a"] = "demain"
    donnees["alertes"][0]["suivant_a"] = True
    al2 = Alertes.restaurer(donnees, ReglagesAlertes(), [A, B], lambda t: "03:12")
    assert al2.tic(500.0) == [] and al2.prochaine_echeance() is None
    # sans échéance, la cascade est arrêtée : un nouvel événement la relance
    effets = al2.ouvrir(Categorie.INTRUSION, "y", 600.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]


def test_restauration_garde_l_etat_de_cascade():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    al.tic(180.0)
    al2 = Alertes.restaurer(json.loads(json.dumps(al.instantane())), ReglagesAlertes(), [A, B], lambda t: "03:12")
    assert al2.prochaine_echeance() == al.prochaine_echeance() == 300.0
    assert [e.contact for e in al2.tic(300.0) if isinstance(e, Appeler)] == ["b"]


def test_delai_appel_plus_long_que_suivant_appel_garde():
    al = Alertes(ReglagesAlertes(delai_appel=200, delai_suivant=180), [A, B], lambda t: "03:12")
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    effets = al.tic(180.0)
    assert [(type(e).__name__, e.contact) for e in effets if isinstance(e, (Notifier, Appeler))] == [
        ("Appeler", "a"),
        ("Notifier", "b"),
    ]


# ------------------------------------- contrainte à plusieurs auteurs (ruling)

C = Contact("c", "Chloé", 3, True, True)


def test_seconde_contrainte_retire_son_auteur():
    al = fabrique(contacts=[A, B, C])
    al.contrainte(0.0, contact="a", par="Anne", texte="t")  # b notifié (rang 2)
    cle = al.ouvertes(publiques=False)[0]["cle"]
    effets = al.contrainte(30.0, contact="b", par="Bruno", texte="t2")
    assert AnnulerAppels(cle, "b") in effets
    assert not [e for e in effets if isinstance(e, (Notifier, Appeler, Publier, Secours))]
    assert all(e.masque for e in effets if isinstance(e, Inscrire))
    contactes = {
        e.contact
        for t in range(30, 2000, 30)
        for e in al.tic(float(t))
        if isinstance(e, (Notifier, Appeler))
    }
    assert contactes == {"c"}
    assert al.acquitter(cle, 2000.0, par="Bruno", contact="b", moyen=Moyen.BOUTON) == []
    assert al.acquitter(cle, 2001.0, par="Anne", contact="a", moyen=Moyen.CODE) == []
    effets = al.acquitter(cle, 2002.0, par="Chloé", contact="c", moyen=Moyen.TOUCHE)
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["c"]  # aucun auteur


def test_seconde_contrainte_relance_sans_les_auteurs():
    al = fabrique(contacts=[A, B, C])
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    for t in range(0, 2000, 30):
        al.tic(float(t))
    effets = al.contrainte(2000.0, contact="b", par="Bruno", texte="t2")
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["c"]


def test_restauration_auteurs_et_ancienne_forme():
    al = fabrique(contacts=[A, B, C])
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    al.contrainte(1.0, contact="b", par="Bruno", texte="t2")
    donnees = json.loads(json.dumps(al.instantane()))
    cle = donnees["alertes"][0]["cle"]
    al2 = Alertes.restaurer(donnees, ReglagesAlertes(), [A, B, C], lambda t: "03:12")
    assert al2.acquitter(cle, 2.0, par="Bruno", contact="b", moyen=Moyen.CODE) == []
    assert al2.acquitter(cle, 2.0, par="Anne", contact="a", moyen=Moyen.CODE) == []
    ancienne = json.loads(json.dumps(donnees))
    del ancienne["alertes"][0]["auteurs"]
    ancienne["alertes"][0]["auteur"] = "a"
    al3 = Alertes.restaurer(ancienne, ReglagesAlertes(), [A, B, C], lambda t: "03:12")
    assert al3.acquitter(cle, 2.0, par="Anne", contact="a", moyen=Moyen.CODE) == []
    assert al3.acquitter(cle, 3.0, par="Bruno", contact="b", moyen=Moyen.CODE) != []
    illisible = json.loads(json.dumps(donnees))
    illisible["alertes"][0]["auteurs"] = "a"
    al4 = Alertes.restaurer(illisible, ReglagesAlertes(), [A, B, C], lambda t: "03:12")
    assert len(al4.ouvertes(publiques=False)) == 1


# ------------------------------------------- relecture finale (vague de correctifs)


def test_contrainte_fin_d_alerte_aux_auteurs_seulement():
    """Ruling 12 : à l'arrêt sous contrainte, la fin d'alerte de chaque alerte
    fondue va à ses auteurs déjà notifiés (même clé, donc même tag), jamais
    aux autres ni au secours."""
    al = fabrique(contacts=[A, B, C])
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)  # a notifié
    al.tic(180.0)  # b notifié (rang 2)
    cle = al.ouvertes()[0]["cle"]
    for moyen in (Moyen.ARRET, Moyen.CODE):
        al2 = Alertes.restaurer(
            json.loads(json.dumps(al.instantane())), ReglagesAlertes(), [A, B, C], lambda t: "03:12"
        )
        effets = al2.contrainte(200.0, contact="a", par="Anne", texte="t", moyen=moyen)
        fins = [e for e in effets if isinstance(e, Notifier) and not e.critique]
        assert fins == [
            Notifier(cle, "a", "Intrusion", "Alerte Intrusion acquittée par Anne à 03:12", False, False)
        ]
        assert not [e for e in effets if isinstance(e, Secours)]


def test_contrainte_fin_d_alerte_aux_auteurs_precedents():
    """Une alerte publique ouverte pendant une contrainte prévient son auteur
    (ruling 5) ; fondue à la contrainte suivante, sa fin lui revient aussi."""
    al = fabrique(contacts=[A, B, C])
    al.contrainte(0.0, contact="b", par="Bruno", texte="t")
    al.ouvrir(Categorie.FUITE, "Fuite d'eau : Cave", 10.0)  # a notifié
    al.tic(190.0)  # b notifié (rang 2)
    cle = al.ouvertes()[0]["cle"]
    effets = al.contrainte(200.0, contact="a", par="Anne", texte="t2")
    fins = [(e.cle, e.contact) for e in effets if isinstance(e, Notifier) and not e.critique]
    assert sorted(fins) == [(cle, "a"), (cle, "b")]


def test_contrainte_auteur_non_notifie_pas_de_fin():
    al = fabrique(contacts=[A, B, C])
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)  # a seul notifié
    effets = al.contrainte(10.0, contact="b", par="Bruno", texte="t")
    assert not [e for e in effets if isinstance(e, Notifier) and not e.critique]


def test_cascade_sans_destinataire_inscrite_et_signalee():
    """Ruling 14 : personne au rang ≥ 1 joignable : inscrit et signalé."""
    for contacts in ([], [V], [Contact("x", "Xavier", 1, False, False)]):
        al = fabrique(contacts=contacts)
        effets = al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
        cle = al.ouvertes()[0]["cle"]
        assert Inscrire(cle, "Aucune personne dans la cascade", False) in effets
        assert Avertir(cle, "Intrusion : Baie") in effets


def test_cascade_avec_destinataire_pas_de_signalement():
    effets = fabrique().ouvrir(Categorie.INTRUSION, "x", 0.0)
    assert not [e for e in effets if isinstance(e, Avertir)]
    assert not [e for e in effets if isinstance(e, Inscrire) and "Aucune personne" in e.message]


def test_contrainte_sans_destinataire_masquee_sans_signalement():
    al = fabrique(contacts=[A])
    effets = al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    assert Inscrire(cle, "Aucune personne dans la cascade", True) in effets
    assert not [e for e in effets if isinstance(e, (Avertir, Publier, Secours, Notifier))]


def test_appels_en_attente_du_rang_en_cours():
    """Spec § 11 : les appels demandés sans issue du rang en cours sont
    redemandés après un redémarrage, sans nouvelle entrée de prévenus."""
    al = fabrique(contacts=[A, B])
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
    (appel,) = [e for e in al.tic(120.0) if isinstance(e, Appeler)]
    al2 = Alertes.restaurer(
        json.loads(json.dumps(al.instantane())), ReglagesAlertes(), [A, B], lambda t: "03:12"
    )
    assert al2.appels_en_attente() == [appel]
    assert len(al2.ouvertes()[0]["prevenus"]) == 2
    # Avec une issue, rien à redemander.
    al2.issue_appel(appel.cle, "a", "sans_reponse", 130.0)
    assert al2.appels_en_attente() == []


def test_appels_qui_se_chevauchent_issue_sur_la_bonne_tentative():
    """Une seule personne, appel immédiat, tour suivant à 60 s : le second appel
    est demandé avant la fin du premier. L'issue du premier revient sur sa
    tentative, et le second reste à redemander après un redémarrage."""
    al = Alertes(ReglagesAlertes(delai_appel=0, delai_suivant=60), [A], lambda t: "03:12")
    effets = al.ouvrir(Categorie.INTRUSION, "x", 0.0) + al.tic(0.0)
    (premier,) = [e for e in effets if isinstance(e, Appeler)]
    (second,) = [e for e in al.tic(60.0) if isinstance(e, Appeler)]
    assert premier.tentative is not None and second.tentative is not None
    assert premier.tentative != second.tentative

    al.issue_appel(premier.cle, "a", "sans_reponse", 90.0, premier.tentative)
    appels = [p for p in al.ouvertes()[0]["prevenus"] if p["canal"] == "appel"]
    assert [p["issue"] for p in appels] == ["sans_reponse", None]
    assert al.appels_en_attente() == [second]

    al.issue_appel(second.cle, "a", "sans_touche", 150.0, second.tentative)
    appels = [p for p in al.ouvertes()[0]["prevenus"] if p["canal"] == "appel"]
    assert [p["issue"] for p in appels] == ["sans_reponse", "sans_touche"]
    assert al.appels_en_attente() == []


def test_issue_sans_tentative_connue_sur_le_dernier_appel_sans_issue():
    """Entrée d'avant la tentative (ou tentative inconnue) : repli sur le dernier
    appel sans issue."""
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    al.tic(120.0)
    al.issue_appel(cle, "a", "sans_reponse", 150.0, 999)
    appels = [p for p in al.ouvertes()[0]["prevenus"] if p["canal"] == "appel"]
    assert [p["issue"] for p in appels] == ["sans_reponse"]


def test_appels_en_attente_hors_rang_et_hors_tour():
    al = fabrique(contacts=[A, B])
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    al.tic(120.0)  # appel de a, sans issue
    al.tic(180.0)  # rang 2 : b notifié
    assert al.appels_en_attente() == []  # a n'est plus du rang en cours
    al.tic(300.0)  # b appelé
    al.tic(360.0)  # second tour : a de nouveau notifié, pas encore rappelé
    assert al.appels_en_attente() == []
    effets = al.tic(480.0)  # appel de a du second tour
    assert al.appels_en_attente() == [e for e in effets if isinstance(e, Appeler)]


def test_appels_en_attente_ni_auteur_ni_alerte_close():
    al = fabrique(contacts=[A, B])
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    al.tic(120.0)  # appel de b (rang 2, premier rang hors auteur)
    assert [e.contact for e in al.appels_en_attente()] == ["b"]
    cle = al.ouvertes(publiques=False)[0]["cle"]
    al.acquitter(cle, 130.0, par="Bruno", contact="b", moyen=Moyen.BOUTON)
    assert al.appels_en_attente() == []


def test_acquittement_accorde_au_libelle():
    """« Essai acquitté », « Incendie acquitté » : le
    participe s'accorde au libellé ; la fin d'alerte dit « Alerte … acquittée »."""
    attendus = {
        Categorie.INCENDIE: "Incendie acquitté par Bruno (bouton) à 03:12",
        Categorie.INTRUSION: "Intrusion acquittée par Bruno (bouton) à 03:12",
        Categorie.FUITE: "Fuite d'eau acquittée par Bruno (bouton) à 03:12",
    }
    for categorie, ligne in attendus.items():
        al = fabrique()
        al.ouvrir(categorie, "x", 0.0)
        cle = al.ouvertes()[0]["cle"]
        effets = al.acquitter(cle, 400.0, par="Bruno", contact="a", moyen=Moyen.BOUTON)
        assert Inscrire(cle, ligne, False) in effets, categorie
    al = fabrique()
    # L'essai n'est pas une alerte publique : sa clé vient de son inscription.
    (cle,) = {e.cle for e in al.essai(0.0) if isinstance(e, Inscrire)}
    effets = al.acquitter(cle, 400.0, par="Bruno", contact="a", moyen=Moyen.TOUCHE)
    assert Inscrire(cle, "Essai acquitté par Bruno (touche 1) à 03:12", False) in effets
