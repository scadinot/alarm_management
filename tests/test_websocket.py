"""Commandes WebSocket du panneau « Alarme »."""
from __future__ import annotations

import copy
import json
import logging
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.alarm_management.const import DOMAIN, OPTIONS_PAR_DEFAUT
from custom_components.alarm_management.machine import Mode
from test_centrale import (
    BAIE,
    CODE_A,
    CODE_B,
    CODE_FAUX,
    CONTRAINTE_A,
    EMPREINTE_A,
    EMPREINTE_B,
    EMPREINTE_CONTRAINTE_A,
    PORTE,
    SIRENE,
    capteur,
    installer,
    personne,
    services_sirene,
    stabiliser,
)

CHAMPS_JOURNAL = {"horodatage", "type", "message", "par", "capteur"}


def journalise(caplog) -> str:
    """Traces de niveau INFO et plus (la trace DEBUG des messages reçus est celle
    de HA, comme pour le panneau d'alarme natif)."""
    return "\n".join(r.getMessage() for r in caplog.records if r.levelno >= logging.INFO)


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


class Client:
    """Client WebSocket : identifiants suivis pour séparer réponses et événements."""

    def __init__(self, ws) -> None:
        self.ws = ws
        self.n = 0
        self.evenements: list[dict] = []

    async def envoyer(self, commande: str, **donnees) -> dict:
        """Envoie une commande ; les événements reçus avant la réponse sont gardés."""
        self.n += 1
        ident = self.n
        await self.ws.send_json({"id": ident, "type": f"{DOMAIN}/{commande}", **donnees})
        while True:
            message = await self.ws.receive_json()
            if message["type"] == "result" and message["id"] == ident:
                return message
            assert message["type"] == "event"
            self.evenements.append(message["event"])

    async def vider(self, hass) -> list[dict]:
        """Événements en attente (la commande `etat` sert de barrière)."""
        await hass.async_block_till_done()
        await self.envoyer("etat")
        evenements, self.evenements = self.evenements, []
        return evenements


async def ouvrir(hass, hass_ws_client, jeton: str | None = None) -> Client:
    if jeton is None:
        return Client(await hass_ws_client(hass))
    return Client(await hass_ws_client(hass, jeton))


def attendu(entree) -> dict:
    """État envoyé au panneau : `etat_public()` et les modes activés."""
    return {
        **entree.runtime_data.etat_public(),
        "modes_actifs": ["armed_away", "armed_night", "armed_vacation"],
    }


async def test_ws_etat(hass, freezer, hass_ws_client, hass_read_only_access_token):
    entree = await installer(hass, capteur("porte", PORTE), personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client, hass_read_only_access_token)
    reponse = await client.envoyer("etat")
    assert reponse["success"]
    assert reponse["result"] == attendu(entree)
    assert reponse["result"]["capteurs"] == {"porte": "Porte"}

    # Modes désactivés : absents des boutons de marche.
    await hass.config_entries.async_unload(entree.entry_id)
    modes = copy.deepcopy(OPTIONS_PAR_DEFAUT["modes"])
    modes["armed_vacation"]["actif"] = False
    hass.config_entries.async_update_entry(entree, options={**entree.options, "modes": modes})
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    reponse = await client.envoyer("etat")
    assert reponse["result"]["modes_actifs"] == ["armed_away", "armed_night"]

    # Aucune entrée chargée : refus explicite.
    await hass.config_entries.async_unload(entree.entry_id)
    for commande, donnees in (
        ("etat", {}),
        ("journal", {}),
        ("abonner", {}),
        ("armer", {"mode": "armed_night"}),
        ("desarmer", {"code": CODE_A}),
    ):
        reponse = await client.envoyer(commande, **donnees)
        assert not reponse["success"]
        assert reponse["error"]["code"] == "pas_de_centrale"


