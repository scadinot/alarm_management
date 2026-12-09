"""Codes d'Alarm Management : hachage, vérification et blocage par source.

Module pur (aucune dépendance à Home Assistant). Un code n'est jamais écrit en
clair : seules des empreintes ``scrypt`` salées sont conservées, et ni les
exceptions, ni l'instantané ne contiennent de code ou d'empreinte.

Blocage (spec § 5.4) : 5 codes faux en 10 minutes glissantes depuis une même
source la bloquent 10 minutes à partir de la 5e erreur. Le clavier n'est
jamais bloqué : au-delà de 5 erreurs, 30 s doivent s'écouler depuis la
dernière avant qu'un nouvel essai soit examiné. Un essai refusé (source
bloquée ou clavier en attente) n'est pas vérifié, ne compte pas comme une
erreur et ne révèle pas si le code était bon.
"""
from __future__ import annotations

import hashlib
import hmac
import os
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

SOURCE_CLAVIER = "clavier:"

ESSAIS_MAX = 5
FENETRE_ERREURS = 600.0
DUREE_BLOCAGE = 600.0
ATTENTE_CLAVIER = 30.0

_N, _R, _P = 2**14, 8, 1
_LONGUEUR_SEL = 16


def _scrypt(code: str, sel: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(
        code.encode(), salt=sel, n=n, r=r, p=p, maxmem=128 * n * r * 2 + (1 << 20)
    )


def hacher(code: str) -> str:
    """Empreinte salée du code : ``scrypt$n$r$p$sel$empreinte`` (hexadécimal)."""
    sel = os.urandom(_LONGUEUR_SEL)
    return f"scrypt${_N}${_R}${_P}${sel.hex()}${_scrypt(code, sel, _N, _R, _P).hex()}"


def verifier(code: str, empreinte: str) -> bool:
    """Vrai si ``code`` correspond à ``empreinte`` ; faux si elle est illisible."""
    try:
        algo, n, r, p, sel, attendue = empreinte.split("$")
        if algo != "scrypt":
            return False
        calculee = _scrypt(code, bytes.fromhex(sel), int(n), int(r), int(p))
        return hmac.compare_digest(calculee, bytes.fromhex(attendue))
    except (ValueError, TypeError, AttributeError):
        return False


def code_valide(code: str) -> bool:
    """Un code est composé de 4 à 12 chiffres ASCII."""
    return code.isascii() and code.isdigit() and 4 <= len(code) <= 12


@dataclass(frozen=True)
class Personne:
    """Personne connue de la centrale ; ``empreinte`` None : contact sans code."""

    ident: str
    nom: str
    empreinte: str | None
    empreinte_contrainte: str | None
    arret_permis: bool
    entite_personne: str | None
    notify: str | None
    telephone: str | None
    rang: int = 0  # place dans la cascade d'appels ; 0 = hors cascade
    canaux: frozenset[str] = frozenset({"notification", "appel"})


@dataclass(frozen=True)
class Resultat:
    """Issue d'un essai ; ``attente`` : secondes avant un nouvel essai ;
    ``vient_de_bloquer`` : cet essai faux a bloqué la source."""

    personne: Personne | None
    contrainte: bool = False
    bloque: bool = False
    attente: float = 0.0
    vient_de_bloquer: bool = False


class Verificateur:
    """Vérifie les codes et tient les compteurs d'erreurs par source."""

    def __init__(self, personnes: Sequence[Personne]) -> None:
        self._personnes = tuple(personnes)
        self._erreurs: dict[str, list[float]] = {}
        self._bloque_jusqua: dict[str, float] = {}

    def verifier(self, source: str, code: str, maintenant: float) -> Resultat:
        """Examine un essai de ``source`` à l'instant ``maintenant``."""
        clavier = source.startswith(SOURCE_CLAVIER)
        if not clavier:
            fin = self._bloque_jusqua.get(source)
            if fin is not None:
                if maintenant < fin:
                    return Resultat(None, bloque=True, attente=fin - maintenant)
                del self._bloque_jusqua[source]
                self._erreurs.pop(source, None)
        erreurs = [
            t for t in self._erreurs.get(source, []) if maintenant - t < FENETRE_ERREURS
        ]
        if clavier and len(erreurs) >= ESSAIS_MAX:
            attente = erreurs[-1] + ATTENTE_CLAVIER - maintenant
            if attente > 0:
                self._erreurs[source] = erreurs
                return Resultat(None, attente=attente)

        trouve: Resultat | None = None
        # Sans court-circuit : chaque empreinte existante est calculée, que le
        # code soit normal, sous contrainte ou faux (même nombre de scrypt).
        for p in self._personnes:
            normal = p.empreinte is not None and verifier(code, p.empreinte)
            contrainte = p.empreinte_contrainte is not None and verifier(
                code, p.empreinte_contrainte
            )
            if normal:
                trouve = trouve or Resultat(p)
            elif contrainte:
                trouve = trouve or Resultat(p, contrainte=True)
        if trouve is not None:
            self._erreurs.pop(source, None)
            return trouve

        erreurs.append(maintenant)
        self._erreurs[source] = erreurs
        if not clavier and len(erreurs) >= ESSAIS_MAX:
            self._bloque_jusqua[source] = maintenant + DUREE_BLOCAGE
            return Resultat(None, vient_de_bloquer=True)
        return Resultat(None)

    def instantane(self) -> dict[str, Any]:
        """Compteurs en JSON pur (aucun code, aucune empreinte)."""
        return {
            "sources": {
                s: {
                    "erreurs": list(self._erreurs.get(s, [])),
                    "bloque_jusqua": self._bloque_jusqua.get(s),
                }
                for s in sorted(set(self._erreurs) | set(self._bloque_jusqua))
            }
        }

    def restaurer(self, donnees: dict[str, Any]) -> None:
        """Reprend un instantané ; tolère clés absentes ou valeurs invalides."""
        self._erreurs = {}
        self._bloque_jusqua = {}
        sources = donnees.get("sources") if isinstance(donnees, dict) else None
        if not isinstance(sources, dict):
            return
        for s, d in sources.items():
            if not isinstance(s, str) or not isinstance(d, dict):
                continue
            erreurs = d.get("erreurs")
            if isinstance(erreurs, list):
                liste = [float(t) for t in erreurs if isinstance(t, (int, float))]
                if liste:
                    self._erreurs[s] = liste
            fin = d.get("bloque_jusqua")
            if isinstance(fin, (int, float)) and not isinstance(fin, bool):
                self._bloque_jusqua[s] = float(fin)
