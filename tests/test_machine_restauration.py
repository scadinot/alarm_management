"""Tests de la machine d'états : instantané, restauration, stabilisation (spec § 5.11)."""
from __future__ import annotations

import json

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
INJ, INC = EtatCapteur.INJOIGNABLE, EtatCapteur.INCONNU


def capteur(ident: str, type_: TypeCapteur, **options) -> Capteur:
    """Capteur aux défauts de son type, options surchargées."""
    return Capteur(ident=ident, nom=ident, type=type_, **{**DEFAUTS_PAR_TYPE[type_], **options})


def tableau(*capteurs: Capteur) -> dict[str, Capteur]:
    return {c.ident: c for c in capteurs}


def redemarrer(m: Machine, maintenant: float, capteurs=None) -> Machine:
    """Instantané passé par JSON (comme le Store HA), puis restauration."""
    donnees = json.loads(json.dumps(m.instantane()))
    return Machine.restaurer(
        donnees, R, m.capteurs if capteurs is None else capteurs, maintenant
    )


def noms(effets) -> list[str]:
    return [e.nom for e in effets if isinstance(e, Evenement)]


def verifier_echeance(m: Machine, t: float) -> None:
    """Après ``tic(t)``, la prochaine échéance est absente ou dans le futur."""
    prochaine = m.prochaine_echeance()
    assert prochaine is None or prochaine > t


def verifier_json_pur(valeur) -> None:
    """Feuilles strictement JSON : un ``StrEnum`` est égal à sa chaîne, on
    vérifie donc le type exact."""
    if isinstance(valeur, dict):
        for cle, v in valeur.items():
            assert type(cle) is str
            verifier_json_pur(v)
    elif isinstance(valeur, list):
        for v in valeur:
            verifier_json_pur(v)
    else:
        assert valeur is None or type(valeur) in (str, int, float, bool), repr(valeur)


# ---------------------------------------------------------------- instantané


def test_instantane_aller_retour():
    porte = capteur("porte", TypeCapteur.PORTE)
    baie = capteur("baie", TypeCapteur.FENETRE, exclusion_auto=frozenset({Mode.ABSENT}))
    fen = capteur("fen", TypeCapteur.FENETRE)
    garage = capteur("garage", TypeCapteur.PORTE, ouvert_permis=True)
    pir = capteur("pir", TypeCapteur.MOUVEMENT)
    fumee = capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True)
    m = Machine(R, tableau(porte, baie, fen, garage, pir, fumee))
    m.capteur("baie", O, 0.0)
    m.capteur("pir", INJ, 0.0)
    m.armer(Mode.ABSENT, 1.0, par="alice", sans_delai=True)
    m.tic(900.0)  # pir en défaut
    m.capteur("fen", O, 920.0)  # déclenchée, échéance 1100
    m.capteur("fumee", O, 950.0)  # incendie jusqu'à 1130
    m.panique(960.0, par="bob")  # panique jusqu'à 1140
    m.capteur("porte", O, 970.0)  # activée pendant la panique

    donnees = m.instantane()
    verifier_json_pur(donnees)
    assert donnees == {
        "etat": "triggered",
        "mode": "armed_away",
        "echeance": 1140.0,
        "par": "bob",
        "exclus": ["baie"],
        "declencheurs": ["fen"],
        "avant_panique": {
            "etat": "triggered",
            "mode": "armed_away",
            "echeance": 1100.0,
            "par": "alice",
        },
        "injoignables_depuis": {"pir": 0.0},
        "reels": {"baie": "ouvert", "fen": "ouvert", "fumee": "ouvert", "porte": "ouvert"},
        "en_defaut": ["pir"],
        "permis": ["garage"],
        "pendant_panique": ["porte"],
        "fin_incendie": 1130.0,
    }
    restauree = redemarrer(m, 980.0)
    assert restauree.instantane() == donnees
    assert restauree.etat is Etat.DECLENCHEE and restauree.mode is Mode.ABSENT
    assert restauree._reels["porte"] is O