async def test_ws_abonnement_recoit_changement(hass, freezer, hass_ws_client):
    entree = await installer(hass, capteur("porte", PORTE))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    ecouteurs = len(entree.runtime_data._ecouteurs)

    reponse = await client.envoyer("abonner")
    assert reponse["success"]
    # L'état courant arrive tout de suite.
    assert (await client.vider(hass)) == [attendu(entree)]
    assert len(entree.runtime_data._ecouteurs) == ecouteurs + 1

    reponse = await client.envoyer("armer", mode="armed_night")
    assert reponse["success"] and reponse["result"] is None
    evenements = await client.vider(hass)
    assert evenements and evenements[-1]["etat"] == "armed_night"
    assert evenements[-1] == attendu(entree)

    hass.states.async_set(PORTE, "on")
    evenements = await client.vider(hass)
    assert evenements[-1]["etat"] == "pending"
    assert evenements[-1]["capteurs_ouverts"] == ["porte"]
    assert evenements[-1]["delai_restant"] == 30

    # Rechargement : l'abonnement suit la nouvelle centrale, sans erreur.
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    evenements = await client.vider(hass)
    assert evenements and evenements[-1] == attendu(entree)
    hass.states.async_set(PORTE, "off")
    await stabiliser(hass, freezer)
    await entree.runtime_data.async_exclure("porte", True)
    evenements = await client.vider(hass)
    assert evenements and evenements[-1]["capteurs_exclus"] == ["porte"]

    # Fermeture : plus d'écouteur sur la centrale.
    ecouteurs = len(entree.runtime_data._ecouteurs)
    await client.ws.close()
    await hass.async_block_till_done()
    assert len(entree.runtime_data._ecouteurs) == ecouteurs - 1


async def test_ws_abonnement_signale_l_indisponibilite(hass, freezer, hass_ws_client):
    """Entrée en erreur ou déchargée : le panneau ne garde pas l'ancien état."""
    entree = await installer(hass)
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    assert (await client.envoyer("abonner"))["success"]
    assert (await client.envoyer("armer", mode="armed_night"))["success"]
    assert (await client.vider(hass))[-1]["etat"] == "armed_night"

    # Rechargement dont la mise en place échoue : entrée en SETUP_ERROR.
    with patch(
        "custom_components.alarm_management.centrale.Centrale.async_demarrer",
        side_effect=RuntimeError("panne simulée"),
    ):
        await hass.config_entries.async_reload(entree.entry_id)
        await hass.async_block_till_done()
    assert entree.state is ConfigEntryState.SETUP_ERROR
    evenements = await client.vider(hass)
    assert evenements and evenements[-1] == {"disponible": False}
    assert all(e.get("etat") != "armed_night" for e in evenements)

    # Remise en place : l'état complet revient.
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    evenements = await client.vider(hass)
    assert evenements[-1] == attendu(entree)

    # Déchargement (entrée désactivée, par exemple) : indisponible aussi.
    await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.state is ConfigEntryState.NOT_LOADED
    # `etat` répond pas_de_centrale : il ne sert pas de barrière ici.
    message = await client.ws.receive_json()
    assert message["type"] == "event" and message["event"] == {"disponible": False}


async def test_ws_journal_filtre_et_limite(hass, freezer, hass_ws_client):
    hass.states.async_set(BAIE, "off")
    entree = await installer(hass, capteur("baie", BAIE, "fenetre"))
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    client = await ouvrir(hass, hass_ws_client)
    await client.envoyer("exclure", capteur="baie", exclure=True)
    await client.envoyer("exclure", capteur="baie", exclure=False)
    await client.envoyer("armer", mode="armed_night")

    reponse = await client.envoyer("journal")
    entrees = reponse["result"]
    assert len(entrees) == len(centrale.journal.lire()) >= 3
    assert all(set(e) == CHAMPS_JOURNAL for e in entrees)
    assert entrees[0]["type"] == "mode"  # le plus récent d'abord

    reponse = await client.envoyer("journal", types=["capteur"])
    assert [e["message"] for e in reponse["result"]] == ["Baie réintégré", "Baie exclu"]
    assert reponse["result"][0]["capteur"] == "baie"

    reponse = await client.envoyer("journal", types=["capteur", "mode"], limite=1)
    assert [e["type"] for e in reponse["result"]] == ["mode"]

    for limite in (501, 0, -1):
        reponse = await client.envoyer("journal", limite=limite)
        assert not reponse["success"]
        assert reponse["error"]["code"] == "invalid_format"
    reponse = await client.envoyer("journal", limite=500)
    assert reponse["success"]


