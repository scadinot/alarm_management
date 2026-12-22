"""Tests des entités : panneau, « Prête », dernier événement, bouton."""
from __future__ import annotations

import json

from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er

from custom_components.alarm_management.const import DOMAIN
from custom_components.alarm_management.machine import Mode
from test_centrale import (
    CODE_A,
    CODE_FAUX,
    CONTRAINTE_A,
    EMPREINTE_A,
    EMPREINTE_CONTRAINTE_A,
    PORTE,
    avancer,
    capteur,
    installer,
    personne,
    services_sirene,
    stabiliser,
)


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


def entite(hass, entree, domaine: str, cle: str) -> str:
    """Identifiant d'entité retrouvé par son unique_id (aucun identifiant en dur)."""
    ident = er.async_get(hass).async_get_entity_id(domaine, DOMAIN, f"{entree.entry_id}_{cle}")
    assert ident is not None, (domaine, cle)
    return ident


async def appeler(hass, domaine, service, **donnees):
    await hass.services.async_call(domaine, service, donnees, blocking=True)
    await hass.async_block_till_done()


async def test_dernier_declenchement_sans_les_autres_alertes(hass, freezer):
    """Ni un délai d'entrée, ni une marche refusée, ni un acquittement n'en sont un."""
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A), capteur("porte", PORTE)
    )
    services_sirene(hass)
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    centrale = entree.runtime_data

    def dernier() -> str | None:
        return hass.states.get(panneau).attributes["dernier_declenchement"]

    # Porte ouverte puis arrêt à temps : le délai d'entrée n'a rien déclenché.
    await appeler(hass, "alarm_control_panel", "alarm_arm_night", entity_id=panneau)
    hass.states.async_set(PORTE, "on")
    await hass.async_block_till_done()
    assert hass.states.get(panneau).state == "pending"
    assert dernier() is None
    await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=CODE_A)

    async def refuser() -> None:
        freezer.tick(3700)  # au-delà de l'anti-répétition des refus
        assert not await centrale.async_armer(
            Mode.NUIT, code=None, source="Porte-clés", distante=True
        )
        await hass.async_block_till_done()
        assert "refusée (Porte-clés)" in centrale.journal.lire(types={"alerte"}, limite=1)[0].message

    await refuser()
    assert dernier() is None

    await centrale.async_panique(par="Porte-clés")
    await hass.async_block_till_done()
    panique = dernier()
    assert panique is not None
    freezer.tick(5)
    await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=CODE_A)
    assert dernier() == panique
    await refuser()
    assert dernier() == panique


async def test_panneau_etats_suivent_la_machine(hass, freezer):
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A), capteur("porte", PORTE)
    )
    services_sirene(hass)
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    etat = hass.states.get(panneau)
    assert etat.state == "disarmed"
    assert etat.attributes["code_format"] == "number"
    assert etat.attributes["code_arm_required"] is False
    assert etat.attributes["friendly_name"] == "Alarme"

    await appeler(hass, "alarm_control_panel", "alarm_arm_night", entity_id=panneau)
    assert hass.states.get(panneau).state == "armed_night"  # Nuit : sans délai de sortie

    hass.states.async_set(PORTE, "on")
    await hass.async_block_till_done()
    etat = hass.states.get(panneau)
    assert etat.state == "pending"
    assert etat.attributes["delai"] == 30
    assert etat.attributes["capteurs_ouverts"] == ["Porte"]

    await avancer(hass, freezer, 31)
    etat = hass.states.get(panneau)
    assert etat.state == "triggered"
    assert etat.attributes["dernier_declenchement"] is not None

    await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=CODE_A)
    etat = hass.states.get(panneau)
    assert etat.state == "disarmed" and etat.attributes["par"] == "Marie"

    await appeler(hass, "alarm_control_panel", "alarm_arm_vacation", entity_id=panneau)
    assert hass.states.get(panneau).state == "arming"
    assert hass.states.get(panneau).attributes["delai"] == 60
    await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=CODE_A)
    await appeler(hass, "alarm_control_panel", "alarm_trigger", entity_id=panneau)
    assert hass.states.get(panneau).state == "triggered"


