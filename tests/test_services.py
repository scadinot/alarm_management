"""Tests des actions alarm_management.* (arm, disarm, skip_delay, test_siren)."""
from __future__ import annotations

import json

import pytest
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.auth.permissions.const import POLICY_CONTROL
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError, Unauthorized, UnknownUser
from homeassistant.helpers import entity_registry as er

from custom_components.alarm_management.const import DOMAIN
from custom_components.alarm_management.machine import Etat
from custom_components.alarm_management.codes import hacher
from test_alerteur import contact, declencher, preparer
from test_centrale import (
    CODE_A,
    CODE_B,
    CODE_FAUX,
    CONTRAINTE_A,
    EMPREINTE_A,
    EMPREINTE_B,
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


def etat_panneau(hass, entree) -> str:
    ident = er.async_get(hass).async_get_entity_id(
        "alarm_control_panel", DOMAIN, f"{entree.entry_id}_alarme"
    )
    return hass.states.get(ident).state


async def action(hass, service: str, **donnees) -> None:
    await hass.services.async_call(DOMAIN, service, donnees, blocking=True)
    await hass.async_block_till_done()


async def utilisateur(hass, groupe: str):
    from pytest_homeassistant_custom_component.common import MockUser

    return MockUser(groups=[await hass.auth.async_get_group(groupe)]).add_to_hass(hass)


async def appel_par(hass, user_id: str | None, service: str, **donnees) -> None:
    await hass.services.async_call(
        DOMAIN, service, donnees, blocking=True, context=Context(user_id=user_id)
    )
    await hass.async_block_till_done()


async def test_actions_refusees_en_lecture_seule(hass, freezer, hass_read_only_user):
    """Réserve 3 : un utilisateur sans droit de contrôle sur le panneau ne peut
    lancer aucune action, même ``arm`` avec ``force``."""
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    lecteur = hass_read_only_user.id
    for donnees in ({"mode": "night"}, {"mode": "night", "force": True}):
        with pytest.raises(Unauthorized) as erreur:
            await appel_par(hass, lecteur, "arm", **donnees)
        assert erreur.value.permission == POLICY_CONTROL
    assert etat_panneau(hass, entree) == "disarmed"
    for service, donnees in (
        ("disarm", {"code": CODE_A}),
        ("skip_delay", {}),
        ("test_siren", {}),
    ):
        with pytest.raises(Unauthorized):
            await appel_par(hass, lecteur, service, **donnees)
    assert entree.runtime_data.journal.lire(types={"code", "sirene"}) == []


async def test_actions_acceptees_pour_un_utilisateur(hass, freezer):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    normal = await utilisateur(hass, GROUP_ID_USER)
    assert not normal.is_admin
    await appel_par(hass, normal.id, "arm", mode="away")
    assert etat_panneau(hass, entree) == "arming"
    await appel_par(hass, normal.id, "skip_delay")
    assert etat_panneau(hass, entree) == "armed_away"
    await appel_par(hass, normal.id, "disarm", code=CODE_A)
    assert etat_panneau(hass, entree) == "disarmed"
    await appel_par(hass, normal.id, "test_siren")


async def test_actions_sans_utilisateur_acceptees(hass, freezer):
    """Automatisations, scripts, système : pas d'utilisateur, pas de contrôle."""
    entree = await installer(hass)
    await stabiliser(hass, freezer)
    await appel_par(hass, None, "arm", mode="night")
    assert etat_panneau(hass, entree) == "armed_night"


async def test_action_utilisateur_inconnu(hass, freezer):
    await installer(hass)
    await stabiliser(hass, freezer)
    with pytest.raises(UnknownUser):
        await appel_par(hass, "utilisateur-inexistant", "arm", mode="night")


async def test_actions_declarees_une_seule_fois(hass):
    await installer(hass)
    for service in ("arm", "disarm", "skip_delay", "test_siren"):
        assert hass.services.has_service(DOMAIN, service)


async def test_action_arm_force(hass, freezer):
    hass.states.async_set(PORTE, "on")
    entree = await installer(hass, capteur("porte", PORTE, delai_sortie=False, marche_fermeture=False))
    await stabiliser(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "arm", mode="night")
    assert erreur.value.translation_key == "refus_capteurs_ouverts"
    assert etat_panneau(hass, entree) == "disarmed"

    await action(hass, "arm", mode="night", force=True)
    assert etat_panneau(hass, entree) == "armed_night"
    assert entree.runtime_data.machine.exclus == {"porte"}


async def test_action_arm_avec_code_et_code_faux(hass, freezer, caplog):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "arm", mode="away", code=CODE_FAUX)
    assert erreur.value.translation_key == "refus_code_faux"
    assert CODE_FAUX not in str(erreur.value) and CODE_FAUX not in caplog.text
    await action(hass, "arm", mode="away", code=CODE_A, skip_delay=True)
    assert etat_panneau(hass, entree) == "armed_away"
    assert entree.runtime_data.etat_public()["par"] == "Marie"


