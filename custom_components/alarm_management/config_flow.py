"""Assistant de configuration d'Alarm Management.

L'entrée principale, unique, se crée sans champ avec les options par défaut.
Les réglages se changent ensuite dans les options (un menu vers six pages), et
les personnes, capteurs, télécommandes et claviers s'ajoutent en sous-entrées
(``config_flow_sousentrees.py``).
"""
from __future__ import annotations

import copy
import re
from collections.abc import Callable
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import (
    ConfigEntry,
    ConfigFlow,
    ConfigFlowResult,
    ConfigSubentryFlow,
    OptionsFlow,
)
from homeassistant.core import callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import selector
from homeassistant.helpers.template import Template

from .config_flow_sousentrees import (
    CapteurFlow,
    ClavierFlow,
    PersonneFlow,
    TelecommandeFlow,
)
from .const import (
    ACTION_NUIT_ARMER,
    ACTION_NUIT_PROPOSER,
    CONF_ACTIF,
    CONF_ACTION_NUIT,
    CONF_DELAI_APPEL,
    CONF_DELAI_ENTREE,
    CONF_DELAI_SORTIE,
    CONF_DELAI_SUIVANT,
    CONF_DUREE_APPEL,
    CONF_DUREE_ENTRANT,
    CONF_DUREE_PANIQUE,
    CONF_DUREE_SIRENE,
    CONF_FENETRE_GROUPE,
    CONF_HEURE_NUIT,
    CONF_INFORMATIONS,
    CONF_INFORMATIONS_LIGNES,
    CONF_INFORMATIONS_MODE,
    CONF_MARCHE_AUTO,
    CONF_MODES,
    CONF_PROPOSER_DEPART,
    CONF_RODAGE,
    CONF_SECOURS,
    CONF_SEUIL_PILE,
    CONF_SIP_APP,
    CONF_SIP_COMPTE,
    CONF_SIP_DOMAINE,
    CONF_SIP_ENREGISTREMENT,
    CONF_SIP_WEBHOOK,
    CONF_SIRENES,
    CONF_SONNERIE,
    CONF_SUPERVISION,
    DOMAIN,
    OPTIONS_PAR_DEFAUT,
    SOUS_ENTREE_CAPTEUR,
    SOUS_ENTREE_CLAVIER,
    SOUS_ENTREE_PERSONNE,
    SOUS_ENTREE_TELECOMMANDE,
    TITRE,
)
from .machine import Mode

# Pages du menu des réglages (options), dans l'ordre du menu.
PAGE_MODES = "modes"
PAGE_SIRENE = "sirene"
PAGE_SURVEILLANCE = "surveillance"
PAGE_AUTOMATISMES = "automatismes"
PAGE_ALERTES = "alertes"
PAGE_RODAGE = "rodage"
ETAPE_ENREGISTRER = "enregistrer"
MENU_REGLAGES = [
    PAGE_MODES,
    PAGE_SIRENE,
    PAGE_SURVEILLANCE,
    PAGE_AUTOMATISMES,
    PAGE_ALERTES,
    PAGE_RODAGE,
    ETAPE_ENREGISTRER,
]

_IDENTIFIANT_WEBHOOK = re.compile(r"[A-Za-z0-9_-]+")


class AlarmManagementConfigFlow(ConfigFlow, domain=DOMAIN):
    """Crée l'unique entrée avec les options par défaut."""

    VERSION = 1
    MINOR_VERSION = 3

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Étape unique, sans champ."""
        await self.async_set_unique_id(DOMAIN)
        self._abort_if_unique_id_configured()
        if user_input is None:
            return self.async_show_form(step_id="user")
        return self.async_create_entry(
            title=TITRE, data={}, options=copy.deepcopy(OPTIONS_PAR_DEFAUT)
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        """Réglages de la centrale."""
        return AlarmManagementOptionsFlow()

    @classmethod
    @callback
    def async_get_supported_subentry_types(
        cls, config_entry: ConfigEntry
    ) -> dict[str, type[ConfigSubentryFlow]]:
        """Personnes, capteurs, télécommandes et claviers."""
        return {
            SOUS_ENTREE_PERSONNE: PersonneFlow,
            SOUS_ENTREE_CAPTEUR: CapteurFlow,
            SOUS_ENTREE_TELECOMMANDE: TelecommandeFlow,
            SOUS_ENTREE_CLAVIER: ClavierFlow,
        }


def _nombre(maximum: int, unite: str) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=0,
            max=maximum,
            step=1,
            mode=selector.NumberSelectorMode.BOX,
            unit_of_measurement=unite,
        )
    )


def _nombre_plage(minimum: int, maximum: int, unite: str | None) -> selector.NumberSelector:
    config: dict[str, Any] = {
        "min": minimum,
        "max": maximum,
        "step": 1,
        "mode": selector.NumberSelectorMode.BOX,
    }
    if unite:
        config["unit_of_measurement"] = unite
    return selector.NumberSelector(selector.NumberSelectorConfig(**config))


def _cle_mode(mode: Mode, cle: str) -> str:
    """Clé d'un réglage de mode dans le formulaire (``armed_away_delai_sortie``)."""
    return f"{mode.value}_{cle}"


