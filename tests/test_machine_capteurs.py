"""Tests de la machine d'états : capteurs, options, supervision, groupes."""
from __future__ import annotations

from dataclasses import replace

from custom_components.alarm_management.const import OPTIONS_PAR_DEFAUT
from custom_components.alarm_management.machine import (
    DEFAUTS_PAR_TYPE,
    Capteur,
    Etat,
    EtatCapteur,
    Evenement,
    Machine,
    Mode,
    Reglages,
    Sirene,
    TypeCapteur,
)

R = Reglages.depuis_options(OPTIONS_PAR_DEFAUT)
O, F = EtatCapteur.OUVERT, EtatCapteur.FERME


def capteur(ident: str, type_: TypeCapteur, **options) -> Capteur:
    """Capteur aux défauts de son type, options surchargées."""
    return Capteur(ident=ident, nom=ident, type=type_, **{**DEFAUTS_PAR_TYPE[type_], **options})


def machine(*capteurs: Capteur) -> Machine:
    return Machine(R, {c.ident: c for c in capteurs})


def noms(effets) -> list[str]:
    return [e.nom for e in effets if isinstance(e, Evenement)]


def evenement(effets, nom: str) -> Evenement:
    return next(e for e in effets if isinstance(e, Evenement) and e.nom == nom)


def verifier_echeance(m: Machine, t: float) -> None:
    """Après ``tic(t)``, la prochaine échéance est absente ou dans le futur."""
    prochaine = m.prochaine_echeance()
    assert prochaine is None or prochaine > t


# --------------------------------------------------------------- défauts


def test_defauts_par_type():
    tous = frozenset(Mode)
    porte = DEFAUTS_PAR_TYPE[TypeCapteur.PORTE]
    assert porte["modes"] == tous and porte["delai_entree"] and porte["marche_fermeture"]
    assert not porte["delai_sortie"]
    fenetre = DEFAUTS_PAR_TYPE[TypeCapteur.FENETRE]
    assert fenetre["modes"] == tous and not fenetre["delai_entree"]
    mouvement = DEFAUTS_PAR_TYPE[TypeCapteur.MOUVEMENT]
    assert mouvement["modes"] == {Mode.ABSENT, Mode.VACANCES}
    assert mouvement["delai_sortie"] and mouvement["delai_entree"]
    assert DEFAUTS_PAR_TYPE[TypeCapteur.SABOTAGE]["modes"] == tous
    env = DEFAUTS_PAR_TYPE[TypeCapteur.ENVIRONNEMENT]
    assert env["toujours_actif"] and env["modes"] == frozenset()


# ------------------------------------------------------- mise en marche


def test_refus_capteur_ouvert():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", O, 0.0)
    eff = m.armer(Mode.NUIT, 1.0)
    assert m.etat is Etat.ARRETEE
    assert eff == [
        Evenement(
            "failed_to_arm",
            {"mode": "armed_night", "raison": "capteurs_ouverts", "capteurs": ["baie"]},
        )
    ]


def test_forcer_exclut_jusqu_a_l_arret():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", O, 0.0)
    eff = m.armer(Mode.NUIT, 1.0, forcer=True)
    assert m.etat is Etat.NUIT and m.exclus == {"baie"}
    assert evenement(eff, "armed").donnees["exclus"] == ["baie"]
    assert m.capteur("baie", F, 5.0) == []
    assert m.capteur("baie", O, 6.0) == []  # toujours exclu
    m.desarmer(10.0)
    assert m.exclus == set()
    m.capteur("baie", F, 11.0)
    m.armer(Mode.NUIT, 12.0)
    m.capteur("baie", O, 13.0)
    assert m.etat is Etat.DECLENCHEE  # l'exclusion n'a pas survécu à l'arrêt


def test_exclusion_auto():
    m = machine(capteur("velux", TypeCapteur.FENETRE, exclusion_auto=frozenset({Mode.NUIT})))
    m.capteur("velux", O, 0.0)
    assert m.pret(Mode.NUIT) == []
    assert m.pret(Mode.ABSENT) == ["velux"]
    eff = m.armer(Mode.NUIT, 1.0)
    assert m.etat is Etat.NUIT and "velux" in m.exclus
    assert evenement(eff, "armed").donnees["exclus"] == ["velux"]
    m.capteur("velux", F, 2.0)
    assert m.capteur("velux", O, 3.0) == []


