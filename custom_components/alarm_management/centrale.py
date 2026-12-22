"""Centrale : liaison entre Home Assistant et la machine d'états.

La centrale lit la configuration (options et sous-entrées), restaure l'état
persisté, transmet à la machine les changements des capteurs et les commandes,
applique ses effets (événements, journal, sirènes), tient une seule minuterie
sur ``prochaine_echeance()`` et persiste l'instantané après chaque changement.

Un même verrou sérialise tous les appels à la machine et au vérificateur de
codes (dont la vérification ``scrypt`` passe par l'exécuteur). Un code n'est
jamais écrit : ni au journal, ni dans les événements, ni dans les traces.
Une contrainte n'est jamais publiée sur le bus : l'alerte silencieuse qu'elle
ouvre (``Alerteur``) la garde au journal, masquée, sous sa clé d'alerte
(spec § 5.4).
"""
from __future__ import annotations

import asyncio
import copy
import logging
import math
from collections.abc import AsyncIterator, Callable, Mapping
from contextlib import asynccontextmanager
from functools import partial
from datetime import datetime
from typing import Any, TypeVar
from uuid import uuid4

from homeassistant.components import persistent_notification
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import (
    CALLBACK_TYPE,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    async_call_later,
    async_track_point_in_utc_time,
    async_track_state_change_event,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .alertes import Categorie, Moyen
from .alerteur import Alerteur
from .capteurs import SuiviPiles, horodatage_event, impulsion, normaliser
from .codes import Personne, Resultat, Verificateur
from .automatismes import Automatismes
from .commandes import Commandes
from .const import (
    CANAL_APPEL,
    CANAL_NOTIFICATION,
    CONF_CANAUX,
    CONF_RANG,
    CONF_ARRET_PERMIS,
    CONF_CODE,
    CONF_CONTRAINTE,
    CONF_DELAI_ENTREE_PROPRE,
    CONF_ENTITE,
    CONF_ENTITE_PERSONNE,
    CONF_ENTITE_PILE,
    CONF_EXCLUSION_AUTO,
    CONF_GROUPE,
    CONF_INCENDIE,
    CONF_MARCHE_FERMETURE,
    CONF_MODES_CAPTEUR,
    CONF_NOTIFY,
    CONF_OUVERT_PERMIS,
    CONF_RODAGE,
    CONF_SEUIL_PILE,
    CONF_SI_INJOIGNABLE,
    CONF_SIRENES,
    CONF_TELEPHONE,
    CONF_TOUJOURS_ACTIF,
    CONF_TYPE,
    CONF_UTILISE_DELAI_ENTREE,
    CONF_UTILISE_DELAI_SORTIE,
    DOMAIN,
    SOUS_ENTREE_CAPTEUR,
    SOUS_ENTREE_CLAVIER,
    SOUS_ENTREE_PERSONNE,
    SOUS_ENTREE_TELECOMMANDE,
)
from .machine import (
    EV_DURESS,
    EV_FAILED_TO_ARM,
    Capteur,
    Effet,
    Etat,
    EtatCapteur,
    Evenement,
    Machine,
    Mode,
    Reglages,
    Sirene,
    TypeCapteur,
)
from .sirene import DUREE_ESSAI, Sirenes
from .stockage import TAILLE_MAX_JOURNAL, Entree, EtatIllisible, Journal, Stockage

_LOGGER = logging.getLogger(__name__)

STABILISATION = 30.0  # secondes après la fin du démarrage de HA
STABILISATION_MAX = 120.0  # au plus, après la mise en place

EV_WRONG_CODE = "wrong_code"
EV_BATTERY_LOW = "battery_low"

# Types des entrées du journal.
J_MODE = "mode"
J_ALERTE = "alerte"
J_NOTIFICATION = "notification"
J_APPEL = "appel"
J_CAPTEUR = "capteur"
J_CODE = "code"
J_SIRENE = "sirene"
J_MAINTENANCE = "maintenance"
J_SYSTEME = "systeme"

# Lignes du journal qui sont un déclenchement (les autres alertes n'en sont pas).
MESSAGE_PANIQUE = "Panique"
LIBELLES_DECLENCHEMENT = {"intrusion": "Déclenchement", "incendie": "Incendie", "fuite": "Fuite"}
DEBUTS_DECLENCHEMENT = tuple(f"{libelle} : " for libelle in LIBELLES_DECLENCHEMENT.values())

# Raisons de refus d'une commande (en plus de celles de la machine).
REFUS_CODE_FAUX = "code_faux"
REFUS_BLOQUE = "bloque"
REFUS_NON_PERMIS = "not_allowed"
REFUS_CODE_REQUIS = "code_requis"
REFUS_PASSER_DELAI = "passer_delai"  # fin du délai refusée : la marche continue

NOMS_MODES = {Mode.ABSENT: "Absent", Mode.NUIT: "Nuit", Mode.VACANCES: "Vacances"}
# Raisons d'un refus de marche, en clair (``capteurs_ouverts`` : les noms).
RAISONS_REFUS = {"mode_inactif": "mode inactif", "etat_incompatible": "centrale déjà en marche"}

_T = TypeVar("_T")

_ERREURS_RESTAURATION = (AssertionError, AttributeError, KeyError, TypeError, ValueError)

NOTIFICATION_RESTAURATION = f"{DOMAIN}_restauration"
MESSAGE_RESTAURATION = (
    "L'état enregistré de l'alarme est illisible : la centrale a été remise à "
    "l'arrêt. Vérifiez son état et remettez-la en marche si besoin."
)


def message_code_faux(source: str) -> str:
    """Message de journal d'un code erroné : la source seulement, jamais le code."""
    return f"Code erroné (source : {source})"


def _capteurs(entry: ConfigEntry) -> tuple[dict[str, Capteur], dict[str, str], dict[str, str]]:
    """Capteurs configurés, leurs entités et leurs entités de pile, par sous-entrée."""
    capteurs: dict[str, Capteur] = {}
    entites: dict[str, str] = {}
    piles: dict[str, str] = {}
    for sous in entry.subentries.values():
        if sous.subentry_type != SOUS_ENTREE_CAPTEUR:
            continue
        d = sous.data
        ident = sous.subentry_id
        capteurs[ident] = Capteur(
            ident=ident,
            nom=sous.title,
            type=TypeCapteur(d[CONF_TYPE]),
            modes=frozenset(Mode(m) for m in d[CONF_MODES_CAPTEUR]),
            delai_sortie=bool(d[CONF_UTILISE_DELAI_SORTIE]),
            delai_entree=bool(d[CONF_UTILISE_DELAI_ENTREE]),
            delai_entree_propre=d.get(CONF_DELAI_ENTREE_PROPRE),
            toujours_actif=bool(d[CONF_TOUJOURS_ACTIF]),
            ouvert_permis=bool(d[CONF_OUVERT_PERMIS]),
            marche_fermeture=bool(d[CONF_MARCHE_FERMETURE]),
            exclusion_auto=frozenset(Mode(m) for m in d[CONF_EXCLUSION_AUTO]),
            si_injoignable=bool(d[CONF_SI_INJOIGNABLE]),
            groupe=d.get(CONF_GROUPE),
            incendie=bool(d.get(CONF_INCENDIE, False)),
        )
        entites[ident] = d[CONF_ENTITE]
        if pile := d.get(CONF_ENTITE_PILE):
            piles[ident] = pile
    return capteurs, entites, piles


def _appareils(entry: ConfigEntry) -> tuple[dict[str, str], dict[str, str]]:
    """Télécommandes et claviers : noms et entités de pile, par sous-entrée."""
    noms: dict[str, str] = {}
    piles: dict[str, str] = {}
    for sous in entry.subentries.values():
        if sous.subentry_type not in (SOUS_ENTREE_TELECOMMANDE, SOUS_ENTREE_CLAVIER):
            continue
        noms[sous.subentry_id] = sous.title
        if pile := sous.data.get(CONF_ENTITE_PILE):
            piles[sous.subentry_id] = pile
    return noms, piles


def _personnes(entry: ConfigEntry) -> list[Personne]:
    return [
        Personne(
            ident=sous.subentry_id,
            nom=sous.title,
            empreinte=sous.data.get(CONF_CODE),
            empreinte_contrainte=sous.data.get(CONF_CONTRAINTE),
            arret_permis=bool(sous.data.get(CONF_ARRET_PERMIS, False)),
            entite_personne=sous.data.get(CONF_ENTITE_PERSONNE),
            notify=sous.data.get(CONF_NOTIFY),
            telephone=sous.data.get(CONF_TELEPHONE),
            rang=int(sous.data.get(CONF_RANG, 0)),
            canaux=frozenset(sous.data.get(CONF_CANAUX, (CANAL_NOTIFICATION, CANAL_APPEL))),
        )
        for sous in entry.subentries.values()
        if sous.subentry_type == SOUS_ENTREE_PERSONNE
    ]


class Centrale:
    """Centrale d'alarme d'une entrée (``entry.runtime_data``)."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self._hass = hass
        self._entry = entry
        options = entry.options
        self._reglages = Reglages.depuis_options(options)
        self._capteurs, self._entites, self.entites_piles = _capteurs(entry)
        self._noms_appareils, piles_appareils = _appareils(entry)
        self.entites_piles = {**self.entites_piles, **piles_appareils}
        self._personnes = _personnes(entry)
        self.seuil_pile = float(options[CONF_SEUIL_PILE])
        self._machine = Machine(self._reglages, self._capteurs)
        self._verificateur = Verificateur(self._personnes)
        self._stockage = Stockage(hass)
        self._journal = Journal(hass)
        self._sirenes = Sirenes(
            hass,
            list(options[CONF_SIRENES]),
            self._reglages.rodage,
            journaliser=lambda message: self._journaliser(J_SIRENE, message),
        )
        self._piles = SuiviPiles(hass, self)
        self._commandes = Commandes(
            hass,
            self,
            [s for s in entry.subentries.values() if s.subentry_type == SOUS_ENTREE_CLAVIER],
            [s for s in entry.subentries.values() if s.subentry_type == SOUS_ENTREE_TELECOMMANDE],
            # L'option en cours fait foi pour suivre l'ancienne centrale (spec § 6).
            lambda: bool(entry.options.get(CONF_RODAGE, False)),
            entry=entry,
        )
        self._automatismes = Automatismes(hass, self, self._personnes, options)
        self._alerteur = Alerteur(hass, self, self._personnes, options)
        self._appel_restaure: Any = None  # appel d'alerte en cours avant l'arrêt
        self._verrou = asyncio.Lock()
        self._debut = 0.0
        self._demarree = False  # machine.demarrer appelé
        self._arretee = False  # entrée déchargée
        self._minuterie: CALLBACK_TYPE | None = None
        self._jeton = 0  # identifie la minuterie en place
        self._desabonnements: list[CALLBACK_TYPE] = []
        self._ecouteurs: list[Callable[[], None]] = []
        self._horodatages: dict[str, str] = {}  # dernier horodatage des entités event
        self._dernier_evenement: dict[str, Any] | None = None
        # Raison du dernier refus d'async_armer / async_desarmer.
        self.dernier_refus: dict[str, Any] | None = None

    # ------------------------------------------------------------- propriétés

    @property
    def machine(self) -> Machine:
        return self._machine

    @property
    def journal(self) -> Journal:
        return self._journal

    def dernier_declenchement(self) -> str | None:
        """Heure du dernier déclenchement (panique, intrusion, incendie, fuite) encore
        au journal. Ni un délai d'entrée, ni un refus, ni un essai n'en sont un.

        La ligne de la machine se reconnaît à son texte (seul gardé au journal) et
        à l'absence de clé, que portent celles des alertes."""
        return next(
            (
                e.horodatage
                for e in self._journal.lire(types={J_ALERTE}, limite=TAILLE_MAX_JOURNAL)
                if e.alerte is None
                and (e.message == MESSAGE_PANIQUE or e.message.startswith(DEBUTS_DECLENCHEMENT))
            ),
            None,
        )

    # ------------------------------------------------------ démarrage, arrêt

    async def async_demarrer(self) -> None:
        """Restaure l'état puis démarre la machine (stabilisation, spec § 5.11).

        HA déjà démarré (rechargement) : pas de stabilisation, les capteurs
        sont réévalués tout de suite. Sinon la machine démarre à la fin du démarrage de HA (fin + 30 s),
        au plus tard à mise en place + 90 s (fin à + 120 s), ou dès la première
        commande (fin à + 120 s). Avant, aucun changement de capteur n'est
        transmis et aucune minuterie n'est posée.
        """
        await self._journal.async_charger()
        self._debut = self._maintenant()
        try:
            donnees = await self._stockage.async_charger()
        except EtatIllisible:
            # Pas un premier démarrage : l'état est perdu, la centrale repart à
            # l'arrêt et le dit (aucune donnée lue n'est reprise).
            self._signaler_etat_illisible()
        else:
            self._restaurer(donnees, self._debut)
        # Écoutées dès maintenant : une commande précoce démarre la machine (_section).
        await self._commandes.async_demarrer()
        await self._automatismes.async_demarrer()
        if self._hass.state is CoreState.running:
            # Rechargement : réévaluation immédiate, sans stabilisation (un
            # changement de capteur juste après ne doit pas être perdu).
            await self._async_lancer(self._debut)
        else:
            self._desabonnements.append(
                async_at_started(self._hass, self._async_ha_demarre)
            )
            self._desabonnements.append(
                async_call_later(
                    self._hass, STABILISATION_MAX - STABILISATION, self._async_attente_ecoulee
                )
            )
        # L'appel en cours avant l'arrêt est raccroché avant tout nouvel appel.
        try:
            await self._alerteur.async_demarrer_telephone(self._appel_restaure)
        except Exception:  # noqa: BLE001 - la centrale démarre quand même
            _LOGGER.error("Démarrage du téléphone en échec", exc_info=True)
        self._appel_restaure = None
        # Les alertes reprennent leur cascade où elle en était, sans attendre.
        self._alertes_sures(self._alerteur.demarrer, publique=True)

    async def _async_ha_demarre(self, _hass: HomeAssistant) -> None:
        fin = min(self._maintenant() + STABILISATION, self._debut + STABILISATION_MAX)
        await self._async_lancer(fin)

    async def _async_attente_ecoulee(self, _maintenant: datetime) -> None:
        await self._async_lancer(self._debut + STABILISATION_MAX)

    async def _async_lancer(self, fin: float) -> None:
        """Démarre la machine (si ce n'est déjà fait) avec cette fin de stabilisation."""
        async with self._section(fin):
            pass

    def _lancer(self, fin: float) -> list[Effet]:
        """Sous verrou : ``machine.demarrer`` (une seule fois) et ouverture des écoutes."""
        self._demarree = True
        maintenant = self._maintenant()
        etats: dict[str, EtatCapteur] = {}
        for ident, entite in self._entites.items():
            state = self._hass.states.get(entite)
            etats[ident] = normaliser(state)
            if (horodatage := horodatage_event(state)) is not None:
                self._horodatages[entite] = horodatage
        effets = self._machine.demarrer(maintenant, etats, fin=fin)
        if fin <= maintenant:
            effets += self._machine.tic(maintenant)  # réévaluation tout de suite
        if self._entites:
            self._desabonnements.append(
                async_track_state_change_event(
                    self._hass, sorted(set(self._entites.values())), self._changement_capteur
                )
            )
        self._piles.demarrer()
        # La surveillance de la chaîne d'alerte compte à partir de la fin de la
        # stabilisation.
        self._alertes_sures(lambda: self._alerteur.demarrer_chaine(fin), publique=True)
        return effets

    async def async_arreter(self) -> None:
        """Déchargement : écoutes et minuteries annulées, état écrit tout de suite."""
        self._arretee = True
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()
        self._piles.arreter()
        self._commandes.arreter()
        self._automatismes.arreter()
        self._annuler_minuterie()
        await self._sirenes.async_arreter()
        async with self._verrou:  # attend la fin d'un appel en cours
            # Alertes et téléphone arrêtés sous le verrou seulement : une section
            # en cours (code sous contrainte vérifié, déclenchement, arrêt) ouvre
            # ou acquitte encore ses alertes, écrites juste après.
            self._alertes_sures(self._alerteur.arreter, publique=True)
            try:
                await self._alerteur.async_arreter_telephone()
            except Exception:  # noqa: BLE001 - l'état est écrit quand même
                _LOGGER.error("Arrêt du téléphone en échec", exc_info=True)
            await self._stockage.async_ecrire_maintenant(self._instantane())
            await self._journal.async_ecrire_maintenant()
        self._ecouteurs.clear()

    def _restaurer(self, donnees: Mapping[str, Any], maintenant: float) -> None:
        """Reprend l'instantané ; données illisibles : centrale neuve, à l'arrêt."""
        if not donnees:
            return  # premier démarrage
        try:
            self._verificateur.restaurer(donnees.get("verificateur", {}))
        except _ERREURS_RESTAURATION:
            self._verificateur = Verificateur(self._personnes)
            self._signaler_restauration("compteurs de codes illisibles, remis à zéro")
        if (machine := donnees.get("machine")) is not None:
            try:
                self._machine = Machine.restaurer(
                    machine, self._reglages, self._capteurs, maintenant
                )
            except _ERREURS_RESTAURATION:
                self._machine = Machine(self._reglages, self._capteurs)
                self._signaler_etat_illisible()
        self._piles.restaurer(donnees.get("piles"))
        self._alertes_sures(lambda: self._alerteur.restaurer(donnees.get("alertes")))
        self._appel_restaure = donnees.get("appel")

    def _signaler_etat_illisible(self) -> None:
        """Centrale remise à l'arrêt : trace, journal et notification persistante."""
        self._signaler_restauration("état illisible, centrale remise à l'arrêt")
        persistent_notification.async_create(
            self._hass,
            MESSAGE_RESTAURATION,
            title="Alarme",
            notification_id=NOTIFICATION_RESTAURATION,
        )

    def _signaler_restauration(self, message: str) -> None:
        # Aucune donnée enregistrée n'est reprise dans la trace ni le journal.
        _LOGGER.warning("Restauration de la centrale : %s", message)
        self._journaliser(J_SYSTEME, f"Restauration : {message}")

    # ------------------------------------------------------------- commandes

    async def async_armer(
        self,
        mode: Mode,
        *,
        code: str | None,
        source: str,
        forcer: bool = False,
        sans_delai: bool = False,
        nom_source: str | None = None,
        distante: bool = False,
    ) -> bool:
        """Mise en marche ; un code donné est vérifié (la personne devient l'auteur).

        Sans code, l'auteur affiché est ``nom_source`` (nom du clavier) s'il est
        donné, sinon ``source`` ; la source reste la clé de blocage des codes.
        ``distante`` (télécommande, ancienne centrale) : la demande ne voit pas
        le refus, qui ouvre une alerte « mise en marche impossible ».
        """
        async with self._section():
            self.dernier_refus = None
            if self._arretee:
                return False
            par = nom_source or source
            if code:
                resultat = await self._async_verifier(code, source, nom_source)
                if resultat is None:
                    return False
                assert resultat.personne is not None
                par = resultat.personne.nom
            effets = self._machine.armer(
                mode, self._maintenant(), par=par, forcer=forcer, sans_delai=sans_delai
            )
            self._appliquer(effets)
            for effet in effets:
                if isinstance(effet, Evenement) and effet.nom == EV_FAILED_TO_ARM:
                    self._refuser(effet.donnees["raison"], effet.donnees["capteurs"])
                    if distante and self._refus_reel(mode, effet.donnees):
                        self._alerter_refus(mode, par, effet.donnees)
                    return False
            return True

    async def async_desarmer(
        self,
        *,
        code: str | None,
        source: str,
        sans_code_par: str | None = None,
        nom_source: str | None = None,
    ) -> bool:
        """Arrêt avec code ; sans code seulement pour ``sans_code_par`` (télécommande
        autorisée, vérifiée par l'appelant). ``nom_source`` : nom affiché de la
        source (clavier) dans le journal d'un refus."""
        async with self._section():
            self.dernier_refus = None
            if self._arretee:
                return False
            if sans_code_par is not None:
                self._appliquer(
                    self._machine.desarmer(self._maintenant(), par=sans_code_par)
                )
                self._alertes_sures(lambda: self._alerteur.arret(sans_code_par), publique=True)
                return True
            if not code:
                self._refuser(REFUS_CODE_REQUIS)
                return False
            resultat = await self._async_verifier(code, source, nom_source)
            if resultat is None:
                return False
            personne = resultat.personne
            assert personne is not None
            # Un code sous contrainte arrête toujours, comme un arrêt normal vu de
            # l'extérieur (spec § 5.4) ; seul le code normal suit le droit d'arrêt.
            if not personne.arret_permis and not resultat.contrainte:
                self._refuser(REFUS_NON_PERMIS)
                self._journaliser(
                    J_CODE, f"Arrêt refusé : {personne.nom} n'a que la marche", par=personne.nom
                )
                return False
            self._appliquer(
                self._machine.desarmer(
                    self._maintenant(), par=personne.nom, contrainte=resultat.contrainte
                )
            )
            # Sous contrainte, l'arrêt paraît normal ; l'alerte part en silence.
            if resultat.contrainte:
                self._contrainte(personne, Moyen.ARRET)
            else:
                self._alertes_sures(lambda: self._alerteur.arret(personne.nom), publique=True)
            return True

    async def async_acquitter(
        self, code: str, source: str, *, publiques: bool = False
    ) -> bool:
        """Acquitte par code les alertes ouvertes (spec § 5.4) ; faux si le code
        est refusé (comme ``async_desarmer``) ou si rien n'a été acquitté.
        ``publiques`` (panneau, ruling 11) : jamais une contrainte, que seuls
        l'action ``acknowledge``, la touche 1 et le bouton ferment.

        Le code sous contrainte rend exactement ce que rendrait le code normal de
        la même personne (vrai si celui-ci aurait acquitté une alerte, une
        contrainte d'un autre comprise hors ``publiques``), sans rien acquitter,
        et ouvre l'alerte silencieuse : les deux codes restent indiscernables."""
        async with self._section():
            self.dernier_refus = None
            if self._arretee:
                return False
            if not code:
                self._refuser(REFUS_CODE_REQUIS)
                return False
            resultat = await self._async_verifier(code, source)
            if resultat is None:
                return False
            personne = resultat.personne
            assert personne is not None
            if resultat.contrainte:
                # Calculé avant d'ouvrir la contrainte (dont la personne devient
                # auteur), comme le code normal l'aurait vu.
                acquitterait = self._alertes_sures(
                    lambda: self._alerteur.acquitterait(personne, publiques=publiques),
                    defaut=False,
                )
                self._contrainte(personne, Moyen.CODE)
                return bool(acquitterait)
            return self._alertes_sures(
                lambda: self._alerteur.acquitter_par(personne, publiques=publiques),
                defaut=False,
            )

    def _contrainte(self, personne: Personne, moyen: Moyen) -> None:
        """Alerte silencieuse ; si elle n'a pas pu s'ouvrir, une entrée masquée
        avec sa clé d'alerte la garde au journal (comme en 0.1.1). L'appelant
        voit le même résultat que pour le code normal."""
        if self._alertes_sures(
            lambda: self._alerteur.contrainte(personne, moyen=moyen), defaut=False
        ):
            return
        self._journaliser(
            J_ALERTE,
            "Arrêt sous contrainte" if moyen is Moyen.ARRET else "Acquittement sous contrainte",
            par=personne.nom,
            masque=True,
            alerte=uuid4().hex,
        )

    def _alertes_sures(
        self, action: Callable[[], _T], *, defaut: _T | None = None, publique: bool = False
    ) -> _T | None:
        """Appel à l'Alerteur : une erreur n'interrompt jamais la centrale. La
        trace ne cite aucune alerte ; ``publique`` (l'appel ne peut concerner
        une contrainte) : avec sa pile."""
        try:
            return action()
        except Exception as err:  # noqa: BLE001 - la centrale passe avant les alertes
            _LOGGER.error(
                "Alertes en échec (%s)", type(err).__name__, exc_info=publique
            )
            return defaut

    @property
    def personnes(self) -> list[Personne]:
        return self._personnes

    @property
    def alerteur(self) -> Alerteur:
        return self._alerteur

    def _refus_reel(self, mode: Mode, donnees: Mapping[str, Any]) -> bool:
        """Refus qui laisse la centrale hors du mode demandé. « Déjà en marche »
        dans ce même mode (double appui, délai de sortie, déclenchement) n'est
        pas un échec : rien à alerter (ni clé d'anti-répétition à occuper)."""
        if donnees.get("raison") != "etat_incompatible":
            return True
        return self._machine.mode is not mode

    def _alerter_refus(self, mode: Mode, source: str, donnees: Mapping[str, Any]) -> None:
        """Marche refusée à une commande distante : alerte « mise en marche
        impossible » (une fois par heure et par source)."""
        if donnees.get("raison") == "capteurs_ouverts":
            detail = "ouverts : " + ", ".join(self._nom(i) for i in donnees.get("capteurs", []))
        else:
            detail = RAISONS_REFUS.get(donnees.get("raison"), str(donnees.get("raison")))
        self._alertes_sures(
            lambda: self._alerteur.ouvrir(
                Categorie.MARCHE_IMPOSSIBLE,
                f"Mise en marche {NOMS_MODES[mode]} refusée ({source}) : {detail}",
                repetition=source,
            ),
            publique=True,
        )

    async def async_panique(self, *, par: str) -> None:
        await self._executer(lambda t: self._machine.panique(t, par=par))

    async def async_passer_delai(self) -> bool:
        """Fin du délai de sortie ; refusée (le délai continue) tant qu'un capteur
        bloquerait une marche sans délai, porte ouverte par exemple."""
        async with self._section():
            self.dernier_refus = None
            if self._arretee:
                return False
            m = self._machine
            if m.etat is Etat.MISE_EN_MARCHE and m.mode is not None:
                if bloquants := m.pret(m.mode, sans_delai=True):
                    self._refuser(REFUS_PASSER_DELAI, bloquants)
                    noms = ", ".join(self._nom(i) for i in bloquants)
                    self._journaliser(
                        J_MODE, f"Fin du délai de sortie refusée, ouverts : {noms}"
                    )
                    return False
            self._appliquer(m.passer_delai(self._maintenant()))
            return True

    async def async_exclure(self, ident: str, exclure: bool) -> None:
        """Exclusion manuelle d'un capteur (gardée jusqu'à l'arrêt), ou réintégration."""
        async with self._section():
            capteur = self._capteurs.get(ident)
            if capteur is None or self._arretee:
                return
            self._journaliser(
                J_CAPTEUR,
                f"{capteur.nom} exclu" if exclure else f"{capteur.nom} réintégré",
                capteur=ident,
            )
            self._appliquer(self._machine.exclure(ident, exclure, self._maintenant()))

    async def async_essai_sirene(self) -> bool:
        """Essai de 2 s ; refusé pendant une vraie sirène (elle serait coupée)."""
        async with self._section():
            if self._arretee:
                return False
            if self._machine.sirene_en_cours:
                self._journaliser(J_SIRENE, "Essai de sirène refusé : sirène en cours")
                return False
            self._journaliser(J_SIRENE, f"Essai de sirène ({DUREE_ESSAI} s)")
            self._sirenes.essai()
            return True

    async def _async_verifier(
        self, code: str, source: str, nom_source: str | None = None
    ) -> Resultat | None:
        """Vérifie un code (scrypt dans l'exécuteur) ; ``None`` et refus noté sinon.

        Une source bloquée (ou un clavier en attente) est refusée sans dire si
        le code était bon ; un code faux émet ``wrong_code`` avec la source. Le
        journal affiche ``nom_source`` (nom du clavier) s'il est donné.
        """
        nom = nom_source or source
        resultat = await self._hass.async_add_executor_job(
            self._verificateur.verifier, source, code, self._maintenant()
        )
        if resultat.bloque or resultat.attente > 0:
            self._refuser(REFUS_BLOQUE)
            self._journaliser(J_CODE, f"Essai de code refusé, source bloquée ({nom})", par=nom)
            return None
        if resultat.personne is None:
            self._refuser(REFUS_CODE_FAUX)
            message = message_code_faux(nom)
            horodatage = self._journaliser(J_CODE, message, par=nom)
            self._emettre(EV_WRONG_CODE, {"source": source}, message, horodatage)
            if resultat.vient_de_bloquer:
                self._alertes_sures(
                    lambda: self._alerteur.ouvrir(
                        Categorie.DEFAUT,
                        f"Essais de code : source {nom} bloquée 10 min",
                        repetition=f"code_{source}",
                    ),
                    publique=True,
                )
            return None
        return resultat

    def _refuser(self, raison: str, capteurs: list[str] | None = None) -> None:
        self.dernier_refus = {"raison": raison, "capteurs": list(capteurs or [])}

    # --------------------------------------------------------- état public

    def etat_public(self) -> dict[str, Any]:
        """État pour les entités et le panneau ; aucune contrainte n'y figure."""
        m = self._machine
        delai = None
        if m.etat in (Etat.MISE_EN_MARCHE, Etat.EN_ATTENTE) and m.echeance is not None:
            delai = max(0, math.ceil(m.echeance - self._maintenant()))
        return {
            "etat": m.etat.value,
            "mode": None if m.mode is None else m.mode.value,
            "par": m.par,
            "delai_restant": delai,
            "rodage": self._reglages.rodage,
            "capteurs": {i: c.nom for i, c in sorted(self._capteurs.items())},
            "capteurs_ouverts": sorted(
                i for i, e in m.etats.items() if e is EtatCapteur.OUVERT
            ),
            "capteurs_exclus": sorted(m.exclus),
            "capteurs_injoignables": sorted(
                i
                for i, e in m.etats.items()
                if e in (EtatCapteur.INJOIGNABLE, EtatCapteur.INCONNU)
            ),
            "telecommandes": dict(sorted(self._noms_appareils.items())),
            "piles_faibles": self._piles.instantane(),
            "piles": self._piles.niveaux(),
            "dernier_evenement": None
            if self._dernier_evenement is None
            else dict(self._dernier_evenement),
            "alertes": self._alerteur.ouvertes(),
            "chaine": {"operationnelle": self._alerteur.chaine_operationnelle()},
        }

    @callback
    def ecouter(self, rappel: Callable[[], None]) -> Callable[[], None]:
        """Appelle ``rappel`` après chaque changement ; renvoie le désabonnement."""
        self._ecouteurs.append(rappel)

        @callback
        def desabonner() -> None:
            if rappel in self._ecouteurs:
                self._ecouteurs.remove(rappel)

        return desabonner

    # ------------------------------------------------------------- piles

    def nom_appareil(self, ident: str) -> str:
        """Titre de la sous-entrée : capteur, télécommande ou clavier."""
        if (capteur := self._capteurs.get(ident)) is not None:
            return capteur.nom
        return self._noms_appareils[ident]

    @callback
    def pile_mise_a_jour(self) -> None:
        """Un niveau de pile a changé sans franchir le seuil : notifie, sans persister."""
        if not self._verrou.locked():  # sinon, la section en cours s'en charge
            self._notifier()

    @callback
    def signaler_pile(self, ident: str, niveau: float | None, *, faible: bool) -> None:
        """Appelé par ``SuiviPiles`` à chaque franchissement du seuil."""
        if faible:
            nom = self.nom_appareil(ident)
            texte = "faible" if niveau is None else f"faible ({niveau:g} %)"
            message = f"Pile {texte} : {nom}"
            horodatage = self._journaliser(J_MAINTENANCE, message, capteur=ident)
            self._emettre(
                EV_BATTERY_LOW,
                {"capteur": ident, "appareil": ident, "nom": nom, "niveau": niveau},
                message,
                horodatage,
            )
            self._alertes_sures(
                lambda: self._alerteur.ouvrir(
                    Categorie.MAINTENANCE, message, capteur=ident, repetition=ident
                ),
                publique=True,
            )
        if not self._verrou.locked():  # sinon, la section en cours s'en charge
            self._persister()
            self._notifier()

    # --------------------------------------------------------- capteurs

    @callback
    def _changement_capteur(self, event: Event[EventStateChangedData]) -> None:
        entite = event.data["entity_id"]
        nouveau = event.data["new_state"]
        idents = [i for i, e in self._entites.items() if e == entite]
        detection = impulsion(nouveau, self._horodatages.get(entite), apres=self._debut)
        if (horodatage := horodatage_event(nouveau)) is not None:
            self._horodatages[entite] = horodatage
        etat = normaliser(nouveau)

        def appliquer(maintenant: float) -> list[Effet]:
            effets: list[Effet] = []
            for ident in idents:
                if detection:  # entité event : ouverture suivie aussitôt d'une fermeture
                    effets += self._machine.capteur(ident, EtatCapteur.OUVERT, maintenant)
                effets += self._machine.capteur(ident, etat, maintenant)
            return effets

        self._entry.async_create_task(
            self._hass, self._executer(appliquer), f"{DOMAIN} capteur {entite}"
        )

    # --------------------------------------------------- exécution, effets

    @asynccontextmanager
    async def _section(self, fin: float | None = None) -> AsyncIterator[None]:
        """Section sous verrou ; à la sortie : persistance, minuterie, écouteurs.

        Aucun appel à la machine entre ``restaurer`` et ``demarrer`` : une
        commande reçue avant la fin du démarrage de HA démarre d'abord la
        machine, avec la stabilisation au plus long (``fin`` absente).
        """
        async with self._verrou:
            try:
                if not self._demarree and not self._arretee:
                    if fin is None:
                        fin = self._debut + STABILISATION_MAX
                    self._appliquer(self._lancer(fin))
                yield
            finally:
                if not self._arretee:
                    self._persister()
                    self._reprogrammer()
                    self._notifier()

    async def _executer(self, action: Callable[[float], list[Effet]]) -> None:
        async with self._section():
            if self._arretee:
                return
            self._appliquer(action(self._maintenant()))

    def _appliquer(self, effets: list[Effet]) -> None:
        """Événements (journal, bus), puis sirènes en tâche suivie, hors verrou :
        la centrale n'attend jamais une sirène. Une publication en échec
        n'empêche ni les autres ni les sirènes. Les échecs d'un même lot donnent
        une seule trace, qui ne nomme pas l'événement : elle porte la pile
        d'appels du premier échec qui n'est pas une contrainte ; l'échec d'une
        contrainte n'y laisse ni pile ni détail (elle reste invisible)."""
        echec = False
        erreur: Exception | None = None
        for effet in effets:
            if isinstance(effet, Evenement):
                try:
                    self._publier(effet)
                except Exception as err:  # noqa: BLE001 - la sirène passe avant tout
                    echec = True
                    if erreur is None and effet.nom != EV_DURESS:
                        erreur = err
                if effet.nom == EV_DURESS:
                    continue  # la contrainte passe par async_desarmer (personne connue)
                try:
                    # Publication en échec ou non, l'alerte part.
                    self._alerteur.sur_evenement(effet)
                except Exception:  # noqa: BLE001 - la sirène passe avant tout
                    # Jamais une contrainte (EV_DURESS est écarté plus haut).
                    _LOGGER.error("Ouverture d'une alerte en échec", exc_info=True)
        if echec:
            _LOGGER.error(
                "Publication d'un événement de la centrale en échec", exc_info=erreur
            )
        for effet in effets:
            if isinstance(effet, Sirene):
                if effet.marche:
                    self._sirenes.marche(effet.duree)
                else:
                    self._sirenes.arret()

    def _publier(self, evenement: Evenement) -> None:
        donnees = evenement.donnees
        if evenement.nom == EV_DURESS:
            # Jamais sur le bus ni dans l'état public : l'alerte silencieuse
            # (Alerteur.contrainte) en tient le journal, masqué.
            return
        type_, message = self._decrire(evenement)
        horodatage = self._journaliser(
            type_, message, par=donnees.get("par"), capteur=donnees.get("capteur")
        )
        self._emettre(evenement.nom, donnees, message, horodatage)

    def _emettre(
        self,
        nom: str,
        donnees: Mapping[str, Any],
        message: str = "",
        horodatage: str = "",
        *,
        dernier: bool = True,
    ) -> None:
        """Événement ``alarm_management_<nom>`` avec l'entité du panneau d'alarme
        (sauf ``wrong_code``, qui ne porte que la source). ``dernier`` : devient
        le dernier événement de l'état public (pas les événements d'alerte,
        qui suivent celui de la centrale)."""
        if nom != EV_WRONG_CODE:  # wrong_code : la source seulement
            donnees = {**donnees, "entity_id": self._panneau()}
        self._hass.bus.async_fire(f"{DOMAIN}_{nom}", dict(donnees))
        if dernier:
            self._dernier_evenement = {
                "type": nom,
                "message": message,
                "horodatage": horodatage,
            }

    def _panneau(self) -> str | None:
        return er.async_get(self._hass).async_get_entity_id(
            "alarm_control_panel", DOMAIN, f"{self._entry.entry_id}_alarme"
        )

    def _journaliser(
        self,
        type_: str,
        message: str,
        *,
        par: str | None = None,
        capteur: str | None = None,
        masque: bool = False,
        alerte: str | None = None,
    ) -> str:
        horodatage = dt_util.utcnow().isoformat()
        self._journal.ajouter(
            Entree(horodatage, type_, message, par, capteur, masque=masque, alerte=alerte)
        )
        return horodatage

    def _nom(self, ident: str | None) -> str:
        capteur = self._capteurs.get(ident) if ident is not None else None
        return capteur.nom if capteur is not None else "capteur inconnu"

    def _decrire(self, evenement: Evenement) -> tuple[str, str]:
        """Type de journal et message lisible d'un événement de la machine."""
        d = evenement.donnees
        mode = NOMS_MODES.get(Mode(d["mode"])) if d.get("mode") else None
        match evenement.nom:
            case "arming":
                return J_MODE, f"Mise en marche {mode} (délai {d['delai']} s)"
            case "armed":
                exclus = ", ".join(self._nom(i) for i in d["exclus"])
                return J_MODE, f"Marche {mode}" + (f", exclus : {exclus}" if exclus else "")
            case "failed_to_arm":
                raisons = {
                    "capteurs_ouverts": "ouverts : "
                    + ", ".join(self._nom(i) for i in d["capteurs"]),
                    "mode_inactif": "mode inactif",
                    "etat_incompatible": "centrale déjà en marche",
                }
                return J_MODE, f"Mise en marche {mode} refusée, {raisons.get(d['raison'], d['raison'])}"
            case "disarmed":
                return J_MODE, f"Arrêt par {d['par']}" if d.get("par") else "Arrêt"
            case "panic":
                return J_ALERTE, MESSAGE_PANIQUE
            case "pending":
                return J_ALERTE, f"Intrusion : {self._nom(d['capteur'])}, délai d'entrée {d['delai']} s"
            case "triggered":
                libelle = LIBELLES_DECLENCHEMENT[d["categorie"]]
                return J_ALERTE, f"{libelle} : {self._nom(d['capteur'])}"
            case "rearmed":
                return J_MODE, f"Fin de sirène, retour en marche {mode}"
            case "sensor_fault":
                return J_CAPTEUR, f"Capteur injoignable : {self._nom(d['capteur'])}"
            case "sensor_restored":
                return J_CAPTEUR, f"Capteur rétabli : {self._nom(d['capteur'])}"
            case "group_first":
                return J_CAPTEUR, f"Groupe {d['groupe']} : {self._nom(d['capteur'])} seul, sans déclenchement"
        return J_SYSTEME, evenement.nom

    # ------------------------------------------- persistance, minuterie

    def _instantane(self) -> dict[str, Any]:
        return copy.deepcopy(
            {
                "machine": self._machine.instantane(),
                "verificateur": self._verificateur.instantane(),
                "piles": self._piles.instantane(),
                "alertes": self._alerteur.instantane(),
                "appel": self._alerteur.appel_en_cours(),
            }
        )

    def _persister(self) -> None:
        self._stockage.planifier(self._instantane())

    def _notifier(self) -> None:
        for rappel in list(self._ecouteurs):
            try:
                rappel()
            except Exception:  # noqa: BLE001 - un écouteur ne bloque pas la centrale
                _LOGGER.exception("Écouteur de la centrale en échec")

    def _reprogrammer(self) -> None:
        """Une seule minuterie, sur ``prochaine_echeance()`` (après le démarrage)."""
        self._annuler_minuterie()
        if not self._demarree or self._arretee:
            return
        echeance = self._machine.prochaine_echeance()
        if echeance is not None:
            self._jeton += 1
            self._minuterie = async_track_point_in_utc_time(
                self._hass,
                partial(self._async_reveil, self._jeton),
                dt_util.utc_from_timestamp(echeance),
            )

    def _annuler_minuterie(self) -> None:
        if self._minuterie is not None:
            self._minuterie()
            self._minuterie = None

    async def _async_reveil(self, jeton: int, instant: datetime) -> None:
        if jeton == self._jeton:  # seulement si la minuterie en place est la sienne
            self._minuterie = None
        # Au moins l'instant programmé : une horloge en retard ne reboucle pas.
        cible = instant.timestamp()
        await self._executer(lambda t: self._machine.tic(max(t, cible)))

    @staticmethod
    def _maintenant() -> float:
        return dt_util.utcnow().timestamp()