def test_instantane_arretee():
    m = Machine(R, {})
    donnees = m.instantane()
    verifier_json_pur(donnees)
    assert donnees["etat"] == "disarmed" and donnees["mode"] is None
    assert donnees["avant_panique"] is None and donnees["fin_incendie"] is None
    assert redemarrer(m, 10.0).instantane() == donnees


# -------------------------------------------------------------- restauration


def test_restaurer_arme():
    baie = capteur("baie", TypeCapteur.FENETRE)
    m = Machine(R, tableau(baie))
    m.capteur("baie", O, 0.0)
    m.armer(Mode.NUIT, 1.0, par="alice", forcer=True)
    r = redemarrer(m, 5000.0)
    assert r.etat is Etat.NUIT and r.mode is Mode.NUIT and r.par == "alice"
    assert r.exclus == {"baie"} and r.echeance is None
    assert r.demarrer(5000.0, {"baie": O}, fin=5030.0) == []
    assert r.tic(5030.0) == []  # exclue : la réévaluation l'ignore
    assert r.etat is Etat.NUIT


def test_restaurer_mise_en_marche_relance_le_delai():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.ABSENT, 0.0, par="alice")  # fin du délai à 60
    r = redemarrer(m, 1000.0)
    assert r.etat is Etat.MISE_EN_MARCHE and r.echeance == 1060.0
    assert r.demarrer(1000.0, {"porte": F}, fin=1030.0) == []
    assert r.tic(1030.0) == []
    assert r.prochaine_echeance() == 1060.0
    eff = r.tic(1060.0)
    assert r.etat is Etat.ABSENT and noms(eff) == ["armed"]


def test_restaurer_attente_devient_declenchee():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("porte", O, 10.0)  # attente jusqu'à 40
    assert m.etat is Etat.EN_ATTENTE
    r = redemarrer(m, 1000.0)
    assert r.etat is Etat.DECLENCHEE and r.echeance == 1180.0
    eff = r.demarrer(1000.0, {"porte": INC}, fin=1030.0)
    assert eff == [
        Sirene(True, 180),
        Evenement(
            "triggered", {"mode": "armed_away", "categorie": "intrusion", "capteur": "porte"}
        ),
    ]
    # Un second démarrage ne redéclenche pas.
    assert redemarrer(r, 1010.0).demarrer(1010.0, {"porte": INC}, fin=1040.0) == [
        Sirene(True, 170)
    ]


def test_restaurer_declenchee_relance_sirene_pour_le_reste():
    fen = capteur("fen", TypeCapteur.FENETRE)
    m = Machine(R, tableau(fen))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("fen", O, 10.0)  # sirène jusqu'à 190
    r = redemarrer(m, 100.0)
    assert r.etat is Etat.DECLENCHEE and r.echeance == 190.0
    assert r.demarrer(100.0, {"fen": INC}, fin=130.0) == [Sirene(True, 90)]


def test_restaurer_declenchee_echeance_passee_revient_au_mode():
    fen = capteur("fen", TypeCapteur.FENETRE)
    m = Machine(R, tableau(fen))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("fen", O, 10.0)  # sirène jusqu'à 190
    m.capteur("fen", F, 20.0)
    r = redemarrer(m, 1000.0)
    eff = r.demarrer(1000.0, {"fen": F}, fin=1030.0)
    assert eff == [Sirene(False), Evenement("rearmed", {"mode": "armed_away", "exclus": []})]
    assert r.etat is Etat.ABSENT
    assert r.prochaine_echeance() == 1030.0
    assert r.tic(1030.0) == []
    verifier_echeance(r, 1030.0)