def test_ouvert_permis_premiere_activation_ignoree():
    # Fermé à la marche : la 1re ouverture est ignorée, la suivante compte.
    m = machine(capteur("baie", TypeCapteur.FENETRE, ouvert_permis=True))
    m.capteur("baie", F, 0.0)
    m.armer(Mode.NUIT, 1.0)
    assert m.capteur("baie", O, 2.0) == [] and m.etat is Etat.NUIT
    assert m.capteur("baie", F, 3.0) == []
    eff = m.capteur("baie", O, 4.0)
    assert m.etat is Etat.DECLENCHEE and "triggered" in noms(eff)

    # Ouvert à la marche : marche acceptée ; fermer puis rouvrir déclenche.
    m = machine(capteur("baie", TypeCapteur.FENETRE, ouvert_permis=True))
    m.capteur("baie", O, 0.0)
    assert m.pret(Mode.NUIT) == []
    m.armer(Mode.NUIT, 1.0)
    assert m.etat is Etat.NUIT and m.exclus == set()
    assert m.capteur("baie", F, 2.0) == []
    m.capteur("baie", O, 3.0)
    assert m.etat is Etat.DECLENCHEE


def test_marche_a_la_fermeture():
    m = machine(capteur("entree", TypeCapteur.PORTE))  # défauts : pas de délai de sortie
    m.armer(Mode.ABSENT, 0.0)  # échéance 60
    assert m.capteur("entree", O, 10.0) == []  # on sort : rien pendant arming
    assert m.capteur("entree", F, 15.0) == []
    assert m.prochaine_echeance() == 20.0
    assert m.tic(19.9) == [] and m.etat is Etat.MISE_EN_MARCHE
    eff = m.tic(20.0)
    assert m.etat is Etat.ABSENT and noms(eff) == ["armed"]
    assert m.tic(60.0) == []  # pas de seconde mise en marche
    verifier_echeance(m, 60.0)


def test_rebond_marche_a_la_fermeture():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0)  # échéance 60
    m.capteur("entree", O, 10.0)
    m.capteur("entree", F, 11.0)
    m.capteur("entree", O, 13.0)  # rebond : réouverture en moins de 5 s
    assert m.tic(16.0) == [] and m.etat is Etat.MISE_EN_MARCHE
    assert m.prochaine_echeance() == 60.0
    eff = m.tic(60.0)  # un seul armed ; la porte restée ouverte est réévaluée
    assert noms(eff) == ["armed", "pending"] and m.etat is Etat.EN_ATTENTE
    assert m.prochaine_echeance() == 90.0


def test_fermeture_juste_avant_l_echeance_un_seul_armed():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0)
    m.capteur("entree", O, 50.0)
    m.capteur("entree", F, 58.0)  # anti-rebond jusqu'à 63, échéance à 60
    assert noms(m.tic(60.0)) == ["armed"]
    assert m.tic(63.0) == []
    verifier_echeance(m, 63.0)


def test_ouverture_avec_delai_de_sortie_ignoree_pendant_arming():
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT))
    m.armer(Mode.ABSENT, 0.0)
    assert m.capteur("pir", O, 5.0) == [] and m.etat is Etat.MISE_EN_MARCHE
    m.capteur("pir", F, 8.0)
    assert noms(m.tic(60.0)) == ["armed"]


def test_capteur_immediat_pendant_mise_en_marche_declenche():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.ABSENT, 0.0)
    eff = m.capteur("baie", O, 10.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    assert evenement(eff, "triggered").donnees["capteur"] == "baie"
    eff = m.tic(190.0)  # fin de sirène : marche acquise, baie exclue
    assert m.etat is Etat.ABSENT and "baie" in m.exclus


def test_fin_de_marche_capteur_ouvert_avec_delai_entree_passe_en_attente():
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT))
    m.armer(Mode.ABSENT, 0.0)
    m.capteur("pir", O, 10.0)  # délai de sortie : ignoré pendant arming
    # Ruling 32 : fin du délai refusée tant que le capteur est actif.
    assert m.passer_delai(20.0) == [] and m.etat is Etat.MISE_EN_MARCHE
    eff = m.tic(60.0)
    assert noms(eff) == ["armed", "pending"] and m.etat is Etat.EN_ATTENTE
    # Capteur immédiat ouvert à la fin de la marche (cas d'un retour à l'état connu).
    m = machine(capteur("baie", TypeCapteur.FENETRE, delai_sortie=True))
    m.armer(Mode.ABSENT, 0.0)
    m.capteur("baie", O, 10.0)
    eff = m.tic(60.0)
    assert m.etat is Etat.DECLENCHEE and "triggered" in noms(eff)