async def test_panneau_arret_code_faux_leve_erreur(hass, freezer, caplog):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    await appeler(hass, "alarm_control_panel", "alarm_arm_away", entity_id=panneau)
    await avancer(hass, freezer, 61)
    assert hass.states.get(panneau).state == "armed_away"

    with pytest.raises(ServiceValidationError) as erreur:
        await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=CODE_FAUX)
    assert erreur.value.translation_domain == DOMAIN
    assert erreur.value.translation_key == "refus_code_faux"
    assert CODE_FAUX not in str(erreur.value) and CODE_FAUX not in repr(erreur.value.translation_placeholders)
    assert CODE_FAUX not in caplog.text
    assert hass.states.get(panneau).state == "armed_away"

    with pytest.raises(ServiceValidationError) as erreur:
        await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau)
    assert erreur.value.translation_key == "refus_code_requis"


async def test_panneau_arm_capteur_ouvert_nomme_le_capteur(hass, freezer):
    hass.states.async_set(PORTE, "on")
    entree = await installer(hass, capteur("porte", PORTE, delai_sortie=False, marche_fermeture=False))
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    with pytest.raises(ServiceValidationError) as erreur:
        await appeler(hass, "alarm_control_panel", "alarm_arm_night", entity_id=panneau)
    assert erreur.value.translation_key == "refus_capteurs_ouverts"
    assert erreur.value.translation_placeholders == {"capteurs": "Porte"}


async def test_prete_suit_les_capteurs(hass, freezer):
    hass.states.async_set(PORTE, "off")
    entree = await installer(hass, capteur("porte", PORTE, delai_sortie=False, marche_fermeture=False))
    await stabiliser(hass, freezer)
    prete = entite(hass, entree, "binary_sensor", "prete_armed_night")
    assert hass.states.get(prete).state == "on"
    assert hass.states.get(prete).attributes["friendly_name"].startswith("Alarme ")

    hass.states.async_set(PORTE, "on")
    await hass.async_block_till_done()
    assert hass.states.get(prete).state == "off"
    assert hass.states.get(prete).attributes["capteurs_bloquants"] == ["Porte"]

    hass.states.async_set(PORTE, "off")
    await hass.async_block_till_done()
    assert hass.states.get(prete).state == "on"


async def test_prete_nuit_porte_ouverte_refusee_sans_delai(hass, freezer):
    """Ruling 32 : Nuit (sortie 0 s) refusée avec la porte ouverte ; Absent acceptée."""
    hass.states.async_set(PORTE, "on")
    entree = await installer(hass, capteur("porte", PORTE))  # défauts : marche à la fermeture
    await stabiliser(hass, freezer)
    assert hass.states.get(entite(hass, entree, "binary_sensor", "prete_armed_night")).state == "off"
    assert hass.states.get(entite(hass, entree, "binary_sensor", "prete_armed_away")).state == "on"
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    with pytest.raises(ServiceValidationError) as erreur:
        await appeler(hass, "alarm_control_panel", "alarm_arm_night", entity_id=panneau)
    assert erreur.value.translation_key == "refus_capteurs_ouverts"
    assert hass.states.get(panneau).state == "disarmed"
    await appeler(hass, "alarm_control_panel", "alarm_arm_away", entity_id=panneau)
    assert hass.states.get(panneau).state == "arming"


async def test_prete_absente_si_mode_inactif(hass, freezer):
    from custom_components.alarm_management.const import OPTIONS_PAR_DEFAUT
    import copy

    modes = copy.deepcopy(OPTIONS_PAR_DEFAUT["modes"])
    modes["armed_vacation"]["actif"] = False
    entree = await installer(hass, modes=modes)
    registre = er.async_get(hass)
    assert registre.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entree.entry_id}_prete_armed_away"
    )
    assert registre.async_get_entity_id(
        "binary_sensor", DOMAIN, f"{entree.entry_id}_prete_armed_night"
    )
    assert (
        registre.async_get_entity_id(
            "binary_sensor", DOMAIN, f"{entree.entry_id}_prete_armed_vacation"
        )
        is None
    )