async def test_ws_desarmer_code_faux(hass, freezer, hass_ws_client, caplog):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    await client.envoyer("armer", mode="armed_night")
    assert entree.runtime_data.etat_public()["etat"] == "armed_night"

    reponse = await client.envoyer("desarmer", code=CODE_FAUX)
    assert not reponse["success"]
    assert reponse["error"]["code"] == "code_faux"
    assert reponse["error"]["message"] == "Code faux."
    # Source unique « panneau » ; un code numérique est lu comme du texte.
    dernier_code = entree.runtime_data.journal.lire(types={"code"})[0]
    assert dernier_code.message.endswith("(source : panneau)")
    reponse = await client.envoyer("desarmer", code=int(CODE_FAUX))
    assert reponse["error"]["code"] == "code_faux"
    reponse = await client.envoyer("desarmer", code="")
    assert reponse["error"]["code"] == "code_requis"
    # Une erreur de format sur un autre champ ne renvoie pas le code.
    reponse = await client.envoyer("armer", mode="inconnu", code=CODE_FAUX)
    assert reponse["error"]["code"] == "invalid_format"
    assert CODE_FAUX not in json.dumps(reponse)
    assert entree.runtime_data.etat_public()["etat"] == "armed_night"

    reponse = await client.envoyer("desarmer", code=CODE_A)
    assert reponse["success"] and reponse["result"] is None
    assert entree.runtime_data.etat_public()["etat"] == "disarmed"
    assert entree.runtime_data.etat_public()["par"] == "Marie"

    # Cinq codes faux : la source « panneau » est bloquée, même avec le bon code.
    await client.envoyer("armer", mode="armed_night")
    for _ in range(5):  # le bon code a remis le compte à zéro
        await client.envoyer("desarmer", code=CODE_FAUX)
    reponse = await client.envoyer("desarmer", code=CODE_A)
    assert reponse["error"]["code"] == "bloque"
    assert CODE_A not in reponse["error"]["message"]
    assert entree.runtime_data.etat_public()["etat"] == "armed_night"
    for code in (CODE_A, CODE_FAUX):
        assert code not in journalise(caplog)


async def test_ws_armer_capteurs_ouverts_renvoie_liste(hass, freezer, hass_ws_client):
    hass.states.async_set(PORTE, "on")
    hass.states.async_set(BAIE, "on")
    entree = await installer(
        hass,
        capteur("porte", PORTE, delai_sortie=False, marche_fermeture=False),
        capteur("baie", BAIE, "fenetre"),
        personne("marie", "Marie", EMPREINTE_A, arret_permis=False),
    )
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)

    reponse = await client.envoyer("armer", mode="armed_night")
    assert not reponse["success"]
    assert reponse["error"]["code"] == "capteurs_ouverts"
    assert reponse["error"]["message"] == "Capteurs ouverts : Baie, Porte."
    assert entree.runtime_data.etat_public()["etat"] == "disarmed"

    reponse = await client.envoyer("armer", mode="armed_night", forcer=True, code=CODE_A)
    assert reponse["success"]
    assert entree.runtime_data.etat_public()["etat"] == "armed_night"
    assert entree.runtime_data.etat_public()["par"] == "Marie"

    reponse = await client.envoyer("armer", mode="armed_away")
    assert reponse["error"]["code"] == "etat_incompatible"
    reponse = await client.envoyer("desarmer", code=CODE_A)
    assert reponse["error"]["code"] == "not_allowed"


async def test_ws_armer_mode_inactif(hass, freezer, hass_ws_client):
    modes = copy.deepcopy(OPTIONS_PAR_DEFAUT["modes"])
    modes["armed_vacation"]["actif"] = False
    await installer(hass, modes=modes)
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer("armer", mode="armed_vacation")
    assert reponse["error"]["code"] == "mode_inactif"