def test_restaurer_declenchee_echeance_passee_porte_forcee_pendant_l_arret():
    """Le retour au mode n'exclut que les capteurs ouverts avant l'arrêt."""
    fen = capteur("fen", TypeCapteur.FENETRE)
    porte = capteur("porte", TypeCapteur.PORTE)
    vitre = capteur("vitre", TypeCapteur.FENETRE)
    m = Machine(R, tableau(fen, porte, vitre))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    m.capteur("fen", O, 10.0)  # sirène jusqu'à 190
    m.capteur("vitre", O, 20.0)  # toujours ouverte à l'arrêt
    r = redemarrer(m, 1000.0)
    eff = r.demarrer(1000.0, {"fen": F, "porte": O, "vitre": O}, fin=1030.0)
    assert eff == [
        Sirene(False),
        Evenement("rearmed", {"mode": "armed_away", "exclus": ["fen", "vitre"]}),
    ]
    eff = r.tic(1030.0)
    assert eff == [
        Evenement("pending", {"mode": "armed_away", "delai": 30, "capteur": "porte"})
    ]


def test_restaurer_panique_en_cours_relance_sirene():
    m = Machine(R, {})
    m.panique(0.0, par="bob")  # jusqu'à 180
    r = redemarrer(m, 100.0)
    assert r.demarrer(100.0, {}, fin=130.0) == [Sirene(True, 80)]
    assert r.tic(130.0) == []
    assert r.tic(180.0) == [Sirene(False)]
    assert r.etat is Etat.ARRETEE


def test_restaurer_panique_passee_revient_a_l_etat_d_avant():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    m.panique(10.0)  # jusqu'à 190
    r = redemarrer(m, 1000.0)
    assert r.demarrer(1000.0, {}, fin=1030.0) == []
    assert r.etat is Etat.DECLENCHEE
    assert r.tic(1030.0) == [Sirene(False)]
    assert r.etat is Etat.NUIT and r.mode is Mode.NUIT
    verifier_echeance(r, 1030.0)


def test_restaurer_incendie_en_cours_relance_sirene():
    fumee = capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True)
    m = Machine(R, tableau(fumee))
    m.capteur("fumee", O, 0.0)  # sirène incendie jusqu'à 180
    m.capteur("fumee", F, 5.0)
    r = redemarrer(m, 100.0)
    assert r.demarrer(100.0, {"fumee": F}, fin=130.0) == [Sirene(True, 80)]


def test_restaurer_capteur_disparu_ignore():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.NUIT, 0.0)
    m.panique(10.0)  # jusqu'à 190
    donnees = json.loads(json.dumps(m.instantane()))
    donnees["exclus"].append("vieux")
    donnees["declencheurs"].append("vieux")
    donnees["injoignables_depuis"]["vieux"] = 0.0
    donnees["reels"]["vieux"] = "ouvert"
    donnees["en_defaut"].append("vieux")
    donnees["permis"].append("vieux")
    donnees["pendant_panique"].append("vieux")
    r = Machine.restaurer(donnees, R, tableau(porte), 1000.0)
    assert "vieux" not in json.dumps(r.instantane())
    r.demarrer(1000.0, {"porte": F, "vieux": O}, fin=1030.0)
    assert r.tic(1030.0) == [Sirene(False)]  # fin de panique, sans KeyError
    assert r.tic(1030.0 + R.supervision) == []
    assert r.etat is Etat.NUIT and "vieux" not in r.etats


# ------------------------------------------------------------- stabilisation


def test_stabilisation_ignore_inconnu_vers_ouvert():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    r = redemarrer(m, 1000.0)
    assert r.demarrer(1000.0, {"porte": INC}, fin=1030.0) == []
    assert r.prochaine_echeance() == 1030.0
    assert r.capteur("porte", O, 1005.0) == []
    assert r.etat is Etat.ABSENT and r.etats["porte"] is O
    assert r.capteur("porte", F, 1010.0) == []
    assert r.tic(1029.0) == []
    assert r.tic(1030.0) == []  # refermée avant la fin : rien
    assert r.etat is Etat.ABSENT
    verifier_echeance(r, 1030.0)


