"""Sous-entrées d'Alarm Management : personnes, capteurs, télécommandes, claviers.

Un code n'est jamais écrit en clair : seules ses empreintes sont stockées, un
formulaire n'est jamais pré-rempli avec un code ou une empreinte, et un
formulaire réaffiché après une erreur ne renvoie pas le code saisi.
"""
from __future__ import annotations

import re
from collections.abc import Iterable
from typing import Any

import voluptuous as vol
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.config_entries import (
    ConfigEntry,
    SOURCE_RECONFIGURE,
    ConfigSubentry,
    ConfigSubentryFlow,
    SubentryFlowResult,
)
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import section
from homeassistant.helpers import (
    device_registry as dr,
    entity_registry as er,
    selector,
)

from .codes import code_valide, hacher, verifier
from .const import (
    CANAL_APPEL,
    CANAL_NOTIFICATION,
    CONF_CANAUX,
    CONF_RANG,
    ACTIONS_TELECOMMANDE,
    CLASSES_INCENDIE,
    CONF_ACTIONS,
    CONF_ANCIENNE_CENTRALE,
    CONF_ARRET_AUTORISE,
    CONF_ARRET_PERMIS,
    CONF_CODE,
    CONF_CODE_MAITRE_ZHA,
    CONF_CONTRAINTE,
    CONF_DELAI_ENTREE_PROPRE,
    CONF_ENTITE,
    CONF_ENTITE_EVENT,
    CONF_ENTITE_PERSONNE,
    CONF_ENTITE_PILE,
    CONF_ENTITE_ZHA,
    CONF_EXCLUSION_AUTO,
    CONF_GROUPE,
    CONF_IEEE,
    CONF_INCENDIE,
    CONF_MARCHE_FERMETURE,
    CONF_MODES_CAPTEUR,
    CONF_NOTIFY,
    CONF_OUVERT_PERMIS,
    CONF_RODAGE,
    CONF_SI_INJOIGNABLE,
    CONF_SOURCE,
    CONF_TELEPHONE,
    CONF_TOUJOURS_ACTIF,
    CONF_TYPE,
    CONF_UTILISE_DELAI_ENTREE,
    CONF_UTILISE_DELAI_SORTIE,
    SOURCE_EVENT,
    SOURCE_ZHA,
    SOUS_ENTREE_CAPTEUR,
    SOUS_ENTREE_PERSONNE,
)
from .machine import DEFAUTS_PAR_TYPE, Mode, TypeCapteur

# Champs de formulaire qui ne sont pas des données stockées.
CHAMP_NOM = "nom"  # devient le titre de la sous-entrée
CHAMP_SUPPRIMER_CONTRAINTE = "supprimer_contrainte"

_CHAMPS_CODE = (CONF_CODE, CONF_CONTRAINTE)

_TEXTE = selector.TextSelector()
_SECRET = selector.TextSelector(
    selector.TextSelectorConfig(type=selector.TextSelectorType.PASSWORD)
)
_BOOLEEN = selector.BooleanSelector()


def _texte(valeur: Any) -> str | None:
    """Texte saisi sans espaces autour, ``None`` s'il est vide."""
    texte = str(valeur or "").strip()
    return texte or None


def _choix_modes() -> selector.SelectSelector:
    return selector.SelectSelector(
        selector.SelectSelectorConfig(
            options=[mode.value for mode in Mode],
            multiple=True,
            mode=selector.SelectSelectorMode.LIST,
            translation_key="mode",
        )
    )


def _modes_ordonnes(valeurs: Iterable[str]) -> list[str]:
    """Modes dans l'ordre de ``Mode``, en valeurs simples (sérialisables)."""
    choisis = {str(valeur) for valeur in valeurs}
    return [mode.value for mode in Mode if mode.value in choisis]


def normaliser_telephone(texte: str) -> str | None:
    """Numéro au format ``0033…`` ; ``None`` s'il n'est pas reconnu.

    Accepte ``+33 6 12 34 56 78``, ``06.12.34.56.78`` ou ``0033612345678``.
    """
    brut = re.sub(r"[\s.\-()]", "", texte)
    if brut.startswith("+"):
        brut = "00" + brut[1:]
    elif re.fullmatch(r"0[1-9]\d{8}", brut):
        brut = "0033" + brut[1:]
    return brut if re.fullmatch(r"00\d{8,15}", brut) else None


def normaliser_ieee(texte: str | None) -> str | None:
    """Adresse IEEE Zigbee en ``aa:bb:…`` minuscules ; ``None`` si invalide."""
    brut = re.sub(r"[\s:\-]", "", texte or "").lower()
    if not re.fullmatch(r"[0-9a-f]{16}", brut):
        return None
    return ":".join(brut[i : i + 2] for i in range(0, 16, 2))