async def test_dernier_evenement_masque_contrainte(hass, freezer):
    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A)
    )
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    dernier = entite(hass, entree, "sensor", "dernier_evenement")
    assert hass.states.get(dernier).state == "unknown"

    async def scenario(code: str):
        await appeler(hass, "alarm_control_panel", "alarm_arm_night", entity_id=panneau)
        await appeler(hass, "alarm_control_panel", "alarm_disarm", entity_id=panneau, code=code)
        etat_dernier = hass.states.get(dernier)
        etat_panneau = hass.states.get(panneau)
        sans_date = {k: v for k, v in dict(etat_dernier.attributes).items() if k != "horodatage"}
        return etat_dernier.state, sans_date, etat_panneau.state, dict(etat_panneau.attributes)

    normal = await scenario(CODE_A)
    assert normal[0] == "Arrêt par Marie"
    sous_contrainte = await scenario(CONTRAINTE_A)
    # Indiscernable d'un arrêt normal : état, texte, auteur, attributs.
    assert normal == sous_contrainte
    for ident in (dernier, panneau):
        etat = hass.states.get(ident)
        sortie = json.dumps({"s": etat.state, "a": dict(etat.attributes)}, default=str).lower()
        assert "contrainte" not in sortie and "duress" not in sortie
        assert CONTRAINTE_A not in sortie


async def test_bouton_essai_sirene(hass, freezer):
    entree = await installer(hass, rodage=False, sirenes=["siren.exterieure"])
    appels = services_sirene(hass)
    await stabiliser(hass, freezer)
    bouton = entite(hass, entree, "button", "essai_sirene")
    await appeler(hass, "button", "press", entity_id=bouton)
    assert [nom for nom, _ in appels] == ["siren.turn_on"]
    await avancer(hass, freezer, 3)
    assert [nom for nom, _ in appels] == ["siren.turn_on", "siren.turn_off"]


async def test_bouton_essai_refuse_pendant_une_vraie_sirene(hass, freezer):
    entree = await installer(hass, rodage=False, sirenes=["siren.exterieure"])
    services_sirene(hass)
    await stabiliser(hass, freezer)
    panneau = entite(hass, entree, "alarm_control_panel", "alarme")
    bouton = entite(hass, entree, "button", "essai_sirene")
    await appeler(hass, "alarm_control_panel", "alarm_trigger", entity_id=panneau)
    with pytest.raises(ServiceValidationError) as erreur:
        await appeler(hass, "button", "press", entity_id=bouton)
    assert erreur.value.translation_key == "essai_refuse"


async def test_entites_desabonnees_au_dechargement(hass, freezer):
    entree = await installer(hass)
    centrale = entree.runtime_data
    assert len(centrale._ecouteurs) == 9  # panneau, 3 « Prête », chaîne, dernier événement, alerte en cours, 2 boutons
    await hass.config_entries.async_unload(entree.entry_id)
    assert len(centrale._ecouteurs) == 0


async def test_capteur_alerte_en_cours(hass, freezer):
    from custom_components.alarm_management.alertes import Categorie

    entree = await installer(
        hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A)
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    capteur_alerte = entite(hass, entree, "sensor", "alerte_en_cours")
    assert hass.states.get(capteur_alerte).state == "Aucune"

    centrale.alerteur.ouvrir(Categorie.INTRUSION, "Intrusion : Porte à 10:00")
    await hass.async_block_till_done()
    etat = hass.states.get(capteur_alerte)
    assert etat.state == "Intrusion"
    assert {"ouverte_a", "tour", "rang", "prevenus"} <= set(etat.attributes)

    assert await centrale.async_acquitter(CODE_A, "panneau")
    await hass.async_block_till_done()
    assert hass.states.get(capteur_alerte).state == "Aucune"

    # Une contrainte n'est jamais visible : l'état reste « Aucune ».
    assert not await centrale.async_acquitter(CONTRAINTE_A, "panneau")
    await hass.async_block_till_done()
    etat = hass.states.get(capteur_alerte)
    assert etat.state == "Aucune"
    sortie = json.dumps({"s": etat.state, "a": dict(etat.attributes)}, default=str).lower()
    assert "contrainte" not in sortie


async def test_bouton_essai_chaine(hass, freezer):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    bouton = entite(hass, entree, "button", "essai_chaine")
    with patch.object(entree.runtime_data.alerteur, "essai", return_value=True) as essai:
        await appeler(hass, "button", "press", entity_id=bouton)
    essai.assert_called_once_with(None)
    with patch.object(entree.runtime_data.alerteur, "essai", return_value=False):
        with pytest.raises(ServiceValidationError) as erreur:
            await appeler(hass, "button", "press", entity_id=bouton)
    assert erreur.value.translation_key == "essai_refuse"