def test_reevaluation_porte_ouverte_declenche_avec_delai():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"porte": INC}, fin=1030.0)
    assert r.capteur("porte", O, 1005.0) == []
    eff = r.tic(1030.0)
    assert eff == [
        Evenement("pending", {"mode": "armed_away", "delai": 30, "capteur": "porte"})
    ]
    assert r.etat is Etat.EN_ATTENTE and r.echeance == 1060.0
    verifier_echeance(r, 1030.0)


def test_reevaluation_porte_forcee_pendant_l_arret():
    """Porte restée ouverte depuis l'arrêt de HA, sans nouvel état réel."""
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"porte": O}, fin=1030.0)
    assert noms(r.tic(1030.0)) == ["pending"]


def test_reevaluation_fumee_active():
    fumee = capteur("fumee", TypeCapteur.ENVIRONNEMENT, incendie=True)
    fuite = capteur("fuite", TypeCapteur.ENVIRONNEMENT)
    m = Machine(R, tableau(fumee, fuite))
    assert m.demarrer(0.0, {"fumee": INC, "fuite": O}, fin=30.0) == []
    assert m.capteur("fumee", O, 10.0) == []
    eff = m.tic(30.0)
    assert eff == [
        Evenement("triggered", {"categorie": "fuite", "capteur": "fuite", "nom": "fuite"}),
        Sirene(True, 180),
        Evenement("triggered", {"categorie": "incendie", "capteur": "fumee", "nom": "fumee"}),
    ]
    assert m.etat is Etat.ARRETEE


def test_reevaluation_injoignable_supervision_depuis_la_fin():
    pir = capteur("pir", TypeCapteur.MOUVEMENT, si_injoignable=True)
    fen = capteur("fen", TypeCapteur.FENETRE)
    m = Machine(R, tableau(pir, fen))
    m.capteur("pir", INJ, 0.0)  # hors ligne depuis 0, sans défaut encore
    m.armer(Mode.ABSENT, 10.0, sans_delai=True)
    r = redemarrer(m, 5000.0)
    r.demarrer(5000.0, {"pir": INJ}, fin=5030.0)  # « fen » sans état connu
    assert r.tic(5030.0) == []  # le temps d'arrêt ne compte pas
    assert r.injoignables_depuis == {"pir": 5030.0, "fen": 5030.0}
    assert r.prochaine_echeance() == 5030.0 + R.supervision
    eff = r.tic(5030.0 + R.supervision)
    assert noms(eff) == ["sensor_fault", "pending", "sensor_fault"]


def test_reevaluation_capteur_revenu_retabli():
    pir = capteur("pir", TypeCapteur.MOUVEMENT)
    m = Machine(R, tableau(pir))
    m.capteur("pir", INJ, 0.0)
    m.tic(R.supervision)  # en défaut
    r = redemarrer(m, 5000.0)
    r.demarrer(5000.0, {"pir": INJ}, fin=5030.0)
    assert r.capteur("pir", F, 5010.0) == []  # pas d'événement pendant la stabilisation
    assert r.tic(5030.0) == [Evenement("sensor_restored", {"capteur": "pir", "nom": "pir"})]
    assert r.en_defaut == set() and r.injoignables_depuis == {}


def test_fin_de_marche_pendant_stabilisation_ouvert_permis():
    garage = capteur("garage", TypeCapteur.PORTE, ouvert_permis=True, marche_fermeture=False)
    m = Machine(R, tableau(garage))
    m.armer(Mode.ABSENT, 0.0)
    r = redemarrer(m, 1000.0)  # délai relancé jusqu'à 1060
    r.demarrer(1000.0, {"garage": F}, fin=1100.0)
    assert r.prochaine_echeance() == 1100.0
    assert r.tic(1060.0) == []  # gelée jusqu'à la fin de la stabilisation
    assert r.capteur("garage", O, 1070.0) == []
    eff = r.tic(1100.0)
    assert noms(eff) == ["armed"]  # le jeton « ouvert permis » n'est consommé qu'une fois
    assert r.etat is Etat.ABSENT
    verifier_echeance(r, 1100.0)