def _code_utilise(code: str, empreintes: list[str]) -> bool:
    """Vrai si ``code`` correspond à l'une des empreintes (scrypt : exécuteur)."""
    return any(verifier(code, empreinte) for empreinte in empreintes)


# --- Personnes -------------------------------------------------------------


def _controler_et_hacher(
    code: str | None,
    contrainte: str | None,
    code_conserve: str | None,
    contrainte_conservee: str | None,
    autres: list[str],
) -> tuple[dict[str, str], str | None, str | None]:
    """Contrôle les codes saisis puis les hache (scrypt : hors boucle d'événements).

    ``code_conserve`` et ``contrainte_conservee`` sont les empreintes gardées
    de la personne modifiée ; ``autres`` celles des autres personnes. Rend les
    erreurs par champ et les empreintes des codes saisis.
    """
    erreurs: dict[str, str] = {}
    if code and contrainte and code == contrainte:
        erreurs[CONF_CONTRAINTE] = "contrainte_egale_code"
    elif (
        code
        and not contrainte
        and contrainte_conservee
        and verifier(code, contrainte_conservee)
    ):
        erreurs[CONF_CONTRAINTE] = "contrainte_egale_code"
    elif contrainte and not code and code_conserve and verifier(contrainte, code_conserve):
        erreurs[CONF_CONTRAINTE] = "contrainte_egale_code"
    for champ, valeur in ((CONF_CODE, code), (CONF_CONTRAINTE, contrainte)):
        if champ in erreurs or not valeur:
            continue
        if any(verifier(valeur, empreinte) for empreinte in autres):
            erreurs[champ] = "code_deja_utilise"
    if erreurs:
        return erreurs, None, None
    return (
        {},
        hacher(code) if code else None,
        hacher(contrainte) if contrainte else None,
    )