async def test_ws_exclure_refuse_non_admin(
    hass, freezer, hass_ws_client, hass_read_only_access_token
):
    hass.states.async_set(BAIE, "on")
    entree = await installer(hass, capteur("baie", BAIE, "fenetre"))
    await stabiliser(hass, freezer)

    lecteur = await ouvrir(hass, hass_ws_client, hass_read_only_access_token)
    reponse = await lecteur.envoyer("exclure", capteur="baie", exclure=True)
    assert reponse["error"]["code"] == "unauthorized"
    reponse = await lecteur.envoyer("essai_sirene")
    assert reponse["error"]["code"] == "unauthorized"
    assert entree.runtime_data.etat_public()["capteurs_exclus"] == []
    # Les autres commandes restent ouvertes à tout utilisateur connecté.
    assert (await lecteur.envoyer("journal"))["success"]
    assert (await lecteur.envoyer("abonner"))["success"]

    admin = await ouvrir(hass, hass_ws_client)
    reponse = await admin.envoyer("exclure", capteur="baie", exclure=True)
    assert reponse["success"]
    assert entree.runtime_data.etat_public()["capteurs_exclus"] == ["baie"]
    reponse = await admin.envoyer("exclure", capteur="inconnu", exclure=True)
    assert reponse["error"]["code"] == "capteur_inconnu"


async def jeton_utilisateur(hass, local_auth) -> str:
    """Jeton d'un utilisateur ordinaire (groupe ``system-users``, non admin)."""
    from homeassistant.auth.const import GROUP_ID_USER
    from homeassistant.auth.models import Credentials
    from pytest_homeassistant_custom_component.common import CLIENT_ID, MockUser

    groupe = await hass.auth.async_get_group(GROUP_ID_USER)
    utilisateur = MockUser(groups=[groupe]).add_to_hass(hass)
    assert not utilisateur.is_admin
    utilisateur.credentials.append(
        Credentials(
            id="identifiant-utilisateur",
            auth_provider_type="homeassistant",
            auth_provider_id=None,
            data={"username": "utilisateur"},
            is_new=False,
        )
    )
    jeton = await hass.auth.async_create_refresh_token(
        utilisateur, CLIENT_ID, credential=utilisateur.credentials[0]
    )
    return hass.auth.async_create_access_token(jeton)


async def test_ws_armer_desarmer_refuses_en_lecture_seule(
    hass, freezer, hass_ws_client, hass_read_only_access_token, caplog
):
    """Copilot 4841974313 : un compte sans droit de contrôle sur le panneau
    d'alarme ne peut ni armer (même en forçant) ni désarmer, même avec le bon
    code ; le code n'est alors pas examiné (aucun essai compté ni journalisé)."""
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    lecteur = await ouvrir(hass, hass_ws_client, hass_read_only_access_token)
    for donnees in ({}, {"forcer": True}, {"code": CODE_A}):
        reponse = await lecteur.envoyer("armer", mode="armed_night", **donnees)
        assert not reponse["success"]
        assert reponse["error"]["code"] == "unauthorized"
        assert reponse["error"]["message"] == (
            "Votre compte n'a pas le droit de commander l'alarme."
        )
    assert centrale.etat_public()["etat"] == "disarmed"

    assert await centrale.async_armer(Mode.NUIT, code=None, source="test")
    for code in (CODE_A, CODE_FAUX):
        reponse = await lecteur.envoyer("desarmer", code=code)
        assert reponse["error"]["code"] == "unauthorized"
    assert centrale.etat_public()["etat"] == "armed_night"
    assert centrale.journal.lire(types={"code"}) == []
    assert CODE_A not in journalise(caplog)


async def test_ws_armer_desarmer_acceptes_pour_un_utilisateur(
    hass, freezer, hass_ws_client, local_auth
):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client, await jeton_utilisateur(hass, local_auth))
    assert (await client.envoyer("armer", mode="armed_night"))["success"]
    assert entree.runtime_data.etat_public()["etat"] == "armed_night"
    assert (await client.envoyer("desarmer", code=CODE_A))["success"]
    assert entree.runtime_data.etat_public()["etat"] == "disarmed"


async def test_ws_panneau_introuvable_refuse_sauf_admin(
    hass, freezer, hass_ws_client, local_auth
):
    """Entité du panneau absente du registre : un utilisateur est refusé, un
    administrateur passe toujours."""
    from homeassistant.helpers import entity_registry as er

    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    registre = er.async_get(hass)
    panneau = registre.async_get_entity_id(
        "alarm_control_panel", DOMAIN, f"{entree.entry_id}_alarme"
    )
    assert panneau is not None
    registre.async_remove(panneau)
    await hass.async_block_till_done()

    client = await ouvrir(hass, hass_ws_client, await jeton_utilisateur(hass, local_auth))
    reponse = await client.envoyer("armer", mode="armed_night")
    assert reponse["error"]["code"] == "unauthorized"
    assert entree.runtime_data.etat_public()["etat"] == "disarmed"

    admin = await ouvrir(hass, hass_ws_client)
    assert (await admin.envoyer("armer", mode="armed_night"))["success"]
    assert (await admin.envoyer("desarmer", code=CODE_A))["success"]