def test_reevaluation_ouvert_avant_arret_pas_d_activation():
    """Ruling 11 : ouvert avant l'arrêt et toujours ouvert, ce n'est pas une
    nouvelle activation (jeton « ouvert permis » déjà consommé)."""
    garage = capteur("garage", TypeCapteur.PORTE, ouvert_permis=True, marche_fermeture=False)
    m = Machine(R, tableau(garage))
    m.capteur("garage", O, 0.0)
    assert noms(m.armer(Mode.ABSENT, 1.0, sans_delai=True)) == ["armed"]  # jeton consommé
    r = redemarrer(m, 1000.0)
    assert r.demarrer(1000.0, {"garage": O}, fin=1030.0) == []
    assert r.tic(1030.0) == []
    assert r.etat is Etat.ABSENT
    assert r.capteur("garage", F, 1040.0) == []
    assert noms(r.capteur("garage", O, 1050.0)) == ["pending"]  # vraie réouverture


def test_reevaluation_ferme_avant_arret_puis_ouvert_declenche():
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.capteur("porte", F, 0.0)
    m.armer(Mode.ABSENT, 1.0, sans_delai=True)
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"porte": O}, fin=1030.0)
    assert noms(r.tic(1030.0)) == ["pending"]


def test_ouvert_avant_arret_ferme_puis_rouvert_pendant_stabilisation():
    """Ruling 12 : une fermeture pendant la stabilisation annule « déjà accepté »."""
    garage = capteur("garage", TypeCapteur.PORTE, ouvert_permis=True, marche_fermeture=False)
    m = Machine(R, tableau(garage))
    m.capteur("garage", O, 0.0)
    m.armer(Mode.ABSENT, 1.0, sans_delai=True)  # jeton consommé
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"garage": O}, fin=1030.0)
    assert r.capteur("garage", F, 1005.0) == []
    assert r.capteur("garage", O, 1010.0) == []
    assert noms(r.tic(1030.0)) == ["pending"]


def test_instantane_pendant_stabilisation_garde_les_etats_d_avant():
    """Ruling 12 : une porte forcée pendant le 1er arrêt n'est pas persistée
    comme acceptée par un instantané pris pendant la stabilisation."""
    porte = capteur("porte", TypeCapteur.PORTE)
    m = Machine(R, tableau(porte))
    m.capteur("porte", F, 0.0)
    m.armer(Mode.ABSENT, 1.0, sans_delai=True)
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"porte": O}, fin=1030.0)
    assert r.instantane()["reels"] == {"porte": "ferme"}
    r2 = redemarrer(r, 1010.0)
    r2.demarrer(1010.0, {"porte": O}, fin=1040.0)
    assert noms(r2.tic(1040.0)) == ["pending"]
    assert r2.instantane()["reels"] == {"porte": "ouvert"}  # réévaluée : état courant


def test_ouvert_permis_jeton_intact_consomme_par_fermeture_pendant_stabilisation():
    garage = capteur("garage", TypeCapteur.PORTE, ouvert_permis=True, marche_fermeture=False)
    m = Machine(R, tableau(garage))
    m.capteur("garage", F, 0.0)
    m.armer(Mode.ABSENT, 1.0, sans_delai=True)  # jeton intact
    r = redemarrer(m, 1000.0)
    r.demarrer(1000.0, {"garage": F}, fin=1030.0)
    r.capteur("garage", O, 1005.0)
    r.capteur("garage", F, 1010.0)  # fermeture : jeton consommé
    r.capteur("garage", O, 1015.0)
    assert noms(r.tic(1030.0)) == ["pending"]
