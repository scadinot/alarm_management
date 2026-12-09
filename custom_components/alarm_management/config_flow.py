"""Assistant de configuration d'Alarm Management.

L'entrée principale, unique, se crée sans champ avec les options par défaut.
Les réglages se changent ensuite dans les options (une étape en sections), et
les personnes, capteurs, télécommandes et claviers s'ajoutent en sous-entrées
(``config_flow_sousentrees.py``).
"""
from __future__ import annotations

import copy
import re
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
from homeassistant.data_entry_flow import section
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

# Sections du formulaire d'options.
SECTION_MODES = "modes"
SECTION_SIRENE = "sirene"
SECTION_SURVEILLANCE = "surveillance"
SECTION_AUTOMATISMES = "automatismes"
SECTION_ALERTES = "alertes"
SECTION_RODAGE = "rodage"

_IDENTIFIANT_WEBHOOK = re.compile(r"[A-Za-z0-9_-]+")


class AlarmManagementConfigFlow(ConfigFlow, domain=DOMAIN):
    """Crée l'unique entrée avec les options par défaut."""

    VERSION = 1
    MINOR_VERSION = 2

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


def _schema_options(
    options: dict[str, Any], services_notify: list[str]
) -> vol.Schema:
    """Formulaire d'options, valeurs actuelles en défaut."""
    modes = options[CONF_MODES]
    booleen = selector.BooleanSelector()
    secondes = _nombre(3600, "s")

    champs_modes: dict[Any, Any] = {}
    durees_sirene: dict[Any, Any] = {}
    for mode in Mode:
        reglages = modes[mode.value]
        champs_modes[
            vol.Required(_cle_mode(mode, CONF_ACTIF), default=reglages[CONF_ACTIF])
        ] = booleen
        for cle in (CONF_DELAI_SORTIE, CONF_DELAI_ENTREE):
            champs_modes[vol.Required(_cle_mode(mode, cle), default=reglages[cle])] = (
                secondes
            )
        durees_sirene[
            vol.Required(
                _cle_mode(mode, CONF_DUREE_SIRENE), default=reglages[CONF_DUREE_SIRENE]
            )
        ] = secondes

    return vol.Schema(
        {
            vol.Required(SECTION_MODES): section(vol.Schema(champs_modes)),
            vol.Required(SECTION_SIRENE): section(
                vol.Schema(
                    {
                        vol.Optional(
                            CONF_SIRENES,
                            description={"suggested_value": options[CONF_SIRENES]},
                        ): selector.EntitySelector(
                            # Spec § 5.6 : siren.* ou, à défaut, switch.*.
                            selector.EntitySelectorConfig(
                                domain=["siren", "switch"], multiple=True
                            )
                        ),
                        **durees_sirene,
                        vol.Required(
                            CONF_DUREE_PANIQUE, default=options[CONF_DUREE_PANIQUE]
                        ): secondes,
                    }
                )
            ),
            vol.Required(SECTION_SURVEILLANCE): section(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_SUPERVISION, default=options[CONF_SUPERVISION]
                        ): _nombre(1440, "min"),
                        vol.Required(
                            CONF_SEUIL_PILE, default=options[CONF_SEUIL_PILE]
                        ): _nombre(100, "%"),
                        vol.Required(
                            CONF_FENETRE_GROUPE, default=options[CONF_FENETRE_GROUPE]
                        ): secondes,
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required(SECTION_AUTOMATISMES): section(
                vol.Schema(
                    {
                        vol.Required(
                            CONF_PROPOSER_DEPART, default=options[CONF_PROPOSER_DEPART]
                        ): booleen,
                        vol.Required(
                            CONF_MARCHE_AUTO, default=options[CONF_MARCHE_AUTO]
                        ): _nombre(1440, "min"),
                        vol.Optional(
                            CONF_HEURE_NUIT,
                            description={"suggested_value": options[CONF_HEURE_NUIT]},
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
                ),
                {"collapsed": True},
            ),
            vol.Required(SECTION_ALERTES): section(
                vol.Schema(
                    {
                        vol.Optional(
                            CONF_SIP_APP,
                            description={"suggested_value": options[CONF_SIP_APP]},
                        ): selector.TextSelector(),
                        vol.Optional(
                            CONF_SIP_DOMAINE,
                            description={"suggested_value": options[CONF_SIP_DOMAINE]},
                        ): selector.TextSelector(),
                        vol.Required(
                            CONF_SIP_COMPTE, default=options[CONF_SIP_COMPTE]
                        ): _nombre_plage(1, 9, None),
                        vol.Optional(
                            CONF_SIP_WEBHOOK,
                            description={"suggested_value": options[CONF_SIP_WEBHOOK]},
                        ): selector.TextSelector(),
                        vol.Optional(
                            CONF_SIP_ENREGISTREMENT,
                            description={
                                "suggested_value": options[CONF_SIP_ENREGISTREMENT]
                            },
                        ): selector.EntitySelector(
                            selector.EntitySelectorConfig(domain="sensor")
                        ),
                        vol.Optional(
                            CONF_SECOURS,
                            description={"suggested_value": options[CONF_SECOURS]},
                        ): selector.SelectSelector(
                            selector.SelectSelectorConfig(
                                options=[f"notify.{service}" for service in services_notify],
                                custom_value=True,
                                mode=selector.SelectSelectorMode.DROPDOWN,
                            )
                        ),
                        vol.Required(
                            CONF_DELAI_APPEL, default=options[CONF_DELAI_APPEL]
                        ): _nombre_plage(0, 3600, "s"),
                        vol.Required(
                            CONF_DELAI_SUIVANT, default=options[CONF_DELAI_SUIVANT]
                        ): _nombre_plage(0, 3600, "s"),
                        vol.Required(
                            CONF_SONNERIE, default=options[CONF_SONNERIE]
                        ): _nombre_plage(10, 120, "s"),
                        vol.Required(
                            CONF_DUREE_APPEL, default=options[CONF_DUREE_APPEL]
                        ): _nombre_plage(20, 300, "s"),
                        vol.Required(
                            CONF_DUREE_ENTRANT, default=options[CONF_DUREE_ENTRANT]
                        ): _nombre_plage(60, 1800, "s"),
                        vol.Optional(
                            CONF_INFORMATIONS,
                            description={"suggested_value": options[CONF_INFORMATIONS]},
                        ): selector.TextSelector(  # TemplateSelector refuserait lui-même, sans notre erreur
                            selector.TextSelectorConfig(multiline=True)
                        ),
                    }
                ),
                {"collapsed": True},
            ),
            vol.Required(SECTION_RODAGE): section(
                vol.Schema(
                    {vol.Required(CONF_RODAGE, default=options[CONF_RODAGE]): booleen}
                )
            ),
        }
    )


def _options_depuis_saisie(saisie: dict[str, Any]) -> dict[str, Any]:
    """Remet les sections à plat dans la structure de ``OPTIONS_PAR_DEFAUT``."""
    modes = saisie[SECTION_MODES]
    sirene = saisie[SECTION_SIRENE]
    surveillance = saisie[SECTION_SURVEILLANCE]
    automatismes = saisie[SECTION_AUTOMATISMES]
    alertes = saisie[SECTION_ALERTES]
    heure = automatismes.get(CONF_HEURE_NUIT) or None
    return {
        CONF_RODAGE: bool(saisie[SECTION_RODAGE][CONF_RODAGE]),
        CONF_MODES: {
            mode.value: {
                CONF_ACTIF: bool(modes[_cle_mode(mode, CONF_ACTIF)]),
                CONF_DELAI_SORTIE: int(modes[_cle_mode(mode, CONF_DELAI_SORTIE)]),
                CONF_DELAI_ENTREE: int(modes[_cle_mode(mode, CONF_DELAI_ENTREE)]),
                CONF_DUREE_SIRENE: int(sirene[_cle_mode(mode, CONF_DUREE_SIRENE)]),
            }
            for mode in Mode
        },
        CONF_SIRENES: list(sirene.get(CONF_SIRENES) or []),
        CONF_DUREE_PANIQUE: int(sirene[CONF_DUREE_PANIQUE]),
        CONF_SUPERVISION: int(surveillance[CONF_SUPERVISION]),
        CONF_SEUIL_PILE: int(surveillance[CONF_SEUIL_PILE]),
        CONF_FENETRE_GROUPE: int(surveillance[CONF_FENETRE_GROUPE]),
        CONF_PROPOSER_DEPART: bool(automatismes[CONF_PROPOSER_DEPART]),
        CONF_MARCHE_AUTO: int(automatismes[CONF_MARCHE_AUTO]),
        # Le sélecteur d'heure renvoie HH:MM:SS ; on garde HH:MM.
        CONF_HEURE_NUIT: heure[:5] if heure else None,
        CONF_ACTION_NUIT: automatismes[CONF_ACTION_NUIT],
        CONF_SIP_APP: (alertes.get(CONF_SIP_APP) or "").strip(),
        CONF_SIP_DOMAINE: (alertes.get(CONF_SIP_DOMAINE) or "").strip(),
        CONF_SIP_COMPTE: int(alertes[CONF_SIP_COMPTE]),
        CONF_SIP_WEBHOOK: (alertes.get(CONF_SIP_WEBHOOK) or "").strip(),
        CONF_SIP_ENREGISTREMENT: alertes.get(CONF_SIP_ENREGISTREMENT) or None,
        CONF_SECOURS: alertes.get(CONF_SECOURS) or None,
        CONF_DELAI_APPEL: int(alertes[CONF_DELAI_APPEL]),
        CONF_DELAI_SUIVANT: int(alertes[CONF_DELAI_SUIVANT]),
        CONF_SONNERIE: int(alertes[CONF_SONNERIE]),
        CONF_DUREE_APPEL: int(alertes[CONF_DUREE_APPEL]),
        CONF_DUREE_ENTRANT: int(alertes[CONF_DUREE_ENTRANT]),
        CONF_INFORMATIONS: alertes.get(CONF_INFORMATIONS) or "",
    }


class AlarmManagementOptionsFlow(OptionsFlow):
    """Réglages de la centrale : modes, sirène, surveillance, automatismes,
    alertes et téléphone, rodage.

    Le rechargement de l'entrée après modification est assuré par l'écouteur
    de mise à jour posé à l'installation de l'entrée.
    """

    async def async_step_init(
        self, user_input: dict[str, Any] | None = None
    ) -> ConfigFlowResult:
        """Étape unique, en sections."""
        erreurs: dict[str, str] = {}
        options = copy.deepcopy(OPTIONS_PAR_DEFAUT)
        options.update(copy.deepcopy(dict(self.config_entry.options)))
        if user_input is not None:
            erreurs = self._erreurs_alertes(user_input[SECTION_ALERTES])
            if not erreurs:
                return self.async_create_entry(data=_options_depuis_saisie(user_input))
            # Les valeurs saisies restent affichées.
            options.update(_options_depuis_saisie(user_input))
        services = sorted(self.hass.services.async_services_for_domain("notify"))
        return self.async_show_form(
            step_id="init",
            data_schema=_schema_options(options, services),
            errors=erreurs,
        )

    def _erreurs_alertes(self, alertes: dict[str, Any]) -> dict[str, str]:
        """Erreurs de la section des alertes, par champ."""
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
