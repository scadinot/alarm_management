"""Capteurs : normalisation des états HA et suivi des piles (spec § 5.3)."""
from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_OFF, STATE_ON, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.util import dt as dt_util

from .machine import EtatCapteur

if TYPE_CHECKING:
    from .centrale import Centrale

DOMAINE_EVENT = "event"
_HORS_SERVICE = frozenset({STATE_UNAVAILABLE, STATE_UNKNOWN})


def normaliser(state: State | None) -> EtatCapteur:
    """État HA → état de capteur de la machine.

    Entité absente ou ``unavailable`` : injoignable ; ``unknown`` : inconnu ;
    ``on`` : ouvert ; ``off`` : fermé. Une
    entité ``event`` est au repos (fermée) quel que soit son horodatage, même
    ``unknown`` (jamais déclenchée) : la détection est l'arrivée d'un nouvel
    horodatage (``impulsion``), que la centrale traduit en ouverture suivie
    aussitôt d'une fermeture.
    """
    if state is None or state.state == STATE_UNAVAILABLE:
        return EtatCapteur.INJOIGNABLE
    if state.domain == DOMAINE_EVENT:
        return EtatCapteur.FERME
    if state.state == STATE_ON:
        return EtatCapteur.OUVERT
    if state.state == STATE_OFF:
        return EtatCapteur.FERME
    return EtatCapteur.INCONNU


def horodatage_event(state: State | None) -> str | None:
    """Horodatage d'une entité ``event`` (``None`` hors service ou autre domaine)."""
    if state is None or state.domain != DOMAINE_EVENT or state.state in _HORS_SERVICE:
        return None
    return state.state


def impulsion(
    state: State | None, dernier: str | None, *, apres: float | None = None
) -> bool:
    """Vrai si ``state`` porte un horodatage nouveau par rapport à ``dernier``.

    Un retour d'``unavailable`` au même horodatage n'est pas une détection.
    Sans horodatage de référence (entité hors service ou absente au
    démarrage), seul un horodatage postérieur à ``apres`` (mise en place de la
    centrale) compte : un horodatage restauré, plus ancien, est le repos.
    """
    horodatage = horodatage_event(state)
    if horodatage is None or horodatage == dernier:
        return False
    if dernier is not None or apres is None:
        return True
    date = dt_util.parse_datetime(horodatage)
    return date is not None and date.timestamp() > apres


def _pile_faible(state: State | None, seuil: float) -> tuple[bool, float | None] | None:
    """(faible, niveau) ; ``None`` si l'état n'est pas lisible (pas un franchissement).

    ``binary_sensor`` de pile : ``on`` = faible ; sinon pourcentage numérique.
    """
    if state is None or state.state in _HORS_SERVICE:
        return None
    if state.domain == "binary_sensor":
        if state.state not in (STATE_ON, STATE_OFF):
            return None
        return state.state == STATE_ON, None
    try:
        niveau = float(state.state)
    except ValueError:
        return None
    if not math.isfinite(niveau):  # nan / inf : illisible, et pas du JSON valide
        return None
    return niveau < seuil, niveau


class SuiviPiles:
    """Piles des appareils (capteurs, télécommandes, claviers) : signal une fois par passage sous le seuil.

    L'ensemble des piles déjà faibles est persisté avec l'état de la centrale :
    un rechargement ou un redémarrage ne répète pas le signal.
    """

    def __init__(self, hass: HomeAssistant, centrale: Centrale) -> None:
        self._hass = hass
        self._centrale = centrale
        self._faibles: set[str] = set()
        self._niveaux: dict[str, float | None] = {}
        self._arret: CALLBACK_TYPE | None = None

    def instantane(self) -> list[str]:
        """Appareils dont la pile est faible (JSON pur)."""
        return sorted(self._faibles)

    def niveaux(self) -> dict[str, dict[str, Any]]:
        """Dernier niveau lu de chaque appareil dont la pile a été lue (JSON pur)."""
        niveaux = {
            i: {"niveau": n, "faible": i in self._faibles}
            for i, n in self._niveaux.items()
        }
        # Pile faible restaurée dont l'entité est illisible : « faible » sans niveau.
        for ident in self._faibles - niveaux.keys():
            niveaux[ident] = {"niveau": None, "faible": True}
        return dict(sorted(niveaux.items()))

    def restaurer(self, donnees: object) -> None:
        """Reprend l'instantané ; ignore ce qui n'est pas une liste de capteurs connus
        (un élément qui n'est pas un identifiant texte est écarté)."""
        if isinstance(donnees, list):
            self._faibles = {
                i for i in donnees if isinstance(i, str) and i in self._centrale.entites_piles
            }

    @callback
    def demarrer(self) -> None:
        """Évalue les piles actuelles puis suit leurs changements."""
        for ident, entite in self._centrale.entites_piles.items():
            self._evaluer(ident, self._hass.states.get(entite))
        entites = sorted(set(self._centrale.entites_piles.values()))
        if entites:
            self._arret = async_track_state_change_event(self._hass, entites, self._changement)

    @callback
    def arreter(self) -> None:
        if self._arret is not None:
            self._arret()
            self._arret = None

    @callback
    def _changement(self, event: Event[EventStateChangedData]) -> None:
        entite = event.data["entity_id"]
        for ident, pile in self._centrale.entites_piles.items():
            if pile == entite:
                self._evaluer(ident, event.data["new_state"])

    @callback
    def _evaluer(self, ident: str, state: State | None) -> None:
        lu = _pile_faible(state, self._centrale.seuil_pile)
        if lu is None:
            return
        faible, niveau = lu
        change = ident not in self._niveaux or self._niveaux[ident] != niveau
        self._niveaux[ident] = niveau
        if faible and ident not in self._faibles:
            self._faibles.add(ident)
            self._centrale.signaler_pile(ident, niveau, faible=True)
        elif not faible and ident in self._faibles:
            self._faibles.discard(ident)
            self._centrale.signaler_pile(ident, niveau, faible=False)
        elif change:  # le franchissement notifie déjà via ``signaler_pile``
            self._centrale.pile_mise_a_jour()