class PersonneFlow(ConfigSubentryFlow):
    """Personne : codes (empreintes), droits et moyens de la prévenir."""

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Ajout d'une personne ; sans code, c'est un contact à prévenir."""
        return await self._etape("user", user_input, None)

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification ; un champ de code vide garde le code actuel."""
        existante = self._get_reconfigure_subentry()
        if existante.data[CONF_CODE] is None:
            return await self.async_step_reconfigure_sans_code(user_input)
        if existante.data[CONF_CONTRAINTE] is None:
            return await self.async_step_reconfigure_sans_contrainte(user_input)
        return await self._etape("reconfigure", user_input, existante)

    async def async_step_reconfigure_sans_code(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification d'une personne sans code : page à part, dont les textes
        le disent."""
        return await self._etape(
            "reconfigure_sans_code", user_input, self._get_reconfigure_subentry()
        )

    async def async_step_reconfigure_sans_contrainte(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification d'une personne avec un code, sans code sous contrainte.

        La fiche dit donc si un code sous contrainte existe, à qui peut l'ouvrir
        (administrateur) : choix de l'utilisateur, la clarté avant le secret."""
        return await self._etape(
            "reconfigure_sans_contrainte", user_input, self._get_reconfigure_subentry()
        )

    async def _etape(
        self,
        step_id: str,
        saisie: dict[str, Any] | None,
        existante: ConfigSubentry | None,
    ) -> SubentryFlowResult:
        erreurs: dict[str, str] = {}
        if saisie is not None:
            erreurs, donnees = await self._valider(saisie, existante)
            if not erreurs:
                titre = saisie[CHAMP_NOM].strip()
                if existante is None:
                    return self.async_create_entry(title=titre, data=donnees)
                fin = self.async_update_and_abort(
                    self._get_entry(), existante, title=titre, data=donnees
                )
                if saisie.get(CHAMP_SUPPRIMER_CONTRAINTE):
                    return self.async_abort(reason="contrainte_supprimee")
                return fin
            # Jamais de code renvoyé dans le formulaire réaffiché.
            suggestions = {
                cle: valeur for cle, valeur in saisie.items() if cle not in _CHAMPS_CODE
            }
        elif existante is not None:
            suggestions = {
                CHAMP_NOM: existante.title,
                CONF_ENTITE_PERSONNE: existante.data[CONF_ENTITE_PERSONNE],
                CONF_NOTIFY: existante.data[CONF_NOTIFY],
                CONF_TELEPHONE: existante.data[CONF_TELEPHONE],
                CONF_RANG: existante.data.get(CONF_RANG, 0),
                CONF_CANAUX: list(
                    existante.data.get(CONF_CANAUX, (CANAL_NOTIFICATION, CANAL_APPEL))
                ),
            }
        else:
            suggestions = {}
        schema = self.add_suggested_values_to_schema(
            self._schema(
                contrainte_supprimable=existante is not None
                and existante.data[CONF_CONTRAINTE] is not None,
                arret_permis=existante.data[CONF_ARRET_PERMIS] if existante else True,
            ),
            suggestions,
        )
        return self.async_show_form(step_id=step_id, data_schema=schema, errors=erreurs)

    def _schema(self, *, contrainte_supprimable: bool, arret_permis: bool) -> vol.Schema:
        services_notify = sorted(self.hass.services.async_services_for_domain("notify"))
        champs: dict[Any, Any] = {
            vol.Required(CHAMP_NOM): _TEXTE,
            vol.Optional(CONF_CODE): _SECRET,
            vol.Optional(CONF_CONTRAINTE): _SECRET,
        }
        if contrainte_supprimable:
            champs[vol.Optional(CHAMP_SUPPRIMER_CONTRAINTE, default=False)] = _BOOLEEN
        champs.update(
            {
                vol.Optional(CONF_ARRET_PERMIS, default=arret_permis): _BOOLEEN,
                vol.Optional(CONF_ENTITE_PERSONNE): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="person")
                ),
                vol.Optional(CONF_NOTIFY): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[f"notify.{service}" for service in services_notify],
                        custom_value=True,
                        mode=selector.SelectSelectorMode.DROPDOWN,
                    )
                ),
                vol.Optional(CONF_TELEPHONE): _TEXTE,
                vol.Required(CONF_RANG, default=0): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0,
                        max=9,
                        step=1,
                        mode=selector.NumberSelectorMode.BOX,
                    )
                ),
                vol.Required(
                    CONF_CANAUX, default=[CANAL_NOTIFICATION, CANAL_APPEL]
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(
                        options=[CANAL_NOTIFICATION, CANAL_APPEL],
                        multiple=True,
                        translation_key=CONF_CANAUX,
                    )
                ),
            }
        )
        return vol.Schema(champs)

    async def _valider(
        self, saisie: dict[str, Any], existante: ConfigSubentry | None
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Erreurs par champ, et données à stocker si aucune."""
        erreurs: dict[str, str] = {}
        if not _texte(saisie.get(CHAMP_NOM)):
            erreurs[CHAMP_NOM] = "nom_requis"
        code = _texte(saisie.get(CONF_CODE))
        contrainte = _texte(saisie.get(CONF_CONTRAINTE))
        supprimer = bool(saisie.get(CHAMP_SUPPRIMER_CONTRAINTE, False))
        if supprimer and contrainte:
            erreurs[CONF_CONTRAINTE] = "contrainte_et_suppression"
            contrainte = None
        code_conserve = existante.data[CONF_CODE] if existante else None
        contrainte_conservee = (
            existante.data[CONF_CONTRAINTE] if existante and not supprimer else None
        )

        if code and not code_valide(code):
            erreurs[CONF_CODE] = "code_invalide"
        if contrainte and not code_valide(contrainte):
            erreurs[CONF_CONTRAINTE] = "code_invalide"
        elif contrainte and not code and code_conserve is None:
            erreurs[CONF_CONTRAINTE] = "contrainte_sans_code"
        # À l'ajout, la case est cochée d'office : un contact sans code la laisse
        # ainsi sans rien demander. À la modification, elle a été cochée exprès.
        if (
            existante is not None
            and saisie.get(CONF_ARRET_PERMIS)
            and not code
            and code_conserve is None
        ):
            erreurs[CONF_ARRET_PERMIS] = "arret_sans_code"
        # Un code maître ZHA (clavier, télécommande) est ignoré au clavier
        # (Ruling 23) : aucune personne ne peut l'avoir.
        maitres = {
            sous_entree.data.get(CONF_CODE_MAITRE_ZHA)
            for sous_entree in self._get_entry().subentries.values()
        } - {None, ""}
        for champ, valeur in ((CONF_CODE, code), (CONF_CONTRAINTE, contrainte)):
            if valeur and champ not in erreurs and valeur in maitres:
                erreurs[champ] = "code_deja_utilise"
        telephone = None
        if texte_telephone := _texte(saisie.get(CONF_TELEPHONE)):
            telephone = normaliser_telephone(texte_telephone)
            if telephone is None:
                erreurs[CONF_TELEPHONE] = "telephone_invalide"
        if erreurs:
            return erreurs, {}

        empreinte_code = empreinte_contrainte = None
        if code or contrainte:
            autres = [
                empreinte
                for sous_entree in self._get_entry().subentries.values()
                if sous_entree.subentry_type == SOUS_ENTREE_PERSONNE
                and (existante is None or sous_entree.subentry_id != existante.subentry_id)
                for empreinte in (
                    sous_entree.data.get(CONF_CODE),
                    sous_entree.data.get(CONF_CONTRAINTE),
                )
                if empreinte
            ]
            erreurs, empreinte_code, empreinte_contrainte = (
                await self.hass.async_add_executor_job(
                    _controler_et_hacher,
                    code,
                    contrainte,
                    code_conserve,
                    contrainte_conservee,
                    autres,
                )
            )
            if erreurs:
                return erreurs, {}

        code_final = empreinte_code or code_conserve
        return {}, {
            CONF_CODE: code_final,
            CONF_CONTRAINTE: empreinte_contrainte or contrainte_conservee,
            # Un contact sans code n'a aucun droit de commande.
            CONF_ARRET_PERMIS: bool(saisie.get(CONF_ARRET_PERMIS, True))
            and code_final is not None,
            CONF_ENTITE_PERSONNE: _texte(saisie.get(CONF_ENTITE_PERSONNE)),
            CONF_NOTIFY: _texte(saisie.get(CONF_NOTIFY)),
            CONF_TELEPHONE: telephone,
            CONF_RANG: int(saisie.get(CONF_RANG, 0)),
            # Toujours dans l'ordre notification, appel.
            CONF_CANAUX: [
                canal
                for canal in (CANAL_NOTIFICATION, CANAL_APPEL)
                if canal in saisie.get(CONF_CANAUX, (CANAL_NOTIFICATION, CANAL_APPEL))
            ],
        }


# --- Capteurs ----------------------------------------------------------------


def _classe_entite(hass: HomeAssistant, entite: str) -> str | None:
    """``device_class`` de l'entité, lue dans son état puis dans le registre."""
    if (etat := hass.states.get(entite)) and (
        classe := etat.attributes.get("device_class")
    ):
        return str(classe)
    if inscrite := er.async_get(hass).async_get(entite):
        return inscrite.device_class or inscrite.original_device_class
    return None


def _nom_affiche(hass: HomeAssistant, entite: str) -> str:
    if etat := hass.states.get(entite):
        return etat.name
    if (inscrite := er.async_get(hass).async_get(entite)) and (
        nom := inscrite.name or inscrite.original_name
    ):
        return nom
    return entite


def appareils_zigbee(hass: HomeAssistant, ieee: str) -> list[str]:
    """Identifiants des appareils Zigbee d'adresse ``ieee``."""
    registre = dr.async_get(hass)
    connexions = {(dr.CONNECTION_ZIGBEE, ieee)}
    if hasattr(registre, "async_get_devices"):
        return [appareil.id for appareil in registre.async_get_devices(connections=connexions)]
    # Home Assistant plus ancien : cette fonction-là disparaît en 2027.8.
    appareil = registre.async_get_device(connections=connexions)
    return [appareil.id] if appareil is not None else []


def pile_de_l_appareil(
    hass: HomeAssistant, *, entite: str | None = None, ieee: str | None = None
) -> str | None:
    """Entité ``sensor`` de pile de l'appareil de ``entite``, sinon de l'appareil ZHA ``ieee``."""
    registre = er.async_get(hass)
    appareils: list[str] = []
    if entite is not None and (inscrite := registre.async_get(entite)) and inscrite.device_id:
        appareils = [inscrite.device_id]
    elif ieee is not None:
        appareils = appareils_zigbee(hass, ieee)
    for id_appareil in appareils:
        for voisine in er.async_entries_for_device(registre, id_appareil):
            if voisine.domain == "sensor" and (
                voisine.device_class or voisine.original_device_class
            ) == SensorDeviceClass.BATTERY:
                return voisine.entity_id
    return None


def pile_proposee(hass: HomeAssistant, entite: str) -> str | None:
    """Entité ``sensor`` de pile du même appareil que ``entite``, s'il y en a une."""
    return pile_de_l_appareil(hass, entite=entite)


def _valeurs_par_defaut(type_capteur: TypeCapteur) -> dict[str, Any]:
    defauts = DEFAUTS_PAR_TYPE[type_capteur]
    return {
        CONF_MODES_CAPTEUR: _modes_ordonnes(defauts["modes"]),
        CONF_UTILISE_DELAI_SORTIE: defauts["delai_sortie"],
        CONF_UTILISE_DELAI_ENTREE: defauts["delai_entree"],
        CONF_DELAI_ENTREE_PROPRE: None,
        CONF_TOUJOURS_ACTIF: defauts["toujours_actif"],
        CONF_OUVERT_PERMIS: False,
        CONF_MARCHE_FERMETURE: defauts["marche_fermeture"],
        CONF_EXCLUSION_AUTO: [],
        CONF_SI_INJOIGNABLE: False,
        CONF_GROUPE: None,
        CONF_ENTITE_PILE: None,
    }


def _schema_options_capteur(valeurs: dict[str, Any]) -> vol.Schema:
    """Options d'un capteur ; cases et modes en défaut, champs vidables suggérés."""
    return vol.Schema(
        {
            vol.Required(
                CONF_MODES_CAPTEUR, default=valeurs[CONF_MODES_CAPTEUR]
            ): _choix_modes(),
            vol.Required(
                CONF_UTILISE_DELAI_SORTIE, default=valeurs[CONF_UTILISE_DELAI_SORTIE]
            ): _BOOLEEN,
            vol.Required(
                CONF_UTILISE_DELAI_ENTREE, default=valeurs[CONF_UTILISE_DELAI_ENTREE]
            ): _BOOLEEN,
            vol.Optional(
                CONF_DELAI_ENTREE_PROPRE,
                description={"suggested_value": valeurs[CONF_DELAI_ENTREE_PROPRE]},
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0,
                    max=3600,
                    step=1,
                    mode=selector.NumberSelectorMode.BOX,
                    unit_of_measurement="s",
                )
            ),
            vol.Required(
                CONF_TOUJOURS_ACTIF, default=valeurs[CONF_TOUJOURS_ACTIF]
            ): _BOOLEEN,
            vol.Required(
                CONF_OUVERT_PERMIS, default=valeurs[CONF_OUVERT_PERMIS]
            ): _BOOLEEN,
            vol.Required(
                CONF_MARCHE_FERMETURE, default=valeurs[CONF_MARCHE_FERMETURE]
            ): _BOOLEEN,
            vol.Required(
                CONF_EXCLUSION_AUTO, default=valeurs[CONF_EXCLUSION_AUTO]
            ): _choix_modes(),
            vol.Required(
                CONF_SI_INJOIGNABLE, default=valeurs[CONF_SI_INJOIGNABLE]
            ): _BOOLEEN,
            vol.Optional(
                CONF_GROUPE, description={"suggested_value": valeurs[CONF_GROUPE]}
            ): _TEXTE,
            vol.Optional(
                CONF_ENTITE_PILE,
                description={"suggested_value": valeurs[CONF_ENTITE_PILE]},
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(
                    domain="sensor", device_class=SensorDeviceClass.BATTERY
                )
            ),
        }
    )


