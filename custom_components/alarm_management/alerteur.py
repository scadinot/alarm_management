"""Alerteur : le moteur d'alertes (``alertes.py``) branché sur Home Assistant.

Couche HA seulement : textes des alertes, une minuterie sur
``prochaine_echeance()``, notifications et secours par les services
``notify.*`` (en tâches suivies de l'entrée : le moteur n'attend jamais), bouton
« Acquitter » des notifications (``mobile_app_notification_action``), journal
et événements par la centrale. Toute la logique (cascade, acquittement,
contrainte, anti-répétition) reste dans ``alertes.py``.

Une contrainte reste invisible (spec § 5.3, § 5.4) : ses entrées du journal
sont masquées jusqu'à sa fermeture, aucun événement ne la cite et l'échec
d'une de ses notifications n'ouvre pas d'alerte *chaîne* (qui préviendrait le
premier rang, son auteur compris, et le secours) : il est seulement inscrit,
masqué. Aucune trace ne cite une alerte (message ou catégorie).

Il fournit aussi au menu vocal entrant (spec § 8) ses appelants, l'état de
l'alarme (``etat_public`` : jamais une contrainte) et les informations maison
(modèle Jinja des options, rendu au décroché).
"""
from __future__ import annotations

import asyncio
import copy
import logging
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.components import persistent_notification
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from .alertes import (
    EV_ALERTE_CLOSE,
    Alertes,
    AnnulerAppels,
    Appeler,
    Avertir,
    Categorie,
    Contact,
    EffetAlerte,
    Inscrire,
    Moyen,
    Notifier,
    Publier,
    ReglagesAlertes,
    Secours,
)
from .codes import Personne
from .const import (
    CANAL_APPEL,
    CANAL_NOTIFICATION,
    CONF_DELAI_APPEL,
    CONF_DELAI_SUIVANT,
    CONF_DUREE_APPEL,
    CONF_DUREE_ENTRANT,
    CONF_INFORMATIONS,
    CONF_INFORMATIONS_LIGNES,
    CONF_INFORMATIONS_MODE,
    MODE_EXPERT,
    MODE_LIGNES,
    CONF_RODAGE,
    CONF_SECOURS,
    CONF_SIP_APP,
    CONF_SIP_COMPTE,
    CONF_SIP_DOMAINE,
    CONF_SIP_ENREGISTREMENT,
    CONF_SIP_WEBHOOK,
    CONF_SONNERIE,
    DOMAIN,
    OPTIONS_PAR_DEFAUT,
)
from .chaine import SurveillanceChaine
from .ha_sip import TelephoneSip
from .informations import (
    INFORMATIONS_ABSENTES,
    INFORMATIONS_EN_ERREUR,
    composer,
    lecteur_hass,
    rendre_modele,
)
from .machine import EV_PANIC, EV_SENSOR_FAULT, EV_TRIGGERED, Etat, Evenement, Mode

if TYPE_CHECKING:
    from .centrale import Centrale

_LOGGER = logging.getLogger(__name__)

EVENEMENT_ACTION = "mobile_app_notification_action"
PREFIXE_ACTION = "ALARM_MANAGEMENT_ACK_"
TITRE_ACQUITTER = "Acquitter"
PUSH_CRITIQUE: dict[str, Any] = {
    "interruption-level": "critical",
    "sound": {"name": "default", "critical": 1, "volume": 1.0},
}
# Clés d'anti-répétition des alertes « chaîne » nées d'un envoi impossible.
REPETITION_ENVOI = "envoi"
REPETITION_TELEPHONE = "telephone"
PREFIXE_CHAINE = "Chaîne d'alerte : "
# Moteur en échec : la minuterie est reposée au plus tôt dans ce délai (pas de
# boucle serrée si l'échec se répète, pas de cascade calée).
RELANCE = 30.0
# Menu vocal entrant : état lisible (comme le panneau), informations maison.
ETATS_LISIBLES = {
    Etat.ARRETEE: "arrêtée",
    Etat.MISE_EN_MARCHE: "en cours de mise en marche",
    Etat.ABSENT: "en marche",
    Etat.NUIT: "en marche",
    Etat.VACANCES: "en marche",
    Etat.EN_ATTENTE: "en délai d'entrée",
    Etat.DECLENCHEE: "déclenchée",
}
ETATS_AVEC_MODE = (Etat.MISE_EN_MARCHE, Etat.ABSENT, Etat.NUIT, Etat.VACANCES)
# Cascade sans destinataire : notification persistante (une par entrée).
TITRE_SANS_DESTINATAIRE = "Alarme : aucune personne dans la cascade"
MESSAGE_SANS_DESTINATAIRE = (
    "{message}\n\nAucune personne de la cascade (rang 1 ou plus) n'a de "
    "notification ni d'appel : cette alerte n'a été envoyée à personne. "
    "Réglez le rang et les canaux des personnes."
)


