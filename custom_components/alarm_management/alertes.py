"""Moteur d'alertes pur d'Alarm Management (aucune dépendance à Home Assistant).

Comme ``machine.py``, le moteur ne connaît ni l'horloge ni les minuteries :
chaque méthode reçoit ``maintenant`` (secondes epoch) et renvoie la liste des
effets à appliquer par la couche HA. La couche HA programme un réveil à
``prochaine_echeance()`` et appelle ``tic()``.

Deux familles d'alertes (spec § 5.1 à 5.3) :

* cascade (contrainte, panique, intrusion, incendie, fuite, essai) : l'alerte
  reste ouverte jusqu'à son acquittement ; elle prévient le premier rang
  aussitôt, l'appelle après ``delai_appel``, passe au rang suivant après
  ``delai_suivant`` ; deux tours, puis la cascade s'arrête (alerte ouverte) ;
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
* ``Avertir`` : avertissement à l'administrateur (cascade sans aucun
  destinataire) ; jamais pour une contrainte, qui ne laisse qu'une entrée
  masquée.
"""
from __future__ import annotations

import math
import uuid
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any

EV_ALERTE_OUVERTE = "alert_opened"
EV_ALERTE_ACQUITTEE = "alert_acknowledged"
EV_ALERTE_CLOSE = "alert_closed"

PREFIXE_RODAGE = "[Rodage] "
SUFFIXE_VOIX = " Appuyez sur 1 pour acquitter."
TEXTE_ESSAI = "Essai de la chaîne d'alerte."
TEXTE_CASCADE_TERMINEE = "Cascade terminée sans acquittement"
TEXTE_ESSAI_SANS_ACQUITTEMENT = "Essai sans acquittement"
TEXTE_SANS_DESTINATAIRE = "Aucune personne dans la cascade"


def _phrase(texte: str) -> str:
    """Texte terminé par un point (pause de la synthèse vocale avant la consigne)."""
    texte = texte.rstrip()
    return texte if texte.endswith((".", "!", "?")) else f"{texte}."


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
# Libellés masculins : « Essai acquitté », pas « acquittée ».
MASCULINS = frozenset({Categorie.INCENDIE, Categorie.DEFAUT, Categorie.ESSAI})


class Moyen(StrEnum):
    """Moyen d'acquittement (spec § 5.4)."""

    TOUCHE = "touche"
    BOUTON = "bouton"
    CODE = "code"
    ARRET = "arret"


LIBELLES_MOYEN: dict[Moyen, str] = {
    Moyen.TOUCHE: "touche 1",
    Moyen.BOUTON: "bouton",
    Moyen.CODE: "code",
    Moyen.ARRET: "arrêt",
}
# Issues d'un appel (spec § 6), telles qu'inscrites au journal.
LIBELLES_ISSUE: dict[str, str] = {
    "acquitte": "acquitté (touche 1)",
    "sans_touche": "terminé sans touche 1",
    "sans_reponse": "pas de réponse",
    "echec": "échec",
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
    # Rang de son entrée dans les prévenus de l'alerte : l'issue revient sur
    # cette tentative, même si un autre appel vers la même personne a suivi.
    tentative: int | None = None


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


@dataclass(frozen=True)
class Avertir:
    """Effet : avertissement à l'administrateur (notification persistante de
    HA) ; jamais pour une contrainte."""

    cle: str
    message: str


EffetAlerte = Notifier | Secours | Appeler | AnnulerAppels | Inscrire | Publier | Avertir


@dataclass
class _Alerte:
    """État d'une alerte (mutable, interne au moteur)."""

    cle: str
    categorie: Categorie
    message: str
    ouverte_a: float
    capteur: str | None = None
    # Contrainte : personnes qui ont saisi un code sous contrainte, retirées
    # de la cascade et privées d'acquittement.
    auteurs: list[str] = field(default_factory=list)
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
            "auteurs": list(self.auteurs),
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
            auteurs=_auteurs(d),
            tour=int(d.get("tour", 1)),
            rang=int(d.get("rang", 0)),
            appel_a=_instant(d.get("appel_a")),
            suivant_a=_instant(d.get("suivant_a")),
            prevenus=[dict(p) for p in d.get("prevenus", []) if isinstance(p, Mapping)],
            secours=bool(d.get("secours", False)),
            terminee=bool(d.get("terminee", False)),
        )


