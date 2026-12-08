"""Stockage de l'état et journal de l'intégration (spec § 5.11).

Aucun code (personne, contrainte, saisie erronée) n'est jamais écrit ici : le
journal ne stocke que le message construit par l'appelant.
"""
from __future__ import annotations

import logging
from dataclasses import asdict, dataclass, fields
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

CLE_ETAT = "alarm_management.etat"
CLE_JOURNAL = "alarm_management.journal"
VERSION = 1
DELAI_ECRITURE = 1.0
DUREE_JOURNAL = timedelta(days=90)
TAILLE_MAX_JOURNAL = 5000


class EtatIllisible(Exception):
    """L'état enregistré existe mais ne peut pas être lu (lecture en échec ou
    contenu qui n'est pas un dictionnaire). Le message ne reprend aucune donnée."""


class Stockage:
    """Instantanés de la machine et du vérificateur (un seul fichier)."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, VERSION, CLE_ETAT)

    async def async_charger(self) -> dict[str, Any]:
        """Instantané enregistré ; `{}` si absent (premier démarrage).

        Lève ``EtatIllisible`` si la lecture échoue ou si le contenu n'est pas
        un dictionnaire : ce n'est pas un premier démarrage, la centrale le
        signale. (Un JSON corrompu est mis de côté par HA lui-même, qui le
        signale dans les réparations et rend « absent ».)
        """
        try:
            donnees = await self._store.async_load()
        except Exception as err:  # noqa: BLE001 - toute erreur de lecture
            raise EtatIllisible("lecture de l'état enregistré en échec") from err
        if donnees is None:
            return {}
        if not isinstance(donnees, dict):
            raise EtatIllisible("état enregistré qui n'est pas un dictionnaire")
        return donnees

    def planifier(self, instantane: dict[str, Any]) -> None:
        """Écriture différée (1 s), regroupant les changements rapprochés."""
        self._store.async_delay_save(lambda: instantane, DELAI_ECRITURE)

    async def async_ecrire_maintenant(self, instantane: dict[str, Any]) -> None:
        """Écriture immédiate (arrêt de HA)."""
        await self._store.async_save(instantane)


@dataclass
class Entree:
    """Ligne du journal. `horodatage` : ISO 8601 UTC."""

    horodatage: str
    type: str
    message: str
    par: str | None = None
    capteur: str | None = None
    masque: bool = False
    alerte: str | None = None


def _date(horodatage: str) -> datetime:
    """Date aware ; ValueError si illisible ou sans fuseau."""
    date = datetime.fromisoformat(horodatage)
    if date.tzinfo is None:
        raise ValueError("horodatage sans fuseau")
    return date


def _valide(entree: Entree) -> bool:
    """Entrée bien formée : horodatage aware, textes, `masque` booléen."""
    try:
        _date(entree.horodatage)
    except (TypeError, ValueError):
        return False
    return (
        isinstance(entree.type, str)
        and isinstance(entree.message, str)
        and isinstance(entree.masque, bool)
    )


def _depuis_dict(brut: Any) -> Entree | None:
    """Entrée reconstruite, ou None si la ligne est malformée."""
    if not isinstance(brut, dict):
        return None
    noms = {f.name for f in fields(Entree)}
    try:
        entree = Entree(**{k: v for k, v in brut.items() if k in noms})
    except TypeError:
        return None
    return entree if _valide(entree) else None


class Journal:
    """Journal borné : 90 jours et 5 000 entrées, enregistré en différé."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._store: Store[dict[str, Any]] = Store(hass, VERSION, CLE_JOURNAL)
        self._entrees: list[Entree] = []  # de la plus ancienne à la plus récente

    async def async_charger(self) -> None:
        """Recharge le journal ; les lignes malformées sont ignorées."""
        try:
            donnees = await self._store.async_load()
        except Exception:  # noqa: BLE001
            donnees = None
        brutes = donnees.get("entrees") if isinstance(donnees, dict) else None
        if not isinstance(brutes, list):
            brutes = []
        entrees = [e for e in map(_depuis_dict, brutes) if e is not None]
        if len(entrees) < len(brutes):
            _LOGGER.warning(
                "Journal : %s ligne(s) malformée(s) écartée(s) au chargement",
                len(brutes) - len(entrees),
            )
        self._entrees = sorted(entrees, key=lambda e: _date(e.horodatage))
        self._purger()

    def ajouter(self, entree: Entree) -> None:
        """Ajoute une entrée puis purge.

        Une entrée dont l'horodatage est illisible ou sans fuseau est rejetée
        sans erreur (jamais de plantage du journal).
        """
        if not _valide(entree):
            # Seul le type est journalisé : jamais le message (code, personne).
            _LOGGER.warning("Journal : entrée de type %r rejetée (malformée)", entree.type)
            return
        self._entrees.append(entree)
        self._entrees.sort(key=lambda e: _date(e.horodatage))
        self._purger()
        self._planifier()

    def _purger(self) -> None:
        """Retire les entrées de plus de 90 jours (par rapport à maintenant),
        puis garde les 5 000 plus récentes."""
        limite = dt_util.utcnow() - DUREE_JOURNAL
        self._entrees = [e for e in self._entrees if _date(e.horodatage) >= limite]
        del self._entrees[: max(0, len(self._entrees) - TAILLE_MAX_JOURNAL)]

    def lire(
        self,
        *,
        types: set[str] | None = None,
        limite: int = 200,
        avec_masques: bool = False,
    ) -> list[Entree]:
        """Entrées les plus récentes d'abord ; masquées exclues par défaut.

        Les entrées de plus de 90 jours sont d'abord purgées (et la purge
        enregistrée) : sans nouvel ajout, rien d'expiré n'est renvoyé."""
        avant = len(self._entrees)
        self._purger()
        if len(self._entrees) < avant:
            self._planifier()
        retenues = [
            e
            for e in reversed(self._entrees)
            if (avec_masques or not e.masque) and (types is None or e.type in types)
        ]
        return retenues[: max(0, limite)]

    def demasquer(self, alerte: str) -> None:
        """Rend visibles toutes les entrées de cette alerte."""
        trouve = False
        for e in self._entrees:
            if e.alerte == alerte and e.masque:
                e.masque = False
                trouve = True
        if trouve:
            self._planifier()

    async def async_ecrire_maintenant(self) -> None:
        """Écriture immédiate (arrêt de HA)."""
        await self._store.async_save(self._donnees())

    def _donnees(self) -> dict[str, Any]:
        return {"entrees": [asdict(e) for e in self._entrees]}

    def _planifier(self) -> None:
        self._store.async_delay_save(self._donnees, DELAI_ECRITURE)
