"""Tests de la machine d'états : modes, délais, marche, arrêt, panique, contrainte."""
from __future__ import annotations

from dataclasses import replace

from custom_components.alarm_management.const import OPTIONS_PAR_DEFAUT
from custom_components.alarm_management.machine import (
    Etat,
    Evenement,
    Machine,
    Mode,
    Reglages,
    Sirene,
)

R = Reglages.depuis_options(OPTIONS_PAR_DEFAUT)


def test_marche_absent_avec_delai():
    m = Machine(R, {})
    eff = m.armer(Mode.ABSENT, 1000.0, par="Stéphane")
    assert m.etat is Etat.MISE_EN_MARCHE and m.echeance == 1060.0
    assert Evenement("arming", {"mode": "armed_away", "delai": 60, "par": "Stéphane"}) in eff
    assert m.tic(1059.9) == [] and m.etat is Etat.MISE_EN_MARCHE
    eff = m.tic(1060.0)
    assert m.etat is Etat.ABSENT and any(e.nom == "armed" for e in eff)


def test_marche_nuit_sans_delai_directe():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    assert m.etat is Etat.NUIT and m.echeance is None


def test_sans_delai_et_passer_delai():
    m = Machine(R, {})
    m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    assert m.etat is Etat.ABSENT
    m2 = Machine(R, {})
    m2.armer(Mode.VACANCES, 0.0)
    m2.passer_delai(5.0)
    assert m2.etat is Etat.VACANCES


def test_mode_desactive_refuse():
    r = replace(R, modes={**R.modes, Mode.VACANCES: replace(R.modes[Mode.VACANCES], actif=False)})
    m = Machine(r, {})
    eff = m.armer(Mode.VACANCES, 0.0)
    assert m.etat is Etat.ARRETEE
    assert Evenement(
        "failed_to_arm",
        {"mode": "armed_vacation", "raison": "mode_inactif", "capteurs": []},
    ) in eff


def test_arret_depuis_tout_etat():
    for preparer in (lambda m: m.armer(Mode.ABSENT, 0.0), lambda m: m.armer(Mode.NUIT, 0.0)):
        m = Machine(R, {})
        preparer(m)
        eff = m.desarmer(10.0, par="Béatrice")
        assert m.etat is Etat.ARRETEE and m.par == "Béatrice"
        assert any(isinstance(e, Evenement) and e.nom == "disarmed" for e in eff)


def test_tout_arret_coupe_la_sirene_meme_deja_arretee():
    """Ruling 32 : chaque arrêt accepté coupe la sirène (idempotent, Ruling 18c),
    même depuis l'arrêt : un second arrêt recoupe une sirène restée allumée."""
    m = Machine(R, {})
    m.panique(0.0)
    assert Sirene(False) in m.desarmer(1.0, par="Béatrice")
    eff = m.desarmer(2.0, par="Béatrice")
    assert eff[0] == Sirene(False) and [e.nom for e in eff[1:]] == ["disarmed"]
    # Arrêt sans sirène en cours, normal ou sous contrainte : même coupure.
    m.armer(Mode.NUIT, 3.0)
    assert Sirene(False) in m.desarmer(4.0)
    m.armer(Mode.NUIT, 5.0)
    assert Sirene(False) in m.desarmer(6.0, contrainte=True)


def test_panique_depuis_arret_revient_a_l_arret():
    m = Machine(R, {})
    eff = m.panique(0.0, par="clavier")
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    eff = m.tic(180.0)
    assert m.etat is Etat.ARRETEE and Sirene(False) in eff


def test_panique_en_marche_revient_au_mode():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    m.panique(1.0)
    m.tic(181.0)
    assert m.etat is Etat.NUIT


def test_contrainte_arrete_et_emet_duress_seulement():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    eff = m.desarmer(5.0, par="Stéphane", contrainte=True)
    assert m.etat is Etat.ARRETEE
    noms = [e.nom for e in eff if isinstance(e, Evenement)]
    assert noms == ["disarmed", "duress"]


def test_arret_coupe_la_panique():
    m = Machine(R, {})
    m.panique(0.0)
    eff = m.desarmer(10.0, par="Béatrice")
    assert m.etat is Etat.ARRETEE and m.echeance is None
    assert Sirene(False) in eff


def test_panique_pendant_la_mise_en_marche_ne_marche_pas_la_maison():
    m = Machine(R, {})
    m.armer(Mode.ABSENT, 0.0)  # échéance 60
    m.panique(10.0)
    m.tic(190.0)  # fin de panique, l'échéance de marche est dépassée
    assert m.etat is Etat.ABSENT  # la mise en marche demandée aboutit, pas plus
    assert m.mode is Mode.ABSENT


def test_prochaine_echeance():
    m = Machine(R, {})
    assert m.prochaine_echeance() is None
    m.armer(Mode.ABSENT, 100.0)
    assert m.prochaine_echeance() == 160.0


def test_armer_hors_arret_refuse_etat_incompatible():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    eff = m.armer(Mode.ABSENT, 1.0)
    assert m.etat is Etat.NUIT
    assert eff == [
        Evenement(
            "failed_to_arm",
            {"mode": "armed_away", "raison": "etat_incompatible", "capteurs": []},
        )
    ]


def test_duress_porte_l_auteur():
    m = Machine(R, {})
    m.armer(Mode.NUIT, 0.0)
    eff = m.desarmer(5.0, par="Stéphane", contrainte=True)
    assert Evenement("duress", {"par": "Stéphane"}) in eff


def test_seconde_panique_ignoree():
    m = Machine(R, {})
    m.panique(0.0, par="clavier")
    assert m.panique(10.0, par="panneau") == []
    assert m.par == "clavier" and m.prochaine_echeance() == 180.0
    m.tic(180.0)
    assert m.etat is Etat.ARRETEE


def test_panique_pendant_la_mise_en_marche_garde_l_auteur():
    m = Machine(R, {})
    m.armer(Mode.ABSENT, 0.0, par="A")
    m.panique(10.0, par="B")
    eff = m.tic(190.0)
    armed = next(e for e in eff if isinstance(e, Evenement) and e.nom == "armed")
    assert armed.donnees["par"] == "A" and m.par == "A"