def tag(cle: str) -> str:
    """Tag des notifications d'une alerte (la fin d'alerte remplace les autres)."""
    return f"{DOMAIN}_{cle}"


def action_acquitter(cle: str, contact: str) -> str:
    """Action du bouton « Acquitter », propre à l'alerte et à la personne."""
    return f"{PREFIXE_ACTION}{cle}_{contact}"


def _service(nom: str | None) -> str | None:
    """``notify.x`` → ``x`` ; vide → ``None``."""
    if not nom:
        return None
    return nom.removeprefix("notify.") or None


def _contacts(personnes: Sequence[Personne]) -> list[Contact]:
    """Contacts de la cascade : un canal compte s'il est coché et renseigné."""
    return [
        Contact(
            ident=p.ident,
            nom=p.nom,
            rang=p.rang,
            notification=bool(p.notify) and CANAL_NOTIFICATION in p.canaux,
            appel=bool(p.telephone) and CANAL_APPEL in p.canaux,
        )
        for p in personnes
    ]


def heure_locale(instant: float) -> str:
    """Heure locale ``HH:MM`` d'un instant (secondes epoch)."""
    return dt_util.as_local(dt_util.utc_from_timestamp(instant)).strftime("%H:%M")


class Alerteur:
    """Alertes d'une centrale : ouverture, cascade, notifications, acquittement."""

    def __init__(
        self,
        hass: HomeAssistant,
        centrale: Centrale,
        personnes: list[Personne],
        options: Mapping[str, Any],
    ) -> None:
        self._hass = hass
        self._centrale = centrale
        self._personnes = {p.ident: p for p in personnes}
        self._reglages = ReglagesAlertes(
            delai_appel=float(options.get(CONF_DELAI_APPEL, OPTIONS_PAR_DEFAUT[CONF_DELAI_APPEL])),
            delai_suivant=float(
                options.get(CONF_DELAI_SUIVANT, OPTIONS_PAR_DEFAUT[CONF_DELAI_SUIVANT])
            ),
            rodage=bool(options.get(CONF_RODAGE, False)),
        )
        self._contacts = _contacts(personnes)
        self._secours = _service(options.get(CONF_SECOURS))
        self._informations = options.get(CONF_INFORMATIONS) or ""
        self._informations_mode = options.get(CONF_INFORMATIONS_MODE) or MODE_LIGNES
        self._lignes = list(options.get(CONF_INFORMATIONS_LIGNES) or [])
        self._alertes = Alertes(self._reglages, self._contacts, heure_locale)
        # Téléphone : sans app, domaine ou webhook, les appels sont désactivés
        # (un appel dû est seulement inscrit).
        self.telephone: TelephoneSip | None = self._creer_telephone(options)
        # Surveillance de la chaîne : seulement si le téléphone est configuré.
        self._chaine: SurveillanceChaine | None = self._creer_chaine(options)
        self._demarre = False
        self._arrete = False
        # Alertes restaurées : leurs appels perdus sont redemandés au démarrage.
        self._reprendre_appels = False
        # Alertes « chaîne » à ouvrir après le lot en cours (envoi impossible).
        self._chaines: list[tuple[str, str]] = []
        # Un verrou par service notify : ses envois partent dans l'ordre.
        self._verrous_envoi: dict[str, asyncio.Lock] = {}
        self._minuterie: CALLBACK_TYPE | None = None
        self._desabonnements: list[CALLBACK_TYPE] = []

    # ------------------------------------------------------ démarrage, arrêt

    def restaurer(self, donnees: Mapping[str, Any] | None) -> None:
        """Reprend les alertes persistées (tolère des données absentes ou illisibles)."""
        self._alertes = Alertes.restaurer(
            donnees if isinstance(donnees, Mapping) else {},
            self._reglages,
            self._contacts,
            heure_locale,
        )
        self._reprendre_appels = True

    def instantane(self) -> dict[str, Any]:
        return self._alertes.instantane()

    def appel_en_cours(self) -> dict[str, Any] | None:
        """Appel en cours, d'alerte ou entrant (raccroché au prochain démarrage)."""
        return self.telephone.instantane() if self.telephone is not None else None

    def _creer_chaine(self, options: Mapping[str, Any]) -> SurveillanceChaine | None:
        """Surveillance seulement si le téléphone est configuré (app, domaine et
        webhook) : sinon les appels sont désactivés et l'entité indisponible."""
        if self.telephone is None:
            return None
        slug = (options.get(CONF_SIP_APP) or "").strip()
        capteur = (options.get(CONF_SIP_ENREGISTREMENT) or "").strip() or None
        return SurveillanceChaine(
            self._hass,
            slug,
            capteur,
            lambda message: self.ouvrir(Categorie.CHAINE, message),
            self._centrale._notifier,
        )

    def demarrer_chaine(self, debut: float) -> None:
        """Début de la surveillance de la chaîne (fin de la stabilisation)."""
        if self._chaine is not None and not self._arrete:
            self._chaine.demarrer(debut)

    def chaine_operationnelle(self) -> bool | None:
        """``None`` : chaîne non surveillée ou état illisible."""
        return None if self._chaine is None else self._chaine.operationnelle

    def _creer_telephone(self, options: Mapping[str, Any]) -> TelephoneSip | None:
        def option(cle: str) -> Any:
            return options.get(cle, OPTIONS_PAR_DEFAUT[cle])

        slug = (option(CONF_SIP_APP) or "").strip()
        domaine = (option(CONF_SIP_DOMAINE) or "").strip()
        webhook_global = (option(CONF_SIP_WEBHOOK) or "").strip()
        if not (slug and domaine and webhook_global):
            return None
        return TelephoneSip(
            self._hass,
            self._centrale._entry,
            slug=slug,
            domaine=domaine,
            compte=int(option(CONF_SIP_COMPTE)),
            webhook_global=webhook_global,
            sonnerie=int(option(CONF_SONNERIE)),
            duree_max=int(option(CONF_DUREE_APPEL)),
            duree_entrant=int(option(CONF_DUREE_ENTRANT)),
            sur_touche=self.touche,
            sur_issue=self.issue_appel,
            journaliser=self._journaliser_appel,
            appelants=self.appelants,
            texte_etat=self.texte_etat,
            texte_informations=self.texte_informations,
            sur_changement=self._appel_change,
        )

    async def async_demarrer_telephone(self, appel_en_cours: Any) -> None:
        """Avant ``demarrer`` : l'appel noté en cours avant l'arrêt est raccroché
        avant que la cascade puisse en demander un autre."""
        if self.telephone is not None and not self._arrete:
            await self.telephone.async_demarrer(
                appel_en_cours if isinstance(appel_en_cours, Mapping) else None
            )

    async def async_arreter_telephone(self) -> None:
        if self.telephone is not None:
            await self.telephone.async_arreter()

    @callback
    def demarrer(self) -> None:
        """Écoute les boutons des notifications ; la minuterie est posée (et une
        échéance passée pendant l'arrêt exécutée) dès que HA a fini de démarrer :
        avant, les services ``notify.*`` peuvent ne pas exister encore et un
        envoi perdu le serait pour de bon (sa chaîne aussi, une heure durant)."""
        if self._demarre or self._arrete:
            return
        self._desabonnements.append(
            self._hass.bus.async_listen(EVENEMENT_ACTION, self._action_notification)
        )
        # HA déjà démarré (rechargement) : appelé tout de suite.
        self._desabonnements.append(async_at_started(self._hass, self._ha_demarre))

    @callback
    def _ha_demarre(self, _hass: HomeAssistant) -> None:
        if self._demarre or self._arrete:
            return
        self._demarre = True
        reprendre, self._reprendre_appels = self._reprendre_appels, False
        echeance = self._alertes.prochaine_echeance()
        if reprendre or (echeance is not None and echeance <= self._maintenant()):
            # Échéances passées pendant l'arrêt et appels perdus : tout de suite.
            self._executer(lambda t: self._reprendre(t, appels=reprendre))
        else:
            self._reprogrammer()

    def _reprendre(self, maintenant: float, *, appels: bool) -> list[EffetAlerte]:
        """Reprise après un redémarrage (spec § 11) : les appels du rang en
        cours demandés sans issue (en file ou en cours à l'arrêt, ce dernier
        raccroché par ``async_demarrer_telephone``) sont redemandés, puis les
        échéances passées s'exécutent. Un appel que ces échéances redemandent
        n'est pas demandé deux fois ; sans téléphone, rien n'est redemandé."""
        en_attente = (
            self._alertes.appels_en_attente() if appels and self.telephone is not None else []
        )
        effets = self._alertes.tic(maintenant)
        deja = {(e.cle, e.contact) for e in effets if isinstance(e, Appeler)}
        ouvertes = {o["cle"] for o in self._alertes.ouvertes(publiques=False)}
        return [
            a for a in en_attente if a.cle in ouvertes and (a.cle, a.contact) not in deja
        ] + effets

    @callback
    def arreter(self) -> None:
        self._arrete = True
        if self._chaine is not None:
            self._chaine.arreter()
        for desabonner in self._desabonnements:
            desabonner()
        self._desabonnements.clear()
        self._annuler_minuterie()

    # ------------------------------------------------------------- lecture

    def ouvertes(self, *, publiques: bool = True) -> list[dict[str, Any]]:
        """Alertes ouvertes, la plus grave d'abord (jamais une contrainte si
        ``publiques``)."""
        return self._alertes.ouvertes(publiques=publiques)

    # ---------------------------------------------------- événements, ouverture

    @callback
    def sur_evenement(self, evenement: Evenement) -> None:
        """Événement de la machine (après sa publication) : ouvre l'alerte qu'il
        appelle. L'arrêt et la contrainte passent par ``arret`` / ``contrainte``."""
        from .centrale import NOMS_MODES  # import différé : centrale importe ce module

        d = evenement.donnees
        a = heure_locale(self._maintenant())
        if evenement.nom == EV_TRIGGERED:
            capteur = d.get("capteur")
            match d.get("categorie"):
                case "intrusion":
                    mode = Mode(d["mode"]) if d.get("mode") else None
                    texte = f"Intrusion : {self._centrale._nom(capteur)} à {a}"
                    if mode is not None:
                        texte += f", alarme en {NOMS_MODES.get(mode, mode.value)}"
                    self.ouvrir(Categorie.INTRUSION, texte, capteur=capteur)
                case "incendie":
                    nom = d.get("nom") or self._centrale._nom(capteur)
                    self.ouvrir(Categorie.INCENDIE, f"Incendie : {nom} à {a}", capteur=capteur)
                case "fuite":
                    nom = d.get("nom") or self._centrale._nom(capteur)
                    self.ouvrir(Categorie.FUITE, f"Fuite d'eau : {nom} à {a}", capteur=capteur)
        elif evenement.nom == EV_PANIC:
            par = d.get("par")
            texte = f"Panique ({par}) à {a}" if par else f"Panique à {a}"
            self.ouvrir(Categorie.PANIQUE, texte)
        elif evenement.nom == EV_SENSOR_FAULT:
            capteur = d.get("capteur")
            nom = d.get("nom") or self._centrale._nom(capteur)
            self.ouvrir(
                Categorie.DEFAUT,
                f"Capteur injoignable : {nom} à {a}",
                capteur=capteur,
                repetition=capteur,
            )

    @callback
    def ouvrir(
        self,
        categorie: Categorie,
        texte: str,
        *,
        capteur: str | None = None,
        repetition: str | None = None,
    ) -> None:
        self._executer(
            lambda t: self._alertes.ouvrir(
                categorie, texte, t, capteur=capteur, repetition=repetition
            )
        )

    # -------------------------------------------------------- acquittement

    @callback
    def arret(self, par: str) -> None:
        """Arrêt de l'alarme (code valide ou télécommande autorisée) : acquitte
        toutes les alertes ouvertes, sauf la contrainte."""
        self._executer(lambda t: self._alertes.arret(t, par=par))

    @callback
    def contrainte(self, personne: Personne, *, moyen: Moyen = Moyen.ARRET) -> bool:
        """Code sous contrainte : ouvre (ou complète) l'alerte silencieuse ; les
        alertes ouvertes paraissent acquittées par la personne (``moyen``).
        Faux si le moteur n'a rien fait (en échec, ou Alerteur arrêté) : la
        centrale garde alors une trace masquée."""
        texte = (
            "Alerte silencieuse : code sous contrainte saisi par "
            f"{personne.nom} à {heure_locale(self._maintenant())}"
        )
        return self._executer(
            lambda t: self._alertes.contrainte(
                t, contact=personne.ident, par=personne.nom, texte=texte, moyen=moyen
            )
        )

    @callback
    def acquitter_par(
        self, personne: Personne, cle: str | None = None, *, publiques: bool = False
    ) -> bool:
        """Acquittement par code : l'alerte ``cle``, ou toutes celles que la
        personne peut acquitter (une contrainte ouverte par un autre comprise,
        sauf avec ``publiques`` : panneau, ruling 11) ; vrai si au moins une a
        été acquittée."""
        cles = (
            [cle]
            if cle is not None
            else [o["cle"] for o in self._alertes.ouvertes(publiques=publiques)]
        )
        acquittees = False

        def action(t: float) -> list[EffetAlerte]:
            nonlocal acquittees
            effets: list[EffetAlerte] = []
            for c in cles:
                lot = self._alertes.acquitter(
                    c, t, par=personne.nom, contact=personne.ident, moyen=Moyen.CODE
                )
                acquittees = acquittees or bool(lot)
                effets += lot
            return effets

        self._executer(action)
        return acquittees

    def acquitterait(self, personne: Personne, *, publiques: bool = False) -> bool:
        """Le code normal de ``personne`` acquitterait-il une alerte maintenant ?
        Ne change rien (réponse du code sous contrainte)."""
        return bool(self._alertes.acquittables(personne.ident, publiques=publiques))

    @callback
    def touche(self, cle: str, contact: str) -> None:
        """Touche 1 pendant un appel d'alerte (Tâche 6)."""
        self._acquitter_contact(cle, contact, Moyen.TOUCHE)

    @callback
    def essai(self, personne: Personne | None) -> bool:
        """Essai de la chaîne vers ``personne`` (ou le premier rang) ; faux si
        refusé (essai en cours, personne joignable)."""
        lance = False

        def action(t: float) -> list[EffetAlerte]:
            nonlocal lance
            effets = self._alertes.essai(
                t, contact=None if personne is None else personne.ident
            )
            lance = bool(effets)
            return effets

        self._executer(action)
        return lance

    @callback
    def issue_appel(
        self, cle: str, contact: str, issue: str, tentative: int | None = None
    ) -> None:
        """Issue d'un appel ; un échec (app arrêtée, commande refusée) est
        inscrit et ouvre une alerte *chaîne* (jamais pour une contrainte)."""
        if issue == "echec" and not self._arrete:
            from .centrale import J_APPEL  # import différé : centrale importe ce module

            masque = cle in self._cles_masquees()
            nom = self._nom(contact)
            self._centrale._journaliser(
                J_APPEL,
                f"Appel impossible vers {nom} : app ha-sip-ng en échec",
                masque=masque,
                alerte=cle,
            )
            self._apres_echec(
                f"App ha-sip-ng en échec (appel impossible vers {nom})",
                REPETITION_TELEPHONE,
                masque,
            )
        self._executer(lambda t: self._alertes.issue_appel(cle, contact, issue, t, tentative))

    def _nom(self, contact: str) -> str:
        personne = self._personnes.get(contact)
        return personne.nom if personne is not None else contact

    def _journaliser_appel(self, message: str, cle: str | None) -> None:
        """Entrée d'appel du téléphone : masquée tant que son alerte est une
        contrainte ouverte ; en clair et sans alerte pour un appel entrant."""
        from .centrale import J_APPEL  # import différé : centrale importe ce module

        self._centrale._journaliser(
            J_APPEL,
            message,
            masque=bool(cle) and cle in self._cles_masquees(),
            alerte=cle or None,
        )

    def _appel_change(self) -> None:
        """Appel en cours changé : persisté (par la section de la centrale si
        elle est en cours)."""
        if not self._arrete and not self._centrale._verrou.locked():
            self._centrale._persister()

    @callback
    def _action_notification(self, event: Event) -> None:
        """Bouton « Acquitter » : seulement l'action de cette alerte et de cette
        personne ; une alerte close ou inconnue est ignorée."""
        action = event.data.get("action")
        if not isinstance(action, str) or not action.startswith(PREFIXE_ACTION):
            return
        cle, _, contact = action.removeprefix(PREFIXE_ACTION).partition("_")
        if cle and contact:
            self._acquitter_contact(cle, contact, Moyen.BOUTON)

    def _acquitter_contact(self, cle: str, contact: str, moyen: Moyen) -> None:
        personne = self._personnes.get(contact)
        if personne is None:
            return
        self._executer(
            lambda t: self._alertes.acquitter(
                cle, t, par=personne.nom, contact=personne.ident, moyen=moyen
            )
        )

    # ---------------------------------------------------------- menu entrant

    def appelants(self) -> dict[str, str]:
        """Numéro → nom des personnes qui ont un téléphone (rang et canaux
        indifférents) : les seules décrochées par le menu entrant."""
        return {p.telephone: p.nom for p in self._personnes.values() if p.telephone}

    def texte_etat(self) -> str:
        """Choix 1 du menu entrant : état et dernier événement publics (jamais
        une contrainte)."""
        from .centrale import NOMS_MODES  # import différé : centrale importe ce module

        public = self._centrale.etat_public()
        etat = Etat(public["etat"])
        texte = f"Alarme {ETATS_LISIBLES.get(etat, etat.value)}"
        if etat in ETATS_AVEC_MODE and public.get("mode"):
            mode = Mode(public["mode"])
            texte += f" {NOMS_MODES.get(mode, mode.value)}"
        texte += "."
        dernier = public.get("dernier_evenement") or {}
        message = (dernier.get("message") or "").strip().rstrip(".")
        instant = dt_util.parse_datetime(dernier.get("horodatage") or "")
        if message and instant is not None:
            a = dt_util.as_local(instant).strftime("%H:%M")
            texte += f" Dernier événement : {message} à {a}."
        return texte

    def texte_informations(self) -> str:
        """Choix 5 du menu entrant : lignes ou modèle des options, rendus maintenant."""
        if self._informations_mode != MODE_EXPERT:
            try:
                return composer(self._lignes, lecteur_hass(self._hass))
            except Exception:  # filet : le menu entrant décroche quand même
                _LOGGER.warning("Informations du menu entrant (lignes) indisponibles")
                return INFORMATIONS_EN_ERREUR
        modele = str(self._informations).strip()
        if not modele:
            return INFORMATIONS_ABSENTES
        try:
            return rendre_modele(self._hass, modele)
        except TemplateError as err:
            _LOGGER.warning("Informations du menu entrant indisponibles : %s", err)
            return INFORMATIONS_EN_ERREUR

    # ------------------------------------------------------------- effets

    def _executer(self, action: Callable[[float], list[EffetAlerte]]) -> bool:
        """Appelle le moteur, applique ses effets, puis minuterie, persistance
        et écouteurs (ces deux derniers par la section de la centrale si elle
        est en cours). Faux si l'Alerteur est arrêté ou si le moteur a échoué :
        la minuterie est reposée quand même (relance), la trace ne cite ni
        l'alerte ni sa pile (elle pourrait concerner une contrainte)."""
        if self._arrete:
            return False
        maintenant = self._maintenant()
        reussi = False
        try:
            self._appliquer(action(maintenant))
            # Envois impossibles du lot : chaque alerte chaîne après lui. La
            # sienne, si elle échoue à son tour, est absorbée par l'anti-répétition.
            while self._chaines:
                message, repetition = self._chaines.pop(0)
                self._appliquer(
                    self._alertes.ouvrir(
                        Categorie.CHAINE, message, maintenant, repetition=repetition
                    )
                )
            reussi = True
        except Exception as err:  # noqa: BLE001 - une alerte ne casse ni la centrale ni la cascade
            self._chaines.clear()
            _LOGGER.error("Moteur d'alertes en échec (%s)", type(err).__name__)
        finally:
            try:
                self._reprogrammer(relance=not reussi)
            except Exception:  # noqa: BLE001 - ne cite aucune alerte
                _LOGGER.error("Minuterie des alertes en échec", exc_info=True)
            if not self._centrale._verrou.locked():
                try:
                    self._centrale._persister()
                except Exception:  # noqa: BLE001 - ne cite aucune alerte
                    _LOGGER.error("Persistance des alertes en échec", exc_info=True)
                self._centrale._notifier()
        return reussi

    def _appliquer(self, effets: list[EffetAlerte]) -> None:
        """Journal, bus, envois. Un effet en échec n'empêche pas les autres ;
        la trace ne cite jamais l'alerte."""
        from .centrale import J_ALERTE  # import différé : centrale importe ce module

        masquees = self._cles_masquees()
        for effet in effets:
            try:
                match effet:
                    case Inscrire():
                        self._centrale._journaliser(
                            J_ALERTE, effet.message, masque=effet.masque, alerte=effet.cle
                        )
                    case Publier():
                        self._centrale._emettre(effet.nom, effet.donnees, dernier=False)
                        if (
                            effet.nom == EV_ALERTE_CLOSE
                            and effet.donnees.get("categorie") == Categorie.CONTRAINTE.value
                        ):
                            # Close, la contrainte n'a plus rien à cacher.
                            self._centrale.journal.demasquer(str(effet.donnees.get("cle")))
                    case Notifier():
                        self._notifier(effet, effet.cle in masquees)
                    case Secours():
                        self._envoyer_secours(effet, effet.cle in masquees)
                    case Appeler():
                        self._appeler(effet, effet.cle in masquees)
                    case AnnulerAppels():
                        if self.telephone is not None:
                            self.telephone.annuler(effet.cle, effet.contact)
                    case Avertir():
                        persistent_notification.async_create(
                            self._hass,
                            MESSAGE_SANS_DESTINATAIRE.format(message=effet.message),
                            title=TITRE_SANS_DESTINATAIRE,
                            notification_id=(
                                f"{DOMAIN}_{self._centrale._entry.entry_id}_sans_destinataire"
                            ),
                        )
            except Exception:  # noqa: BLE001 - un effet ne bloque pas les autres
                # La pile seulement pour un effet qui ne touche pas une contrainte.
                _LOGGER.error(
                    "Effet d'alerte en échec (%s)",
                    type(effet).__name__,
                    exc_info=not self._touche_contrainte(effet, masquees),
                )

    @staticmethod
    def _touche_contrainte(effet: EffetAlerte, masquees: set[str]) -> bool:
        if isinstance(effet, Publier):
            return (
                effet.donnees.get("cle") in masquees
                or effet.donnees.get("categorie") == Categorie.CONTRAINTE.value
            )
        return effet.cle in masquees

    def _cles_masquees(self) -> set[str]:
        """Clés des contraintes ouvertes (leurs entrées restent masquées)."""
        return {
            o["cle"]
            for o in self._alertes.ouvertes(publiques=False)
            if o["categorie"] == Categorie.CONTRAINTE.value
        }

    # --------------------------------------------------------------- envois

    def _notifier(self, effet: Notifier, masque: bool) -> None:
        personne = self._personnes.get(effet.contact)
        service = _service(personne.notify) if personne is not None else None
        nom = personne.nom if personne is not None else effet.contact
        if service is None:
            self._echec_envoi(f"Notification impossible vers {nom}", effet.cle, masque)
            return
        donnees: dict[str, Any] = {"tag": tag(effet.cle)}
        if effet.critique:
            donnees["push"] = copy.deepcopy(PUSH_CRITIQUE)
        if effet.bouton:
            donnees["actions"] = [
                {"action": action_acquitter(effet.cle, effet.contact), "title": TITRE_ACQUITTER}
            ]
        self._lancer(
            service,
            {"title": effet.titre, "message": effet.message, "data": donnees},
            f"Notification impossible vers {nom}",
            effet.cle,
            masque,
            contact=effet.contact,
        )

    def _envoyer_secours(self, effet: Secours, masque: bool) -> None:
        if self._secours is None:
            return  # secours non configuré : rien à envoyer
        self._lancer(
            self._secours,
            {"message": effet.message},
            "Notification impossible vers le secours",
            effet.cle,
            masque,
        )

    def _appeler(self, effet: Appeler, masque: bool) -> None:
        from .centrale import J_APPEL  # import différé : centrale importe ce module

        personne = self._personnes.get(effet.contact)
        numero = personne.telephone if personne is not None else None
        nom = personne.nom if personne is not None else effet.contact
        if self.telephone is None:
            # Téléphone non configuré (app, domaine ou webhook vide) : appels
            # désactivés (spec § 9), inscrit seulement, sans alerte chaîne.
            self._centrale._journaliser(
                J_APPEL,
                f"Appel vers {nom} non passé : téléphone non configuré",
                masque=masque,
                alerte=effet.cle,
            )
            return
        if numero:
            self.telephone.appeler(
                effet.cle,
                effet.contact,
                numero,
                effet.message,
                effet.priorite,
                tentative=effet.tentative,
            )
            return
        self._centrale._journaliser(
            J_APPEL,
            f"Appel impossible vers {nom} : numéro absent",
            masque=masque,
            alerte=effet.cle,
        )
        self._apres_echec(
            f"Numéro absent (appel impossible vers {nom})",
            REPETITION_TELEPHONE,
            masque,
        )

    def _lancer(
        self,
        service: str,
        donnees: dict[str, Any],
        echec: str,
        cle: str,
        masque: bool,
        *,
        contact: str | None = None,
    ) -> None:
        """Appel du service ``notify`` en tâche suivie de l'entrée (jamais
        attendu) ; ``contact`` : destinataire, revérifié au moment d'envoyer."""
        self._centrale._entry.async_create_task(
            self._hass,
            self._async_envoyer(service, donnees, echec, cle, masque, contact),
            f"{DOMAIN} notification",
            eager_start=False,
        )

    async def _async_envoyer(
        self,
        service: str,
        donnees: dict[str, Any],
        echec: str,
        cle: str,
        masque: bool,
        contact: str | None = None,
    ) -> None:
        """Envois d'un même service un à un, dans l'ordre des effets : la fin
        d'alerte (même ``tag``) ne peut pas passer avant la notification
        critique qu'elle remplace. Un destinataire devenu auteur de la
        contrainte pendant l'attente (il a saisi son code sous contrainte)
        n'en reçoit rien."""
        verrou = self._verrous_envoi.setdefault(service, asyncio.Lock())
        try:
            async with verrou:
                if contact is not None and self._alertes.auteur_de(cle, contact):
                    return
                await self._hass.services.async_call("notify", service, donnees, blocking=True)
        except Exception as err:  # noqa: BLE001 - service absent ou en erreur
            # La trace ne cite ni l'alerte ni son message.
            _LOGGER.warning("Notification d'alerte en échec (%s)", type(err).__name__)
            if not self._arrete:
                if masque:
                    # Masquage relu à l'échec : une contrainte close entre-temps
                    # a déjà été démasquée, son entrée ne doit pas rester cachée.
                    try:
                        masque = cle in self._cles_masquees()
                    except Exception:  # noqa: BLE001 - dans le doute, masquée
                        _LOGGER.exception("Lecture des contraintes ouvertes en échec")
                self._echec_envoi(echec, cle, masque)
                self._executer(lambda _t: [])  # chaîne, persistance, écouteurs

    def _echec_envoi(self, message: str, cle: str, masque: bool) -> None:
        from .centrale import J_NOTIFICATION  # import différé : centrale importe ce module

        self._centrale._journaliser(J_NOTIFICATION, message, masque=masque, alerte=cle)
        self._apres_echec(message, REPETITION_ENVOI, masque)

    def _apres_echec(self, message: str, repetition: str, masque: bool) -> None:
        """Envoi impossible : alerte *chaîne* (anti-répétition : jamais de boucle,
        l'échec de sa propre notification est absorbé). Pour une contrainte,
        l'entrée masquée suffit : la chaîne la trahirait."""
        if not masque:
            texte = f"{PREFIXE_CHAINE}{message[:1].lower()}{message[1:]}"
            self._chaines.append((texte, repetition))

    # ------------------------------------------------------------ minuterie

    def _reprogrammer(self, *, relance: bool = False) -> None:
        """Une seule minuterie, sur ``prochaine_echeance()`` (après ``demarrer``) ;
        ``relance`` (moteur en échec) : au plus tôt dans ``RELANCE`` secondes."""
        self._annuler_minuterie()
        if not self._demarre or self._arrete:
            return
        echeance = self._alertes.prochaine_echeance()
        if echeance is None:
            return
        if relance:
            echeance = max(echeance, self._maintenant() + RELANCE)
        cible = echeance

        @callback
        def reveil(_instant: datetime) -> None:
            self._minuterie = None
            # Au moins l'instant programmé : une horloge en retard ne reboucle pas.
            self._executer(lambda t: self._alertes.tic(max(t, cible)))

        self._minuterie = async_track_point_in_utc_time(
            self._hass, reveil, dt_util.utc_from_timestamp(echeance)
        )

    def _annuler_minuterie(self) -> None:
        if self._minuterie is not None:
            self._minuterie()
            self._minuterie = None

    @staticmethod
    def _maintenant() -> float:
        return dt_util.utcnow().timestamp()