def _options_capteur(saisie: dict[str, Any]) -> dict[str, Any]:
    propre = saisie.get(CONF_DELAI_ENTREE_PROPRE)
    return {
        CONF_MODES_CAPTEUR: _modes_ordonnes(saisie[CONF_MODES_CAPTEUR]),
        CONF_UTILISE_DELAI_SORTIE: bool(saisie[CONF_UTILISE_DELAI_SORTIE]),
        CONF_UTILISE_DELAI_ENTREE: bool(saisie[CONF_UTILISE_DELAI_ENTREE]),
        CONF_DELAI_ENTREE_PROPRE: int(propre) if propre is not None else None,
        CONF_TOUJOURS_ACTIF: bool(saisie[CONF_TOUJOURS_ACTIF]),
        CONF_OUVERT_PERMIS: bool(saisie[CONF_OUVERT_PERMIS]),
        CONF_MARCHE_FERMETURE: bool(saisie[CONF_MARCHE_FERMETURE]),
        CONF_EXCLUSION_AUTO: _modes_ordonnes(saisie[CONF_EXCLUSION_AUTO]),
        CONF_SI_INJOIGNABLE: bool(saisie[CONF_SI_INJOIGNABLE]),
        CONF_GROUPE: _texte(saisie.get(CONF_GROUPE)),
        CONF_ENTITE_PILE: _texte(saisie.get(CONF_ENTITE_PILE)),
    }


