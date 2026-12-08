"""Machine d'états pure d'Alarm Management (aucune dépendance à Home Assistant).

La machine ne connaît ni l'horloge ni les minuteries : chaque méthode reçoit
``maintenant`` (secondes epoch) et renvoie la liste des effets à appliquer par
la couche HA (``centrale.py``). La couche HA programme un réveil à
``prochaine_echeance()`` et appelle ``tic()``.

Effets
------
* ``Sirene(marche, duree)`` : allumer (avec durée) ou couper la sirène.
* ``Evenement(nom, donnees)`` : événement métier. Charges utiles :

  ======================  =====================================================
  ``arming``              ``{"mode", "delai", "par"}``
  ``armed``               ``{"mode", "par"}``
  ``failed_to_arm``       ``{"mode", "raison", "capteurs"}``
  ``disarmed``            ``{"par"}``
  ``duress``              ``{"par"}`` (masqué par la couche HA, § 5.4)
  ``panic``               ``{"par"}``
  ======================  =====================================================

  Les autres noms (``pending``, ``triggered``, ``sensor_fault``, ...) sont
  réservés aux tâches suivantes (capteurs, alertes).
"""
from __future__ import annotations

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


class Machine:
    """Machine d'états de la centrale."""

    def __init__(self, reglages: Reglages, capteurs: Mapping[str, Any]) -> None:
        self.reglages = reglages
        self.capteurs = capteurs  # Mapping[str, Capteur] à partir de la tâche 3
        self.etat: Etat = Etat.ARRETEE
        self.mode: Mode | None = None
        self.echeance: float | None = None
        self.par: str | None = None
        self.exclus: set[str] = set()
        self.declencheurs: list[str] = []
        # État mémorisé pendant une panique : (état, mode, échéance).
        self._avant_panique: tuple[Etat, Mode | None, float | None] | None = None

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
        """Met en marche dans ``mode`` (avec délai de sortie sauf ``sans_delai``)."""
        reglage = self.reglages.modes.get(mode)
        if reglage is None or not reglage.actif:
            return [self._refus(mode, "mode_inactif", [])]
        if self.etat is not Etat.ARRETEE:
            return [self._refus(mode, "etat_incompatible", [])]
        bloquants = self._capteurs_bloquants(mode, forcer)
        if bloquants:
            return [self._refus(mode, "capteurs_ouverts", bloquants)]

        self.mode = mode
        self.par = par
        delai = 0 if sans_delai else reglage.delai_sortie
        if delai <= 0:
            return self._finir_marche()
        self.etat = Etat.MISE_EN_MARCHE
        self.echeance = maintenant + delai
        return [Evenement(EV_ARMING, {"mode": mode.value, "delai": delai, "par": par})]

    def _capteurs_bloquants(self, mode: Mode, forcer: bool) -> list[str]:
        """Point d'extension (tâche 3) : capteurs ouverts qui interdisent la marche."""
        return []

    def _refus(self, mode: Mode, raison: str, capteurs: list[str]) -> Evenement:
        return Evenement(
            EV_FAILED_TO_ARM,
            {"mode": mode.value, "raison": raison, "capteurs": capteurs},
        )

    def _finir_marche(self) -> list[Effet]:
        """Passe à l'état armé du mode choisi."""
        assert self.mode is not None
        self.etat = _ETAT_DU_MODE[self.mode]
        self.echeance = None
        return [Evenement(EV_ARMED, {"mode": self.mode.value, "par": self.par})]

    # ------------------------------------------------------------------- arrêt

    def desarmer(
        self,
        maintenant: float,
        *,
        par: str | None = None,
        contrainte: bool = False,
    ) -> list[Effet]:
        """Arrête depuis n'importe quel état ; ``contrainte`` ajoute l'événement duress."""
        etait_declenchee = self.etat is Etat.DECLENCHEE
        self.etat = Etat.ARRETEE
        self.mode = None
        self.echeance = None
        self.par = par
        self.exclus = set()
        self.declencheurs = []
        self._avant_panique = None
        effets: list[Effet] = []
        if etait_declenchee:
            effets.append(Sirene(False))
        effets.append(Evenement(EV_DISARMED, {"par": par}))
        if contrainte:
            effets.append(Evenement(EV_DURESS, {"par": par}))
        return effets

    # ----------------------------------------------------------------- panique

    def panique(self, maintenant: float, *, par: str | None = None) -> list[Effet]:
        """Déclenche la sirène de panique, quel que soit l'état."""
        if self._avant_panique is not None:
            return []  # déjà en panique
        self._avant_panique = (self.etat, self.mode, self.echeance)
        self.etat = Etat.DECLENCHEE
        self.par = par
        self.echeance = maintenant + self.reglages.duree_panique
        return [
            Sirene(True, self.reglages.duree_panique),
            Evenement(EV_PANIC, {"par": par}),
        ]

    def _fin_panique(self, maintenant: float) -> list[Effet]:
        """Retour à l'état d'avant ; une panique ne met jamais la maison en marche."""
        assert self._avant_panique is not None
        self.etat, self.mode, self.echeance = self._avant_panique
        self._avant_panique = None
        effets: list[Effet] = [Sirene(False)]
        if self.etat is Etat.MISE_EN_MARCHE and self.echeance is not None:
            # La marche demandée avant la panique reprend son cours.
            effets += self.tic(maintenant)
        return effets

    # ------------------------------------------------------------------ temps

    def passer_delai(self, maintenant: float) -> list[Effet]:
        """Court-circuite le délai de sortie en cours (service ``skip_delay``)."""
        if self.etat is Etat.MISE_EN_MARCHE:
            return self._finir_marche()
        return []

    def tic(self, maintenant: float) -> list[Effet]:
        """Traite l'échéance si elle est atteinte."""
        if self.echeance is None or maintenant < self.echeance:
            return []
        if self._avant_panique is not None:
            return self._fin_panique(maintenant)
        if self.etat is Etat.MISE_EN_MARCHE:
            return self._finir_marche()
        return []

    def prochaine_echeance(self) -> float | None:
        """Instant du prochain réveil nécessaire, ``None`` s'il n'y en a pas."""
        return self.echeance