def test_fin_de_marche_capteur_ouvert_exclusion_auto_exclu():
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT, exclusion_auto=frozenset({Mode.ABSENT})))
    m.armer(Mode.ABSENT, 0.0)
    m.capteur("pir", O, 10.0)
    eff = m.tic(60.0)
    assert m.etat is Etat.ABSENT and noms(eff) == ["armed"]
    assert evenement(eff, "armed").donnees["exclus"] == ["pir"]


def test_sans_delai_de_sortie_porte_ouverte_refusee():
    """Ruling 32 : sans délai de sortie effectif (mode à 0 s ou ``sans_delai``),
    un capteur « marche à la fermeture » ou « délai de sortie » ouvert bloque."""
    m = machine(
        capteur("entree", TypeCapteur.PORTE),  # Nuit : 0 s par défaut
        capteur("pir", TypeCapteur.MOUVEMENT, modes=frozenset(Mode)),
    )
    m.capteur("entree", O, 0.0)
    assert m.pret(Mode.NUIT) == ["entree"]
    eff = m.armer(Mode.NUIT, 1.0)
    assert m.etat is Etat.ARRETEE
    assert eff == [
        Evenement(
            "failed_to_arm",
            {"mode": "armed_night", "raison": "capteurs_ouverts", "capteurs": ["entree"]},
        )
    ]
    # Absent (60 s) : inchangé, la fermeture terminera la marche.
    assert m.pret(Mode.ABSENT) == []
    # Absent sans délai : même règle que Nuit.
    assert m.pret(Mode.ABSENT, sans_delai=True) == ["entree"]
    assert noms(m.armer(Mode.ABSENT, 2.0, sans_delai=True)) == ["failed_to_arm"]
    assert m.etat is Etat.ARRETEE
    # Délai de sortie : même règle.
    m.capteur("entree", F, 3.0)
    m.capteur("pir", O, 3.0)
    assert m.pret(Mode.NUIT) == ["pir"] and m.pret(Mode.ABSENT) == []
    # Forcer : exclu comme les autres, armé sans attente ni sirène.
    m.capteur("entree", O, 4.0)
    eff = m.armer(Mode.NUIT, 5.0, forcer=True)
    assert m.etat is Etat.NUIT and noms(eff) == ["armed"]
    assert m.exclus == {"entree", "pir"}
    assert m.tic(100.0) == [] and m.etat is Etat.NUIT


def test_passer_delai_refuse_avec_porte_ouverte():
    """Fin du délai demandée, porte encore ouverte : refusée, le délai continue."""
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.capteur("entree", O, 0.0)
    m.armer(Mode.ABSENT, 1.0)  # échéance 61
    assert m.passer_delai(5.0) == [] and m.etat is Etat.MISE_EN_MARCHE
    assert m.prochaine_echeance() == 61.0
    m.capteur("entree", F, 10.0)  # la fermeture termine la marche
    assert noms(m.tic(15.0)) == ["armed"] and m.etat is Etat.ABSENT
    # Porte fermée : la fin du délai est acceptée.
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.capteur("entree", F, 0.0)
    m.armer(Mode.ABSENT, 1.0)
    assert noms(m.passer_delai(5.0)) == ["armed"] and m.etat is Etat.ABSENT


def test_porte_ouverte_marche_a_la_fermeture_permise():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.capteur("entree", O, 0.0)
    assert m.pret(Mode.ABSENT) == []
    eff = m.armer(Mode.ABSENT, 1.0)
    assert m.etat is Etat.MISE_EN_MARCHE and noms(eff) == ["arming"]
    m.capteur("entree", F, 10.0)
    eff = m.tic(15.0)
    assert m.etat is Etat.ABSENT and noms(eff) == ["armed"]
    assert m.exclus == set()


# ---------------------------------------------------------------- armé


