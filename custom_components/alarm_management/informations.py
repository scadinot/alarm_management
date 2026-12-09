"""Message d'informations du menu entrant (choix 5), composé par lignes.

Module pur côté calcul : ``composer`` et ``rendre_lignes`` ne connaissent que
un lecteur de valeurs (``Lecteur``), le même pour le téléphone et pour
l'aperçu du panneau. Les phrases ne passent jamais par le moteur de modèles :
seul ``{valeur}`` y est remplacé.
"""
from __future__ import annotations

import math
import re
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers.template import Template

INFORMATIONS_ABSENTES = "Aucune information configurée."
INFORMATIONS_EN_ERREUR = "Informations indisponibles."

# Valeur brute de l'état (attribut ``None``) ou de l'attribut ; ``None`` si
# l'entité ou l'attribut manque.
Lecteur = Callable[[str, "str | None"], Any]

MAX_LIGNES = 12
MAX_TEXTE = 300
MAX_CAS = 6
MAX_CONTIENT = 6
_FORMAT_ENTITE = re.compile(r"^[a-z0-9_]+\.[a-z0-9_]+$")
_VALEURS_INCONNUES = ("unknown", "unavailable")


@dataclass(frozen=True)
class RenduLigne:
    """Résultat d'une ligne : valeur mise en forme, phrase retenue, erreur."""

    valeur: str | None
    phrase: str | None
    erreur: str | None = None


def _nombre(brut: Any) -> float | None:
    """Le nombre que représente la valeur, ou ``None`` (booléens exclus)."""
    if isinstance(brut, bool):
        return None
    if isinstance(brut, (int, float)):
        x = float(brut)
    elif isinstance(brut, str):
        try:
            x = float(brut)
        except ValueError:
            return None
    else:
        return None
    return x if math.isfinite(x) else None


def _mettre_en_forme(brut: Any, decimales: int | None) -> str | None:
    """Valeur écrite pour la voix, ou ``None`` si elle est inconnue."""
    if brut is None:
        return None
    if isinstance(brut, str) and (
        not brut.strip() or brut.strip().lower() in _VALEURS_INCONNUES
    ):
        return None
    x = _nombre(brut)
    if decimales is not None:
        if x is None:
            return None
        return f"{round(x, decimales):.{decimales}f}".replace(".", ",")
    texte = str(brut)
    return texte.replace(".", ",") if x is not None else texte


def _phrase_retenue(ligne: dict[str, Any], valeur: str) -> str:
    """Phrase du premier cas qui correspond, sinon phrase par défaut."""
    cherche = valeur.casefold()
    for cas in ligne.get("cas") or []:
        textes = [t for t in cas.get("contient") or [] if t]
        if any(t.casefold() in cherche for t in textes):
            return str(cas.get("phrase") or "")
    return str(ligne.get("phrase") or "")


def rendre_lignes(lignes: list[dict[str, Any]], lire: Lecteur) -> list[RenduLigne]:
    """Rend chaque ligne ; une ligne en défaut est signalée sans bloquer les autres."""
    rendu: list[RenduLigne] = []
    for ligne in lignes:
        entite = ligne.get("entite")
        if not isinstance(entite, str) or not _FORMAT_ENTITE.match(entite):
            rendu.append(RenduLigne(None, None, "entite_invalide"))
            continue
        if not str(ligne.get("phrase") or "").strip():
            rendu.append(RenduLigne(None, None, "phrase_vide"))
            continue
        decimales = ligne.get("decimales")
        valeur = _mettre_en_forme(
            lire(entite, ligne.get("attribut") or None),
            decimales if isinstance(decimales, int) else None,
        )
        if valeur is None:
            inconnu = str(ligne.get("si_inconnu") or "").strip()
            rendu.append(RenduLigne(None, inconnu or None))
            continue
        phrase = _phrase_retenue(ligne, valeur).replace("{valeur}", valeur)
        rendu.append(RenduLigne(valeur, phrase or None))
    return rendu


def composer(lignes: list[dict[str, Any]], lire: Lecteur) -> str:
    """Texte lu au téléphone : les phrases retenues, jointes par une espace."""
    if not lignes:
        return INFORMATIONS_ABSENTES
    phrases = [r.phrase for r in rendre_lignes(lignes, lire) if r.phrase]
    return " ".join(phrases) if phrases else INFORMATIONS_EN_ERREUR


def lecteur_hass(hass: HomeAssistant) -> Lecteur:
    """Lecteur branché sur les états de Home Assistant."""

    def lire(entite: str, attribut: str | None) -> Any:
        etat = hass.states.get(entite)
        if etat is None:
            return None
        return etat.state if attribut is None else etat.attributes.get(attribut)

    return lire


def rendre_modele(hass: HomeAssistant, modele: str) -> str:
    """Rend le modèle Jinja du mode expert ; lève ``TemplateError`` s'il échoue."""
    rendu = Template(modele, hass).async_render(parse_result=False)
    return str(rendu).strip() or INFORMATIONS_ABSENTES


_TEXTE = vol.All(str, vol.Length(max=MAX_TEXTE))
_PHRASE = vol.All(str, vol.Length(min=1, max=MAX_TEXTE))

SCHEMA_LIGNES = vol.Schema(
    vol.All(
        [
            vol.Schema(
                {
                    vol.Required("entite"): vol.All(str, vol.Match(_FORMAT_ENTITE)),
                    vol.Optional("attribut"): _TEXTE,
                    vol.Optional("decimales"): vol.All(int, vol.Range(0, 3)),
                    vol.Optional("cas"): vol.All(
                        [
                            vol.Schema(
                                {
                                    vol.Required("contient"): vol.All(
                                        [_TEXTE], vol.Length(max=MAX_CONTIENT)
                                    ),
                                    vol.Required("phrase"): _PHRASE,
                                }
                            )
                        ],
                        vol.Length(max=MAX_CAS),
                    ),
                    vol.Required("phrase"): _PHRASE,
                    vol.Optional("si_inconnu"): _TEXTE,
                }
            )
        ],
        vol.Length(max=MAX_LIGNES),
    )
)
