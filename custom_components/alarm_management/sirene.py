"""Pilotage des sirènes : entités ``siren.*`` ou ``switch.*`` (spec § 5.6)."""
from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine, Sequence
from datetime import datetime
from typing import Any

from homeassistant.components.siren import SirenEntityFeature
from homeassistant.const import ATTR_ENTITY_ID, ATTR_SUPPORTED_FEATURES
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback, split_entity_id
from homeassistant.helpers.event import async_call_later

_LOGGER = logging.getLogger(__name__)

DUREE_ESSAI = 2
DELAI_APPEL = 10.0  # secondes au plus par appel de service
MESSAGE_RODAGE = "Sirène inhibée (rodage)"
# Libellés des appels pour le journal d'un échec (jamais le texte de l'erreur).
_ACTIONS = {"turn_on": "la mise en marche", "turn_off": "l'arrêt"}

_Appel = tuple[str, str, dict[str, Any]]


class Sirenes:
    """Met en marche et coupe les sirènes configurées.

    ``siren.*`` reçoit ``duration`` si l'entité le permet ; sinon (et pour
    ``switch.*``) l'arrêt est programmé ici. Chaque mise en marche remplace la
    précédente : l'arrêt programmé en cours est annulé, et un compteur de
    génération empêche un arrêt programmé déjà parti de couper une sirène
    rallumée entre-temps. Les commandes s'exécutent dans l'ordre (verrou
    propre aux sirènes) ; les appels d'une commande partent en parallèle,
    chacun borné à 10 s, une erreur n'arrêtant que l'entité concernée.

    ``marche``, ``arret``, ``essai`` et l'arrêt programmé lancent la commande en
    tâche suivie (annulée au déchargement) : la centrale n'attend jamais une sirène. En
    rodage, aucun appel : une mise en marche est seulement inscrite au journal.
    Un appel en échec ou sans réponse est tracé et inscrit au journal.
    """

    def __init__(
        self,
        hass: HomeAssistant,
        entites: Sequence[str],
        rodage: bool,
        *,
        journaliser: Callable[[str], None] | None = None,
    ) -> None:
        self._hass = hass
        self._entites = list(entites)
        self._rodage = rodage
        self._journaliser = journaliser
        self._verrou = asyncio.Lock()
        self._generation = 0
        self._arret_programme: CALLBACK_TYPE | None = None
        self._essai_en_cours = False
        self._taches: set[asyncio.Task[None]] = set()

    # ------------------------------------------------ commandes en tâche suivie

    @callback
    def marche(self, duree: int | None) -> None:
        self._lancer(self.async_marche(duree))

    @callback
    def arret(self) -> None:
        self._lancer(self.async_arret())

    @callback
    def essai(self) -> None:
        self._lancer(self.async_essai())

    def _lancer(self, commande: Coroutine[Any, Any, None]) -> None:
        tache = self._hass.async_create_task(commande, "alarm_management sirène")
        self._taches.add(tache)
        tache.add_done_callback(self._taches.discard)

    # -------------------------------------------------------------- commandes

    async def async_marche(self, duree: int | None, *, essai: bool = False) -> None:
        """Met en marche, pour ``duree`` secondes si elle est donnée."""
        async with self._verrou:
            self._generation += 1
            self._annuler_arret()
            self._essai_en_cours = False
            if self._rodage:
                if self._journaliser is not None:
                    self._journaliser(MESSAGE_RODAGE)
                return
            appels: list[_Appel] = []
            a_couper: list[str] = []
            for entite in self._entites:
                domaine = split_entity_id(entite)[0]
                donnees: dict[str, Any] = {ATTR_ENTITY_ID: entite}
                if domaine == "siren" and duree is not None and self._avec_duree(entite):
                    donnees["duration"] = duree
                else:
                    a_couper.append(entite)
                appels.append((domaine, "turn_on", donnees))
            # Posé avant l'attente : un déchargement pendant un turn_on lent
            # coupe quand même l'essai (le switch peut déjà être allumé).
            self._essai_en_cours = essai
            await self._appeler_tous(appels)
            if not a_couper:
                # Chaque sirène gère seule sa durée : rien à couper ici.
                self._essai_en_cours = False
            if duree is not None and a_couper:
                generation = self._generation

                @callback
                def _couper(_maintenant: datetime) -> None:
                    # Coupure en tâche suivie : annulée et attendue au déchargement.
                    self._lancer(self._async_couper(generation, a_couper))

                self._arret_programme = async_call_later(self._hass, duree, _couper)

    async def _async_couper(self, generation: int, entites: list[str]) -> None:
        """Arrêt programmé ; le drapeau d'essai reste vrai jusqu'à la fin de la
        coupure (un déchargement pendant le turn_off recoupe donc l'essai)."""
        async with self._verrou:
            if generation != self._generation:
                return  # une commande plus récente a pris la main
            self._arret_programme = None
            await self._appeler_tous(_arrets(entites))
            self._essai_en_cours = False

    async def async_arret(self) -> None:
        """Coupe toutes les sirènes (sans effet indésirable si elles le sont déjà).

        Un essai interrompu garde son drapeau jusqu'à la fin du turn_off : un
        déchargement pendant cette coupure la refait."""
        async with self._verrou:
            self._generation += 1
            self._annuler_arret()
            if not self._rodage:
                await self._appeler_tous(_arrets(self._entites))
            self._essai_en_cours = False

    async def async_essai(self) -> None:
        """Essai de sirène : 2 secondes."""
        await self.async_marche(DUREE_ESSAI, essai=True)

    async def async_arreter(self) -> None:
        """Déchargement : commandes en cours annulées, arrêt programmé annulé ;
        un essai en cours est coupé (une vraie sirène reste en l'état)."""
        self._generation += 1
        self._annuler_arret()
        taches = list(self._taches)
        for tache in taches:
            tache.cancel()
        await asyncio.gather(*taches, return_exceptions=True)
        if self._essai_en_cours and not self._rodage:
            self._essai_en_cours = False
            await self._appeler_tous(_arrets(self._entites))

    # ----------------------------------------------------------------- outils

    def _annuler_arret(self) -> None:
        if self._arret_programme is not None:
            self._arret_programme()
            self._arret_programme = None

    def _avec_duree(self, entite: str) -> bool:
        state = self._hass.states.get(entite)
        if state is None:
            return False
        fonctions = state.attributes.get(ATTR_SUPPORTED_FEATURES, 0) or 0
        return bool(fonctions & SirenEntityFeature.DURATION)

    async def _appeler_tous(self, appels: list[_Appel]) -> None:
        await asyncio.gather(*(self._appeler(*appel) for appel in appels))

    async def _appeler(self, domaine: str, service: str, donnees: dict[str, Any]) -> None:
        """Appel de service borné ; un échec est tracé et inscrit au journal,
        sans toucher aux autres."""
        entite = donnees[ATTR_ENTITY_ID]
        action = _ACTIONS.get(service, service)
        try:
            async with asyncio.timeout(DELAI_APPEL):
                await self._hass.services.async_call(domaine, service, donnees, blocking=True)
        except TimeoutError:
            _LOGGER.warning(
                "Sirène %s : %s.%s sans réponse après %s s",
                entite,
                domaine,
                service,
                DELAI_APPEL,
            )
            accord = "restée" if service == "turn_on" else "resté"
            self._noter(f"Sirène {entite} : {action} est {accord} sans réponse")
        except Exception as err:  # noqa: BLE001 - une sirène ne bloque pas les autres
            _LOGGER.warning(
                "Sirène %s : %s.%s en échec (%s)",
                entite,
                domaine,
                service,
                err,
            )
            self._noter(f"Sirène {entite} : {action} a échoué")

    def _noter(self, message: str) -> None:
        if self._journaliser is not None:
            self._journaliser(message)


def _arrets(entites: Sequence[str]) -> list[_Appel]:
    return [(split_entity_id(e)[0], "turn_off", {ATTR_ENTITY_ID: e}) for e in entites]