async def test_action_arm_mode_inactif_et_sans_delai(hass, freezer):
    import copy

    from custom_components.alarm_management.const import OPTIONS_PAR_DEFAUT

    modes = copy.deepcopy(OPTIONS_PAR_DEFAUT["modes"])
    modes["armed_vacation"]["actif"] = False
    entree = await installer(hass, modes=modes)
    await stabiliser(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "arm", mode="vacation")
    assert erreur.value.translation_key == "refus_mode_inactif"
    await action(hass, "arm", mode="away")
    assert etat_panneau(hass, entree) == "arming"
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "arm", mode="night")
    assert erreur.value.translation_key == "refus_etat_incompatible"


@pytest.mark.parametrize(
    "fichier", ["strings.json", "translations/fr.json", "translations/en.json"]
)
def test_chaque_refus_a_son_message(fichier):
    """Chaque raison de refus levée par les actions a son texte traduit."""
    from pathlib import Path

    from custom_components.alarm_management.services import _RAISONS

    racine = Path(__file__).parent.parent / "custom_components" / "alarm_management"
    textes = json.loads((racine / fichier).read_text(encoding="utf-8"))["exceptions"]
    for raison in _RAISONS | {"inconnu"}:
        assert textes[f"refus_{raison}"]["message"]


async def test_action_skip_delay(hass, freezer):
    entree = await installer(hass)
    await stabiliser(hass, freezer)
    await action(hass, "arm", mode="away")
    assert etat_panneau(hass, entree) == "arming"
    await action(hass, "skip_delay")
    assert etat_panneau(hass, entree) == "armed_away"


async def test_action_skip_delay_refusee_porte_ouverte(hass, freezer):
    """Ruling 32 : fin du délai refusée tant que la porte est ouverte (le délai
    continue, aucune attente ni sirène)."""
    hass.states.async_set(PORTE, "on")
    entree = await installer(hass, capteur("porte", PORTE))
    await stabiliser(hass, freezer)
    await action(hass, "arm", mode="away")
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "skip_delay")
    # Message dédié : la mise en marche continue (pas « mise en marche impossible »).
    assert erreur.value.translation_key == "refus_passer_delai"
    assert erreur.value.translation_placeholders == {"capteurs": "Porte"}
    assert etat_panneau(hass, entree) == "arming"
    assert any(
        "délai de sortie" in e.message and "Porte" in e.message
        for e in entree.runtime_data.journal.lire()
    )
    hass.states.async_set(PORTE, "off")
    await avancer(hass, freezer, 6)  # la fermeture termine la marche
    assert etat_panneau(hass, entree) == "armed_away"


async def test_action_disarm_code(hass, freezer, caplog):
    entree = await installer(
        hass,
        personne("marie", "Marie", EMPREINTE_A),
        personne("paul", "Paul", EMPREINTE_B, arret_permis=False),
    )
    await stabiliser(hass, freezer)
    await action(hass, "arm", mode="night")
    assert etat_panneau(hass, entree) == "armed_night"

    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "disarm", code=CODE_FAUX)
    assert erreur.value.translation_key == "refus_code_faux"
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "disarm", code=CODE_B)  # Paul : la marche seulement
    assert erreur.value.translation_key == "refus_not_allowed"
    assert etat_panneau(hass, entree) == "armed_night"

    await action(hass, "disarm", code=CODE_A)
    assert etat_panneau(hass, entree) == "disarmed"
    assert entree.runtime_data.etat_public()["par"] == "Marie"
    for code in (CODE_A, CODE_B, CODE_FAUX):
        assert code not in caplog.text


async def test_action_disarm_source_bloquee(hass, freezer):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    await action(hass, "arm", mode="night")
    for _ in range(5):
        with pytest.raises(ServiceValidationError):
            await action(hass, "disarm", code=CODE_FAUX)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "disarm", code=CODE_A)  # bon code, mais source bloquée
    assert erreur.value.translation_key == "refus_bloque"
    assert etat_panneau(hass, entree) == "armed_night"


async def test_action_test_siren(hass, freezer):
    await installer(hass, rodage=False, sirenes=["siren.exterieure"])
    appels = services_sirene(hass)
    await stabiliser(hass, freezer)
    await action(hass, "test_siren")
    await avancer(hass, freezer, 3)
    assert [nom for nom, _ in appels] == ["siren.turn_on", "siren.turn_off"]


async def test_action_sans_entree_chargee(hass):
    entree = await installer(hass)
    await hass.config_entries.async_unload(entree.entry_id)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "skip_delay")
    assert erreur.value.translation_key == "pas_de_centrale"


async def test_aucun_code_dans_les_erreurs(hass, freezer):
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    await action(hass, "arm", mode="night")
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "disarm", code=CODE_FAUX)
    e = erreur.value
    assert CODE_FAUX not in json.dumps([str(e), e.translation_placeholders, e.args], default=str)


