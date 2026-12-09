"""Moteur d'alertes pur d'Alarm Management (aucune dépendance à Home Assistant).

Comme ``machine.py``, le moteur ne connaît ni l'horloge ni les minuteries :
chaque méthode reçoit ``maintenant`` (secondes epoch) et renvoie la liste des
effets à appliquer par la couche HA. La couche HA programme un réveil à
``prochaine_echeance()`` et appelle ``tic()``.

Deux familles d'alertes (spec § 5.1 à 5.3) :

* cascade (contrainte, panique, intrusion, incendie, fuite, essai) : l'alerte
  reste ouverte jusqu'à son acquittement ; elle prévient le premier rang
  aussitôt, puis les suivants (cascade chronométrée, tâche suivante) ;
* notification seule (défaut, maintenance, mise en marche impossible, chaîne) :
  envoyée aux personnes du premier rang puis close aussitôt ; défaut et chaîne
  y ajoutent le secours.

Effets
------
* ``Notifier`` : notification à un contact (critique et avec bouton
  « Acquitter » pour une cascade).
* ``Secours`` : copie texte au service de secours.
* ``Appeler`` / ``AnnulerAppels`` : appel vocal à lancer ou à retirer.
* ``Inscrire`` : entrée du journal (``masque`` : masquée, pour la contrainte).
* ``Publier`` : événement sur le bus (``alert_opened``, ``alert_acknowledged``,
  ``alert_closed``).
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

EV_ALERTE_OUVERTE = "alert_opened"
EV_ALERTE_ACQUITTEE = "alert_acknowledged"
EV_ALERTE_CLOSE = "alert_closed"

PREFIXE_RODAGE = "[Rodage] "


class Categorie(StrEnum):
    """Catégories d'alerte (spec § 5.1)."""

    INTRUSION = "intrusion"
    INCENDIE = "incendie"
    FUITE = "fuite"
    PANIQUE = "panique"
    CONTRAINTE = "contrainte"
    DEFAUT = "defaut"
    MAINTENANCE = "maintenance"
    MARCHE_IMPOSSIBLE = "marche_impossible"
    CHAINE = "chaine"
    ESSAI = "essai"


# Alertes à cascade : elles restent ouvertes jusqu'à leur acquittement.
CASCADE: frozenset[Categorie] = frozenset(
    {
        Categorie.CONTRAINTE,
        Categorie.PANIQUE,
        Categorie.INTRUSION,
        Categorie.INCENDIE,
        Categorie.FUITE,
    }
)
# Alertes « notification seule » qui préviennent aussi le secours.
AVEC_SECOURS: frozenset[Categorie] = frozenset({Categorie.DEFAUT, Categorie.CHAINE})
# Ordre d'affichage : la plus grave d'abord.
PRIORITE: tuple[Categorie, ...] = (
    Categorie.CONTRAINTE,
    Categorie.PANIQUE,
    Categorie.INTRUSION,
    Categorie.INCENDIE,
    Categorie.FUITE,
    Categorie.ESSAI,
)
LIBELLES: dict[Categorie, str] = {
    Categorie.INTRUSION: "Intrusion",
    Categorie.INCENDIE: "Incendie",
    Categorie.FUITE: "Fuite d'eau",
    Categorie.PANIQUE: "Panique",
    Categorie.CONTRAINTE: "Contrainte",
    Categorie.DEFAUT: "Défaut",
    Categorie.MAINTENANCE: "Maintenance",
    Categorie.MARCHE_IMPOSSIBLE: "Mise en marche impossible",
    Categorie.CHAINE: "Chaîne d'alerte",
    Categorie.ESSAI: "Essai",
}

# Catégories qui suivent une cascade (l'essai éprouve la cascade sans secours).
_A_CASCADE = CASCADE | {Categorie.ESSAI}
# Catégories dont l'ouverture prévient le secours.
_A_SECOURS = (CASCADE - {Categorie.CONTRAINTE}) | AVEC_SECOURS


@dataclass(frozen=True)
class Contact:
    """Personne de la cascade (sous-entrée ``personne``)."""

    ident: str
    nom: str
    rang: int  # 0 = hors cascade
    notification: bool  # canal coché et service de notification présent
    appel: bool  # canal coché et téléphone présent


@dataclass(frozen=True)
class ReglagesAlertes:
    """Réglages des alertes, en secondes."""

    delai_appel: float = 120
    delai_suivant: float = 180
    rodage: bool = False
    anti_repetition: float = 3600


@dataclass(frozen=True)
class Notifier:
    """Effet : notification à un contact."""

    cle: str
    contact: str
    titre: str
    message: str
    critique: bool
    bouton: bool


@dataclass(frozen=True)
class Secours:
    """Effet : copie texte au service de secours."""

    cle: str
    message: str


@dataclass(frozen=True)
class Appeler:
    """Effet : appel vocal à un contact."""

    cle: str
    contact: str
    message: str
    priorite: int


@dataclass(frozen=True)
class AnnulerAppels:
    """Effet : retire les appels de l'alerte (d'un contact, ou de tous)."""

    cle: str
    contact: str | None = None