def test_delai_entree_puis_declenchement():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    eff = m.capteur("entree", O, 100.0)
    assert m.etat is Etat.EN_ATTENTE and m.prochaine_echeance() == 130.0
    assert evenement(eff, "pending").donnees == {
        "mode": "armed_away",
        "delai": 30,
        "capteur": "entree",
    }
    assert m.tic(129.0) == [] and m.etat is Etat.EN_ATTENTE
    eff = m.tic(130.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    trig = evenement(eff, "triggered")
    assert trig.donnees["categorie"] == "intrusion" and trig.donnees["capteur"] == "entree"
    assert "entree" in m.declencheurs


def test_delai_entree_propre():
    m = machine(capteur("garage", TypeCapteur.PORTE, delai_entree_propre=10))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    eff = m.capteur("garage", O, 100.0)
    assert evenement(eff, "pending").donnees["delai"] == 10
    assert m.prochaine_echeance() == 110.0


def test_arret_pendant_l_attente():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("entree", O, 100.0)
    eff = m.desarmer(110.0, par="Stéphane")
    # Ruling 32 : tout arrêt coupe la sirène, même sans sirène en cours.
    assert m.etat is Etat.ARRETEE and Sirene(False) in eff
    assert m.prochaine_echeance() is None


def test_immediat_pendant_attente():
    m = machine(capteur("entree", TypeCapteur.PORTE), capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("entree", O, 100.0)
    assert m.etat is Etat.EN_ATTENTE
    eff = m.capteur("baie", O, 105.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    assert m.prochaine_echeance() == 285.0


def test_nuit_ignore_mouvement():
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT))
    m.armer(Mode.NUIT, 0.0)
    assert m.capteur("pir", O, 10.0) == [] and m.etat is Etat.NUIT
    m.desarmer(20.0)
    m.capteur("pir", F, 21.0)
    m.armer(Mode.ABSENT, 22.0, sans_delai=True)
    m.capteur("pir", O, 30.0)
    assert m.etat is Etat.EN_ATTENTE


def test_sabotage_immediat_dans_tous_les_modes():
    for mode in Mode:
        m = machine(capteur("capot", TypeCapteur.SABOTAGE))
        m.armer(mode, 0.0, sans_delai=True)
        m.capteur("capot", O, 1.0)
        assert m.etat is Etat.DECLENCHEE


def test_retour_en_marche_apres_sirene_et_exclusion():
    m = Machine(R, {"baie": capteur("baie", TypeCapteur.FENETRE)})
    m.armer(Mode.NUIT, 0.0)
    eff = m.capteur("baie", EtatCapteur.OUVERT, 10.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    eff = m.tic(190.0)
    assert m.etat is Etat.NUIT and "baie" in m.exclus and Sirene(False) in eff
    assert evenement(eff, "rearmed").donnees == {"mode": "armed_night", "exclus": ["baie"]}
    assert m.capteur("baie", EtatCapteur.FERME, 200.0) == []
    assert m.capteur("baie", EtatCapteur.OUVERT, 210.0) == []   # exclu jusqu'à l'arrêt
    verifier_echeance(m, 210.0)


def test_capteur_inconnu_ou_etat_inchange():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    assert m.capteur("fantome", O, 0.0) == []
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", F, 1.0)
    assert m.capteur("baie", F, 2.0) == []


# ------------------------------------------------------- toujours actif


def test_toujours_actif_ne_change_pas_l_etat():
    for armer in (False, True):
        m = machine(capteur("fuite", TypeCapteur.ENVIRONNEMENT))
        if armer:
            m.armer(Mode.NUIT, 0.0)
        etat = m.etat
        eff = m.capteur("fuite", O, 10.0)
        assert m.etat is etat
        assert evenement(eff, "triggered").donnees["categorie"] == "fuite"


def test_incendie_sirene_fuite_sans_sirene():
    m = machine(
        capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True),
        capteur("fuite", TypeCapteur.ENVIRONNEMENT),
    )
    eff = m.capteur("fuite", O, 0.0)
    assert not any(isinstance(e, Sirene) for e in eff)
    assert m.prochaine_echeance() is None

    eff = m.capteur("fumee", O, 10.0)
    assert m.etat is Etat.ARRETEE and Sirene(True, 180) in eff
    trig = evenement(eff, "triggered")
    assert trig.donnees["categorie"] == "incendie" and trig.donnees["capteur"] == "fumee"
    assert m.prochaine_echeance() == 190.0
    assert m.tic(189.0) == []
    assert m.tic(190.0) == [Sirene(False)]
    assert m.etat is Etat.ARRETEE
    verifier_echeance(m, 190.0)


def test_arret_coupe_la_sirene_incendie():
    m = machine(capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True))
    m.capteur("fumee", O, 0.0)
    eff = m.desarmer(5.0)
    assert Sirene(False) in eff and m.prochaine_echeance() is None


def test_fin_incendie_ne_coupe_pas_la_sirene_d_intrusion():
    m = machine(
        capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True),
        capteur("baie", TypeCapteur.FENETRE),
    )
    m.armer(Mode.NUIT, 0.0)
    m.capteur("fumee", O, 0.0)  # sirène incendie jusqu'à 180
    m.capteur("baie", O, 100.0)  # intrusion : sirène jusqu'à 280
    eff = m.tic(180.0)
    assert Sirene(False) not in eff and Sirene(True, 100) in eff  # reste de l'intrusion
    assert m.etat is Etat.DECLENCHEE
    assert Sirene(False) in m.tic(280.0)