# --- Alertes : acquittement et essai de la chaîne ----------------------------------


async def test_acknowledge_code_valide(hass, freezer):
    entree, _ = await preparer(hass, freezer)
    await declencher(hass, entree.runtime_data)
    await action(hass, "acknowledge", code=CODE_A)
    assert entree.runtime_data.etat_public()["alertes"] == []
    assert entree.runtime_data.machine.etat is Etat.DECLENCHEE


async def test_acknowledge_code_faux(hass, freezer, caplog):
    entree, _ = await preparer(hass, freezer)
    await declencher(hass, entree.runtime_data)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "acknowledge", code=CODE_FAUX)
    assert erreur.value.translation_key == "refus_code_faux"
    assert CODE_FAUX not in caplog.text


async def test_acknowledge_rien_a_acquitter(hass, freezer):
    await preparer(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "acknowledge", code=CODE_A)
    assert erreur.value.translation_key == "rien_a_acquitter"


async def test_acknowledge_contrainte_invisible(hass, freezer):
    """Le code sous contrainte se comporte comme le code normal pour l'appelant."""
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    await action(hass, "acknowledge", code=CONTRAINTE_A)  # aucune exception
    assert centrale.etat_public()["alertes"] == []
    assert "Alerte silencieuse" in services["mobile_app_b"][-1].data["message"]


async def test_acknowledge_contrainte_sans_alerte_comme_code_normal(hass, freezer):
    entree, services = await preparer(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "acknowledge", code=CONTRAINTE_A)
    assert erreur.value.translation_key == "rien_a_acquitter"
    await hass.async_block_till_done()
    assert "Alerte silencieuse" in services["mobile_app_b"][-1].data["message"]


CODE_C = "26481937"
CONTRAINTE_C = "64193728"


async def preparer_contrainte_de_a(hass, freezer):
    """A a ouvert une contrainte (aucune autre alerte) ; C a ses deux codes."""
    entree, services = await preparer(
        hass,
        freezer,
        contact(
            "c",
            "C",
            rang=2,
            notify=None,
            code=hacher(CODE_C),
            contrainte=hacher(CONTRAINTE_C),
        ),
    )
    centrale = entree.runtime_data
    assert await centrale.async_acquitter(CONTRAINTE_A, "test") is False
    assert len(centrale._alerteur.ouvertes(publiques=False)) == 1
    return centrale


@pytest.mark.parametrize("code", [CODE_C, CONTRAINTE_C])
async def test_acknowledge_contrainte_d_un_autre_codes_indiscernables(hass, freezer, code):
    """Seule une contrainte de A est ouverte : le code normal de C l'acquitte,
    son code sous contrainte répond pareil (aucune exception) sans l'acquitter."""
    centrale = await preparer_contrainte_de_a(hass, freezer)
    await action(hass, "acknowledge", code=code)  # aucune exception dans les deux cas
    ouvertes = centrale._alerteur.ouvertes(publiques=False)
    if code == CODE_C:
        assert ouvertes == []
    else:
        # La contrainte reste ouverte, en silence, C parmi ses auteurs.
        assert [o["categorie"] for o in ouvertes] == ["contrainte"]
        assert centrale.etat_public()["alertes"] == []


@pytest.mark.parametrize("code", [CODE_C, CONTRAINTE_C])
async def test_panneau_contrainte_d_un_autre_codes_indiscernables(hass, freezer, code):
    """Depuis le panneau (ruling 11), ni l'un ni l'autre code n'acquitte la
    contrainte de A : même réponse."""
    centrale = await preparer_contrainte_de_a(hass, freezer)
    assert await centrale.async_acquitter(code, "panneau", publiques=True) is False


async def test_test_alert_chain_premier_rang(hass, freezer):
    entree, services = await preparer(hass, freezer)
    await action(hass, "test_alert_chain")
    assert "Essai" in services["mobile_app_a"][0].data["message"]
    assert services["mobile_app_b"] == []
    with pytest.raises(ServiceValidationError) as erreur:  # essai déjà en cours
        await action(hass, "test_alert_chain")
    assert erreur.value.translation_key == "essai_impossible"


async def test_test_alert_chain_personne_nommee(hass, freezer):
    entree, services = await preparer(hass, freezer)
    await action(hass, "test_alert_chain", personne=" B ")
    assert "Essai" in services["mobile_app_b"][0].data["message"]
    assert services["mobile_app_a"] == []


async def test_test_alert_chain_personne_inconnue(hass, freezer):
    entree, services = await preparer(hass, freezer)
    with pytest.raises(ServiceValidationError) as erreur:
        await action(hass, "test_alert_chain", personne="b")  # casse respectée
    assert erreur.value.translation_key == "personne_inconnue"
    assert services["mobile_app_a"] == [] and services["mobile_app_b"] == []
