"""Machine d'états pure d'Alarm Management (aucune dépendance à Home Assistant).

La machine ne connaît ni l'horloge ni les minuteries : chaque méthode reçoit
``maintenant`` (secondes epoch) et renvoie la liste des effets à appliquer par
la couche HA (``centrale.py``). La couche HA programme un réveil à
``prochaine_echeance()`` et appelle ``tic()`` ; après ``tic(t)``, la prochaine
échéance est toujours absente ou postérieure à ``t``.

Au redémarrage, ``Machine.restaurer(instantane(), ...)`` reprend l'état
persisté, puis ``demarrer()`` ouvre la stabilisation (spec § 5.11).

Effets
------
* ``Sirene(marche, duree)`` : allumer (avec durée) ou couper la sirène.
* ``Evenement(nom, donnees)`` : événement métier. Charges utiles :

  ======================  =====================================================
  ``arming``              ``{"mode", "delai", "par"}``
  ``armed``               ``{"mode", "par", "exclus"}``
  ``failed_to_arm``       ``{"mode", "raison", "capteurs"}``
  ``disarmed``            ``{"par"}``
  ``duress``              ``{"par"}`` (masqué par la couche HA, § 5.4)
  ``panic``               ``{"par"}``
  ``pending``             ``{"mode", "delai", "capteur"}``
  ``triggered``           intrusion : ``{"mode", "categorie": "intrusion",
                          "capteur"}`` ; toujours actif : ``{"categorie":
                          "incendie" | "fuite", "capteur", "nom"}``
  ``rearmed``             ``{"mode", "exclus"}``
  ``sensor_fault``        ``{"capteur", "nom"}``
  ``sensor_restored``     ``{"capteur", "nom"}``
  ``group_first``         ``{"groupe", "capteur"}``
  ======================  =====================================================
"""
from __future__ import annotations

import math
from collections.abc import Mapping
from dataclasses import dataclass
from enum import StrEnum
from typing import Any

EV_ARMED = "armed"
EV_ARMING = "arming"
EV_DISARMED = "disarmed"
EV_FAILED_TO_ARM = "failed_to_arm"
EV_PENDING = "pending"
EV_TRIGGERED = "triggered"
EV_PANIC = "panic"
EV_DURESS = "duress"
EV_SENSOR_FAULT = "sensor_fault"
EV_SENSOR_RESTORED = "sensor_restored"
EV_GROUP_FIRST = "group_first"
EV_REARMED = "rearmed"

ANTI_REBOND = 5  # secondes sans réouverture pour la marche à la fermeture


class Etat(StrEnum):
    """États de la centrale (ceux de ``alarm_control_panel``)."""

    ARRETEE = "disarmed"
    MISE_EN_MARCHE = "arming"
    ABSENT = "armed_away"
    NUIT = "armed_night"
    VACANCES = "armed_vacation"
    EN_ATTENTE = "pending"
    DECLENCHEE = "triggered"


class Mode(StrEnum):
    """Modes de marche, de mêmes valeurs que les états armés."""

    ABSENT = "armed_away"
    NUIT = "armed_night"
    VACANCES = "armed_vacation"


class TypeCapteur(StrEnum):
    """Types de capteur (spec § 5.3)."""

    PORTE = "porte"
    FENETRE = "fenetre"
    MOUVEMENT = "mouvement"
    SABOTAGE = "sabotage"
    ENVIRONNEMENT = "environnement"


class EtatCapteur(StrEnum):
    """État normalisé d'un capteur (``capteurs.normaliser``, tâche 8)."""

    OUVERT = "ouvert"
    FERME = "ferme"
    INJOIGNABLE = "injoignable"
    INCONNU = "inconnu"


_HORS_LIGNE = frozenset({EtatCapteur.INJOIGNABLE, EtatCapteur.INCONNU})


@dataclass(frozen=True)
class Capteur:
    """Capteur configuré (sous-entrée ``capteur``) et ses options."""

    ident: str  # identifiant de la sous-entrée
    nom: str
    type: TypeCapteur
    modes: frozenset[Mode] = frozenset()
    delai_sortie: bool = False
    delai_entree: bool = False
    delai_entree_propre: int | None = None
    toujours_actif: bool = False
    ouvert_permis: bool = False
    marche_fermeture: bool = False
    exclusion_auto: frozenset[Mode] = frozenset()
    si_injoignable: bool = False
    groupe: str | None = None
    # Vrai pour un capteur d'environnement smoke, gas, carbon_monoxide ou
    # heat ; calculé par la configuration (tâche 6).
    incendie: bool = False


_TOUS_LES_MODES = frozenset(Mode)