def test_fin_intrusion_ne_coupe_pas_la_sirene_incendie():
    m = machine(
        capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True),
        capteur("baie", TypeCapteur.FENETRE),
    )
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 0.0)  # intrusion : sirène jusqu'à 180
    m.capteur("fumee", O, 100.0)  # incendie : sirène jusqu'à 280
    eff = m.tic(180.0)
    assert m.etat is Etat.NUIT and Sirene(False) not in eff
    assert Sirene(True, 100) in eff  # reste de l'incendie
    assert m.tic(280.0) == [Sirene(False)]


# ---------------------------------------------------------- supervision


def test_supervision_apres_15_minutes():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", F, 0.0)
    assert m.capteur("baie", EtatCapteur.INJOIGNABLE, 0.0) == []
    assert m.prochaine_echeance() == 900.0
    assert m.tic(899.0) == []
    eff = m.tic(900.0)
    assert eff == [Evenement("sensor_fault", {"capteur": "baie", "nom": "baie"})]
    verifier_echeance(m, 900.0)
    assert m.tic(2000.0) == []  # une seule fois
    eff = m.capteur("baie", F, 2100.0)
    assert eff == [Evenement("sensor_restored", {"capteur": "baie", "nom": "baie"})]


def test_supervision_inconnu_et_retour_avant_le_delai():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", EtatCapteur.INCONNU, 0.0)
    m.capteur("baie", EtatCapteur.INJOIGNABLE, 100.0)  # toujours injoignable depuis 0
    assert m.prochaine_echeance() == 900.0
    assert m.capteur("baie", F, 500.0) == []  # revenu avant 15 min : rien
    assert m.prochaine_echeance() is None


def test_injoignable_declenche_si_option():
    m = machine(
        capteur("baie", TypeCapteur.FENETRE, si_injoignable=True),
        capteur("velux", TypeCapteur.FENETRE),
    )
    m.capteur("baie", F, 0.0)
    m.capteur("velux", F, 0.0)
    m.armer(Mode.NUIT, 0.0)
    assert m.capteur("velux", EtatCapteur.INJOIGNABLE, 0.0) == []
    assert m.capteur("baie", EtatCapteur.INJOIGNABLE, 0.0) == []
    assert m.etat is Etat.NUIT
    assert m.tic(899.0) == [] and m.etat is Etat.NUIT
    eff = m.tic(900.0)
    assert m.etat is Etat.DECLENCHEE
    assert noms(eff) == ["sensor_fault", "sensor_fault", "triggered"]
    assert evenement(eff, "triggered").donnees["capteur"] == "baie"


def test_injoignable_inconnu_declenche_aussi():
    m = machine(capteur("baie", TypeCapteur.FENETRE, si_injoignable=True))
    m.capteur("baie", F, 0.0)
    m.armer(Mode.NUIT, 0.0)
    assert m.capteur("baie", EtatCapteur.INCONNU, 10.0) == []
    eff = m.tic(910.0)
    assert m.etat is Etat.DECLENCHEE and noms(eff) == ["sensor_fault", "triggered"]


# --------------------------------------------------------------- groupes


def test_groupe_deux_capteurs():
    m = machine(
        capteur("baie_salon", TypeCapteur.FENETRE, groupe="salon"),
        capteur("fenetre_salon", TypeCapteur.FENETRE, groupe="salon"),
    )
    m.armer(Mode.NUIT, 0.0)
    eff = m.capteur("baie_salon", O, 10.0)
    assert m.etat is Etat.NUIT
    assert eff == [Evenement("group_first", {"groupe": "salon", "capteur": "baie_salon"})]
    assert m.prochaine_echeance() == 70.0
    eff = m.capteur("fenetre_salon", O, 69.0)
    assert m.etat is Etat.DECLENCHEE and "triggered" in noms(eff)


def test_groupe_fenetre_expiree():
    m = machine(
        capteur("a", TypeCapteur.FENETRE, groupe="g"),
        capteur("b", TypeCapteur.FENETRE, groupe="g"),
    )
    m.armer(Mode.NUIT, 0.0)
    m.capteur("a", O, 10.0)
    assert m.tic(70.0) == []
    verifier_echeance(m, 70.0)
    assert noms(m.capteur("b", O, 70.0)) == ["group_first"]
    assert m.etat is Etat.NUIT