@dataclass(frozen=True)
class Inscrire:
    """Effet : entrée du journal."""

    cle: str
    message: str
    masque: bool


@dataclass(frozen=True)
class Publier:
    """Effet : événement à publier sur le bus."""

    nom: str
    donnees: dict


EffetAlerte = Notifier | Secours | Appeler | AnnulerAppels | Inscrire | Publier


@dataclass
class _Alerte:
    """État d'une alerte (mutable, interne au moteur)."""

    cle: str
    categorie: Categorie
    message: str
    ouverte_a: float
    capteur: str | None = None
    auteur: str | None = None  # contrainte : personne retirée de la cascade
    tour: int = 1  # 1 = premier tour, 2 = second tour de la cascade
    rang: int = 0  # rang en cours de la cascade (0 = personne prévenue)
    appel_a: float | None = None  # prochain appel du rang en cours
    suivant_a: float | None = None  # passage au rang suivant
    prevenus: list[dict[str, Any]] = field(default_factory=list)
    secours: bool = False  # le secours a été prévenu
    terminee: bool = False  # cascade finie sans acquittement

    def vers_dict(self) -> dict[str, Any]:
        return {
            "cle": self.cle,
            "categorie": self.categorie.value,
            "message": self.message,
            "ouverte_a": self.ouverte_a,
            "capteur": self.capteur,
            "auteur": self.auteur,
            "tour": self.tour,
            "rang": self.rang,
            "appel_a": self.appel_a,
            "suivant_a": self.suivant_a,
            "prevenus": [dict(p) for p in self.prevenus],
            "secours": self.secours,
            "terminee": self.terminee,
        }

    @classmethod
    def depuis_dict(cls, d: Mapping[str, Any]) -> _Alerte:
        """Reconstruit une alerte ; lève une exception si elle est illisible."""
        return cls(
            cle=str(d["cle"]),
            categorie=Categorie(d["categorie"]),
            message=str(d.get("message", "")),
            ouverte_a=float(d["ouverte_a"]),
            capteur=d.get("capteur"),
            auteur=d.get("auteur"),
            tour=int(d.get("tour", 1)),
            rang=int(d.get("rang", 0)),
            appel_a=d.get("appel_a"),
            suivant_a=d.get("suivant_a"),
            prevenus=[dict(p) for p in d.get("prevenus", []) if isinstance(p, Mapping)],
            secours=bool(d.get("secours", False)),
            terminee=bool(d.get("terminee", False)),
        )