# --- Formulaires des pages ----------------------------------------------------
# Chaque page reçoit les réglages en attente (valeurs en défaut ou suggérées) et
# rend son schéma ; ``_APPLIQUER`` reporte la saisie validée d'une page dans ces
# réglages, à la structure de ``OPTIONS_PAR_DEFAUT``. Un champ facultatif laissé
# vide est retiré (aucune sirène, pas d'heure de nuit…), comme dans l'ancien
# formulaire unique.


def _schema_modes(options: dict[str, Any], _services: list[str]) -> vol.Schema:
    secondes = _nombre(3600, "s")
    champs: dict[Any, Any] = {}
    for mode in Mode:
        reglages = options[CONF_MODES][mode.value]
        champs[vol.Required(_cle_mode(mode, CONF_ACTIF), default=reglages[CONF_ACTIF])] = (
            selector.BooleanSelector()
        )
        for cle in (CONF_DELAI_SORTIE, CONF_DELAI_ENTREE):
            champs[vol.Required(_cle_mode(mode, cle), default=reglages[cle])] = secondes
    return vol.Schema(champs)


def _appliquer_modes(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    for mode in Mode:
        reglages = options[CONF_MODES][mode.value]
        reglages[CONF_ACTIF] = bool(saisie[_cle_mode(mode, CONF_ACTIF)])
        reglages[CONF_DELAI_SORTIE] = int(saisie[_cle_mode(mode, CONF_DELAI_SORTIE)])
        reglages[CONF_DELAI_ENTREE] = int(saisie[_cle_mode(mode, CONF_DELAI_ENTREE)])


def _schema_sirene(options: dict[str, Any], _services: list[str]) -> vol.Schema:
    secondes = _nombre(3600, "s")
    champs: dict[Any, Any] = {
        vol.Optional(
            CONF_SIRENES, description={"suggested_value": options[CONF_SIRENES]}
        ): selector.EntitySelector(
            # Spec § 5.6 : siren.* ou, à défaut, switch.*.
            selector.EntitySelectorConfig(domain=["siren", "switch"], multiple=True)
        ),
    }
    for mode in Mode:
        champs[
            vol.Required(
                _cle_mode(mode, CONF_DUREE_SIRENE),
                default=options[CONF_MODES][mode.value][CONF_DUREE_SIRENE],
            )
        ] = secondes
    champs[vol.Required(CONF_DUREE_PANIQUE, default=options[CONF_DUREE_PANIQUE])] = (
        secondes
    )
    return vol.Schema(champs)


def _appliquer_sirene(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    options[CONF_SIRENES] = list(saisie.get(CONF_SIRENES) or [])
    for mode in Mode:
        options[CONF_MODES][mode.value][CONF_DUREE_SIRENE] = int(
            saisie[_cle_mode(mode, CONF_DUREE_SIRENE)]
        )
    options[CONF_DUREE_PANIQUE] = int(saisie[CONF_DUREE_PANIQUE])


def _schema_surveillance(options: dict[str, Any], _services: list[str]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_SUPERVISION, default=options[CONF_SUPERVISION]): _nombre(
                1440, "min"
            ),
            vol.Required(CONF_SEUIL_PILE, default=options[CONF_SEUIL_PILE]): _nombre(
                100, "%"
            ),
            vol.Required(
                CONF_FENETRE_GROUPE, default=options[CONF_FENETRE_GROUPE]
            ): _nombre(3600, "s"),
        }
    )


def _appliquer_surveillance(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    for cle in (CONF_SUPERVISION, CONF_SEUIL_PILE, CONF_FENETRE_GROUPE):
        options[cle] = int(saisie[cle])


def _schema_automatismes(options: dict[str, Any], _services: list[str]) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(
                CONF_PROPOSER_DEPART, default=options[CONF_PROPOSER_DEPART]
            ): selector.BooleanSelector(),
            vol.Required(CONF_MARCHE_AUTO, default=options[CONF_MARCHE_AUTO]): _nombre(
                1440, "min"
            ),
            vol.Optional(
                CONF_HEURE_NUIT, description={"suggested_value": options[CONF_HEURE_NUIT]}
            ): selector.TimeSelector(),
            vol.Required(
                CONF_ACTION_NUIT, default=options[CONF_ACTION_NUIT]
            ): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[ACTION_NUIT_PROPOSER, ACTION_NUIT_ARMER],
                    translation_key=CONF_ACTION_NUIT,
                )
            ),
        }
    )