def test_groupe_meme_capteur_deux_fois_ne_declenche_pas():
    m = machine(
        capteur("a", TypeCapteur.FENETRE, groupe="g"),
        capteur("b", TypeCapteur.FENETRE, groupe="g"),
    )
    m.armer(Mode.NUIT, 0.0)
    m.capteur("a", O, 10.0)
    m.capteur("a", F, 11.0)
    eff = m.capteur("a", O, 12.0)
    assert m.etat is Etat.NUIT and noms(eff) == ["group_first"]


# ------------------------------------------------------------------ prête


def test_pret():
    m = machine(
        capteur("baie", TypeCapteur.FENETRE),
        capteur("pir", TypeCapteur.MOUVEMENT),
        capteur("velux", TypeCapteur.FENETRE, ouvert_permis=True),
        capteur("fuite", TypeCapteur.ENVIRONNEMENT),
        capteur("entree", TypeCapteur.PORTE),
    )
    assert m.pret(Mode.ABSENT) == []
    for ident in ("baie", "pir", "velux", "fuite", "entree"):
        m.capteur(ident, O, 0.0)
    # pir : délai de sortie ; velux : ouvert permis ; entree : marche à la fermeture
    assert m.pret(Mode.ABSENT) == ["baie"]
    # Nuit (sortie 0 s) : la porte « marche à la fermeture » bloque (Ruling 32).
    assert m.pret(Mode.NUIT) == ["baie", "entree"]
    m.capteur("baie", F, 1.0)
    assert m.pret(Mode.NUIT) == ["entree"]
    m.capteur("entree", F, 2.0)
    assert m.pret(Mode.NUIT) == []


# --------------------------------------------------------------- panique


def test_panique_pendant_l_attente_reprend_le_declenchement():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("entree", O, 100.0)  # attente jusqu'à 130
    m.panique(110.0)  # sirène de panique jusqu'à 290
    eff = m.tic(290.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(False) not in eff
    assert "triggered" in noms(eff)
    verifier_echeance(m, 290.0)


def test_panique_pendant_un_declenchement():
    # L'intrusion est échue à la fin de la panique : retour au mode, sirène coupée.
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 0.0)  # intrusion : sirène jusqu'à 180
    m.panique(10.0)  # panique jusqu'à 190
    eff = m.tic(190.0)
    assert m.etat is Etat.NUIT and Sirene(False) in eff and "baie" in m.exclus

    # L'intrusion court encore : la sirène est relancée pour son reste.
    m = Machine(replace(R, duree_panique=60), {"baie": capteur("baie", TypeCapteur.FENETRE)})
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 0.0)
    m.panique(10.0)  # panique jusqu'à 70, intrusion jusqu'à 180
    eff = m.tic(70.0)
    assert m.etat is Etat.DECLENCHEE and eff == [Sirene(True, 110)]
    verifier_echeance(m, 70.0)


# ------------------------------------------------------- cas limites


def test_retour_d_injoignable_a_ferme_n_est_pas_une_fermeture():
    m = machine(capteur("entree", TypeCapteur.PORTE))
    m.armer(Mode.ABSENT, 0.0)  # échéance 60
    m.capteur("entree", EtatCapteur.INJOIGNABLE, 10.0)
    m.capteur("entree", F, 11.0)  # retour en ligne, pas une fermeture
    assert m.prochaine_echeance() == 60.0
    assert m.tic(16.0) == [] and m.etat is Etat.MISE_EN_MARCHE


def test_toujours_actif_injoignable_sans_alerte_ni_sirene():
    m = machine(capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True, si_injoignable=True))
    m.capteur("fumee", F, 0.0)
    m.armer(Mode.NUIT, 1.0)
    assert m.capteur("fumee", EtatCapteur.INJOIGNABLE, 5.0) == []
    assert m.prochaine_echeance() == 905.0  # seule la supervision court
    assert noms(m.tic(905.0)) == ["sensor_fault"] and m.etat is Etat.NUIT


def test_groupe_hors_fenetre_sans_tic_intermediaire():
    m = machine(
        capteur("a", TypeCapteur.FENETRE, groupe="g"),
        capteur("b", TypeCapteur.FENETRE, groupe="g"),
    )
    m.armer(Mode.NUIT, 0.0)
    m.capteur("a", O, 10.0)
    assert noms(m.capteur("b", O, 75.0)) == ["group_first"]  # fenêtre close à 70
    assert m.etat is Etat.NUIT



