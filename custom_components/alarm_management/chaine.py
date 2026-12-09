"""Surveillance de la chaîne d'alerte (spec § 7) : l'app ha-sip-ng tourne-t-elle
et la ligne SIP est-elle enregistrée ?

Partie pure (``EtatChaine``, horloge en paramètre) : décide quand une alerte est
due. Partie HA (``SurveillanceChaine``) : lit l'app (Supervisor) et le capteur
d'enregistrement toutes les 60 s et à chaque changement du capteur, puis rend
les messages à l'Alerteur. Après un redémarrage de HA le capteur est absent
jusqu'à ce que l'app se réenregistre (jusqu'à 10 min) : tant que l'état est
illisible, l'alerte n'est due qu'après 15 min.
"""
from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import timedelta
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.util import dt as dt_util

_LOGGER = logging.getLogger(__name__)

DELAI_DEFAUT = 300.0  # app arrêtée ou ligne non enregistrée : alerte après 5 min
DELAI_ILLISIBLE = 900.0  # état illisible : alerte après 15 min
PERIODE_LECTURE = 60.0

ENREGISTRE = "registered"
ETATS_DEFAUT_LIGNE = ("unregistered", "failed")

GENRE_APP = "app"
GENRE_LIGNE = "ligne"
GENRE_ILLISIBLE = "illisible"

MESSAGE_APP = "Chaîne d'alerte : app ha-sip-ng arrêtée"
MESSAGE_ILLISIBLE = "Chaîne d'alerte : enregistrement SIP illisible"
MESSAGE_RETABLIE = "Chaîne d'alerte rétablie"


def _message_ligne(etat: str) -> str:
    return f"Chaîne d'alerte : ligne SIP non enregistrée ({etat})"


class EtatChaine:
    """Décide des alertes de la chaîne ; ``debut`` est la fin de la stabilisation
    de la centrale (rien ne compte avant)."""

    def __init__(self, debut: float = 0.0) -> None:
        self._debut = debut
        self._genre: str | None = None  # défaut en cours (None : chaîne saine)
        self._depuis = 0.0
        self._alerte = False  # alerte envoyée pour le défaut en cours
        self._signale = False  # une alerte a été envoyée depuis le dernier retour
        self._operationnelle: bool | None = None

    @property
    def operationnelle(self) -> bool | None:
        """``True`` app démarrée et ligne enregistrée ; ``False`` défaut ;
        ``None`` illisible."""
        return self._operationnelle

    def evaluer(
        self, app: bool | None, enregistrement: str | None, maintenant: float
    ) -> list[str]:
        """Prend une lecture (``None`` : illisible) ; rend les alertes à ouvrir."""
        if app is False:
            genre, message, delai = GENRE_APP, MESSAGE_APP, DELAI_DEFAUT
            self._operationnelle = False
        elif enregistrement in ETATS_DEFAUT_LIGNE:
            genre, message, delai = GENRE_LIGNE, _message_ligne(enregistrement), DELAI_DEFAUT
            self._operationnelle = False
        elif app is None or enregistrement != ENREGISTRE:
            genre, message, delai = GENRE_ILLISIBLE, MESSAGE_ILLISIBLE, DELAI_ILLISIBLE
            self._operationnelle = None
        else:
            self._operationnelle = True
            self._genre = None
            self._alerte = False
            if self._signale:
                self._signale = False
                return [MESSAGE_RETABLIE]
            return []

        if genre != self._genre:
            self._genre = genre
            self._alerte = False
            self._depuis = max(maintenant, self._debut)  # le compte part de ``debut``
        if not self._alerte and maintenant - self._depuis >= delai:
            self._alerte = True
            self._signale = True
            return [message]
        return []


async def etat_app(hass: HomeAssistant, slug: str) -> bool | None:
    """L'app est-elle démarrée ? ``None`` si le Supervisor est indisponible ou
    l'app inconnue. Ne lève jamais."""
    try:
        from homeassistant.components.hassio import get_addons_info

        info = get_addons_info(hass).get(slug)
    except Exception:  # noqa: BLE001 - Supervisor absent ou pas prêt : illisible
        return None
    if not info:
        return None
    return info.get("state") == "started"


class SurveillanceChaine:
    """Lit l'app et le capteur d'enregistrement, et alerte par ``sur_alerte``."""

    def __init__(
        self,
        hass: HomeAssistant,
        slug: str,
        capteur: str | None,
        sur_alerte: Callable[[str], None],
        sur_changement: Callable[[], None],
    ) -> None:
        self._hass = hass
        self._slug = slug
        self._capteur = capteur
        self._sur_alerte = sur_alerte
        self._sur_changement = sur_changement
        self._etat = EtatChaine()
        self._desabonnements: list[CALLBACK_TYPE] = []
        self._arretee = False

    @property
    def operationnelle(self) -> bool | None:
        return self._etat.operationnelle

    @callback
    def demarrer(self, debut: float) -> None:
        """Commence la surveillance ; ``debut`` : fin de la stabilisation."""
        if self._desabonnements or self._arretee:
            return
        self._etat = EtatChaine(debut)
        self._desabonnements.append(
            async_track_time_interval(
                self._hass, self._lire, timedelta(seconds=PERIODE_LECTURE)
            )
        )
        if self._capteur is not None:
            self._desabonnements.append(
                async_track_state_change_event(self._hass, [self._capteur], self._lire)
            )
        self._hass.async_create_task(self._lire())

    @callback
    def arreter(self) -> None:
        self._arretee = True
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()

    async def _lire(self, _evenement: Any = None) -> None:
        app = await etat_app(self._hass, self._slug)
        if self._arretee:
            return
        if self._capteur is None:
            # Pas de capteur d'enregistrement configuré : la chaîne est jugée sur
            # l'app seule, l'enregistrement est tenu pour lisible et correct.
            enregistrement: str | None = ENREGISTRE
        else:
            etat = self._hass.states.get(self._capteur)
            valeur = None if etat is None else etat.state
            enregistrement = None if valeur in (None, "unknown", "unavailable") else valeur
        avant = self._etat.operationnelle
        messages = self._etat.evaluer(app, enregistrement, dt_util.utcnow().timestamp())
        for message in messages:
            try:
                self._sur_alerte(message)
            except Exception:  # noqa: BLE001 - la surveillance continue
                _LOGGER.exception("Alerte de la chaîne d'alerte en échec")
        if messages or self._etat.operationnelle != avant:
            self._sur_changement()