# Défauts par type (spec § 5.3, repris d'Alarmo).
DEFAUTS_PAR_TYPE: dict[TypeCapteur, dict[str, Any]] = {
    TypeCapteur.PORTE: {
        "modes": _TOUS_LES_MODES,
        "delai_sortie": False,
        "delai_entree": True,
        "toujours_actif": False,
        "marche_fermeture": True,
    },
    TypeCapteur.FENETRE: {
        "modes": _TOUS_LES_MODES,
        "delai_sortie": False,
        "delai_entree": False,
        "toujours_actif": False,
        "marche_fermeture": False,
    },
    TypeCapteur.MOUVEMENT: {
        "modes": frozenset({Mode.ABSENT, Mode.VACANCES}),
        "delai_sortie": True,
        "delai_entree": True,
        "toujours_actif": False,
        "marche_fermeture": False,
    },
    TypeCapteur.SABOTAGE: {
        "modes": _TOUS_LES_MODES,
        "delai_sortie": False,
        "delai_entree": False,
        "toujours_actif": False,
        "marche_fermeture": False,
    },
    TypeCapteur.ENVIRONNEMENT: {
        "modes": frozenset(),
        "delai_sortie": False,
        "delai_entree": False,
        "toujours_actif": True,
        "marche_fermeture": False,
    },
}


@dataclass(frozen=True)
class ReglagesMode:
    """Réglages d'un mode (délais et durée de sirène en secondes)."""

    actif: bool
    delai_sortie: int
    delai_entree: int
    duree_sirene: int


@dataclass(frozen=True)
class Reglages:
    """Réglages de la machine, tirés des options de l'entrée."""

    modes: dict[Mode, ReglagesMode]
    duree_panique: int
    supervision: int  # secondes
    fenetre_groupe: int
    rodage: bool

    @classmethod
    def depuis_options(cls, options: Mapping[str, Any]) -> Reglages:
        """Construit les réglages depuis la structure d'options (const.py)."""
        modes = {
            Mode(cle): ReglagesMode(
                actif=bool(m["actif"]),
                delai_sortie=int(m["delai_sortie"]),
                delai_entree=int(m["delai_entree"]),
                duree_sirene=int(m["duree_sirene"]),
            )
            for cle, m in options["modes"].items()
        }
        return cls(
            modes=modes,
            duree_panique=int(options["duree_panique"]),
            supervision=int(options["supervision_minutes"]) * 60,
            fenetre_groupe=int(options["fenetre_groupe"]),
            rodage=bool(options["rodage"]),
        )


@dataclass(frozen=True)
class Sirene:
    """Effet : allumer (``marche`` et ``duree``) ou couper la sirène."""

    marche: bool
    duree: int | None = None


@dataclass(frozen=True)
class Evenement:
    """Effet : événement métier à publier."""

    nom: str
    donnees: dict


Effet = Sirene | Evenement

_ETAT_DU_MODE = {
    Mode.ABSENT: Etat.ABSENT,
    Mode.NUIT: Etat.NUIT,
    Mode.VACANCES: Etat.VACANCES,
}
_ETATS_ARMES = frozenset(_ETAT_DU_MODE.values())


def _valeur(mode: Mode | None) -> str | None:
    return None if mode is None else mode.value


def _mode(valeur: str | None) -> Mode | None:
    return None if valeur is None else Mode(valeur)