class Alertes:
    """Moteur d'alertes : ouverture, cascade, instantané."""

    def __init__(
        self,
        reglages: ReglagesAlertes,
        contacts: Sequence[Contact],
        format_heure: Callable[[float], str],
    ) -> None:
        self.reglages = reglages
        self.contacts = list(contacts)
        self.format_heure = format_heure
        self._alertes: dict[str, _Alerte] = {}
        # Dernière ouverture par (catégorie, clé d'anti-répétition).
        self._dernieres: dict[str, float] = {}

    # ------------------------------------------------------------ ouverture

    def ouvrir(
        self,
        categorie: Categorie,
        texte: str,
        maintenant: float,
        *,
        capteur: str | None = None,
        repetition: str | None = None,
        auteur: str | None = None,
    ) -> list[EffetAlerte]:
        """Ouvre une alerte ; ``repetition`` est la clé d'anti-répétition
        (``None`` : aucune), ``auteur`` le contact retiré (contrainte)."""
        if repetition is not None:
            cle_rep = f"{categorie.value}|{repetition}"
            derniere = self._dernieres.get(cle_rep)
            if derniere is not None and maintenant - derniere < self.reglages.anti_repetition:
                return []
            self._dernieres[cle_rep] = maintenant
            self._purger_repetitions(maintenant)

        alerte = _Alerte(
            cle=uuid.uuid4().hex,
            categorie=categorie,
            message=texte,
            ouverte_a=maintenant,
            capteur=capteur,
            auteur=auteur,
        )
        masque = categorie is Categorie.CONTRAINTE
        effets: list[EffetAlerte] = [Inscrire(alerte.cle, texte, masque)]
        if not masque:
            effets.append(Publier(EV_ALERTE_OUVERTE, self._donnees_evenement(alerte)))

        if categorie in _A_CASCADE:
            effets += self._notifier_premier_rang(alerte, maintenant, cascade=True)
            if categorie in _A_SECOURS:
                effets += self._prevenir_secours(alerte)
            alerte.suivant_a = maintenant + self.reglages.delai_suivant
            alerte.appel_a = maintenant + self.reglages.delai_appel
            self._alertes[alerte.cle] = alerte
            return effets

        effets += self._notifier_premier_rang(alerte, maintenant, cascade=False)
        if categorie in _A_SECOURS:
            effets += self._prevenir_secours(alerte)
        effets.append(Publier(EV_ALERTE_CLOSE, self._donnees_evenement(alerte)))
        return effets

    def _purger_repetitions(self, maintenant: float) -> None:
        """Oublie les ouvertures plus anciennes que la fenêtre d'anti-répétition."""
        limite = maintenant - self.reglages.anti_repetition
        self._dernieres = {c: t for c, t in self._dernieres.items() if t > limite}

    def _texte(self, texte: str) -> str:
        """Message envoyé : préfixé en rodage."""
        return PREFIXE_RODAGE + texte if self.reglages.rodage else texte

    def _premier_rang(self, alerte: _Alerte) -> list[Contact]:
        """Personnes du premier rang (rang > 0), hors l'auteur d'une contrainte."""
        candidats = [
            c for c in self.contacts if c.rang > 0 and c.ident != alerte.auteur
        ]
        if not candidats:
            return []
        premier = min(c.rang for c in candidats)
        return [c for c in candidats if c.rang == premier]

    def _notifier_premier_rang(
        self, alerte: _Alerte, maintenant: float, *, cascade: bool
    ) -> list[EffetAlerte]:
        """Notifie le premier rang (celles qui ont un service de notification)."""
        rang = self._premier_rang(alerte)
        if cascade and rang:
            alerte.rang = rang[0].rang
        effets: list[EffetAlerte] = []
        for c in rang:
            if not c.notification:
                continue
            effets.append(
                Notifier(
                    cle=alerte.cle,
                    contact=c.ident,
                    titre=LIBELLES[alerte.categorie],
                    message=self._texte(alerte.message),
                    critique=cascade,
                    bouton=cascade,
                )
            )
            alerte.prevenus.append(
                {
                    "contact": c.ident,
                    "nom": c.nom,
                    "canal": "notification",
                    "a": maintenant,
                    "issue": None,
                }
            )
        return effets

    def _prevenir_secours(self, alerte: _Alerte) -> list[EffetAlerte]:
        alerte.secours = True
        return [Secours(alerte.cle, self._texte(alerte.message))]

    def _donnees_evenement(self, alerte: _Alerte) -> dict[str, Any]:
        return {
            "cle": alerte.cle,
            "categorie": alerte.categorie.value,
            "libelle": LIBELLES[alerte.categorie],
            "message": alerte.message,
            "capteur": alerte.capteur,
            "ouverte_a": alerte.ouverte_a,
        }

    # --------------------------------------------------------------- lecture

    def ouvertes(self, *, publiques: bool = True) -> list[dict[str, Any]]:
        """Alertes ouvertes, la plus grave d'abord ; ``publiques`` exclut la
        contrainte (masquée)."""
        ordre = {c: i for i, c in enumerate(PRIORITE)}
        alertes = sorted(
            (
                a
                for a in self._alertes.values()
                if not publiques or a.categorie is not Categorie.CONTRAINTE
            ),
            key=lambda a: (ordre.get(a.categorie, len(ordre)), a.ouverte_a),
        )
        return [
            {
                "cle": a.cle,
                "categorie": a.categorie.value,
                "libelle": LIBELLES[a.categorie],
                "message": a.message,
                "ouverte_a": a.ouverte_a,
                "tour": a.tour,
                "rang": a.rang,
                "prevenus": [dict(p) for p in a.prevenus],
                "terminee": a.terminee,
            }
            for a in alertes
        ]

    # ----------------------------------------------------------------- temps

    def prochaine_echeance(self) -> float | None:
        """Instant du prochain réveil nécessaire (la cascade chronométrée est
        l'objet de la tâche suivante : aucun pour l'instant)."""
        return None

    def tic(self, maintenant: float) -> list[EffetAlerte]:
        """Traite les échéances atteintes (cascade chronométrée : tâche suivante)."""
        return []

    # ----------------------------------------------------------- persistance

    def instantane(self) -> dict[str, Any]:
        """État à persister, en JSON pur."""
        return {
            "alertes": [a.vers_dict() for a in self._alertes.values()],
            "dernieres": dict(self._dernieres),
        }

    @classmethod
    def restaurer(
        cls,
        donnees: Mapping[str, Any],
        reglages: ReglagesAlertes,
        contacts: Sequence[Contact],
        format_heure: Callable[[float], str],
    ) -> Alertes:
        """Moteur repris d'un ``instantane()`` : tolère les clés absentes ou
        illisibles ; l'historique des prévenus garde les contacts disparus."""
        al = cls(reglages, contacts, format_heure)
        brutes = donnees.get("alertes") if isinstance(donnees, Mapping) else None
        if isinstance(brutes, list):
            for brute in brutes:
                try:
                    alerte = _Alerte.depuis_dict(brute)
                except (KeyError, TypeError, ValueError, AttributeError):
                    continue
                al._alertes[alerte.cle] = alerte
        dernieres = donnees.get("dernieres") if isinstance(donnees, Mapping) else None
        if isinstance(dernieres, Mapping):
            for cle, t in dernieres.items():
                if isinstance(t, (int, float)) and not isinstance(t, bool):
                    al._dernieres[str(cle)] = float(t)
        return al
