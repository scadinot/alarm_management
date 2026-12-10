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
_FORMAT_ENTITE = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")  # toujours en fullmatch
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
        arrondi = round(x, decimales)
        if arrondi == 0:
            arrondi = 0.0  # jamais « -0 » : -0.3 à 0 décimale se lit « 0 »
        return f"{arrondi:.{decimales}f}".replace(".", ",")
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


def _decimales(ligne: dict[str, Any]) -> int | None:
    """Décimales demandées ; tout autre chose qu'un entier (booléen compris) : absent."""
    decimales = ligne.get("decimales")
    if isinstance(decimales, bool) or not isinstance(decimales, int):
        return None
    return decimales


def _rendre_ligne(ligne: dict[str, Any], lire: Lecteur) -> RenduLigne:
    entite = ligne.get("entite")
    if not isinstance(entite, str) or not _FORMAT_ENTITE.fullmatch(entite):
        return RenduLigne(None, None, "entite_invalide")
    if not str(ligne.get("phrase") or "").strip():
        return RenduLigne(None, None, "phrase_vide")
    valeur = _mettre_en_forme(
        lire(entite, ligne.get("attribut") or None), _decimales(ligne)
    )
    if valeur is None:
        inconnu = str(ligne.get("si_inconnu") or "").strip()
        return RenduLigne(None, inconnu or None)
    phrase = _phrase_retenue(ligne, valeur).replace("{valeur}", valeur)
    return RenduLigne(valeur, phrase or None)


def rendre_lignes(lignes: list[Any], lire: Lecteur) -> list[RenduLigne]:
    """Rend chaque ligne ; une ligne en défaut est signalée sans bloquer les autres.

    Rendu tolérant (brouillon de l'aperçu) : une ligne aux types inattendus
    (pas un objet, cas qui n'est pas un objet, décimales hors limites…) donne
    l'erreur ``ligne_invalide`` au lieu de faire échouer tout le message.
    """
    rendu: list[RenduLigne] = []
    for ligne in lignes:
        try:
            rendu.append(_rendre_ligne(ligne, lire))
        except Exception:  # noqa: BLE001 - ligne aberrante : signalée, les autres sont lues
            rendu.append(RenduLigne(None, None, "ligne_invalide"))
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


def _non_blanc(texte: str) -> str:
    """Refuse une phrase faite d'espaces ; la garde telle quelle sinon."""
    if not texte.strip():
        raise vol.Invalid("phrase vide")
    return texte


def _entite(texte: str) -> str:
    """Forme ``domaine.objet``, sur toute la chaîne (pas de saut de ligne final)."""
    if not _FORMAT_ENTITE.fullmatch(texte):
        raise vol.Invalid("entité invalide")
    return texte


def _sans_booleen(valeur: Any) -> Any:
    """``True`` est un ``int`` pour Python : refusé comme nombre de décimales."""
    if isinstance(valeur, bool):
        raise vol.Invalid("booléen refusé")
    return valeur


_TEXTE = vol.All(str, vol.Length(max=MAX_TEXTE))
_PHRASE = vol.All(str, vol.Length(min=1, max=MAX_TEXTE), _non_blanc)

SCHEMA_LIGNES = vol.Schema(
    vol.All(
        [
            vol.Schema(
                {
                    vol.Required("entite"): vol.All(str, _entite),
                    vol.Optional("attribut"): _TEXTE,
                    vol.Optional("decimales"): vol.All(_sans_booleen, int, vol.Range(0, 3)),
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

# Refus de l'enregistrement en mode lignes, en français.
AU_MOINS_UNE_LIGNE = "Au moins une ligne est nécessaire en mode Lignes."
TROP_DE_LIGNES = f"{MAX_LIGNES} lignes au plus."
_CHAMPS_INVALIDES = {
    "entite": "entité invalide",
    "attribut": "attribut invalide",
    "decimales": "décimales invalides",  # accord : champ au pluriel
    "phrase": "phrase invalide",
    "si_inconnu": "« si inconnu » invalide",
    "cas": "cas invalide",
    "contient": "contient invalide",
}


def _champ_invalide(champ: Any) -> str:
    return _CHAMPS_INVALIDES.get(champ, f"champ « {champ} » invalide")


def expliquer_refus(err: vol.Invalid) -> str:
    """Message d'un refus de ``SCHEMA_LIGNES`` (première erreur) : la ligne, le
    cas et le champ en cause, numérotés à partir de 1. Un chemin vide ne vient
    que de la limite du nombre de lignes (la commande impose déjà une liste)."""
    chemin = list(err.path)
    if not chemin or not isinstance(chemin[0], int):
        return TROP_DE_LIGNES
    ligne, reste = chemin[0] + 1, chemin[1:]
    if not reste:
        return f"Ligne {ligne} invalide"
    if reste[0] == "cas" and len(reste) > 1 and isinstance(reste[1], int):
        cas = reste[1] + 1
        if len(reste) == 2:
            return f"Ligne {ligne}, cas {cas} invalide"
        return f"Ligne {ligne}, cas {cas} : {_champ_invalide(reste[2])}"
    return f"Ligne {ligne} : {_champ_invalide(reste[0])}"