def _appliquer_automatismes(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    heure = saisie.get(CONF_HEURE_NUIT) or None
    options[CONF_PROPOSER_DEPART] = bool(saisie[CONF_PROPOSER_DEPART])
    options[CONF_MARCHE_AUTO] = int(saisie[CONF_MARCHE_AUTO])
    # Le sélecteur d'heure renvoie HH:MM:SS ; on garde HH:MM.
    options[CONF_HEURE_NUIT] = heure[:5] if heure else None
    options[CONF_ACTION_NUIT] = saisie[CONF_ACTION_NUIT]


def _schema_alertes(options: dict[str, Any], services_notify: list[str]) -> vol.Schema:
    def suggere(cle: str) -> dict[str, Any]:
        return {"suggested_value": options[cle]}

    return vol.Schema(
        {
            vol.Optional(CONF_SIP_APP, description=suggere(CONF_SIP_APP)): (
                selector.TextSelector()
            ),
            vol.Optional(CONF_SIP_DOMAINE, description=suggere(CONF_SIP_DOMAINE)): (
                selector.TextSelector()
            ),
            vol.Required(CONF_SIP_COMPTE, default=options[CONF_SIP_COMPTE]): _nombre_plage(
                1, 9, None
            ),
            vol.Optional(CONF_SIP_WEBHOOK, description=suggere(CONF_SIP_WEBHOOK)): (
                selector.TextSelector()
            ),
            vol.Optional(
                CONF_SIP_ENREGISTREMENT, description=suggere(CONF_SIP_ENREGISTREMENT)
            ): selector.EntitySelector(selector.EntitySelectorConfig(domain="sensor")),
            vol.Optional(CONF_SECOURS, description=suggere(CONF_SECOURS)): (
                selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[f"notify.{service}" for service in services_notify],
                        custom_value=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                )
            ),
            vol.Required(CONF_DELAI_APPEL, default=options[CONF_DELAI_APPEL]): (
                _nombre_plage(0, 3600, "s")
            ),
            vol.Required(CONF_DELAI_SUIVANT, default=options[CONF_DELAI_SUIVANT]): (
                _nombre_plage(0, 3600, "s")
            ),
            vol.Required(CONF_SONNERIE, default=options[CONF_SONNERIE]): _nombre_plage(
                10, 120, "s"
            ),
            vol.Required(CONF_DUREE_APPEL, default=options[CONF_DUREE_APPEL]): (
                _nombre_plage(20, 300, "s")
            ),
            vol.Required(CONF_DUREE_ENTRANT, default=options[CONF_DUREE_ENTRANT]): (
                _nombre_plage(60, 1800, "s")
            ),
            vol.Optional(CONF_INFORMATIONS, description=suggere(CONF_INFORMATIONS)): (
                # TemplateSelector refuserait lui-même, sans notre erreur.
                selector.TextSelector(selector.TextSelectorConfig(multiline=True))
            ),
        }
    )