class CapteurFlow(ConfigSubentryFlow):
    """Capteur : entité et type, puis options pré-remplies selon le type."""

    _entite: str
    _type: TypeCapteur
    _valeurs: dict[str, Any]

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Choix de l'entité et du type."""
        if user_input is not None:
            entite = user_input[CONF_ENTITE]
            if any(
                sous_entree.subentry_type == SOUS_ENTREE_CAPTEUR
                and sous_entree.data.get(CONF_ENTITE) == entite
                for sous_entree in self._get_entry().subentries.values()
            ):
                return self.async_abort(reason="already_configured")
            self._entite = entite
            self._type = TypeCapteur(user_input[CONF_TYPE])
            self._valeurs = _valeurs_par_defaut(self._type)
            self._valeurs[CONF_ENTITE_PILE] = pile_proposee(self.hass, entite)
            return await self.async_step_options()
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema(
                {
                    vol.Required(CONF_ENTITE): selector.EntitySelector(
                        selector.EntitySelectorConfig(domain=["binary_sensor", "event"])
                    ),
                    vol.Required(CONF_TYPE): selector.SelectSelector(
                        selector.SelectSelectorConfig(
                            options=[type_capteur.value for type_capteur in TypeCapteur],
                            mode=selector.SelectSelectorMode.LIST,
                            translation_key="type_capteur",
                        )
                    ),
                }
            ),
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification des options ; l'entité et le type restent."""
        donnees = self._get_reconfigure_subentry().data
        self._entite = donnees[CONF_ENTITE]
        self._type = TypeCapteur(donnees[CONF_TYPE])
        self._valeurs = {**_valeurs_par_defaut(self._type), **donnees}
        return await self.async_step_options()

    async def async_step_options(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Options du capteur."""
        if user_input is None:
            return self.async_show_form(
                step_id="options", data_schema=_schema_options_capteur(self._valeurs)
            )
        if self.source == SOURCE_RECONFIGURE:
            sous_entree = self._get_reconfigure_subentry()
            return self.async_update_and_abort(
                self._get_entry(),
                sous_entree,
                data={**sous_entree.data, **_options_capteur(user_input)},
            )
        return self.async_create_entry(
            title=_nom_affiche(self.hass, self._entite),
            data={
                CONF_ENTITE: self._entite,
                CONF_TYPE: self._type.value,
                **_options_capteur(user_input),
                CONF_INCENDIE: _classe_entite(self.hass, self._entite)
                in CLASSES_INCENDIE,
            },
        )


# --- Télécommandes et claviers ---------------------------------------------------


def _selecteur_pile() -> selector.EntitySelector:
    return selector.EntitySelector(
        selector.EntitySelectorConfig(
            domain="sensor", device_class=SensorDeviceClass.BATTERY
        )
    )


async def _code_maitre_pris(
    hass: HomeAssistant, entree: ConfigEntry, maitre: str | None
) -> bool:
    """Vrai si ``maitre`` est le code (ou le code sous contrainte) d'une personne."""
    empreintes = [
        empreinte
        for sous_entree in entree.subentries.values()
        if sous_entree.subentry_type == SOUS_ENTREE_PERSONNE
        for empreinte in (
            sous_entree.data.get(CONF_CODE),
            sous_entree.data.get(CONF_CONTRAINTE),
        )
        if empreinte
    ]
    return bool(maitre and empreintes) and await hass.async_add_executor_job(
        _code_utilise, maitre, empreintes
    )


class TelecommandeFlow(ConfigSubentryFlow):
    """Télécommande : un bouton (événement ou commande ZHA) par action."""

    def _afficher(
        self,
        etape: str,
        suggestions: dict[str, Any] | None,
        erreurs: dict[str, str],
    ) -> SubentryFlowResult:
        """Formulaire ; « ancienne centrale » n'est proposée qu'en rodage."""
        rodage = bool(self._get_entry().options.get(CONF_RODAGE, False))
        champs: dict[Any, Any] = {
            vol.Required(CHAMP_NOM): _TEXTE,
            vol.Required(CONF_SOURCE, default=SOURCE_EVENT): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[SOURCE_EVENT, SOURCE_ZHA],
                    mode=selector.SelectSelectorMode.LIST,
                    translation_key="source_telecommande",
                )
            ),
            vol.Optional(CONF_ENTITE_EVENT): selector.EntitySelector(
                selector.EntitySelectorConfig(domain="event")
            ),
            vol.Optional(CONF_IEEE): _TEXTE,
            vol.Optional(CONF_ENTITE_PILE): _selecteur_pile(),
            vol.Required(CONF_ACTIONS): section(
                vol.Schema(
                    {vol.Optional(action): _TEXTE for action in ACTIONS_TELECOMMANDE}
                )
            ),
            vol.Required(CONF_ARRET_AUTORISE, default=False): _BOOLEEN,
            vol.Optional(CONF_CODE_MAITRE_ZHA): _SECRET,
        }
        if rodage:
            champs[vol.Required(CONF_ANCIENNE_CENTRALE, default=False)] = _BOOLEEN
        # Jamais de code renvoyé dans le formulaire réaffiché.
        suggestions = {
            cle: valeur
            for cle, valeur in (suggestions or {}).items()
            if cle != CONF_CODE_MAITRE_ZHA
        }
        return self.async_show_form(
            step_id=etape,
            data_schema=self.add_suggested_values_to_schema(
                vol.Schema(champs), suggestions
            ),
            errors=erreurs,
        )

    async def _valider(
        self,
        saisie: dict[str, Any],
        ancienne_centrale: bool = False,
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Erreurs et données de la sous-entrée (sans la pile, laissée à l'appelant).

        ``ancienne_centrale`` : valeur déjà enregistrée, reprise hors rodage où
        le champ n'est pas affiché (en rodage, la saisie fait foi).
        """
        rodage = bool(self._get_entry().options.get(CONF_RODAGE, False))
        erreurs: dict[str, str] = {}
        if not _texte(saisie.get(CHAMP_NOM)):
            erreurs[CHAMP_NOM] = "nom_requis"
        source = saisie[CONF_SOURCE]
        entite_event = ieee = None
        if source == SOURCE_EVENT:
            entite_event = _texte(saisie.get(CONF_ENTITE_EVENT))
            if entite_event is None:
                erreurs[CONF_ENTITE_EVENT] = "entite_event_requise"
        else:
            ieee = normaliser_ieee(saisie.get(CONF_IEEE))
            if ieee is None:
                erreurs[CONF_IEEE] = "ieee_invalide"
        maitre = _texte(saisie.get(CONF_CODE_MAITRE_ZHA)) if source == SOURCE_ZHA else None
        if await _code_maitre_pris(self.hass, self._get_entry(), maitre):
            erreurs[CONF_CODE_MAITRE_ZHA] = "code_deja_utilise"
        if erreurs:
            return erreurs, {}
        actions = saisie.get(CONF_ACTIONS) or {}
        return {}, {
            CONF_SOURCE: source,
            CONF_ENTITE_EVENT: entite_event,
            CONF_IEEE: ieee,
            CONF_ACTIONS: {
                action: _texte(actions.get(action)) or ""
                for action in ACTIONS_TELECOMMANDE
            },
            CONF_ARRET_AUTORISE: bool(saisie[CONF_ARRET_AUTORISE]),
            # Hors rodage, le champ est absent : on garde la valeur enregistrée
            # (faux à la création).
            CONF_ANCIENNE_CENTRALE: bool(saisie.get(CONF_ANCIENNE_CENTRALE, False))
            if rodage
            else ancienne_centrale,
            # Code maître de ZHA (pas celui d'une personne) : en clair.
            CONF_CODE_MAITRE_ZHA: maitre or "",
            CONF_ENTITE_PILE: _texte(saisie.get(CONF_ENTITE_PILE)),
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Création ; la pile de l'appareil est proposée si le champ est vide."""
        if user_input is None:
            return self._afficher("user", None, {})
        erreurs, donnees = await self._valider(user_input)
        if erreurs:
            return self._afficher("user", user_input, erreurs)
        if donnees[CONF_ENTITE_PILE] is None:
            donnees[CONF_ENTITE_PILE] = pile_de_l_appareil(
                self.hass,
                entite=donnees[CONF_ENTITE_EVENT],
                ieee=donnees[CONF_IEEE],
            )
        return self.async_create_entry(
            title=user_input[CHAMP_NOM].strip(), data=donnees
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification ; un champ pile vidé reste vide (pas de reproposition).

        Seule une sous-entrée d'avant la 0.1.1 (sans clé de pile) se voit
        suggérer la pile de son appareil.
        """
        sous_entree = self._get_reconfigure_subentry()
        if user_input is None:
            suggestions = {**sous_entree.data, CHAMP_NOM: sous_entree.title}
            if CONF_ENTITE_PILE not in sous_entree.data:
                suggestions[CONF_ENTITE_PILE] = pile_de_l_appareil(
                    self.hass,
                    entite=sous_entree.data.get(CONF_ENTITE_EVENT),
                    ieee=sous_entree.data.get(CONF_IEEE),
                )
            return self._afficher("reconfigure", suggestions, {})
        erreurs, donnees = await self._valider(
            user_input, bool(sous_entree.data.get(CONF_ANCIENNE_CENTRALE, False))
        )
        if erreurs:
            return self._afficher("reconfigure", user_input, erreurs)
        if donnees[CONF_SOURCE] == SOURCE_ZHA and not donnees[CONF_CODE_MAITRE_ZHA]:
            donnees[CONF_CODE_MAITRE_ZHA] = sous_entree.data.get(CONF_CODE_MAITRE_ZHA, "")
        return self.async_update_and_abort(
            self._get_entry(),
            sous_entree,
            title=user_input[CHAMP_NOM].strip(),
            data=donnees,
        )


class ClavierFlow(ConfigSubentryFlow):
    """Clavier Zigbee suivi par ZHA."""

    def _afficher(
        self,
        etape: str,
        suggestions: dict[str, Any] | None,
        erreurs: dict[str, str],
    ) -> SubentryFlowResult:
        """Formulaire ; le code maître n'est jamais suggéré (ni renvoyé)."""
        schema = vol.Schema(
            {
                vol.Required(CHAMP_NOM): _TEXTE,
                vol.Required(CONF_IEEE): _TEXTE,
                vol.Optional(CONF_ENTITE_ZHA): selector.EntitySelector(
                    selector.EntitySelectorConfig(domain="alarm_control_panel")
                ),
                vol.Optional(CONF_ENTITE_PILE): _selecteur_pile(),
                vol.Optional(CONF_CODE_MAITRE_ZHA): _SECRET,
            }
        )
        # Jamais de code renvoyé dans le formulaire réaffiché.
        propres = {
            cle: valeur
            for cle, valeur in (suggestions or {}).items()
            if cle != CONF_CODE_MAITRE_ZHA
        }
        return self.async_show_form(
            step_id=etape,
            data_schema=self.add_suggested_values_to_schema(schema, propres),
            errors=erreurs,
        )

    async def _valider(
        self, saisie: dict[str, Any]
    ) -> tuple[dict[str, str], dict[str, Any]]:
        """Erreurs et données (sans le code maître ni la pile, laissés à l'appelant)."""
        erreurs: dict[str, str] = {}
        if not _texte(saisie.get(CHAMP_NOM)):
            erreurs[CHAMP_NOM] = "nom_requis"
        ieee = normaliser_ieee(saisie.get(CONF_IEEE))
        if ieee is None:
            erreurs[CONF_IEEE] = "ieee_invalide"
        maitre = _texte(saisie.get(CONF_CODE_MAITRE_ZHA))
        if maitre:
            # Le code maître est ignoré au clavier (Ruling 23) : il ne peut
            # pas être le code (ou le code sous contrainte) d'une personne.
            if await _code_maitre_pris(self.hass, self._get_entry(), maitre):
                erreurs[CONF_CODE_MAITRE_ZHA] = "code_deja_utilise"
        if erreurs:
            return erreurs, {}
        return {}, {
            CONF_IEEE: ieee,
            CONF_ENTITE_ZHA: _texte(saisie.get(CONF_ENTITE_ZHA)),
            # Code maître de ZHA (pas celui d'une personne) : en clair.
            CONF_CODE_MAITRE_ZHA: maitre or "",
            CONF_ENTITE_PILE: _texte(saisie.get(CONF_ENTITE_PILE)),
        }

    async def async_step_user(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Création ; la pile de l'appareil est proposée si le champ est vide."""
        if user_input is None:
            return self._afficher("user", None, {})
        erreurs, donnees = await self._valider(user_input)
        if erreurs:
            return self._afficher("user", user_input, erreurs)
        if donnees[CONF_ENTITE_PILE] is None:
            donnees[CONF_ENTITE_PILE] = pile_de_l_appareil(
                self.hass, ieee=donnees[CONF_IEEE]
            ) or (
                pile_de_l_appareil(self.hass, entite=donnees[CONF_ENTITE_ZHA])
                if donnees[CONF_ENTITE_ZHA]
                else None
            )
        return self.async_create_entry(
            title=user_input[CHAMP_NOM].strip(), data=donnees
        )

    async def async_step_reconfigure(
        self, user_input: dict[str, Any] | None = None
    ) -> SubentryFlowResult:
        """Modification ; code maître vide = gardé, pile vidée = reste vide."""
        sous_entree = self._get_reconfigure_subentry()
        if user_input is None:
            suggestions = {**sous_entree.data, CHAMP_NOM: sous_entree.title}
            if CONF_ENTITE_PILE not in sous_entree.data:
                # Sous-entrée d'avant la 0.1.1 : on propose la pile de l'appareil.
                zha = sous_entree.data.get(CONF_ENTITE_ZHA)
                suggestions[CONF_ENTITE_PILE] = pile_de_l_appareil(
                    self.hass, ieee=sous_entree.data.get(CONF_IEEE)
                ) or (pile_de_l_appareil(self.hass, entite=zha) if zha else None)
            return self._afficher("reconfigure", suggestions, {})
        erreurs, donnees = await self._valider(user_input)
        if erreurs:
            return self._afficher("reconfigure", user_input, erreurs)
        if not donnees[CONF_CODE_MAITRE_ZHA]:
            donnees[CONF_CODE_MAITRE_ZHA] = sous_entree.data.get(CONF_CODE_MAITRE_ZHA, "")
        return self.async_update_and_abort(
            self._get_entry(),
            sous_entree,
            title=user_input[CHAMP_NOM].strip(),
            data=donnees,
        )