def test_intrusion_pendant_panique_en_marche_declenche_apres():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.panique(10.0)  # jusqu'à 190
    assert m.capteur("baie", O, 20.0) == []
    eff = m.tic(190.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(False) not in eff
    assert Sirene(True, 180) in eff and "triggered" in noms(eff)
    assert m.declencheurs == ["baie"]


def test_second_capteur_pendant_declenchement_dans_declencheurs():
    m = machine(capteur("baie", TypeCapteur.FENETRE), capteur("velux", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 10.0)
    assert m.capteur("velux", O, 20.0) == []
    assert m.declencheurs == ["baie", "velux"] and m.etat is Etat.DECLENCHEE


def test_retour_radio_en_ouvert_n_est_pas_une_activation():
    m = machine(
        capteur("baie", TypeCapteur.FENETRE, ouvert_permis=True),
        capteur("a", TypeCapteur.FENETRE, groupe="g"),
    )
    m.capteur("baie", O, 0.0)
    m.armer(Mode.NUIT, 1.0)
    for t in (10.0, 12.0):  # deux coupures radio, fenêtre toujours ouverte
        assert m.capteur("baie", EtatCapteur.INJOIGNABLE, t) == []
        assert m.capteur("baie", O, t + 1) == []
    assert m.etat is Etat.NUIT
    assert noms(m.capteur("a", O, 20.0)) == ["group_first"]
    m.capteur("a", EtatCapteur.INJOIGNABLE, 100.0)
    assert m.capteur("a", O, 101.0) == []  # pas de faux group_first
    m.capteur("baie", F, 200.0)
    m.capteur("baie", O, 201.0)  # vraie réouverture
    assert m.etat is Etat.DECLENCHEE


# ------------------------------------------- dernier état réel et défauts


def test_capteur_hors_ligne_dernier_reel_ouvert_refuse_ou_exclu():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", O, 0.0)
    m.capteur("baie", EtatCapteur.INJOIGNABLE, 5.0)
    assert m.pret(Mode.NUIT) == ["baie"]
    assert evenement(m.armer(Mode.NUIT, 6.0), "failed_to_arm").donnees["capteurs"] == ["baie"]

    m = machine(capteur("baie", TypeCapteur.FENETRE, exclusion_auto=frozenset({Mode.NUIT})))
    m.capteur("baie", O, 0.0)
    m.capteur("baie", EtatCapteur.INCONNU, 5.0)
    eff = m.armer(Mode.NUIT, 6.0)
    assert m.etat is Etat.NUIT and evenement(eff, "armed").donnees["exclus"] == ["baie"]

    # Délai de sortie : accepté, puis réévalué à la fin de la marche.
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT))
    m.capteur("pir", O, 0.0)
    m.capteur("pir", EtatCapteur.INJOIGNABLE, 5.0)
    m.armer(Mode.ABSENT, 6.0)
    assert noms(m.tic(66.0)) == ["armed", "pending"]

    # Fin de sirène : un capteur hors ligne resté ouvert est exclu.
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 10.0)
    m.capteur("baie", EtatCapteur.INJOIGNABLE, 20.0)
    m.tic(190.0)
    assert m.etat is Etat.NUIT and "baie" in m.exclus


def test_si_injoignable_deja_en_defaut_a_la_marche():
    m = machine(capteur("baie", TypeCapteur.FENETRE, si_injoignable=True))
    m.capteur("baie", F, 0.0)
    m.capteur("baie", EtatCapteur.INJOIGNABLE, 0.0)
    assert noms(m.tic(900.0)) == ["sensor_fault"] and m.etat is Etat.ARRETEE
    assert m.pret(Mode.NUIT) == ["baie"]
    assert noms(m.armer(Mode.NUIT, 1000.0)) == ["failed_to_arm"]

    m = machine(capteur("baie", TypeCapteur.FENETRE, si_injoignable=True,
                        exclusion_auto=frozenset({Mode.NUIT})))
    m.capteur("baie", EtatCapteur.INJOIGNABLE, 0.0)
    m.tic(900.0)
    eff = m.armer(Mode.NUIT, 1000.0)
    assert m.etat is Etat.NUIT and evenement(eff, "armed").donnees["exclus"] == ["baie"]

    # Délai de sortie : la marche est acceptée, le défaut déclenche à sa fin.
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT, si_injoignable=True))
    m.capteur("pir", EtatCapteur.INJOIGNABLE, 0.0)
    m.tic(900.0)
    assert m.pret(Mode.ABSENT) == []
    m.armer(Mode.ABSENT, 1000.0)
    assert noms(m.tic(1060.0)) == ["armed", "pending"]