class Machine:
    """Machine d'états de la centrale."""

    def __init__(self, reglages: Reglages, capteurs: Mapping[str, Capteur]) -> None:
        self.reglages = reglages
        self.capteurs = capteurs
        self.etat: Etat = Etat.ARRETEE
        self.mode: Mode | None = None
        self.echeance: float | None = None
        self.par: str | None = None
        self.exclus: set[str] = set()
        self.declencheurs: list[str] = []
        # Dernier état connu de chaque capteur.
        self.etats: dict[str, EtatCapteur] = {}
        # Dernier état réel (ouvert ou fermé) : un retour en ligne n'est ni une
        # ouverture ni une fermeture.
        self._reels: dict[str, EtatCapteur] = {}
        # Début de la période injoignable / inconnue en cours, par capteur.
        self.injoignables_depuis: dict[str, float] = {}
        # Capteurs dont le défaut (sensor_fault) a été signalé.
        self.en_defaut: set[str] = set()
        # État mémorisé pendant une panique : (état, mode, échéance, auteur).
        self._avant_panique: (
            tuple[Etat, Mode | None, float | None, str | None] | None
        ) = None
        # Fin de l'anti-rebond « marche à la fermeture ».
        self._fin_rebond: float | None = None
        # Fin de la sirène incendie (capteur toujours actif).
        self._fin_incendie: float | None = None
        # Capteurs « ouvert permis » dont la 1re activation sera ignorée.
        self._permis: set[str] = set()
        # Capteurs activés pendant une panique, réévalués à sa fin.
        self._pendant_panique: set[str] = set()
        # Groupes ouverts : groupe -> (1er capteur, instant de son activation).
        self._groupes: dict[str, tuple[str, float]] = {}
        # Fin de la stabilisation au démarrage ; ``None`` hors stabilisation.
        self._fin_stabilisation: float | None = None
        # Attente interrompue par un redémarrage, déclenchée par ``demarrer``.
        self._attente_interrompue = False
        # Capteurs dont le dernier état réel persisté était ouvert et qui ne se
        # sont pas fermés depuis (``demarrer``, jusqu'à la réévaluation).
        self._ouverts_avant_arret: set[str] = set()
        # États réels d'avant ``demarrer`` : un instantané pris pendant la
        # stabilisation ne persiste pas des états encore non évalués.
        self._reels_avant_demarrage: dict[str, EtatCapteur] | None = None

    # ------------------------------------------------------------ persistance

    def instantane(self) -> dict[str, Any]:
        """État à persister, en JSON pur (spec § 5.11).

        L'anti-rebond et les groupes ouverts, fenêtres courtes, ne sont pas
        conservés.
        """
        avant = self._avant_panique
        reels = self._reels if self._reels_avant_demarrage is None else self._reels_avant_demarrage
        return {
            "etat": self.etat.value,
            "mode": _valeur(self.mode),
            "echeance": self.echeance,
            "par": self.par,
            "exclus": sorted(self.exclus),
            "declencheurs": list(self.declencheurs),
            "avant_panique": None
            if avant is None
            else {
                "etat": avant[0].value,
                "mode": _valeur(avant[1]),
                "echeance": avant[2],
                "par": avant[3],
            },
            "injoignables_depuis": dict(self.injoignables_depuis),
            "reels": {ident: etat.value for ident, etat in sorted(reels.items())},
            "en_defaut": sorted(self.en_defaut),
            "permis": sorted(self._permis),
            "pendant_panique": sorted(self._pendant_panique),
            "fin_incendie": self._fin_incendie,
        }

    @classmethod
    def restaurer(
        cls,
        donnees: Mapping[str, Any],
        reglages: Reglages,
        capteurs: Mapping[str, Capteur],
        maintenant: float,
    ) -> Machine:
        """Machine reprise d'un ``instantane()`` au redémarrage (spec § 5.11).

        Un mode armé est restauré ; une mise en marche reprend son délai de
        sortie en entier ; une attente devient un déclenchement (sirène et
        événement émis par ``demarrer``) ; un déclenchement ou une panique
        gardent leur échéance (une échéance passée est traitée par ``demarrer``
        pour un déclenchement, à la fin de la stabilisation pour une panique).
        Un capteur disparu de la configuration est ignoré partout.
        """
        m = cls(reglages, capteurs)

        def connus(idents: list[str]) -> set[str]:
            return {i for i in idents if i in capteurs}

        m.etat = Etat(donnees["etat"])
        m.mode = _mode(donnees["mode"])
        m.echeance = donnees["echeance"]
        m.par = donnees["par"]
        m.exclus = connus(donnees["exclus"])
        m.declencheurs = [i for i in donnees["declencheurs"] if i in capteurs]
        if (avant := donnees["avant_panique"]) is not None:
            m._avant_panique = (
                Etat(avant["etat"]),
                _mode(avant["mode"]),
                avant["echeance"],
                avant["par"],
            )
        m.injoignables_depuis = {
            i: t for i, t in donnees["injoignables_depuis"].items() if i in capteurs
        }
        m._reels = {i: EtatCapteur(e) for i, e in donnees["reels"].items() if i in capteurs}
        m.en_defaut = connus(donnees["en_defaut"])
        m._permis = connus(donnees["permis"])
        m._pendant_panique = connus(donnees["pendant_panique"])
        m._fin_incendie = donnees["fin_incendie"]

        if m.etat is Etat.MISE_EN_MARCHE:
            assert m.mode is not None
            m.echeance = maintenant + reglages.modes[m.mode].delai_sortie
        elif m.etat is Etat.EN_ATTENTE:
            assert m.mode is not None
            m.etat = Etat.DECLENCHEE
            m.echeance = maintenant + reglages.modes[m.mode].duree_sirene
            m._attente_interrompue = True
        return m

    def demarrer(
        self, maintenant: float, etats: Mapping[str, EtatCapteur], *, fin: float
    ) -> list[Effet]:
        """Démarrage : stabilisation jusqu'à ``fin`` (spec § 5.11).

        Relance la sirène d'un déclenchement, d'une panique ou d'un incendie
        encore en cours ; un déclenchement dont la sirène a fini pendant l'arrêt
        revient au mode, avant l'enregistrement des nouveaux états : seuls les
        capteurs ouverts avant l'arrêt sont exclus. Jusqu'à ``fin`` la machine
        est gelée : un capteur met à jour son état connu sans rien décider et
        ``tic`` n'agit pas ; à ``fin``, tous les capteurs sont réévalués, puis
        les échéances passées sont traitées.
        """
        if self._attente_interrompue:
            self._attente_interrompue = False
            dernier = self.declencheurs[-1] if self.declencheurs else None
            effets = self._declencher(dernier, maintenant)
        elif (
            self.etat is Etat.DECLENCHEE
            and self._avant_panique is None
            and self.echeance is not None
            and maintenant >= self.echeance
        ):
            effets = self._rearmer(maintenant)
        else:
            relais = self._relais_sirene(maintenant)
            effets = [] if relais == [Sirene(False)] else relais
        self._reels_avant_demarrage = dict(self._reels)
        self._ouverts_avant_arret = {
            i for i, e in self._reels.items() if e is EtatCapteur.OUVERT
        }
        for ident, etat in etats.items():
            if ident in self.capteurs:
                self._noter_pendant_stabilisation(ident, etat)
        self._fin_stabilisation = fin
        return effets

    def _reevaluer(self, maintenant: float) -> list[Effet]:
        """Fin de stabilisation : réévalue tous les capteurs selon leurs règles.

        Un capteur hors ligne (ou sans état connu) relève de la supervision à
        partir de ``maintenant`` : le temps d'arrêt de HA ne compte pas. Un
        capteur actif suit les règles normales d'activation (délai d'entrée,
        exclusions, jeton « ouvert permis », panique) ; un toujours actif
        ouvert ouvre son alerte.

        Hors mise en marche, un capteur ouvert avant l'arrêt et toujours ouvert
        n'est pas une nouvelle activation : il avait été accepté ouvert (sauf
        « déclencher si injoignable » en défaut, traité comme avant).
        """
        effets: list[Effet] = []
        for ident in sorted(self.capteurs):
            c = self.capteurs[ident]
            if self.etats.get(ident, EtatCapteur.INCONNU) in _HORS_LIGNE:
                if ident not in self.en_defaut:
                    self.injoignables_depuis[ident] = maintenant
            else:
                effets += self._en_ligne(c)
            reel_ouvert = self._reels.get(ident) is EtatCapteur.OUVERT
            if c.toujours_actif:
                actif = reel_ouvert
            else:
                deja_accepte = (
                    reel_ouvert
                    and ident in self._ouverts_avant_arret
                    and self.etat is not Etat.MISE_EN_MARCHE
                    and not (c.si_injoignable and ident in self.en_defaut)
                )
                actif = self._ouvert(ident) and not deja_accepte
            if actif:
                effets += self._activation(c, maintenant)
        self._ouverts_avant_arret = set()
        self._reels_avant_demarrage = None
        return effets

    # ------------------------------------------------------------------ marche

    def armer(
        self,
        mode: Mode,
        maintenant: float,
        *,
        par: str | None = None,
        forcer: bool = False,
        sans_delai: bool = False,
    ) -> list[Effet]:
        """Met en marche dans ``mode`` (avec délai de sortie sauf ``sans_delai``).

        ``forcer`` exclut jusqu'à l'arrêt les capteurs ouverts qui auraient
        empêché la marche ; un capteur ouvert à « exclusion automatique » pour
        ce mode est exclu dans tous les cas. Sans délai de sortie effectif, une
        porte ouverte bloque la marche (``pret``).
        """
        reglage = self.reglages.modes.get(mode)
        if reglage is None or not reglage.actif:
            return [self._refus(mode, "mode_inactif", [])]
        if self.etat is not Etat.ARRETEE:
            return [self._refus(mode, "etat_incompatible", [])]
        bloquants = self.pret(mode, sans_delai=sans_delai)
        if bloquants and not forcer:
            return [self._refus(mode, "capteurs_ouverts", bloquants)]

        self.exclus |= set(bloquants)
        self.exclus |= {
            c.ident
            for c in self._surveilles(mode)
            if mode in c.exclusion_auto and self._ouvert(c.ident)
        }
        self.mode = mode
        self.par = par
        delai = 0 if sans_delai else reglage.delai_sortie
        if delai <= 0:
            return self._finir_marche(maintenant)
        self.etat = Etat.MISE_EN_MARCHE
        self.echeance = maintenant + delai
        return [Evenement(EV_ARMING, {"mode": mode.value, "delai": delai, "par": par})]

    def pret(self, mode: Mode, *, sans_delai: bool = False) -> list[str]:
        """Capteurs ouverts qui empêcheraient la marche dans ``mode`` (vide = prête).

        Un capteur exclu à la main n'empêche pas la marche. Un capteur « délai
        de sortie » ou « marche à la fermeture » ouvert ne l'empêche que s'il
        n'y a pas de délai de sortie (mode à 0 s ou ``sans_delai``) : la marche
        serait aussitôt acquise, porte ouverte, et l'attente suivrait.
        """
        reglage = self.reglages.modes.get(mode)
        immediat = sans_delai or reglage is None or reglage.delai_sortie <= 0
        return sorted(
            c.ident
            for c in self._surveilles(mode)
            if self._ouvert(c.ident)
            and c.ident not in self.exclus
            and (immediat or not (c.delai_sortie or c.marche_fermeture))
            and not c.ouvert_permis
            and mode not in c.exclusion_auto
        )

    def _surveilles(self, mode: Mode) -> list[Capteur]:
        """Capteurs d'intrusion surveillés dans ``mode``."""
        return [
            c for c in self.capteurs.values() if mode in c.modes and not c.toujours_actif
        ]

    def _ouvert(self, ident: str) -> bool:
        """Capteur actif : dernier état réel ouvert (même s'il est hors ligne
        depuis), ou « déclencher si injoignable » et en défaut de supervision."""
        if self._reels.get(ident) is EtatCapteur.OUVERT:
            return True
        c = self.capteurs.get(ident)
        return c is not None and c.si_injoignable and ident in self.en_defaut

    def _refus(self, mode: Mode, raison: str, capteurs: list[str]) -> Evenement:
        return Evenement(
            EV_FAILED_TO_ARM,
            {"mode": mode.value, "raison": raison, "capteurs": capteurs},
        )

    def _finir_marche(self, maintenant: float) -> list[Effet]:
        """Passe à l'état armé du mode choisi, puis réévalue les capteurs ouverts.

        Un capteur surveillé encore ouvert est exclu s'il a « exclusion
        automatique » pour ce mode, sinon il suit les règles normales (attente
        ou déclenchement) ; un « ouvert permis » ouvert consomme ainsi son jeton.
        """
        mode = self.mode
        assert mode is not None
        self.etat = _ETAT_DU_MODE[mode]
        self.echeance = None
        self._fin_rebond = None
        self._permis = {c.ident for c in self._surveilles(mode) if c.ouvert_permis}
        ouverts = sorted(
            (
                c
                for c in self._surveilles(mode)
                if self._ouvert(c.ident) and c.ident not in self.exclus
            ),
            key=lambda c: c.ident,
        )
        self.exclus |= {c.ident for c in ouverts if mode in c.exclusion_auto}
        effets: list[Effet] = [
            Evenement(
                EV_ARMED,
                {"mode": mode.value, "par": self.par, "exclus": sorted(self.exclus)},
            )
        ]
        for c in ouverts:
            if c.ident not in self.exclus:
                effets += self._activation(c, maintenant)
        return effets

    # ------------------------------------------------------------------- arrêt

    def desarmer(
        self,
        maintenant: float,
        *,
        par: str | None = None,
        contrainte: bool = False,
    ) -> list[Effet]:
        """Arrête depuis n'importe quel état ; ``contrainte`` ajoute l'événement duress.

        Un arrêt coupe toute sirène en cours, incendie compris.
        """
        sirene_en_cours = self.sirene_en_cours
        self.etat = Etat.ARRETEE
        self.mode = None
        self.echeance = None
        self.par = par
        self.exclus = set()
        self.declencheurs = []
        self._avant_panique = None
        self._fin_rebond = None
        self._fin_incendie = None
        self._permis = set()
        self._pendant_panique = set()
        self._groupes = {}
        effets: list[Effet] = []
        if sirene_en_cours:
            effets.append(Sirene(False))
        effets.append(Evenement(EV_DISARMED, {"par": par}))
        if contrainte:
            effets.append(Evenement(EV_DURESS, {"par": par}))
        return effets

    @property
    def sirene_en_cours(self) -> bool:
        """Vrai si une cause de sirène court (déclenchement, panique, incendie)."""
        return self.etat is Etat.DECLENCHEE or self._fin_incendie is not None

    # --------------------------------------------------------------- exclusion

    def exclure(self, ident: str, exclure: bool, maintenant: float) -> list[Effet]:
        """Exclusion manuelle d'un capteur, dans tout état, gardée jusqu'à l'arrêt.

        Réintégrer, en marche, un capteur surveillé encore actif suit les
        règles normales d'activation (attente, déclenchement, panique) ; pendant
        la mise en marche, la fin de la marche le réévalue ; pendant la
        stabilisation, la réévaluation de fin s'en charge. Un capteur toujours
        actif n'est pas réévalué (pas de nouvelle alerte technique).
        """
        c = self.capteurs.get(ident)
        if c is None:
            return []
        if exclure:
            self.exclus.add(ident)
            return []
        if ident not in self.exclus:
            return []
        self.exclus.discard(ident)
        if (
            self._fin_stabilisation is not None
            or c.toujours_actif
            or self.etat in (Etat.ARRETEE, Etat.MISE_EN_MARCHE)
            or not self._ouvert(ident)
        ):
            return []
        return self._activation(c, maintenant)

    # ----------------------------------------------------------------- panique

    def panique(self, maintenant: float, *, par: str | None = None) -> list[Effet]:
        """Déclenche la sirène de panique, quel que soit l'état."""
        if self._avant_panique is not None:
            return []  # déjà en panique
        self._avant_panique = (self.etat, self.mode, self.echeance, self.par)
        self.etat = Etat.DECLENCHEE
        self.par = par
        self.echeance = maintenant + self.reglages.duree_panique
        return [
            Sirene(True, self.reglages.duree_panique),
            Evenement(EV_PANIC, {"par": par}),
        ]

    def _fin_panique(self, maintenant: float) -> list[Effet]:
        """Retour à l'état d'avant ; une panique ne met jamais la maison en marche.

        Une marche, une attente ou un déclenchement interrompus reprennent leur
        cours, même si leur échéance est passée pendant la panique.
        """
        assert self._avant_panique is not None
        self.etat, self.mode, self.echeance, self.par = self._avant_panique
        self._avant_panique = None
        suite: list[Effet] = []
        # Capteurs activés pendant la panique et toujours actifs : règles normales.
        for ident in sorted(self._pendant_panique):
            c = self.capteurs[ident]
            if self._ouvert(ident):
                suite += self._activation(c, maintenant)
        self._pendant_panique = set()
        suite += self._echeance_principale(maintenant)
        if any(isinstance(e, Sirene) for e in suite):
            return suite  # la suite a déjà réglé la sirène
        return self._relais_sirene(maintenant) + suite

    # ----------------------------------------------------------------- capteurs

    def capteur(self, ident: str, etat: EtatCapteur, maintenant: float) -> list[Effet]:
        """Traite un changement d'état de capteur."""
        c = self.capteurs.get(ident)
        precedent = self.etats.get(ident)
        if c is None or etat is precedent:
            return []
        if self._fin_stabilisation is not None:
            self._noter_pendant_stabilisation(ident, etat)
            return []  # rien n'est décidé avant la fin de la stabilisation
        reel = self._reels.get(ident)
        self._noter(ident, etat)

        # Supervision : période hors ligne continue.
        effets: list[Effet] = []
        if etat in _HORS_LIGNE:
            self.injoignables_depuis.setdefault(ident, maintenant)
        else:
            effets += self._en_ligne(c)

        # Seules comptent les vraies transitions entre ouvert et fermé : un
        # retour en ligne dans l'état réel précédent n'est ni une ouverture ni
        # une fermeture. « Déclencher si injoignable » passe par la supervision.
        if etat is EtatCapteur.OUVERT and reel is not EtatCapteur.OUVERT:
            effets += self._activation(c, maintenant)
        elif etat is EtatCapteur.FERME and reel is EtatCapteur.OUVERT:
            effets += self._fermeture(c, maintenant)
        return effets

    def _noter(self, ident: str, etat: EtatCapteur) -> None:
        """Met à jour l'état connu et, s'il est réel, le dernier état réel."""
        self.etats[ident] = etat
        if etat in (EtatCapteur.OUVERT, EtatCapteur.FERME):
            self._reels[ident] = etat

    def _noter_pendant_stabilisation(self, ident: str, etat: EtatCapteur) -> None:
        """Stabilisation : état connu seulement. Une vraie fermeture retire le
        capteur des « ouverts avant l'arrêt » et consomme son jeton « ouvert
        permis », comme ``_fermeture`` hors stabilisation."""
        reel = self._reels.get(ident)
        self._noter(ident, etat)
        if etat is EtatCapteur.FERME and reel is EtatCapteur.OUVERT:
            self._ouverts_avant_arret.discard(ident)
            self._permis.discard(ident)

    def _en_ligne(self, c: Capteur) -> list[Effet]:
        """Capteur en ligne : fin de la période hors ligne, défaut rétabli."""
        self.injoignables_depuis.pop(c.ident, None)
        if c.ident not in self.en_defaut:
            return []
        self.en_defaut.discard(c.ident)
        return [Evenement(EV_SENSOR_RESTORED, {"capteur": c.ident, "nom": c.nom})]

    def _fermeture(self, c: Capteur, maintenant: float) -> list[Effet]:
        """Fermeture : lance l'anti-rebond, consomme le jeton « ouvert permis »."""
        self._permis.discard(c.ident)
        if self.etat is Etat.MISE_EN_MARCHE and c.marche_fermeture:
            self._fin_rebond = maintenant + ANTI_REBOND
        return []

    def _activation(self, c: Capteur, maintenant: float) -> list[Effet]:
        """Activation d'un capteur (ouverture, ou injoignable avec l'option)."""
        if c.toujours_actif:
            return self._alerte_technique(c, maintenant)
        if self._avant_panique is not None:
            self._pendant_panique.add(c.ident)  # réévalué à la fin de la panique
            return []
        if self.etat is Etat.ARRETEE:
            return []
        assert self.mode is not None
        if self.mode not in c.modes or c.ident in self.exclus:
            return []
        if self.etat is Etat.DECLENCHEE:
            self.declencheurs.append(c.ident)  # la sirène sonne déjà
            return []
        if self.etat is Etat.MISE_EN_MARCHE:
            if c.marche_fermeture:
                self._fin_rebond = None  # réouverture : l'anti-rebond repart à zéro
                return []
            if c.delai_sortie or c.ouvert_permis:
                return []  # réévalué à la fin de la marche
        elif c.ident in self._permis:
            self._permis.discard(c.ident)
            return []  # 1re activation après la marche : ignorée
        if c.groupe is not None:
            premier = self._groupes.get(c.groupe)
            if (
                premier is None
                or premier[0] == c.ident
                or maintenant >= premier[1] + self.reglages.fenetre_groupe
            ):
                self._groupes[c.groupe] = (c.ident, maintenant)
                return [Evenement(EV_GROUP_FIRST, {"groupe": c.groupe, "capteur": c.ident})]
            del self._groupes[c.groupe]  # second capteur du groupe : règles normales

        if c.delai_entree and self.etat is not Etat.MISE_EN_MARCHE:
            if self.etat is Etat.EN_ATTENTE:
                self.declencheurs.append(c.ident)
                return []  # l'attente en cours continue
            delai = (
                c.delai_entree_propre
                if c.delai_entree_propre is not None
                else self.reglages.modes[self.mode].delai_entree
            )
            self.declencheurs.append(c.ident)
            self.etat = Etat.EN_ATTENTE
            self.echeance = maintenant + delai
            return [
                Evenement(
                    EV_PENDING,
                    {"mode": self.mode.value, "delai": delai, "capteur": c.ident},
                )
            ]
        self.declencheurs.append(c.ident)
        return self._declencher(c.ident, maintenant)

    def _declencher(self, ident: str | None, maintenant: float) -> list[Effet]:
        """Passe en ``triggered`` : sirène pour la durée du mode."""
        assert self.mode is not None
        duree = self.reglages.modes[self.mode].duree_sirene
        self.etat = Etat.DECLENCHEE
        self.echeance = maintenant + duree
        return [
            Sirene(True, duree),
            Evenement(
                EV_TRIGGERED,
                {"mode": self.mode.value, "categorie": "intrusion", "capteur": ident},
            ),
        ]

    def _rearmer(self, maintenant: float) -> list[Effet]:
        """Fin de sirène : retour au mode armé, capteurs encore ouverts exclus."""
        assert self.mode is not None
        self.exclus |= {c.ident for c in self._surveilles(self.mode) if self._ouvert(c.ident)}
        self.etat = _ETAT_DU_MODE[self.mode]
        self.echeance = None
        return self._relais_sirene(maintenant) + [
            Evenement(EV_REARMED, {"mode": self.mode.value, "exclus": sorted(self.exclus)})
        ]

    def _alerte_technique(self, c: Capteur, maintenant: float) -> list[Effet]:
        """Capteur toujours actif : alerte sans changer l'état ; sirène si incendie."""
        categorie = "incendie" if c.incendie else "fuite"
        effets: list[Effet] = []
        if c.incendie:
            duree = self.reglages.duree_panique
            self._fin_incendie = maintenant + duree
            effets.append(Sirene(True, duree))
        effets.append(
            Evenement(EV_TRIGGERED, {"categorie": categorie, "capteur": c.ident, "nom": c.nom})
        )
        return effets

    def _relais_sirene(self, maintenant: float) -> list[Effet]:
        """Fin d'une cause de sirène : coupe, ou relance pour une autre cause.

        Chaque mise en marche de la sirène porte sa propre durée et remplace la
        précédente : quand une cause se termine alors qu'une autre (intrusion,
        panique, incendie) court encore, la sirène est relancée pour le reste
        de celle-ci au lieu d'être coupée.
        """
        fins = [
            t
            for t in (
                self.echeance if self.etat is Etat.DECLENCHEE else None,
                self._fin_incendie,
            )
            if t is not None and t > maintenant
        ]
        if not fins:
            return [Sirene(False)]
        return [Sirene(True, math.ceil(max(fins) - maintenant))]

    # ------------------------------------------------------------------ temps

    def passer_delai(self, maintenant: float) -> list[Effet]:
        """Court-circuite le délai de sortie en cours (service ``skip_delay``).

        Refusé (aucun effet, le délai continue) tant qu'un capteur bloquerait
        une marche sans délai (``pret(mode, sans_delai=True)``) : la fin de la
        marche ne se fait jamais sur une porte encore ouverte.
        """
        if self.etat is not Etat.MISE_EN_MARCHE:
            return []
        assert self.mode is not None
        if self.pret(self.mode, sans_delai=True):
            return []
        return self._finir_marche(maintenant)

    def tic(self, maintenant: float) -> list[Effet]:
        """Traite toutes les échéances atteintes."""
        effets: list[Effet] = []
        if self._fin_stabilisation is not None:
            if maintenant < self._fin_stabilisation:
                return []  # machine gelée pendant la stabilisation
            self._fin_stabilisation = None
            # Réévaluation avant les échéances : une fin de marche passée
            # consomme ainsi une seule fois le jeton « ouvert permis ».
            effets += self._reevaluer(maintenant)
        effets += self._tic_supervision(maintenant)
        for groupe, (_, debut) in list(self._groupes.items()):
            if maintenant >= debut + self.reglages.fenetre_groupe:
                del self._groupes[groupe]
        if self._fin_incendie is not None and maintenant >= self._fin_incendie:
            self._fin_incendie = None
            effets += self._relais_sirene(maintenant)
        if self._fin_rebond is not None and maintenant >= self._fin_rebond:
            self._fin_rebond = None
            if self.etat is Etat.MISE_EN_MARCHE:
                effets += self._finir_marche(maintenant)
        if self.echeance is not None and maintenant >= self.echeance:
            if self._avant_panique is not None:
                effets += self._fin_panique(maintenant)
            else:
                effets += self._echeance_principale(maintenant)
        return effets

    def _echeance_principale(self, maintenant: float) -> list[Effet]:
        """Échéance de l'état courant (hors panique), si elle est atteinte."""
        if self.echeance is None or maintenant < self.echeance:
            return []
        if self.etat is Etat.MISE_EN_MARCHE:
            return self._finir_marche(maintenant)
        if self.etat is Etat.EN_ATTENTE:
            dernier = self.declencheurs[-1] if self.declencheurs else None
            return self._declencher(dernier, maintenant)
        if self.etat is Etat.DECLENCHEE:
            return self._rearmer(maintenant)
        return []

    def _tic_supervision(self, maintenant: float) -> list[Effet]:
        """Signale les capteurs hors ligne depuis plus de ``supervision`` secondes."""
        effets: list[Effet] = []
        for ident, debut in self.injoignables_depuis.items():
            if ident in self.en_defaut or maintenant < debut + self.reglages.supervision:
                continue
            c = self.capteurs[ident]
            self.en_defaut.add(ident)
            effets.append(Evenement(EV_SENSOR_FAULT, {"capteur": ident, "nom": c.nom}))
            if c.si_injoignable and not c.toujours_actif:
                effets += self._activation(c, maintenant)  # spec § 5.3
        return effets

    def prochaine_echeance(self) -> float | None:
        """Instant du prochain réveil nécessaire, ``None`` s'il n'y en a pas."""
        if self._fin_stabilisation is not None:
            return self._fin_stabilisation  # rien n'est traité avant
        candidates = [
            t for t in (self.echeance, self._fin_rebond, self._fin_incendie) if t is not None
        ]
        candidates += [
            debut + self.reglages.supervision
            for ident, debut in self.injoignables_depuis.items()
            if ident not in self.en_defaut
        ]
        candidates += [
            debut + self.reglages.fenetre_groupe for _, debut in self._groupes.values()
        ]
        return min(candidates, default=None)