async def test_ws_essai_sirene(hass, freezer, hass_ws_client):
    entree = await installer(hass, rodage=False, sirenes=[SIRENE])
    appels = services_sirene(hass)
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer("essai_sirene")
    assert reponse["success"]
    assert [nom for nom, _ in appels][:1] == ["siren.turn_on"]

    await entree.runtime_data.async_panique(par="test")
    reponse = await client.envoyer("essai_sirene")
    assert reponse["error"]["code"] == "essai_refuse"


async def test_ws_ne_montre_pas_la_contrainte(hass, freezer, hass_ws_client, caplog):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    assert (await client.envoyer("abonner"))["success"]
    await client.vider(hass)

    def sans_horodatage(donnees):
        if isinstance(donnees, dict):
            return {c: sans_horodatage(v) for c, v in donnees.items() if c != "horodatage"}
        if isinstance(donnees, list):
            return [sans_horodatage(v) for v in donnees]
        return donnees

    async def scenario(code: str):
        assert (await client.envoyer("armer", mode="armed_night"))["success"]
        await client.vider(hass)
        reponse = await client.envoyer("desarmer", code=code)
        evenements = await client.vider(hass)
        etat = (await client.envoyer("etat"))["result"]
        journal = (await client.envoyer("journal", limite=500))["result"]
        return sans_horodatage(
            [reponse["success"], reponse.get("result"), evenements, etat, journal[:2]]
        )

    normal = await scenario(CODE_A)
    sous_contrainte = await scenario(CONTRAINTE_A)
    assert normal == sous_contrainte
    assert normal[0] is True and normal[3]["etat"] == "disarmed"

    # La centrale a bien noté une entrée masquée, jamais envoyée au panneau.
    assert any(e.masque for e in entree.runtime_data.journal.lire(avec_masques=True, limite=500))
    journal = (await client.envoyer("journal", limite=500))["result"]
    assert len(journal) == len(entree.runtime_data.journal.lire(limite=500))
    texte = json.dumps(journal).lower()
    assert "contrainte" not in texte and "duress" not in texte
    assert CONTRAINTE_A not in journalise(caplog)


async def test_ws_acquitter_code_faux_et_bon(hass, freezer, hass_ws_client, caplog):
    from custom_components.alarm_management.alertes import Categorie

    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A))
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    client = await ouvrir(hass, hass_ws_client)

    # Rien d'ouvert : code bon, mais rien à acquitter.
    reponse = await client.envoyer("acquitter", code=CODE_A)
    assert reponse["success"] and reponse["result"] == {"ok": False}

    centrale.alerteur.ouvrir(Categorie.INTRUSION, "Intrusion : Porte")
    await hass.async_block_till_done()
    reponse = await client.envoyer("acquitter", code=CODE_FAUX)
    assert not reponse["success"]
    assert reponse["error"]["code"] == "code_faux"
    assert reponse["error"]["message"] == "Code faux."
    assert centrale.etat_public()["alertes"]
    reponse = await client.envoyer("acquitter", code="")
    assert reponse["error"]["code"] == "code_requis"

    reponse = await client.envoyer("acquitter", code=CODE_A)
    assert reponse["success"] and reponse["result"] == {"ok": True}
    assert centrale.etat_public()["alertes"] == []
    for code in (CODE_A, CODE_FAUX):
        assert code not in journalise(caplog)