def _appliquer_alertes(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    for cle in (CONF_SIP_APP, CONF_SIP_DOMAINE, CONF_SIP_WEBHOOK):
        options[cle] = (saisie.get(cle) or "").strip()
    options[CONF_SIP_ENREGISTREMENT] = saisie.get(CONF_SIP_ENREGISTREMENT) or None
    options[CONF_SECOURS] = saisie.get(CONF_SECOURS) or None
    for cle in (
        CONF_SIP_COMPTE,
        CONF_DELAI_APPEL,
        CONF_DELAI_SUIVANT,
        CONF_SONNERIE,
        CONF_DUREE_APPEL,
        CONF_DUREE_ENTRANT,
    ):
        options[cle] = int(saisie[cle])
    options[CONF_INFORMATIONS] = saisie.get(CONF_INFORMATIONS) or ""


def _schema_rodage(options: dict[str, Any], _services: list[str]) -> vol.Schema:
    return vol.Schema(
        {vol.Required(CONF_RODAGE, default=options[CONF_RODAGE]): selector.BooleanSelector()}
    )


def _appliquer_rodage(options: dict[str, Any], saisie: dict[str, Any]) -> None:
    options[CONF_RODAGE] = bool(saisie[CONF_RODAGE])


_SCHEMAS: dict[str, Callable[[dict[str, Any], list[str]], vol.Schema]] = {
    PAGE_MODES: _schema_modes,
    PAGE_SIRENE: _schema_sirene,
    PAGE_SURVEILLANCE: _schema_surveillance,
    PAGE_AUTOMATISMES: _schema_automatismes,
    PAGE_ALERTES: _schema_alertes,
    PAGE_RODAGE: _schema_rodage,
}
_APPLIQUER: dict[str, Callable[[dict[str, Any], dict[str, Any]], None]] = {
    PAGE_MODES: _appliquer_modes,
    PAGE_SIRENE: _appliquer_sirene,
    PAGE_SURVEILLANCE: _appliquer_surveillance,
    PAGE_AUTOMATISMES: _appliquer_automatismes,
    PAGE_ALERTES: _appliquer_alertes,
    PAGE_RODAGE: _appliquer_rodage,
}


class AlarmManagementOptionsFlow(OptionsFlow):
    """Réglages de la centrale : un menu vers six pages (modes, sirène,
    surveillance, automatismes, alertes et téléphone, rodage).

    Chaque page validée revient au menu ; ses valeurs restent en attente jusqu'à
    « Valider et enregistrer », qui écrit tout d'un coup (un seul rechargement,
    assuré par l'écouteur de mise à jour posé à l'installation de l'entrée).
    Fermer sans valider ne change rien.
    """

    _en_attente: dict[str, Any]
    _modele_initial: str

    def _reglages(self) -> dict[str, Any]:
        """Réglages en attente, lus de l'entrée à la première page ouverte."""
        if not hasattr(self, "_en_attente"):
            options = copy.deepcopy(OPTIONS_PAR_DEFAUT)
            options.update(copy.deepcopy(dict(self.config_entry.options)))
            self._en_attente = options
            self._modele_initial = options.get(CONF_INFORMATIONS) or ""
        return self._en_attente

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Menu des réglages."""
        self._reglages()
        return self.async_show_menu(step_id="init", menu_options=MENU_REGLAGES)

    async def _page(
        self, page: str, user_input: dict[str, Any] | None
    ) -> ConfigFlowResult:
        """Formulaire d'une page ; une saisie valide est mise en attente."""
        reglages = self._reglages()
        affiches = reglages
        erreurs: dict[str, str] = {}
        if user_input is not None:
            if page == PAGE_ALERTES:
                erreurs = self._erreurs_alertes(user_input)
            if not erreurs:
                _APPLIQUER[page](reglages, user_input)
                return await self.async_step_init()
            # Refusée : la saisie reste affichée, rien n'est mis en attente.
            affiches = copy.deepcopy(reglages)
            _APPLIQUER[page](affiches, user_input)
        services = sorted(self.hass.services.async_services_for_domain("notify"))
        return self.async_show_form(
            step_id=page, data_schema=_SCHEMAS[page](affiches, services), errors=erreurs
        )

    async def async_step_modes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_MODES, user_input)

    async def async_step_sirene(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_SIRENE, user_input)

    async def async_step_surveillance(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_SURVEILLANCE, user_input)

    async def async_step_automatismes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_AUTOMATISMES, user_input)

    async def async_step_alertes(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_ALERTES, user_input)

    async def async_step_rodage(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        return await self._page(PAGE_RODAGE, user_input)

    async def async_step_enregistrer(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Valider et enregistrer : écrit toutes les pages d'un coup."""
        reglages = copy.deepcopy(self._reglages())
        # Le mode et les lignes se règlent dans le panneau : on les relit dans
        # l'entrée à l'instant d'écrire, pour ne pas remettre d'anciennes valeurs.
        for cle in (CONF_INFORMATIONS_MODE, CONF_INFORMATIONS_LIGNES):
            if cle in self.config_entry.options:
                reglages[cle] = copy.deepcopy(self.config_entry.options[cle])
        # Le modèle Jinja aussi s'enregistre depuis le panneau : celui du flux
        # n'est écrit que si l'utilisateur l'a changé pendant ce flux.
        modele = reglages.get(CONF_INFORMATIONS) or ""
        if modele == self._modele_initial and CONF_INFORMATIONS in self.config_entry.options:
            reglages[CONF_INFORMATIONS] = self.config_entry.options[CONF_INFORMATIONS]
        return self.async_create_entry(data=reglages)

    def _erreurs_alertes(self, alertes: dict[str, Any]) -> dict[str, str]:
        """Erreurs de la page des alertes, par champ."""
        erreurs: dict[str, str] = {}
        webhook = (alertes.get(CONF_SIP_WEBHOOK) or "").strip()
        if webhook and not _IDENTIFIANT_WEBHOOK.fullmatch(webhook):
            erreurs[CONF_SIP_WEBHOOK] = "webhook_invalide"
        modele = alertes.get(CONF_INFORMATIONS) or ""
        if modele.strip():
            try:
                Template(modele, self.hass).ensure_valid()
            except TemplateError:
                erreurs[CONF_INFORMATIONS] = "modele_invalide"
        return erreurs