def _auteurs(d: Mapping[str, Any]) -> list[str]:
    """Auteurs restaurés ; accepte l'ancienne forme (``auteur`` unique)."""
    brut = d.get("auteurs", d.get("auteur"))
    if isinstance(brut, str):
        return [brut]
    if isinstance(brut, list):
        return [a for a in brut if isinstance(a, str)]
    return []


def _avant(p: Mapping[str, Any], q: Mapping[str, Any]) -> bool:
    """Vrai si l'entrée de prévenus ``p`` est strictement antérieure à ``q``."""
    a, b = _instant(p.get("a")), _instant(q.get("a"))
    return a is not None and b is not None and a < b


def _instant(valeur: Any) -> float | None:
    """Échéance restaurée : un nombre fini, sinon ``None`` (valeur illisible)."""
    if isinstance(valeur, bool) or not isinstance(valeur, (int, float)):
        return None
    valeur = float(valeur)
    return valeur if math.isfinite(valeur) else None


class Alertes:
    """Moteur d'alertes : ouverture, cascade, acquittement, instantané."""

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
        (``None`` : aucune), ``auteur`` le contact retiré (contrainte).

        Une seule alerte de cascade ouverte par catégorie : un nouvel
        événement s'ajoute à celle qui tourne (journal seul), ou relance une
        cascade complète sur la même alerte si la sienne est terminée."""
        if repetition is not None:
            cle_rep = f"{categorie.value}|{repetition}"
            derniere = self._dernieres.get(cle_rep)
            if derniere is not None and maintenant - derniere < self.reglages.anti_repetition:
                return []
            self._dernieres[cle_rep] = maintenant
            self._purger_repetitions(maintenant)

        masque = categorie is Categorie.CONTRAINTE
        if categorie in CASCADE:
            existante = next(
                (a for a in self._alertes.values() if a.categorie is categorie), None
            )
            if existante is not None:
                return self._fusionner(existante, texte, maintenant, auteur=auteur)

        alerte = _Alerte(
            cle=uuid.uuid4().hex,
            categorie=categorie,
            message=texte,
            ouverte_a=maintenant,
            capteur=capteur,
            auteurs=[auteur] if auteur is not None else [],
        )
        effets: list[EffetAlerte] = [Inscrire(alerte.cle, texte, masque)]
        if not masque:
            effets.append(Publier(EV_ALERTE_OUVERTE, self._donnees_evenement(alerte)))

        if categorie in _A_CASCADE:
            self._alertes[alerte.cle] = alerte
            effets += self._lancer_cascade(alerte, maintenant)
            return effets

        rangs = self._rangs(alerte)
        for c in self._membres(alerte, rangs[0]) if rangs else []:
            if c.notification:
                effets.append(self._notification(alerte, c, maintenant, cascade=False))
        if categorie in _A_SECOURS:
            effets += self._prevenir_secours(alerte)
        effets.append(Publier(EV_ALERTE_CLOSE, self._donnees_evenement(alerte)))
        return effets

    def _fusionner(
        self, alerte: _Alerte, texte: str, maintenant: float, *, auteur: str | None
    ) -> list[EffetAlerte]:
        """Nouvel événement d'une catégorie déjà ouverte : inscrit ; relance la
        cascade (au nouveau message) si elle ne tourne plus. Un nouvel auteur
        de contrainte est retiré de la cascade et ses appels annulés."""
        effets: list[EffetAlerte] = [
            Inscrire(alerte.cle, texte, alerte.categorie is Categorie.CONTRAINTE)
        ]
        if auteur is not None and auteur not in alerte.auteurs:
            alerte.auteurs.append(auteur)
            effets.append(AnnulerAppels(alerte.cle, auteur))
        # Sans échéance (cascade finie, ou restaurée illisible), elle ne tourne plus.
        if not alerte.terminee and alerte.suivant_a is not None:
            return effets
        alerte.message = texte
        alerte.terminee = False
        effets += self._lancer_cascade(alerte, maintenant)
        return effets

    def _lancer_cascade(self, alerte: _Alerte, maintenant: float) -> list[EffetAlerte]:
        """Cascade complète : tour 1, premier rang, puis le secours. Sans aucun
        destinataire (personne au rang ≥ 1 qui ait la notification ou
        l'appel), c'est inscrit et signalé (contrainte : inscrit, masqué)."""
        alerte.tour = 1
        rangs = self._rangs(alerte)
        effets: list[EffetAlerte] = []
        if not any(
            c.notification or c.appel for r in rangs for c in self._membres(alerte, r)
        ):
            masque = alerte.categorie is Categorie.CONTRAINTE
            effets.append(Inscrire(alerte.cle, TEXTE_SANS_DESTINATAIRE, masque))
            if not masque:
                effets.append(Avertir(alerte.cle, alerte.message))
        effets += self._lancer_rang(alerte, rangs[0] if rangs else 0, maintenant)
        if alerte.categorie in _A_SECOURS:
            effets += self._prevenir_secours(alerte)
        return effets

    def _purger_repetitions(self, maintenant: float) -> None:
        """Oublie les ouvertures plus anciennes que la fenêtre d'anti-répétition."""
        limite = maintenant - self.reglages.anti_repetition
        self._dernieres = {c: t for c, t in self._dernieres.items() if t > limite}

    def _texte(self, texte: str) -> str:
        """Message envoyé : préfixé en rodage."""
        return PREFIXE_RODAGE + texte if self.reglages.rodage else texte

    # --------------------------------------------------------------- cascade

    def _rangs(self, alerte: _Alerte) -> list[int]:
        """Rangs de la cascade (rang > 0), hors les auteurs d'une contrainte ; en
        rodage, le premier seulement."""
        rangs = sorted(
            {c.rang for c in self.contacts if c.rang > 0 and c.ident not in alerte.auteurs}
        )
        return rangs[:1] if self.reglages.rodage else rangs

    def _membres(self, alerte: _Alerte, rang: int) -> list[Contact]:
        """Personnes d'un rang, hors les auteurs d'une contrainte."""
        return [
            c
            for c in self.contacts
            if rang > 0 and c.rang == rang and c.ident not in alerte.auteurs
        ]

    def _lancer_rang(self, alerte: _Alerte, rang: int, maintenant: float) -> list[EffetAlerte]:
        """Prévient un rang : notification à qui l'a, appel tout de suite à qui
        n'a que le téléphone ; l'appel des autres attend ``delai_appel``."""
        alerte.rang = rang
        effets: list[EffetAlerte] = []
        appel_differe = False
        for c in self._membres(alerte, rang):
            if c.notification:
                effets.append(self._notification(alerte, c, maintenant, cascade=True))
                appel_differe = appel_differe or c.appel
            elif c.appel:
                effets.append(self._appel(alerte, c, maintenant))
        alerte.appel_a = maintenant + self.reglages.delai_appel if appel_differe else None
        alerte.suivant_a = maintenant + self.reglages.delai_suivant
        return effets

    def _appeler_rang(self, alerte: _Alerte, maintenant: float) -> list[EffetAlerte]:
        """Appel différé du rang en cours (personnes notifiées qui ont un
        téléphone)."""
        alerte.appel_a = None
        return [
            self._appel(alerte, c, maintenant)
            for c in self._membres(alerte, alerte.rang)
            if c.notification and c.appel
        ]

    def _avancer(self, alerte: _Alerte, maintenant: float) -> list[EffetAlerte]:
        """Rang suivant ; après le dernier, second tour, puis fin de cascade
        (l'alerte reste ouverte). Un essai n'a qu'un tour : il se ferme."""
        effets: list[EffetAlerte] = []
        if alerte.appel_a is not None:  # appel encore dû : il passe d'abord
            effets += self._appeler_rang(alerte, maintenant)
        if alerte.categorie is Categorie.ESSAI:
            return effets + self._fermer_essai(alerte)
        rangs = self._rangs(alerte)
        suivant = next((r for r in rangs if r > alerte.rang), None)
        if suivant is None and alerte.tour == 1 and rangs:
            alerte.tour = 2
            suivant = rangs[0]
        if suivant is None:
            alerte.terminee = True
            alerte.appel_a = alerte.suivant_a = None
            effets.append(
                Inscrire(
                    alerte.cle,
                    TEXTE_CASCADE_TERMINEE,
                    alerte.categorie is Categorie.CONTRAINTE,
                )
            )
            return effets
        return effets + self._lancer_rang(alerte, suivant, maintenant)

    def _fermer_essai(self, alerte: _Alerte) -> list[EffetAlerte]:
        """Essai sans acquittement à la fin de son tour : fermé."""
        del self._alertes[alerte.cle]
        return [
            AnnulerAppels(alerte.cle),
            Inscrire(alerte.cle, TEXTE_ESSAI_SANS_ACQUITTEMENT, False),
            Publier(EV_ALERTE_CLOSE, {"cle": alerte.cle, "categorie": alerte.categorie.value}),
        ]

    def _notification(
        self, alerte: _Alerte, c: Contact, maintenant: float, *, cascade: bool
    ) -> Notifier:
        """Notification d'alerte (critique et avec bouton pour une cascade)."""
        self._noter(alerte, c, "notification", maintenant)
        return Notifier(
            cle=alerte.cle,
            contact=c.ident,
            titre=LIBELLES[alerte.categorie],
            message=self._texte(alerte.message),
            critique=cascade,
            bouton=cascade,
        )

    def _appel(self, alerte: _Alerte, c: Contact, maintenant: float) -> Appeler:
        """Appel vocal (noté parmi les prévenus, avec son numéro de tentative)."""
        tentative = len(alerte.prevenus)
        self._noter(alerte, c, "appel", maintenant)
        alerte.prevenus[-1]["tentative"] = tentative
        return self._effet_appel(alerte, c, tentative)

    def _effet_appel(self, alerte: _Alerte, c: Contact, tentative: int | None) -> Appeler:
        """Appel vocal : le message, puis la consigne d'acquittement."""
        priorite = (
            PRIORITE.index(alerte.categorie)
            if alerte.categorie in PRIORITE
            else len(PRIORITE)
        )
        return Appeler(
            cle=alerte.cle,
            contact=c.ident,
            message=_phrase(self._texte(alerte.message)) + SUFFIXE_VOIX,
            priorite=priorite,
            tentative=tentative,
        )

    @staticmethod
    def _noter(alerte: _Alerte, c: Contact, canal: str, maintenant: float) -> None:
        alerte.prevenus.append(
            {"contact": c.ident, "nom": c.nom, "canal": canal, "a": maintenant, "issue": None}
        )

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

    # --------------------------------------------------------- acquittement

    def acquitter(
        self,
        cle: str,
        maintenant: float,
        *,
        par: str,
        contact: str | None,
        moyen: Moyen,
    ) -> list[EffetAlerte]:
        """Acquitte une alerte ouverte ; ``[]`` si elle est close ou inconnue,
        ou si c'est une contrainte acquittée par l'un de ses auteurs ou par
        l'arrêt."""
        alerte = self._alertes.get(cle)
        if alerte is None:
            return []
        if alerte.categorie is Categorie.CONTRAINTE and (
            moyen is Moyen.ARRET or (contact is not None and contact in alerte.auteurs)
        ):
            return []
        return self._fermer(alerte, maintenant, par=par, moyen=moyen, fin=True)

    def auteur_de(self, cle: str, contact: str) -> bool:
        """``contact`` est-il un auteur de la contrainte ouverte ``cle`` (donc
        exclu de ses envois) ?"""
        alerte = self._alertes.get(cle)
        return (
            alerte is not None
            and alerte.categorie is Categorie.CONTRAINTE
            and contact in alerte.auteurs
        )

    def acquittables(self, contact: str | None, *, publiques: bool = False) -> list[str]:
        """Clés des alertes ouvertes qu'un code de ``contact`` acquitterait (même
        règle que ``acquitter`` : jamais une contrainte dont il est l'auteur ;
        ``publiques`` exclut toute contrainte). Ne change rien."""
        return [
            a.cle
            for a in self._alertes.values()
            if a.categorie is not Categorie.CONTRAINTE
            or (not publiques and (contact is None or contact not in a.auteurs))
        ]

    def arret(self, maintenant: float, *, par: str) -> list[EffetAlerte]:
        """Arrêt de l'alarme : acquitte toutes les alertes ouvertes sauf la
        contrainte."""
        effets: list[EffetAlerte] = []
        for o in self.ouvertes():
            effets += self.acquitter(o["cle"], maintenant, par=par, contact=None, moyen=Moyen.ARRET)
        return effets

    def _fermer(
        self,
        alerte: _Alerte,
        maintenant: float,
        *,
        par: str,
        moyen: Moyen,
        fin: bool,
        fin_pour: frozenset[str] = frozenset(),
    ) -> list[EffetAlerte]:
        """Ferme une alerte acquittée ; ``fin`` : envoie la fin d'alerte aux
        personnes déjà notifiées, hors les auteurs d'une contrainte (et au
        secours s'il avait été prévenu). Sans ``fin`` (arrêt sous contrainte),
        la fin d'alerte ne va qu'aux personnes de ``fin_pour`` déjà notifiées,
        jamais au secours."""
        del self._alertes[alerte.cle]
        heure = self.format_heure(maintenant)
        libelle = LIBELLES[alerte.categorie]
        acquitte = "acquitté" if alerte.categorie in MASCULINS else "acquittée"
        cat = alerte.categorie.value
        # Close, une contrainte n'est plus masquée.
        effets: list[EffetAlerte] = [
            AnnulerAppels(alerte.cle),
            Inscrire(
                alerte.cle,
                f"{libelle} {acquitte} par {par} ({LIBELLES_MOYEN[moyen]}) à {heure}",
                False,
            ),
            Publier(
                EV_ALERTE_ACQUITTEE,
                {"cle": alerte.cle, "categorie": cat, "par": par, "moyen": moyen.value},
            ),
            Publier(EV_ALERTE_CLOSE, {"cle": alerte.cle, "categorie": cat}),
        ]
        texte = self._texte(f"Alerte {libelle} acquittée par {par} à {heure}")
        notifies = {p.get("contact") for p in alerte.prevenus if p.get("canal") == "notification"}
        for c in self.contacts:
            if not (c.notification and c.ident in notifies):
                continue
            # Sans ``fin`` (arrêt sous contrainte), seuls les auteurs la reçoivent.
            if (c.ident not in alerte.auteurs) if fin else (c.ident in fin_pour):
                effets.append(Notifier(alerte.cle, c.ident, libelle, texte, False, False))
        if fin and alerte.secours:
            effets.append(Secours(alerte.cle, texte))
        return effets

    def contrainte(
        self,
        maintenant: float,
        *,
        contact: str,
        par: str,
        texte: str,
        moyen: Moyen = Moyen.ARRET,
    ) -> list[EffetAlerte]:
        """Code sous contrainte saisi par ``contact`` (spec § 5.4) : les alertes
        ouvertes paraissent acquittées par lui, par ``moyen`` (l'arrêt, ou le
        code de l'action d'acquittement : comme le ferait son code normal).
        Leur fin d'alerte (même tag : elle remplace la notification critique)
        ne va qu'aux auteurs de la contrainte qui les avaient reçues, jamais
        aux autres ni au secours. Elles sont fondues dans l'alerte contrainte,
        dont le message les cite : sa cascade (nouvelle, ou relancée si elle
        était terminée) repart du premier rang hors les auteurs ; celle d'une
        contrainte qui tourne encore continue sans être relancée."""
        auteurs = frozenset(
            {contact}
            | {
                a
                for alerte in self._alertes.values()
                if alerte.categorie is Categorie.CONTRAINTE
                for a in alerte.auteurs
            }
        )
        effets: list[EffetAlerte] = []
        for o in self.ouvertes():
            alerte = self._alertes[o["cle"]]
            if alerte.categorie in CASCADE:
                texte += f", après {alerte.message}"
            effets += self._fermer(
                alerte, maintenant, par=par, moyen=moyen, fin=False, fin_pour=auteurs
            )
        return effets + self.ouvrir(Categorie.CONTRAINTE, texte, maintenant, auteur=contact)

    # ----------------------------------------------------------------- essai

    def essai(self, maintenant: float, *, contact: str | None = None) -> list[EffetAlerte]:
        """Essai de la chaîne vers ``contact`` (ou le premier rang) :
        notification et appel tout de suite, un seul tour ; ``[]`` si un essai
        est déjà en cours ou si personne n'est joignable."""
        if any(a.categorie is Categorie.ESSAI for a in self._alertes.values()):
            return []
        alerte = _Alerte(
            cle=uuid.uuid4().hex,
            categorie=Categorie.ESSAI,
            message=TEXTE_ESSAI,
            ouverte_a=maintenant,
        )
        if contact is None:
            rangs = self._rangs(alerte)
            cibles = self._membres(alerte, rangs[0]) if rangs else []
        else:
            cibles = [c for c in self.contacts if c.ident == contact]
        cibles = [c for c in cibles if c.notification or c.appel]
        if not cibles:
            return []
        effets: list[EffetAlerte] = [
            Inscrire(alerte.cle, TEXTE_ESSAI, False),
            Publier(EV_ALERTE_OUVERTE, self._donnees_evenement(alerte)),
        ]
        for c in cibles:
            if c.notification:
                effets.append(self._notification(alerte, c, maintenant, cascade=True))
            if c.appel:
                effets.append(self._appel(alerte, c, maintenant))
        alerte.rang = cibles[0].rang
        alerte.suivant_a = maintenant + self.reglages.delai_suivant
        self._alertes[alerte.cle] = alerte
        return effets

    # ---------------------------------------------------------------- appels

    def issue_appel(
        self,
        cle: str,
        contact: str,
        issue: str,
        maintenant: float,
        tentative: int | None = None,
    ) -> list[EffetAlerte]:
        """Issue d'un appel, notée dans l'alerte et au journal ; ``"acquitte"``
        ne ferme rien (la touche passe par ``acquitter``). ``[]`` si l'alerte
        est close ou inconnue. ``tentative`` désigne l'appel (son entrée des
        prévenus) : deux appels vers la même personne peuvent se chevaucher
        (un tour suivant demandé avant la fin du précédent)."""
        alerte = self._alertes.get(cle)
        if alerte is None:
            return []
        appels = [
            p
            for p in alerte.prevenus
            if p.get("contact") == contact and p.get("canal") == "appel"
        ]
        cibles = [p for p in appels if tentative is not None and p.get("tentative") == tentative]
        if not cibles:
            # Tentative inconnue : le dernier appel sans issue, à défaut le dernier.
            cibles = [p for p in appels if p.get("issue") is None] or appels
        if cibles:
            cibles[-1]["issue"] = issue
        nom = next((c.nom for c in self.contacts if c.ident == contact), None)
        if nom is None:
            nom = next((p.get("nom") for p in reversed(appels)), contact)
        return [
            Inscrire(
                cle,
                f"Appel de {nom} : {LIBELLES_ISSUE.get(issue, issue)}",
                alerte.categorie is Categorie.CONTRAINTE,
            )
        ]

    def appels_en_attente(self) -> list[Appeler]:
        """Appels du rang en cours demandés et restés sans issue (en file ou en
        cours au moment d'un arrêt) : à redemander après un redémarrage (spec
        § 11), sans nouvelle entrée de prévenus (l'issue viendra sur celle-ci).
        Pour chaque personne du rang (hors auteurs d'une contrainte), seul son
        dernier appel compte, et seulement s'il suit sa dernière notification
        (sinon c'est l'appel d'un tour précédent)."""
        effets: list[Appeler] = []
        for alerte in self._alertes.values():
            for c in self._membres(alerte, alerte.rang):
                if not c.appel:
                    continue
                appel = notification = None
                for p in alerte.prevenus:
                    if p.get("contact") != c.ident:
                        continue
                    if p.get("canal") == "appel":
                        appel = p
                    elif p.get("canal") == "notification":
                        notification = p
                if appel is None or appel.get("issue") is not None:
                    continue
                if notification is not None and _avant(appel, notification):
                    continue
                tentative = appel.get("tentative")
                effets.append(
                    self._effet_appel(
                        alerte, c, tentative if isinstance(tentative, int) else None
                    )
                )
        return effets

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
        """Instant du prochain réveil nécessaire, ``None`` s'il n'y en a pas."""
        return min(
            (
                t
                for a in self._alertes.values()
                for t in (a.appel_a, a.suivant_a)
                if t is not None
            ),
            default=None,
        )

    def tic(self, maintenant: float) -> list[EffetAlerte]:
        """Traite toutes les échéances atteintes (une échéance passée pendant
        un arrêt s'exécute ici ; la suite repart de ``maintenant``)."""
        effets: list[EffetAlerte] = []
        for alerte in list(self._alertes.values()):
            while alerte.cle in self._alertes:
                appel, suivant = alerte.appel_a, alerte.suivant_a
                if appel is not None and appel <= maintenant and (suivant is None or appel <= suivant):
                    effets += self._appeler_rang(alerte, maintenant)
                elif suivant is not None and suivant <= maintenant:
                    effets += self._avancer(alerte, maintenant)
                else:
                    break
        return effets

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