async def test_ws_acquitter_contrainte_indiscernable(hass, freezer, hass_ws_client):
    from custom_components.alarm_management.alertes import Categorie

    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A))
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    client = await ouvrir(hass, hass_ws_client)

    async def scenario(code: str):
        sans = (await client.envoyer("acquitter", code=code))["result"]
        centrale.alerteur.ouvrir(Categorie.INTRUSION, "Intrusion : Porte")
        await hass.async_block_till_done()
        avec = (await client.envoyer("acquitter", code=code))["result"]
        etat = (await client.envoyer("etat"))["result"]
        return sans, avec, etat["alertes"], etat["chaine"]

    normal = await scenario(CODE_A)
    contrainte = await scenario(CONTRAINTE_A)
    assert normal == contrainte
    assert normal[:2] == ({"ok": False}, {"ok": True})
    assert "contrainte" not in json.dumps(contrainte).lower()


async def test_ws_etat_contient_alertes_sans_contrainte(hass, freezer, hass_ws_client):
    from custom_components.alarm_management.alertes import Categorie

    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A, EMPREINTE_CONTRAINTE_A))
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer("etat")
    assert reponse["result"]["alertes"] == []
    assert "operationnelle" in reponse["result"]["chaine"]

    centrale.alerteur.ouvrir(Categorie.INTRUSION, "Intrusion : Porte")
    await hass.async_block_till_done()
    assert (await client.envoyer("acquitter", code=CONTRAINTE_A))["result"] == {"ok": True}
    centrale.alerteur.ouvrir(Categorie.INCENDIE, "Incendie : Cuisine")
    await hass.async_block_till_done()
    etat = (await client.envoyer("etat"))["result"]
    assert [a["categorie"] for a in etat["alertes"]] == ["incendie"]
    assert "contrainte" not in json.dumps(etat).lower()
    assert etat == attendu(entree)


async def test_ws_essai_chaine(hass, freezer, hass_ws_client):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    with patch.object(entree.runtime_data.alerteur, "essai", return_value=True) as essai:
        reponse = await client.envoyer("essai_chaine")
    essai.assert_called_once_with(None)
    assert reponse["success"] and reponse["result"] == {"ok": True}
    with patch.object(entree.runtime_data.alerteur, "essai", return_value=False):
        reponse = await client.envoyer("essai_chaine")
    assert reponse["success"] and reponse["result"] == {"ok": False}