def test_supervision_echue_pendant_la_marche_rattrapee():
    m = machine(capteur("pir", TypeCapteur.MOUVEMENT, si_injoignable=True))
    m.capteur("pir", F, 0.0)
    m.capteur("pir", EtatCapteur.INJOIGNABLE, 0.0)
    m.armer(Mode.ABSENT, 870.0)  # fin de marche à 930
    eff = m.tic(900.0)
    assert noms(eff) == ["sensor_fault"] and m.etat is Etat.MISE_EN_MARCHE
    eff = m.tic(930.0)
    assert noms(eff) == ["armed", "pending"] and m.etat is Etat.EN_ATTENTE


# ------------------------------------------------------ exclusion manuelle


def test_exclusion_manuelle_gardee_a_la_marche_jusqu_a_l_arret():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", O, 0.0)
    assert m.exclure("baie", True, 1.0) == []
    # Exclue, la fenêtre ouverte n'empêche plus la marche et reste exclue.
    assert m.pret(Mode.NUIT) == []
    eff = m.armer(Mode.NUIT, 2.0)
    assert m.etat is Etat.NUIT
    assert evenement(eff, "armed").donnees["exclus"] == ["baie"]
    m.capteur("baie", F, 3.0)
    assert m.capteur("baie", O, 4.0) == [] and m.etat is Etat.NUIT
    m.desarmer(5.0)
    assert m.exclus == set()


def test_exclusion_manuelle_en_marche_ignore_le_capteur():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.capteur("baie", F, 0.0)
    m.armer(Mode.NUIT, 1.0)
    m.exclure("baie", True, 2.0)
    assert m.capteur("baie", O, 3.0) == [] and m.etat is Etat.NUIT


def test_reintegration_en_marche_d_un_capteur_ouvert_active():
    m = machine(capteur("baie", TypeCapteur.FENETRE), capteur("porte", TypeCapteur.PORTE))
    m.armer(Mode.NUIT, 0.0)
    m.exclure("baie", True, 1.0)
    m.exclure("porte", True, 1.0)
    m.capteur("baie", O, 2.0)
    m.capteur("porte", O, 2.0)
    eff = m.exclure("porte", False, 3.0)
    assert noms(eff) == ["pending"] and m.etat is Etat.EN_ATTENTE
    eff = m.exclure("baie", False, 4.0)
    assert Sirene(True, 180) in eff and m.etat is Etat.DECLENCHEE


def test_reintegration_capteur_ferme_ou_arretee_sans_effet():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.exclure("baie", True, 1.0)
    assert m.exclure("baie", False, 2.0) == [] and "baie" not in m.exclus
    m.desarmer(3.0)
    m.capteur("baie", O, 4.0)
    m.exclure("baie", True, 5.0)
    assert m.exclure("baie", False, 6.0) == [] and m.etat is Etat.ARRETEE


def test_reintegration_pendant_la_marche_reevaluee_a_sa_fin():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.ABSENT, 0.0)  # délai de sortie de 60 s
    m.exclure("baie", True, 1.0)
    m.capteur("baie", O, 2.0)
    assert m.exclure("baie", False, 3.0) == [] and m.etat is Etat.MISE_EN_MARCHE
    assert Sirene(True, 180) in m.tic(60.0)


def test_exclusion_capteur_inconnu_ou_toujours_actif():
    fumee = capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True)
    m = machine(fumee)
    assert m.exclure("inconnu", True, 0.0) == [] and m.exclus == set()
    m.capteur("fumee", O, 1.0)
    m.desarmer(2.0)  # coupe la sirène incendie
    m.exclure("fumee", True, 3.0)
    assert m.exclure("fumee", False, 4.0) == []  # pas de nouvelle alerte


def test_reintegration_pendant_la_stabilisation_sans_decision():
    m = machine(capteur("baie", TypeCapteur.FENETRE))
    m.armer(Mode.NUIT, 0.0)
    m.exclure("baie", True, 1.0)
    m.capteur("baie", F, 2.0)  # ouverte ensuite, pendant l'arrêt de HA
    m2 = Machine.restaurer(m.instantane(), R, m.capteurs, 10.0)
    m2.demarrer(10.0, {"baie": O}, fin=40.0)
    assert m2.exclure("baie", False, 11.0) == [] and m2.etat is Etat.NUIT
    assert Sirene(True, 180) in m2.tic(40.0)


def test_sirene_en_cours():
    m = machine(capteur("baie", TypeCapteur.FENETRE),
                capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True))
    assert not m.sirene_en_cours
    m.armer(Mode.NUIT, 0.0)
    m.capteur("baie", O, 1.0)
    assert m.sirene_en_cours
    m.desarmer(2.0)
    assert not m.sirene_en_cours
    m.capteur("fumee", O, 3.0)
    assert m.sirene_en_cours and m.etat is Etat.ARRETEE