async def test_ws_acquitter_ne_ferme_pas_une_contrainte(hass, freezer, hass_ws_client):
    """Ruling 11 : le panneau (WebSocket) n'acquitte que les alertes publiques ;
    l'action ``acknowledge`` garde la règle de la spec (le code d'une autre
    personne ferme aussi la contrainte)."""
    from pytest_homeassistant_custom_component.common import async_mock_service

    from custom_components.alarm_management.alertes import Categorie
    from test_alerteur import contact

    services = {
        nom: async_mock_service(hass, "notify", nom)
        for nom in ("mobile_app_a", "mobile_app_b", "secours")
    }
    entree = await installer(
        hass,
        contact(
            "a", "A", rang=1, notify="notify.mobile_app_a",
            code=EMPREINTE_A, contrainte=EMPREINTE_CONTRAINTE_A,
        ),
        contact("b", "B", rang=2, notify="notify.mobile_app_b", code=EMPREINTE_B),
        secours="notify.secours",
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    client = await ouvrir(hass, hass_ws_client)

    # Contrainte de A (comme le code normal : rien d'ouvert, faux).
    assert (await client.envoyer("acquitter", code=CONTRAINTE_A))["result"] == {"ok": False}
    centrale.alerteur.ouvrir(Categorie.FUITE, "Fuite d'eau : Cave")
    await hass.async_block_till_done()

    # B acquitte la fuite au panneau : la contrainte reste ouverte et masquée.
    assert (await client.envoyer("acquitter", code=CODE_B))["result"] == {"ok": True}
    await hass.async_block_till_done()
    assert [o["categorie"] for o in centrale.alerteur.ouvertes(publiques=False)] == [
        "contrainte"
    ]
    assert [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert not [e for e in centrale.journal.lire() if "silencieuse" in e.message.lower()]
    secours = " ".join(a.data["message"] for a in services["secours"]).lower()
    assert "silencieuse" not in secours and "contrainte" not in secours
    etat = (await client.envoyer("etat"))["result"]
    assert etat["alertes"] == [] and "contrainte" not in json.dumps(etat).lower()

    # L'action acknowledge avec le code de B ferme la contrainte (spec § 5.4).
    await hass.services.async_call(DOMAIN, "acknowledge", {"code": CODE_B}, blocking=True)
    await hass.async_block_till_done()
    assert centrale.alerteur.ouvertes(publiques=False) == []
    assert not [e for e in centrale.journal.lire(avec_masques=True) if e.masque]


LIGNE_TEMPERATURE = {
    "entite": "sensor.salon",
    "phrase": "Il fait {valeur} degrés au salon.",
}


async def test_ws_informations_refusees_non_admin(
    hass, freezer, hass_ws_client, hass_read_only_access_token
):
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client, hass_read_only_access_token)
    for commande in ("informations", "apercu_informations", "enregistrer_informations"):
        donnees = (
            {}
            if commande == "informations"
            else {"mode": "lignes", "lignes": [], "modele": ""}
        )
        reponse = await client.envoyer(commande, **donnees)
        assert not reponse["success"]
        assert reponse["error"]["code"] == "unauthorized"


async def test_ws_informations_valeurs_par_defaut(hass, freezer, hass_ws_client):
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer("informations")
    assert reponse["result"] == {"mode": "lignes", "lignes": [], "modele": ""}


async def test_ws_apercu_informations_lignes(hass, freezer, hass_ws_client):
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    hass.states.async_set("sensor.salon", "21.5")
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer(
        "apercu_informations",
        mode="lignes",
        lignes=[LIGNE_TEMPERATURE, {"entite": "sensor.salon", "phrase": ""}, "bizarre"],
        modele="",
    )
    resultat = reponse["result"]
    assert resultat["texte"] == "Il fait 21,5 degrés au salon."
    assert resultat["lignes"][0] == {
        "valeur": "21,5",
        "phrase": "Il fait 21,5 degrés au salon.",
        "erreur": None,
    }
    assert resultat["lignes"][1]["erreur"] == "phrase_vide"
    assert resultat["lignes"][2]["erreur"] == "entite_invalide"


async def test_ws_apercu_informations_expert(hass, freezer, hass_ws_client):
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer(
        "apercu_informations", mode="expert", lignes=[], modele="{{ 19 + 1 }}"
    )
    assert reponse["result"] == {"texte": "20"}
    reponse = await client.envoyer(
        "apercu_informations", mode="expert", lignes=[], modele="{{ 19 + }}"
    )
    assert reponse["success"]
    assert "erreur" in reponse["result"] and "texte" not in reponse["result"]


async def test_ws_enregistrer_informations(hass, freezer, hass_ws_client):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    hass.states.async_set("sensor.salon", "21.5")
    avant = dict(entree.options)
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer(
        "enregistrer_informations",
        mode="lignes",
        lignes=[LIGNE_TEMPERATURE],
        modele="",
    )
    assert reponse["success"]
    await hass.async_block_till_done()
    entree = hass.config_entries.async_get_entry(entree.entry_id)
    assert entree.state is ConfigEntryState.LOADED
    for cle in ("seuil_pile", "informations"):
        assert entree.options[cle] == avant[cle]
    relu = (await client.envoyer("informations"))["result"]
    assert relu["mode"] == "lignes"
    assert relu["lignes"][0]["entite"] == "sensor.salon"
    assert (
        entree.runtime_data.alerteur.texte_informations()
        == "Il fait 21,5 degrés au salon."
    )


async def test_ws_enregistrer_informations_refuse(hass, freezer, hass_ws_client):
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    avant = copy.deepcopy(dict(entree.options))
    client = await ouvrir(hass, hass_ws_client)
    cas = [
        ("lignes", [LIGNE_TEMPERATURE] * 13, "", "lignes_invalides", "12 lignes au plus."),
        (
            "lignes",
            [],
            "",
            "lignes_invalides",
            "Au moins une ligne est nécessaire en mode Lignes.",
        ),
        (
            "lignes",
            [{**LIGNE_TEMPERATURE, "phrase": ""}],
            "",
            "lignes_invalides",
            "Ligne 1 : phrase invalide",
        ),
        ("expert", [], "{{ 19 + }}", "modele_invalide", None),
    ]
    for mode, lignes, modele, code, message in cas:
        reponse = await client.envoyer(
            "enregistrer_informations", mode=mode, lignes=lignes, modele=modele
        )
        assert not reponse["success"]
        assert reponse["error"]["code"] == code
        if message is not None:
            assert reponse["error"]["message"] == message
    await hass.async_block_till_done()
    assert dict(entree.options) == avant


async def _enregistrer(hass, client, entree, **commande):
    """Enregistre puis attend le rechargement ; rend la réponse et l'entrée relue."""
    reponse = await client.envoyer("enregistrer_informations", **commande)
    await hass.async_block_till_done()
    return reponse, hass.config_entries.async_get_entry(entree.entry_id)


async def test_ws_enregistrer_informations_garde_l_autre_mode_s_il_est_invalide(
    hass, freezer, hass_ws_client
):
    """Seul le contenu du mode choisi est validé strictement ; celui de l'autre
    mode n'est écrit que s'il est valide, sinon la valeur stockée reste. La
    réponse est le triplet réellement enregistré."""
    entree = await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    hass.states.async_set("sensor.salon", "21.5")
    client = await ouvrir(hass, hass_ws_client)
    reponse, entree = await _enregistrer(
        hass, client, entree, mode="lignes", lignes=[LIGNE_TEMPERATURE], modele="{{ 1 }}"
    )
    assert reponse["result"] == {
        "mode": "lignes",
        "lignes": [LIGNE_TEMPERATURE],
        "modele": "{{ 1 }}",
    }

    # Expert avec des lignes brouillon invalides : enregistré, lignes gardées.
    reponse, entree = await _enregistrer(
        hass,
        client,
        entree,
        mode="expert",
        lignes=[{"entite": "sensor.salon", "phrase": ""}],
        modele="{{ 19 + 1 }}",
    )
    assert reponse["success"]
    assert reponse["result"] == {
        "mode": "expert",
        "lignes": [LIGNE_TEMPERATURE],
        "modele": "{{ 19 + 1 }}",
    }
    assert entree.options["informations_mode"] == "expert"
    assert entree.options["informations_lignes"] == [LIGNE_TEMPERATURE]
    assert entree.options["informations"] == "{{ 19 + 1 }}"
    assert entree.runtime_data.alerteur.texte_informations() == "20"

    # Lignes avec un Jinja brouillon invalide : enregistré, modèle gardé.
    reponse, entree = await _enregistrer(
        hass, client, entree, mode="lignes", lignes=[LIGNE_TEMPERATURE], modele="{{ 19 + }}"
    )
    assert reponse["success"]
    assert reponse["result"]["modele"] == "{{ 19 + 1 }}"
    assert entree.options["informations_mode"] == "lignes"
    assert entree.options["informations"] == "{{ 19 + 1 }}"
    assert (
        entree.runtime_data.alerteur.texte_informations()
        == "Il fait 21,5 degrés au salon."
    )

    # Expert avec un modèle vide : enregistré (le message dit alors qu'il n'y a rien).
    reponse, entree = await _enregistrer(
        hass, client, entree, mode="expert", lignes=[LIGNE_TEMPERATURE], modele=""
    )
    assert reponse["success"]
    assert reponse["result"] == {
        "mode": "expert",
        "lignes": [LIGNE_TEMPERATURE],
        "modele": "",
    }
    assert entree.options["informations_mode"] == "expert"
    assert entree.options["informations"] == ""


async def test_ws_apercu_informations_ligne_aberrante(hass, freezer, hass_ws_client):
    """Une ligne aux types inattendus est signalée ; l'aperçu des autres reste."""
    await installer(hass, personne("marie", "Marie", EMPREINTE_A))
    await stabiliser(hass, freezer)
    hass.states.async_set("sensor.salon", "21.5")
    client = await ouvrir(hass, hass_ws_client)
    reponse = await client.envoyer(
        "apercu_informations",
        mode="lignes",
        lignes=[{**LIGNE_TEMPERATURE, "cas": ["pas un cas"]}, LIGNE_TEMPERATURE],
        modele="",
    )
    assert reponse["success"]
    resultat = reponse["result"]
    assert resultat["texte"] == "Il fait 21,5 degrés au salon."
    assert resultat["lignes"][0]["erreur"] == "ligne_invalide"
    assert resultat["lignes"][1]["erreur"] is None
