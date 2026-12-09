"""Tests des appels d'alerte par ha-sip-ng (``ha_sip.py``) : commandes
``hassio.addon_stdin`` capturées, webhooks alimentés comme par ha-sip-ng,
file d'appels, priorité, corrélation, raccrochage de sécurité, redémarrage,
et branchement sur l'Alerteur. Aucun vrai appel."""
from __future__ import annotations

import asyncio
import re
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_mock_service,
)

from custom_components.alarm_management.const import DOMAIN
from custom_components.alarm_management.ha_sip import TelephoneSip
from custom_components.alarm_management.machine import Mode
from test_alerteur import contact, declencher, heure
from test_centrale import (
    BAIE,
    CONTRAINTE_A,
    EMPREINTE_A,
    EMPREINTE_CONTRAINTE_A,
    avancer,
    capteur,
    installer,
    stabiliser,
)

SLUG = "abcd1234_ha-sip"
DOMAINE = "sip.example.net"
GLOBAL = "ha_sip_global"
NUMERO_A = "0033600000001"
NUMERO_B = "0033600000002"
NUMERO_C = "0033600000003"
IDENTIFIANT = re.compile(r"alarm_management_appel_[0-9a-f]{32}")
CLES_WEBHOOK = ("ring_timeout", "call_established", "dtmf_digit", "call_disconnected")
CREES: list[TelephoneSip] = []


# --- Outils ---------------------------------------------------------------------


class Rappels:
    """Ce que le téléphone rend à l'Alerteur, dans l'ordre."""

    def __init__(self) -> None:
        self.ordre: list[tuple] = []
        self.journal: list[tuple[str, str]] = []
        self.tentatives: list[int | None] = []

    def touche(self, cle: str, contact_: str) -> None:
        self.ordre.append(("touche", cle, contact_))

    def issue(self, cle: str, contact_: str, issue: str, tentative: int | None = None) -> None:
        self.ordre.append(("issue", cle, contact_, issue))
        self.tentatives.append(tentative)

    def journaliser(self, message: str, cle: str | None) -> None:
        self.journal.append((message, cle))

    @property
    def touches(self) -> list[tuple]:
        return [o[1:] for o in self.ordre if o[0] == "touche"]

    @property
    def issues(self) -> list[tuple]:
        return [o[1:] for o in self.ordre if o[0] == "issue"]


@pytest.fixture(autouse=True)
async def arreter_a_la_fin(hass: HomeAssistant):
    """Arrête les téléphones créés (et décharge les entrées) : aucune minuterie ne reste."""
    yield
    while CREES:
        await CREES.pop().async_arreter()
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


@pytest.fixture
async def stdin(hass: HomeAssistant) -> list[ServiceCall]:
    """Service ``hassio.addon_stdin`` simulé (et webhooks chargés)."""
    assert await async_setup_component(hass, "webhook", {})
    return async_mock_service(hass, "hassio", "addon_stdin")


@pytest.fixture
def rappels() -> Rappels:
    return Rappels()


@pytest.fixture
async def client(hass, hass_client_no_auth):
    assert await async_setup_component(hass, "webhook", {})
    return await hass_client_no_auth()


def nouveau(hass: HomeAssistant, rappels: Rappels, **reglages) -> TelephoneSip:
    entree = MockConfigEntry(domain=DOMAIN)
    entree.add_to_hass(hass)
    parametres = {
        "slug": SLUG,
        "domaine": DOMAINE,
        "compte": 1,
        "webhook_global": GLOBAL,
        "sonnerie": 30,
        "duree_max": 60,
        "duree_entrant": 300,
        "appelants": lambda: {NUMERO_A: "A", NUMERO_B: "B"},
        "texte_etat": lambda: "Alarme arrêtée.",
        "texte_informations": lambda: "Aucune information configurée.",
    }
    parametres.update(reglages)
    telephone = TelephoneSip(
        hass,
        entree,
        **parametres,
        sur_touche=lambda *a: rappels.touche(*a),
        sur_issue=rappels.issue,
        journaliser=rappels.journaliser,
    )
    CREES.append(telephone)
    return telephone


async def demarre(hass, rappels, appel_en_cours=None, **reglages) -> TelephoneSip:
    telephone = nouveau(hass, rappels, **reglages)
    await telephone.async_demarrer(appel_en_cours)
    await hass.async_block_till_done()
    return telephone


def commandes(stdin: list[ServiceCall]) -> list[tuple[str, str]]:
    """(commande, numéro) envoyés à l'app, dans l'ordre."""
    return [(c.data["input"]["command"], c.data["input"]["number"]) for c in stdin]


def sip(numero: str) -> str:
    return f"sip:{numero}@{DOMAINE}"


def webhook_appel(appel: ServiceCall) -> str:
    return appel.data["input"]["webhook_to_call"]["call_disconnected"]


def evenement(
    nom: str,
    internal_id: int = 7,
    numero: str | None = NUMERO_A,
    dialogue: str | None = None,
    **extra,
) -> dict:
    """Charge d'un événement ha-sip-ng (champs listés par la spec § 3 ; la
    forme exacte de ``parsed_remote_uri`` n'est pas connue : URI SIP ici).
    ``call_id`` (``dialogue``) : propre à l'appel ; par défaut, déduit de
    ``internal_id`` (dans ha-sip-ng, l'URI appelée, la même d'un appel à
    l'autre vers un même numéro)."""
    donnees = {
        "event": nom,
        "internal_id": internal_id,
        "call_direction": "outgoing",
        "call_id": dialogue if dialogue is not None else f"appel-{internal_id}",
        "sip_account": 1,
        **extra,
    }
    if numero is not None:
        donnees["parsed_remote_uri"] = f"sip:{numero}@{DOMAINE}"
    return donnees


def entrant(
    nom: str = "incoming_call",
    internal_id: int = 12,
    appelant: str | None = NUMERO_A,
    dialogue: str | None = None,
    **extra,
) -> dict:
    """Charge d'un événement d'appel entrant, dans la forme relevée sur la
    vraie installation (``parsed_caller`` au format ``0033…``). ``call_id``
    (``dialogue``) : propre à l'appel ; par défaut, déduit de ``internal_id``."""
    donnees = {
        "event": nom,
        "internal_id": internal_id,
        "call_id": dialogue if dialogue is not None else f"entrant-{internal_id}",
        "call_direction": "incoming",
        "sip_account": 1,
        **extra,
    }
    if appelant is not None:
        donnees["caller"] = f"<sip:{appelant}@{DOMAINE}>"
        donnees["parsed_caller"] = appelant
    return donnees


def menu_entrant(etat: str, informations: str) -> dict:
    return {
        "id": "accueil",
        "message": "Bonjour. Tapez 1 pour l'état de l'alarme, 5 pour les informations, "
        "0 pour raccrocher.",
        "language": "fr-FR",
        "timeout": 60,
        "post_action": "repeat_message",
        "choices": {
            "1": {"id": "etat", "message": etat, "post_action": "return"},
            "5": {"id": "informations", "message": informations, "post_action": "return"},
            "0": {"id": "fin", "message": "Au revoir.", "post_action": "hangup"},
        },
    }


async def poster(hass, client, ident: str, donnees: dict) -> None:
    reponse = await client.post(f"/api/webhook/{ident}", json=donnees)
    assert reponse.status == 200
    await hass.async_block_till_done()


# --- Commande dial -------------------------------------------------------------


async def test_dial_contenu(hass, stdin, rappels):
    telephone = await demarre(hass, rappels)
    message = "Intrusion : Baie à 10:00. Appuyez sur 1 pour acquitter."
    telephone.appeler("k1", "a", NUMERO_A, message, 2)
    await hass.async_block_till_done()

    (appel,) = stdin
    assert appel.domain == "hassio" and appel.service == "addon_stdin"
    ident = webhook_appel(appel)
    assert IDENTIFIANT.fullmatch(ident)
    assert appel.data == {
        "addon": SLUG,
        "input": {
            "command": "dial",
            "number": sip(NUMERO_A),
            "ring_timeout": 30,
            "sip_account": 1,
            "webhook_to_call": {cle: ident for cle in CLES_WEBHOOK},
            "menu": {
                "id": "alerte",
                "message": message,
                "language": "fr-FR",
                "timeout": 60,
                "post_action": "repeat_message",
                "choices": {
                    "1": {
                        "id": "acquitte",
                        "message": "Alerte acquittée. Au revoir.",
                        "post_action": "hangup",
                    }
                },
            },
        },
    }
    assert telephone.occupe is True
    assert telephone.instantane() == {"numero": NUMERO_A, "cle": "k1", "contact": "a"}


async def test_chaque_appel_son_webhook(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    premier = webhook_appel(stdin[0])
    await poster(hass, client, premier, evenement("call_disconnected", 7))
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    second = webhook_appel(stdin[1])
    assert premier != second
    # Le webhook du premier appel n'existe plus : rien ne le rattache au second.
    await poster(hass, client, premier, evenement("dtmf_digit", 8, digit="1"))
    assert rappels.touches == []


# --- Issues --------------------------------------------------------------------


async def test_touche_1_acquitte(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])

    await poster(hass, client, ident, evenement("call_established"))
    assert rappels.ordre == []
    await poster(hass, client, ident, evenement("dtmf_digit", digit="1"))
    assert rappels.ordre == [("touche", "k1", "a"), ("issue", "k1", "a", "acquitte")]
    assert telephone.occupe is True  # le message d'au revoir, puis hangup par l'app

    await poster(hass, client, ident, evenement("call_disconnected"))
    assert len(rappels.ordre) == 2  # pas d'issue « sans touche » en plus
    assert telephone.occupe is False and telephone.instantane() is None


async def test_decroche_sans_touche_n_acquitte_pas(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])

    await poster(hass, client, ident, evenement("call_established"))
    await poster(hass, client, ident, evenement("dtmf_digit", digit="2"))
    await poster(hass, client, ident, evenement("call_disconnected"))
    assert rappels.touches == []
    assert rappels.issues == [("k1", "a", "sans_touche")]
    assert telephone.occupe is False


async def test_pas_de_reponse(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])

    await poster(hass, client, ident, evenement("ring_timeout"))
    assert rappels.issues == [("k1", "a", "sans_reponse")]
    # Ligne libérée : l'appel suivant part.
    assert commandes(stdin) == [("dial", sip(NUMERO_A)), ("dial", sip(NUMERO_B))]
    assert telephone.instantane() == {"numero": NUMERO_B, "cle": "k1", "contact": "b"}
    # Un call_disconnected tardif du premier appel (webhook global) n'y change rien.
    await poster(hass, client, GLOBAL, evenement("call_disconnected"))
    assert rappels.issues == [("k1", "a", "sans_reponse")]
    assert telephone.occupe is True


# --- File d'appels -------------------------------------------------------------


async def test_file_un_seul_appel_et_priorite(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    # Priorités du moteur : contrainte 0, panique 1, intrusion 2, incendie 3, fuite 4.
    telephone.appeler("fuite", "a", NUMERO_A, "Fuite", 4)
    await hass.async_block_till_done()
    telephone.appeler("fuite", "b", NUMERO_B, "Fuite", 4)
    telephone.appeler("contrainte", "c", NUMERO_C, "Contrainte", 0)
    await hass.async_block_till_done()
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]  # un seul appel à la fois

    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_disconnected", 1))
    # La contrainte passe devant la fuite arrivée avant elle.
    assert commandes(stdin)[1:] == [("dial", sip(NUMERO_C))]
    assert stdin[1].data["input"]["menu"]["message"] == "Contrainte"

    await poster(hass, client, webhook_appel(stdin[1]), evenement("call_disconnected", 2))
    assert commandes(stdin)[2:] == [("dial", sip(NUMERO_B))]
    await poster(hass, client, webhook_appel(stdin[2]), evenement("call_disconnected", 3))
    assert len(stdin) == 3 and telephone.occupe is False
    assert [i[:2] for i in rappels.issues] == [("fuite", "a"), ("contrainte", "c"), ("fuite", "b")]


async def test_meme_priorite_ordre_d_arrivee(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k0", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    telephone.appeler("k2", "c", NUMERO_C, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_disconnected", 1))
    await poster(hass, client, webhook_appel(stdin[1]), evenement("call_disconnected", 2))
    assert commandes(stdin) == [
        ("dial", sip(NUMERO_A)),
        ("dial", sip(NUMERO_B)),
        ("dial", sip(NUMERO_C)),
    ]


# --- Raccrochage de sécurité ---------------------------------------------------


async def test_raccrochage_securite(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()

    await avancer(hass, freezer, 89)
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]
    await avancer(hass, freezer, 1)  # sonnerie 30 s + durée maximale 60 s
    # Le hangup part avant l'appel suivant (même numéro possible).
    assert commandes(stdin) == [
        ("dial", sip(NUMERO_A)),
        ("hangup", sip(NUMERO_A)),
        ("dial", sip(NUMERO_B)),
    ]
    assert stdin[1].data == {
        "addon": SLUG,
        "input": {"command": "hangup", "number": sip(NUMERO_A)},
    }
    # Jamais décroché : pas de réponse.
    assert rappels.issues == [("k1", "a", "sans_reponse")]
    assert telephone.instantane() == {"numero": NUMERO_B, "cle": "k1", "contact": "b"}
    # Le journal ne cite jamais un numéro en clair.
    ((message, cle),) = rappels.journal
    assert cle == "k1" and "Raccrochage de sécurité" in message
    assert NUMERO_A not in message and message.endswith("01")
    # La fin tardive du premier appel (jamais vu) n'est pas prise pour celle de B.
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 40, NUMERO_B))
    assert len(rappels.issues) == 1 and telephone.occupe is True


async def test_raccrochage_securite_apres_decroche(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels, sonnerie=20, duree_max=40)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_established"))
    await avancer(hass, freezer, 60)
    assert commandes(stdin)[-1] == ("hangup", sip(NUMERO_A))
    assert rappels.issues == [("k1", "a", "sans_touche")]
    assert telephone.occupe is False


async def test_raccrochage_securite_apres_touche_1(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("dtmf_digit", digit="1"))
    await avancer(hass, freezer, 90)
    assert commandes(stdin)[-1] == ("hangup", sip(NUMERO_A))
    assert rappels.issues == [("k1", "a", "acquitte")]  # une seule issue
    assert telephone.occupe is False


async def test_aucune_minuterie_apres_l_appel(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_disconnected"))
    await avancer(hass, freezer, 200)
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]
    assert telephone.occupe is False


# --- Annulation ----------------------------------------------------------------


async def test_annulation_retire_de_la_file(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    telephone.appeler("k2", "c", NUMERO_C, "m", 2)
    telephone.appeler("k3", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()

    telephone.annuler("k2", "b")  # seulement B pour k2
    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_disconnected", 1))
    assert commandes(stdin)[1:] == [("dial", sip(NUMERO_C))]

    telephone.annuler("k3")  # tous les appels de k3
    await poster(hass, client, webhook_appel(stdin[1]), evenement("call_disconnected", 2))
    assert len(stdin) == 2 and telephone.occupe is False


async def test_annulation_raccroche_l_appel_en_cours(hass, stdin, rappels, client):
    """Un auteur de contrainte en cours d'appel : raccroché aussitôt."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 0)
    telephone.appeler("k1", "b", NUMERO_B, "m", 0)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])

    telephone.annuler("k1", "a")
    await hass.async_block_till_done()
    assert commandes(stdin) == [
        ("dial", sip(NUMERO_A)),
        ("hangup", sip(NUMERO_A)),
        ("dial", sip(NUMERO_B)),
    ]
    assert rappels.issues == []  # retiré, pas d'issue (jamais re-entrant)
    # Ses événements tardifs ne touchent plus à rien : ni sur son webhook…
    await poster(hass, client, ident, evenement("dtmf_digit", digit="1"))
    # … ni sur le global, où son identifiant n'a jamais été vu.
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 21))
    assert rappels.ordre == []
    assert telephone.occupe is True and telephone.instantane()["contact"] == "b"
    # Le webhook de B le lie à son identifiant ; le global suit cet identifiant.
    await poster(hass, client, webhook_appel(stdin[2]), evenement("call_established", 22))
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 22, None, digit="1"))
    assert rappels.touches == [("k1", "b")]


async def test_annulation_ne_coupe_pas_l_au_revoir(hass, stdin, rappels, client):
    """Touche 1 : l'acquittement annule les appels de l'alerte, mais l'appel
    en cours finit son message d'au revoir."""
    telephone = await demarre(hass, rappels)
    rappels.touche = lambda cle, c: telephone.annuler(cle)  # comme l'Alerteur
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("dtmf_digit", digit="1"))
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]  # ni hangup, ni B
    assert telephone.occupe is True


# --- Corrélation, doublons -----------------------------------------------------


async def test_evenement_double_traite_une_fois(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])

    touche = evenement("dtmf_digit", digit="1")
    await poster(hass, client, ident, touche)
    await poster(hass, client, GLOBAL, touche)
    await poster(hass, client, ident, touche)  # ha-sip-ng qui réessaie
    assert rappels.touches == [("k1", "a")]
    assert rappels.issues == [("k1", "a", "acquitte")]

    fin = evenement("call_disconnected")
    await poster(hass, client, GLOBAL, fin)
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    assert telephone.instantane()["contact"] == "b"
    # Le même call_disconnected, en retard sur le webhook de l'appel : ignoré.
    await poster(hass, client, ident, fin)
    await poster(hass, client, GLOBAL, fin)
    assert telephone.occupe is True and len(rappels.ordre) == 2


async def test_global_seul_route_vers_l_appel_en_cours(hass, stdin, rappels, client):
    """Repli : ``webhook_to_call`` non honoré, tout arrive sur le global."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("call_established", 9))
    # Un événement d'un autre appel sortant (autre call_id) : ignoré.
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 4, digit="1"))
    assert rappels.ordre == []
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 9, digit="1"))
    assert rappels.touches == [("k1", "a")]
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 9))
    assert telephone.occupe is False


@pytest.mark.parametrize(
    "champ, valeur",
    [
        ("parsed_remote_uri", "sip:+33600000001@sip.example.net"),
        ("parsed_remote_uri", "0600000001"),
        ("parsed_caller", "0033600000001"),
        ("remote_uri", "<sip:0033600000001@192.168.1.10:5060>"),
    ],
)
async def test_global_numero_distant_formes(hass, stdin, rappels, client, champ, valeur):
    """Les 9 derniers chiffres du numéro distant suffisent (0033, +33, 0)."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    donnees = evenement("dtmf_digit", 9, None, digit="1") | {champ: valeur}
    await poster(hass, client, GLOBAL, donnees)
    assert rappels.touches == [("k1", "a")]


async def test_global_autre_numero_ignore(hass, stdin, rappels, client):
    """Un appel sortant étranger (autre automatisation, ancien appel resté
    actif) ne libère pas l'appel en cours et n'acquitte rien."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 50, NUMERO_C))
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 50, NUMERO_C, digit="1"))
    assert rappels.ordre == []
    assert telephone.instantane()["contact"] == "a"
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]
    # Le vrai appel est ensuite lié normalement.
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 51, NUMERO_A, digit="1"))
    assert rappels.touches == [("k1", "a")]


async def test_global_sans_numero_ignore(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 60, None))
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 60, "", digit="1"))
    assert rappels.ordre == [] and telephone.occupe is True


async def test_global_sans_call_id_ignore(hass, stdin, rappels, client):
    """Sans ``call_id``, un événement global n'est rattaché à aucun appel."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    for nom, extra in (("call_established", {}), ("dtmf_digit", {"digit": "1"})):
        donnees = evenement(nom, **extra)
        del donnees["call_id"]
        await poster(hass, client, GLOBAL, donnees)
    assert rappels.ordre == [] and telephone.occupe is True


async def test_global_rappel_du_meme_numero_adopte(hass, stdin, rappels, client):
    """Un second appel vers le même numéro garde le même ``internal_id`` (l'URI
    appelée) mais reçoit un autre ``call_id`` : le global le lie."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("call_established", 7))
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 7))
    assert rappels.issues == [("k1", "a", "sans_touche")]

    telephone.appeler("k2", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 7, dialogue="appel-7b", digit="1"))
    assert rappels.touches == [("k2", "a")]


async def test_evenement_tardif_n_acquitte_pas_l_appel_suivant(hass, stdin, rappels, client):
    """Le second appel vers le même numéro est lié par son propre webhook ; une
    touche 1 tardive du premier (même ``internal_id``, ancien ``call_id``)
    arrivée sur le global n'acquitte pas la nouvelle alerte."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("call_established", 7))
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 7))

    telephone.appeler("k2", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    second = webhook_appel(stdin[-1])
    await poster(hass, client, second, evenement("call_established", 7, dialogue="appel-7b"))
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 7, digit="1"))
    assert rappels.touches == [] and telephone.instantane()["cle"] == "k2"
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 7, dialogue="appel-7b", digit="1"))
    assert rappels.touches == [("k2", "a")]


async def test_evenement_entrant_non_route(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    entrant = evenement("dtmf_digit", 3, digit="1") | {"call_direction": "incoming"}
    await poster(hass, client, GLOBAL, entrant)
    fin = evenement("call_disconnected", 3) | {"call_direction": "incoming"}
    await poster(hass, client, GLOBAL, fin)
    assert rappels.ordre == [] and telephone.occupe is True


async def test_charge_illisible_ignoree(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    reponse = await client.post(f"/api/webhook/{webhook_appel(stdin[0])}", data="pas du json")
    assert reponse.status == 200
    reponse = await client.post(f"/api/webhook/{GLOBAL}", json=["liste"])
    assert reponse.status == 200
    await hass.async_block_till_done()
    assert rappels.ordre == [] and telephone.occupe is True


# --- Démarrage, arrêt ----------------------------------------------------------


async def test_redemarrage_pendant_appel(hass, freezer, stdin, rappels, client):
    telephone = nouveau(hass, rappels)
    # Une alerte demandée avant la fin du démarrage attend dans la file.
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    assert stdin == []

    await telephone.async_demarrer({"numero": NUMERO_A, "cle": "k1", "contact": "a"})
    await hass.async_block_till_done()
    # L'appel noté en cours est raccroché, puis la file reprend.
    assert commandes(stdin) == [("hangup", sip(NUMERO_A)), ("dial", sip(NUMERO_B))]
    assert rappels.issues == []
    ((message, cle),) = rappels.journal
    assert cle == "k1" and NUMERO_A not in message
    # La fin de l'appel raccroché arrive sur le global : elle ne libère pas B,
    # même si son numéro distant ressemblait à celui de B.
    await poster(hass, client, GLOBAL, evenement("call_disconnected", 30, NUMERO_B))
    assert rappels.ordre == [] and telephone.occupe is True
    # Passé ce délai, le global seul lie de nouveau l'appel en cours.
    await avancer(hass, freezer, 20)
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 31, NUMERO_B, digit="1"))
    assert rappels.touches == [("k2", "b")]


async def test_redemarrage_journal_en_erreur_file_reprise(hass, stdin, rappels):
    telephone = nouveau(hass, rappels)

    def journal_en_erreur(message: str, cle: str) -> None:
        raise RuntimeError("journal")

    telephone._journaliser = journal_en_erreur
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    with pytest.raises(RuntimeError):
        await telephone.async_demarrer({"numero": NUMERO_A, "cle": "k1", "contact": "a"})
    await hass.async_block_till_done()
    assert commandes(stdin) == [("hangup", sip(NUMERO_A)), ("dial", sip(NUMERO_B))]


async def test_redemarrage_ligne_libre(hass, stdin, rappels):
    telephone = await demarre(hass, rappels, {"numero": NUMERO_A, "cle": "k1", "contact": "a"})
    assert commandes(stdin) == [("hangup", sip(NUMERO_A))]
    assert telephone.occupe is False and telephone.instantane() is None


@pytest.mark.parametrize("appel_en_cours", [None, {}, {"numero": 12}, {"cle": "k1"}, "x"])
async def test_redemarrage_sans_appel_valide(hass, stdin, rappels, appel_en_cours):
    telephone = await demarre(hass, rappels, appel_en_cours)
    assert stdin == [] and telephone.occupe is False


async def test_redemarrage_hangup_en_echec(hass, rappels):
    """L'app injoignable au démarrage : rien ne casse ; « raccrochage
    impossible » inscrit (sans numéro en clair), pas « raccroché », et la file
    repart."""
    assert await async_setup_component(hass, "webhook", {})
    telephone = nouveau(hass, rappels)
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    await telephone.async_demarrer({"numero": NUMERO_A, "cle": "k1", "contact": "a"})
    await hass.async_block_till_done()
    ((message, cle),) = rappels.journal
    assert cle == "k1"
    assert message == "Appel interrompu par le redémarrage, raccrochage impossible (•••••••••••01)"
    assert NUMERO_A not in message and NUMERO_A[-9:] not in message
    # La file est repartie : l'appel de B a été tenté (en échec lui aussi).
    assert rappels.issues == [("k2", "b", "echec")]
    assert telephone.occupe is False


async def test_redemarrage_hangup_reussi_inscrit_raccroche(hass, stdin, rappels):
    await demarre(hass, rappels, {"numero": NUMERO_A, "cle": "k1", "contact": "a"})
    assert rappels.journal == [
        ("Appel interrompu par le redémarrage, raccroché (•••••••••••01)", "k1")
    ]


async def test_entrant_persiste_puis_raccroche_au_redemarrage(hass, stdin, rappels, client):
    """Un appel entrant décroché figure dans l'instantané (son internal_id et
    son call_id) ; si son raccrochage à l'arrêt échoue, il reçoit un hangup au
    démarrage suivant, avant que la file parte."""
    changements: list[int] = []
    telephone = await demarre(hass, rappels, sur_changement=lambda: changements.append(1))
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))
    assert telephone.instantane() == {"entrant": 12, "dialogue": "entrant-12"} and changements
    with patch.object(telephone, "_async_commande", AsyncMock(return_value=False)):
        await telephone.async_arreter()
    instantane = telephone.instantane()
    assert instantane == {"entrant": 12, "dialogue": "entrant-12"}

    autres = Rappels()
    second = nouveau(hass, autres)
    second.appeler("k2", "b", NUMERO_B, "m", 2)
    await second.async_demarrer(instantane)
    await hass.async_block_till_done()
    assert commandes(stdin)[1:] == [("hangup", 12), ("dial", sip(NUMERO_B))]
    assert autres.journal == [("Appel entrant interrompu par le redémarrage, raccroché", None)]
    # Un incoming_call tardif de cet appel n'est pas décroché de nouveau.
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))
    assert [c for c in commandes(stdin) if c[0] == "answer"] == [("answer", 12)]


async def test_entrant_fini_plus_dans_l_instantane(hass, stdin, rappels, client):
    changements: list[int] = []
    telephone = await demarre(hass, rappels, sur_changement=lambda: changements.append(1))
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    avant = len(changements)
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert telephone.instantane() is None and len(changements) > avant


@pytest.mark.parametrize("entrant_", [True, None, 1.5, [12]])
async def test_redemarrage_entrant_illisible_ignore(hass, stdin, rappels, entrant_):
    await demarre(hass, rappels, {"entrant": entrant_})
    assert stdin == [] and rappels.journal == []


async def test_redemarrage_entrant_hangup_en_echec(hass, rappels):
    assert await async_setup_component(hass, "webhook", {})
    await demarre(hass, rappels, {"entrant": 12})
    assert rappels.journal == [
        ("Appel entrant interrompu par le redémarrage, raccrochage impossible", None)
    ]


async def test_arret_desenregistre_les_webhooks(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(stdin[0])
    await telephone.async_arreter()
    # L'appel en cours est raccroché tout de suite (une désactivation n'a pas
    # de démarrage suivant) : rien ne reste dans l'instantané.
    assert commandes(stdin) == [("dial", sip(NUMERO_A)), ("hangup", sip(NUMERO_A))]
    assert telephone.instantane() is None
    assert rappels.journal == [
        ("Appel interrompu par l'arrêt de l'intégration, raccroché (•••••••••••01)", "k1")
    ]
    await poster(hass, client, ident, evenement("dtmf_digit", digit="1"))
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", digit="1"))
    assert rappels.ordre == []

    # Rechargement : les mêmes webhooks s'enregistrent de nouveau.
    autres = Rappels()
    second = await demarre(hass, autres)
    second.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", 11, digit="1"))
    assert autres.touches == [("k1", "a")]


async def test_arret_annule_le_raccrochage_de_securite(hass, freezer, stdin, rappels):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await telephone.async_arreter()
    await avancer(hass, freezer, 120)
    # Le seul hangup est celui de l'arrêt.
    assert commandes(stdin) == [("dial", sip(NUMERO_A)), ("hangup", sip(NUMERO_A))]


async def test_arret_raccrochage_en_echec_garde_l_instantane(hass, stdin, rappels):
    """Raccrochage refusé à l'arrêt : l'appel reste dans l'instantané (raccroché
    au prochain démarrage), sans entrée « raccroché »."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    with patch.object(telephone, "_async_commande", AsyncMock(return_value=False)):
        await telephone.async_arreter()
    assert telephone.instantane() == {"numero": NUMERO_A, "cle": "k1", "contact": "a"}
    assert rappels.journal == []


async def test_arret_raccrochage_trop_lent_garde_l_instantane(hass, stdin, rappels):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()

    async def lente(_donnees):
        await asyncio.sleep(3600)

    with (
        patch.object(telephone, "_async_commande", lente),
        patch("custom_components.alarm_management.ha_sip.DELAI_RACCROCHAGE_ARRET", 0.01),
    ):
        await telephone.async_arreter()
    assert telephone.instantane() == {"numero": NUMERO_A, "cle": "k1", "contact": "a"}


async def test_arret_dial_pas_encore_parti_ne_part_plus(hass, stdin, rappels):
    """Un dial demandé juste avant l'arrêt ne part plus après le hangup."""
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await telephone.async_arreter()
    await hass.async_block_till_done()
    assert commandes(stdin) == [("hangup", sip(NUMERO_A))]
    assert rappels.issues == []


async def test_arret_deux_fois_un_seul_raccrochage(hass, stdin, rappels):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await telephone.async_arreter()
    await telephone.async_arreter()
    assert commandes(stdin) == [("dial", sip(NUMERO_A)), ("hangup", sip(NUMERO_A))]


async def test_sans_webhook_global(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels, webhook_global="")
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, evenement("dtmf_digit", digit="1"))
    assert rappels.ordre == []
    await poster(hass, client, webhook_appel(stdin[0]), evenement("dtmf_digit", digit="1"))
    assert rappels.touches == [("k1", "a")]


# --- Échec ---------------------------------------------------------------------


async def test_app_non_configuree_echec(hass, stdin, rappels):
    telephone = await demarre(hass, rappels, slug="")
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    # Jamais d'issue pendant appeler() : l'Alerteur est en plein lot d'effets.
    assert rappels.issues == []
    await hass.async_block_till_done()
    assert stdin == []
    assert rappels.issues == [("k1", "a", "echec")]
    assert telephone.occupe is False


async def test_service_absent_echec_puis_appel_suivant(hass, rappels):
    assert await async_setup_component(hass, "webhook", {})
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    assert rappels.issues == [("k1", "a", "echec"), ("k1", "b", "echec")]
    assert telephone.occupe is False


async def test_service_en_erreur_echec(hass, rappels):
    assert await async_setup_component(hass, "webhook", {})
    recus: list[ServiceCall] = []

    async def addon_stdin(appel: ServiceCall) -> None:
        recus.append(appel)
        if len(recus) == 1:
            raise HomeAssistantError("app arrêtée")

    hass.services.async_register("hassio", "addon_stdin", addon_stdin)
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k1", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    assert rappels.issues == [("k1", "a", "echec")]
    # Ligne libérée, appel suivant.
    assert commandes(recus) == [("dial", sip(NUMERO_A)), ("dial", sip(NUMERO_B))]
    assert telephone.instantane()["contact"] == "b"


# --- Raccrochage refusé par l'app --------------------------------------------------


def stdin_refusant(hass, refus: int) -> list[ServiceCall]:
    """``addon_stdin`` qui refuse les ``refus`` premiers ``hangup``."""
    recus: list[ServiceCall] = []
    restant = [refus]

    async def addon_stdin(appel: ServiceCall) -> None:
        recus.append(appel)
        if appel.data["input"]["command"] == "hangup" and restant[0] > 0:
            restant[0] -= 1
            raise HomeAssistantError("app injoignable")

    hass.services.async_register("hassio", "addon_stdin", addon_stdin)
    return recus


async def test_tentative_rendue_avec_l_issue(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2, tentative=5)
    await hass.async_block_till_done()
    await poster(hass, client, webhook_appel(stdin[0]), evenement("ring_timeout"))
    assert rappels.issues == [("k1", "a", "sans_reponse")]
    assert rappels.tentatives == [5]


async def test_raccrochage_refuse_puis_accepte_ligne_gardee(hass, freezer, rappels):
    """Annulation dont le hangup est refusé : la ligne reste prise (pas de dial
    suivant), le hangup est retenté 15 s plus tard ; accepté, l'appel suivant part."""
    assert await async_setup_component(hass, "webhook", {})
    recus = stdin_refusant(hass, 1)
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    telephone.appeler("k2", "b", NUMERO_B, "m", 2)
    await hass.async_block_till_done()
    telephone.annuler("k1", "a")
    await hass.async_block_till_done()
    assert commandes(recus) == [("dial", sip(NUMERO_A)), ("hangup", sip(NUMERO_A))]
    assert telephone.instantane()["contact"] == "a"
    await avancer(hass, freezer, 15)
    assert commandes(recus)[2:] == [("hangup", sip(NUMERO_A)), ("dial", sip(NUMERO_B))]
    assert telephone.instantane() == {"numero": NUMERO_B, "cle": "k2", "contact": "b"}
    assert rappels.issues == []


async def test_raccrochage_impossible_garde_l_appel_pour_le_redemarrage(
    hass, freezer, rappels
):
    """Trois refus : la ligne est libérée (la cascade continue), le journal dit
    « raccrochage impossible », et l'appel reste dans l'instantané pour être
    raccroché au démarrage suivant."""
    assert await async_setup_component(hass, "webhook", {})
    recus = stdin_refusant(hass, 3)
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await avancer(hass, freezer, 90)  # raccrochage de sécurité
    assert rappels.issues == [("k1", "a", "sans_reponse")]
    await avancer(hass, freezer, 15)
    assert telephone.occupe is True
    await avancer(hass, freezer, 15)
    assert [c for c in commandes(recus) if c[0] == "hangup"] == [("hangup", sip(NUMERO_A))] * 3
    assert telephone.occupe is False
    assert rappels.journal[-1] == ("Raccrochage impossible de l'appel vers •••••••••••01", "k1")
    instantane = telephone.instantane()
    assert instantane == {"restes": [{"numero": NUMERO_A, "cle": "k1"}]}
    await telephone.async_arreter()

    autres = Rappels()
    second = nouveau(hass, autres)
    await second.async_demarrer(instantane)
    await hass.async_block_till_done()
    assert commandes(recus)[-1] == ("hangup", sip(NUMERO_A))
    assert autres.journal == [
        ("Appel interrompu par le redémarrage, raccroché (•••••••••••01)", "k1")
    ]
    assert second.instantane() is None


async def test_raccrochage_en_attente_fin_d_appel_libere_sans_issue(
    hass, freezer, rappels, client
):
    """Pendant un raccrochage refusé, la fin de l'appel libère la ligne ; une
    touche 1 n'acquitte pas l'alerte annulée et aucune issue n'est rendue."""
    assert await async_setup_component(hass, "webhook", {})
    recus = stdin_refusant(hass, 3)
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    ident = webhook_appel(recus[0])
    telephone.annuler("k1", "a")
    await hass.async_block_till_done()
    await poster(hass, client, ident, evenement("dtmf_digit", digit="1"))
    assert telephone.occupe is True
    await poster(hass, client, ident, evenement("call_disconnected"))
    assert telephone.occupe is False and rappels.ordre == []
    await avancer(hass, freezer, 60)
    assert [c for c in commandes(recus) if c[0] == "hangup"] == [("hangup", sip(NUMERO_A))]
    assert telephone.instantane() is None


async def test_entrant_raccrochage_de_securite_impossible(hass, freezer, rappels, client):
    assert await async_setup_component(hass, "webhook", {})
    recus = stdin_refusant(hass, 3)
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    await avancer(hass, freezer, 300)
    assert telephone.instantane() == {"entrant": 12, "dialogue": "entrant-12"}
    await avancer(hass, freezer, 15)
    await avancer(hass, freezer, 15)
    assert commandes(recus) == [("answer", 12)] + [("hangup", 12)] * 3
    assert telephone.instantane() == {"restes": [{"entrant": 12, "dialogue": "entrant-12"}]}
    assert rappels.journal[-1] == ("Raccrochage impossible de l'appel entrant de A", None)


# --- Appels entrants (menu en lecture seule) ------------------------------------


def commande_entrante(stdin: list[ServiceCall], rang: int = 0) -> ServiceCall:
    appel = stdin[rang]
    assert appel.data["input"]["command"] == "answer"
    return appel


async def test_entrant_connu_decroche_menu(hass, stdin, rappels, client):
    etats = iter(["Alarme arrêtée.", "Alarme en marche Absent."])
    telephone = await demarre(
        hass,
        rappels,
        texte_etat=lambda: next(etats),
        texte_informations=lambda: "Il fait beau.",
    )
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))

    (answer,) = stdin
    ident = answer.data["input"]["webhook_to_call"]["call_disconnected"]
    assert IDENTIFIANT.fullmatch(ident)
    assert answer.data == {
        "addon": SLUG,
        "input": {
            "command": "answer",
            "number": 12,
            "webhook_to_call": {"call_disconnected": ident},
            "menu": menu_entrant("Alarme arrêtée.", "Il fait beau."),
        },
    }
    # Journal en clair : un appel entrant ne relève d'aucune alerte.
    assert rappels.journal == [("Appel entrant de A", None)]
    assert rappels.ordre == []
    # L'appel entrant n'est pas un appel d'alerte, mais il est persisté (raccroché
    # au prochain démarrage) par son internal_id.
    assert telephone.occupe is False
    assert telephone.instantane() == {"entrant": 12, "dialogue": "entrant-12"}

    # Les textes sont lus à chaque décroché.
    await poster(hass, client, ident, entrant("call_disconnected", 12))
    await poster(hass, client, GLOBAL, entrant(internal_id=13, appelant=NUMERO_B))
    assert commande_entrante(stdin, 1).data["input"]["menu"]["choices"]["1"]["message"] == (
        "Alarme en marche Absent."
    )
    assert rappels.journal[-1] == ("Appel entrant de B", None)


@pytest.mark.parametrize(
    "enregistre", ["+33600000001", "+33 6 00 00 00 01", "0600000001", "0033600000001"]
)
async def test_entrant_formes_du_numero(hass, stdin, rappels, client, enregistre):
    """Le numéro de la personne, sous toutes ses formes, reconnaît l'appelant
    présenté en ``0033…`` (9 derniers chiffres)."""
    await demarre(hass, rappels, appelants=lambda: {enregistre: "A"})
    await poster(hass, client, GLOBAL, entrant(appelant=NUMERO_A))
    assert commandes(stdin) == [("answer", 12)]
    assert rappels.journal == [("Appel entrant de A", None)]


async def test_entrant_inconnu_refuse_numero_masque(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=20, appelant="0033611223399"))
    assert stdin == []
    assert rappels.journal == [("Appel entrant refusé (…99)", None)]
    # Le doublon du même appel n'est pas inscrit deux fois.
    await poster(hass, client, GLOBAL, entrant(internal_id=20, appelant="0033611223399"))
    assert len(rappels.journal) == 1
    # Numéro masqué par l'appelant : refusé aussi.
    await poster(hass, client, GLOBAL, entrant(internal_id=21, appelant=None))
    assert rappels.journal[-1] == ("Appel entrant refusé (numéro masqué)", None)
    # Sa fin ne libère rien et la ligne reste libre : l'alerte part aussitôt.
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 20, "0033611223399"))
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]


async def test_entrant_raccrochage_securite(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels, duree_entrant=120)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()

    await avancer(hass, freezer, 119)
    assert commandes(stdin) == [("answer", 12)]
    await avancer(hass, freezer, 1)
    # hangup de l'appel entrant : number = internal_id ; puis la file reprend.
    assert commandes(stdin) == [("answer", 12), ("hangup", 12), ("dial", sip(NUMERO_A))]
    assert stdin[1].data == {"addon": SLUG, "input": {"command": "hangup", "number": 12}}
    assert rappels.journal[-1] == ("Raccrochage de sécurité de l'appel entrant de A", None)
    assert rappels.ordre == []
    # Sa fin, tardive, ne libère pas l'appel d'alerte.
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert telephone.instantane()["contact"] == "a"


async def test_entrant_retarde_la_file(hass, freezer, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    ident = webhook_appel(stdin[0])
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    assert commandes(stdin) == [("answer", 12)]  # l'alerte attend la fin de l'appel entrant
    assert telephone.occupe is False

    # Touches et fin d'un autre appel entrant : la ligne reste prise.
    await poster(hass, client, GLOBAL, entrant("dtmf_digit", 12, digit="1"))
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 99, NUMERO_B))
    assert commandes(stdin) == [("answer", 12)]
    assert rappels.ordre == []  # le menu entrant n'acquitte rien

    await poster(hass, client, ident, entrant("call_disconnected", 12))
    assert commandes(stdin) == [("answer", 12), ("dial", sip(NUMERO_A))]
    # La même fin, en double sur le global : libérée une seule fois.
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert telephone.instantane()["contact"] == "a" and rappels.ordre == []
    # Plus de raccrochage de sécurité de l'appel entrant.
    await avancer(hass, freezer, 20)
    await poster(hass, client, webhook_appel(stdin[1]), evenement("call_established"))
    await avancer(hass, freezer, 290)
    assert ("hangup", 12) not in commandes(stdin)


async def test_entrant_fin_par_le_global(hass, stdin, rappels, client):
    """Repli : le ``webhook_to_call`` non honoré, la fin arrive sur le global."""
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert commandes(stdin) == [("answer", 12), ("dial", sip(NUMERO_A))]


async def test_entrant_pendant_appel_sortant_ignore(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_B))
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]
    assert rappels.journal == []
    # L'appel d'alerte continue normalement.
    await poster(hass, client, webhook_appel(stdin[0]), evenement("dtmf_digit", digit="1"))
    assert rappels.touches == [("k1", "a")]
    # Fin de l'appel d'alerte : l'appel entrant ignoré n'est pas décroché après
    # coup, même si son incoming_call revient.
    await poster(hass, client, webhook_appel(stdin[0]), evenement("call_disconnected"))
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_B))
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]
    assert telephone.occupe is False


async def test_entrant_pendant_appel_entrant_ignore(hass, stdin, rappels, client):
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))  # doublon
    await poster(hass, client, GLOBAL, entrant(internal_id=13, appelant=NUMERO_B))
    assert commandes(stdin) == [("answer", 12)]
    assert rappels.journal == [("Appel entrant de A", None)]
    # La fin du second, jamais décroché, ne libère pas le premier.
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 13, NUMERO_B))
    assert commandes(stdin) == [("answer", 12)]
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert commandes(stdin) == [("answer", 12), ("dial", sip(NUMERO_A))]
    # Un incoming_call tardif de l'appel fini n'est pas décroché de nouveau.
    await poster(hass, client, webhook_appel(stdin[1]), evenement("call_disconnected"))
    await poster(hass, client, GLOBAL, entrant(internal_id=12, appelant=NUMERO_A))
    assert commandes(stdin) == [("answer", 12), ("dial", sip(NUMERO_A))]


async def test_entrant_decroche_en_echec_libere_la_ligne(hass, rappels, client):
    recus: list[ServiceCall] = []

    async def addon_stdin(appel: ServiceCall) -> None:
        recus.append(appel)
        if len(recus) == 1:
            raise HomeAssistantError("app arrêtée")

    hass.services.async_register("hassio", "addon_stdin", addon_stdin)
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    telephone.appeler("k1", "a", NUMERO_A, "m", 2)
    await hass.async_block_till_done()
    # Le décroché a échoué : l'alerte n'attend pas le raccrochage de sécurité.
    assert commandes(recus) == [("answer", 12), ("dial", sip(NUMERO_A))]


async def test_entrant_sans_identifiant_ignore(hass, stdin, rappels, client):
    """Il faut l'``internal_id`` (pour ``answer``) et le ``call_id`` (pour la
    corrélation) : sans l'un ou l'autre, l'appel n'est pas décroché."""
    await demarre(hass, rappels)
    for champ in ("internal_id", "call_id"):
        donnees = entrant()
        del donnees[champ]
        await poster(hass, client, GLOBAL, donnees)
    assert stdin == [] and rappels.journal == []


async def test_entrant_rappel_du_meme_numero_decroche(hass, stdin, rappels, client):
    """L'appelant rappelle aussitôt : même ``internal_id`` (son URI), autre
    ``call_id`` : un nouvel appel, décroché, pas un doublon."""
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    await poster(hass, client, GLOBAL, entrant(internal_id=12))  # doublon tardif
    await poster(hass, client, GLOBAL, entrant(internal_id=12, dialogue="entrant-12b"))
    assert commandes(stdin) == [("answer", 12), ("answer", 12)]
    # La fin tardive du premier appel ne libère pas le second.
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 12))
    assert telephone.instantane() == {"entrant": 12, "dialogue": "entrant-12b"}


async def test_entrant_arret_avant_le_decroche(hass, stdin, rappels):
    """Un answer pas encore parti à l'arrêt ne part plus : seul le hangup part."""
    telephone = await demarre(hass, rappels)
    telephone._evenement_entrant(entrant(internal_id=12))
    await telephone.async_arreter()
    await hass.async_block_till_done()
    assert commandes(stdin) == [("hangup", 12)]


async def test_entrant_meme_identifiant_apres_le_delai(hass, freezer, stdin, rappels, client):
    """Passé le délai des doublons, un ``call_id`` déjà vu est oublié."""
    await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=1))
    await poster(hass, client, GLOBAL, entrant("call_disconnected", 1))
    await poster(hass, client, GLOBAL, entrant(internal_id=1))  # doublon tardif
    assert commandes(stdin) == [("answer", 1)]
    await avancer(hass, freezer, 61)
    await poster(hass, client, GLOBAL, entrant(internal_id=1, appelant=NUMERO_B))
    assert commandes(stdin) == [("answer", 1), ("answer", 1)]
    assert rappels.journal == [("Appel entrant de A", None), ("Appel entrant de B", None)]


async def test_entrant_arret_annule_le_raccrochage_de_securite(
    hass, freezer, stdin, rappels, client
):
    telephone = await demarre(hass, rappels)
    await poster(hass, client, GLOBAL, entrant(internal_id=12))
    await telephone.async_arreter()
    await avancer(hass, freezer, 400)
    # Le seul hangup est celui de l'arrêt.
    assert commandes(stdin) == [("answer", 12), ("hangup", 12)]
    assert rappels.journal[-1] == (
        "Appel entrant interrompu par l'arrêt de l'intégration, raccroché",
        None,
    )


# --- Branchement sur l'Alerteur --------------------------------------------------

OPTIONS_SIP = {
    "sip_app": SLUG,
    "sip_domaine": DOMAINE,
    "sip_webhook": GLOBAL,
}


async def preparer_sip(hass, freezer, *, telephone_b: str | None = NUMERO_B, **options):
    notifications = {
        nom: async_mock_service(hass, "notify", nom)
        for nom in ("mobile_app_a", "mobile_app_b", "secours")
    }
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass,
        capteur("baie", BAIE, "fenetre"),
        contact(
            "a",
            "A",
            rang=1,
            notify="notify.mobile_app_a",
            telephone=NUMERO_A,
            code=EMPREINTE_A,
            contrainte=EMPREINTE_CONTRAINTE_A,
        ),
        contact("b", "B", rang=2, notify="notify.mobile_app_b", telephone=telephone_b),
        secours="notify.secours",
        rodage=False,
        **(OPTIONS_SIP | options),
    )
    await stabiliser(hass, freezer)
    return entree, notifications


async def test_alerte_appelle_et_touche_1_acquitte(hass, freezer, hass_client_no_auth):
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    client = await hass_client_no_auth()
    acquittees = async_capture_events(hass, f"{DOMAIN}_alert_acknowledged")
    await declencher(hass, centrale)
    texte = f"Intrusion : Baie à {heure()}, alarme en Absent"

    await avancer(hass, freezer, 120)  # délai d'appel du premier rang
    (dial,) = stdin
    assert dial.data["input"]["number"] == sip(NUMERO_A)
    assert dial.data["input"]["menu"]["message"] == f"{texte}. Appuyez sur 1 pour acquitter."
    # L'appel en cours est persisté avec la centrale.
    cle = centrale.etat_public()["alertes"][0]["cle"]
    assert centrale._instantane()["appel"] == {"numero": NUMERO_A, "cle": cle, "contact": "a"}

    ident = webhook_appel(dial)
    await poster(hass, client, ident, evenement("call_established"))
    await poster(hass, client, ident, evenement("dtmf_digit", digit="1"))
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "touche")]
    assert centrale.etat_public()["alertes"] == []
    await poster(hass, client, ident, evenement("call_disconnected"))
    assert centrale._instantane()["appel"] is None


async def test_alerte_sans_reponse_inscrite(hass, freezer, hass_client_no_auth):
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    client = await hass_client_no_auth()
    await declencher(hass, centrale)
    await avancer(hass, freezer, 120)
    await poster(hass, client, webhook_appel(stdin[0]), evenement("ring_timeout"))
    assert [e for e in centrale.journal.lire() if e.message == "Appel de A : pas de réponse"]
    prevenus = centrale.etat_public()["alertes"][0]["prevenus"]
    assert next(p for p in prevenus if p["canal"] == "appel")["issue"] == "sans_reponse"


async def test_echec_ouvre_une_alerte_chaine(hass, freezer):
    entree, notifications = await preparer_sip(hass, freezer)  # hassio absent
    centrale = entree.runtime_data
    ouvertes = async_capture_events(hass, f"{DOMAIN}_alert_opened")
    await declencher(hass, centrale)
    await avancer(hass, freezer, 120)

    journal = centrale.journal.lire()
    assert [e for e in journal if e.message == "Appel de A : échec"]
    (impossible,) = [e for e in journal if e.message.startswith("Appel impossible vers A")]
    assert impossible.type == "appel"
    assert [e.data["categorie"] for e in ouvertes] == ["intrusion", "chaine"]
    assert notifications["secours"][-1].data["message"] == (
        "Chaîne d'alerte : app ha-sip-ng en échec (appel impossible vers A)"
    )
    # La cascade continue : B au rang 2 (appel en échec lui aussi, sans nouvelle chaîne).
    await avancer(hass, freezer, 60)
    assert len(notifications["mobile_app_b"]) == 1
    await avancer(hass, freezer, 120)
    assert len([e for e in centrale.journal.lire() if e.message == "Appel de B : échec"]) == 1
    assert [e.data["categorie"] for e in ouvertes] == ["intrusion", "chaine"]


async def test_contrainte_appels_masques_sans_chaine(hass, freezer):
    tous = async_capture_events(hass, f"{DOMAIN}_alert_opened")
    entree, notifications = await preparer_sip(hass, freezer)  # hassio absent : échec
    centrale = entree.runtime_data
    await centrale.async_acquitter(CONTRAINTE_A, "service")  # ouvre la contrainte
    await hass.async_block_till_done()
    assert [o["categorie"] for o in centrale.alerteur.ouvertes(publiques=False)] == [
        "contrainte"
    ]
    await avancer(hass, freezer, 120)  # appel de B (rang 2, seul destinataire)

    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert [e for e in masquees if e.message == "Appel de B : échec"]
    impossibles = [
        e
        for e in centrale.journal.lire(avec_masques=True)
        if e.message.startswith("Appel impossible")
    ]
    assert impossibles and all(e.masque and e.type == "appel" for e in impossibles)
    # Aucune alerte chaîne : elle trahirait la contrainte.
    assert tous == []
    assert notifications["secours"] == []
    visibles = " ".join(e.message for e in centrale.journal.lire())
    assert "Appel" not in visibles and NUMERO_B not in visibles


async def test_contrainte_raccrochage_masque(hass, freezer):
    async_mock_service(hass, "hassio", "addon_stdin")
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    await centrale.async_acquitter(CONTRAINTE_A, "service")
    await hass.async_block_till_done()
    await avancer(hass, freezer, 120)  # appel de B
    await avancer(hass, freezer, 90)  # raccrochage de sécurité
    tout = centrale.journal.lire(avec_masques=True)
    securite = [e for e in tout if "Raccrochage de sécurité" in e.message]
    assert securite and all(e.masque and e.type == "appel" and e.alerte for e in securite)
    assert not [e for e in centrale.journal.lire() if "Raccrochage" in e.message]


async def test_rechargement_pendant_appel_raccroche(hass, freezer):
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    await avancer(hass, freezer, 120)
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]

    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    # Raccroché, puis redemandé : l'appel interrompu n'a pas eu d'issue (§ 11).
    assert commandes(stdin) == [
        ("dial", sip(NUMERO_A)),
        ("hangup", sip(NUMERO_A)),
        ("dial", sip(NUMERO_A)),
    ]
    assert entree.runtime_data._instantane()["appel"]["contact"] == "a"
    # La cascade reprend : B au rang 2, appelé 120 s après sa notification
    # (l'appel redemandé de A finit à son raccrochage de sécurité).
    await avancer(hass, freezer, 60)  # t0 + 180 s : notification de B
    await avancer(hass, freezer, 30)  # t0 + 210 s : raccrochage de sécurité de A
    assert commandes(stdin)[-1] == ("hangup", sip(NUMERO_A))
    await avancer(hass, freezer, 90)  # t0 + 300 s : appel de B
    assert commandes(stdin)[-1] == ("dial", sip(NUMERO_B))


async def test_rechargement_appels_en_file_redemandes(hass, freezer, hass_client_no_auth):
    """Spec § 11 : la cascade reprend où elle en était ; les appels du rang en
    cours demandés sans issue (en cours ou en file) sont redemandés."""
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    for nom in ("mobile_app_a", "mobile_app_c"):
        async_mock_service(hass, "notify", nom)
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass,
        capteur("baie", BAIE, "fenetre"),
        contact("a", "A", rang=1, notify="notify.mobile_app_a", telephone=NUMERO_A),
        contact("c", "C", rang=1, notify="notify.mobile_app_c", telephone=NUMERO_C),
        rodage=False,
        **OPTIONS_SIP,
    )
    await stabiliser(hass, freezer)
    client = await hass_client_no_auth()
    await declencher(hass, entree.runtime_data)
    await avancer(hass, freezer, 120)  # A appelé, C en file
    assert commandes(stdin) == [("dial", sip(NUMERO_A))]

    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    # L'appel en cours est raccroché, puis redemandé ; C attend son tour.
    assert commandes(stdin)[1:] == [("hangup", sip(NUMERO_A)), ("dial", sip(NUMERO_A))]
    await poster(hass, client, webhook_appel(stdin[-1]), evenement("call_disconnected", 8))
    assert commandes(stdin)[-1] == ("dial", sip(NUMERO_C))
    # Une seule entrée d'appel par personne : l'issue vient sur celle d'avant.
    prevenus = entree.runtime_data.etat_public()["alertes"][0]["prevenus"]
    appels = [(p["contact"], p["issue"]) for p in prevenus if p["canal"] == "appel"]
    assert appels == [("a", "sans_touche"), ("c", None)]


async def test_sans_app_telephone_non_configure(hass, freezer):
    """App, domaine ou webhook absent : pas de téléphone (chemin existant)."""
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass,
        capteur("baie", BAIE, "fenetre"),
        contact("a", "A", rang=1, notify=None, telephone=NUMERO_A),
        sip_app=SLUG,
        sip_domaine=DOMAINE,
        sip_webhook="",
        rodage=False,
    )
    await stabiliser(hass, freezer)
    assert entree.runtime_data.alerteur.telephone is None
    await declencher(hass, entree.runtime_data)
    await hass.async_block_till_done()
    assert stdin == []
    assert [
        e for e in entree.runtime_data.journal.lire() if "téléphone non configuré" in e.message
    ]


# --- Menu entrant branché sur l'Alerteur ----------------------------------------


async def test_informations_modele_rendu(hass, freezer, hass_client_no_auth):
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    entree, _ = await preparer_sip(
        hass, freezer, informations_mode="expert", informations="Il fait {{ 19 + 1 }} degrés."
    )
    centrale = entree.runtime_data
    client = await hass_client_no_auth()
    await poster(hass, client, GLOBAL, entrant(appelant=NUMERO_B))

    menu = commande_entrante(stdin).data["input"]["menu"]
    assert menu == menu_entrant(centrale.alerteur.texte_etat(), "Il fait 20 degrés.")
    assert menu["choices"]["1"]["message"].startswith("Alarme arrêtée.")
    # Entrée en clair, rattachée à aucune alerte.
    (inscrite,) = [e for e in centrale.journal.lire() if e.message == "Appel entrant de B"]
    assert inscrite.type == "appel" and not inscrite.masque and inscrite.alerte is None


async def test_informations_vides(hass, freezer):
    entree, _ = await preparer_sip(hass, freezer, informations_mode="expert", informations="  ")
    assert entree.runtime_data.alerteur.texte_informations() == "Aucune information configurée."


async def test_informations_en_lignes(hass, freezer):
    hass.states.async_set("sensor.soc", "42")
    entree, _ = await preparer_sip(
        hass,
        freezer,
        informations_mode="lignes",
        informations_lignes=[
            {"entite": "sensor.soc", "phrase": "Batteries à {valeur} pour cent."}
        ],
    )
    assert entree.runtime_data.alerteur.texte_informations() == "Batteries à 42 pour cent."


async def test_informations_lignes_vides(hass, freezer):
    entree, _ = await preparer_sip(
        hass, freezer, informations_mode="lignes", informations_lignes=[]
    )
    assert entree.runtime_data.alerteur.texte_informations() == "Aucune information configurée."


@pytest.mark.parametrize("modele", ["Il fait {{ 19 + }} degrés.", "{{ 1 / 0 }}"])
async def test_informations_modele_en_erreur(hass, freezer, caplog, modele):
    entree, _ = await preparer_sip(hass, freezer, informations_mode="expert", informations=modele)
    assert entree.runtime_data.alerteur.texte_informations() == "Informations indisponibles."
    assert "Informations du menu entrant indisponibles" in caplog.text


async def test_menu_entrant_modele_en_erreur_decroche_quand_meme(
    hass, freezer, hass_client_no_auth
):
    stdin = async_mock_service(hass, "hassio", "addon_stdin")
    await preparer_sip(hass, freezer, informations_mode="expert", informations="{{ 1 / 0 }}")
    client = await hass_client_no_auth()
    await poster(hass, client, GLOBAL, entrant(appelant=NUMERO_A))
    choix = commande_entrante(stdin).data["input"]["menu"]["choices"]
    assert choix["5"]["message"] == "Informations indisponibles."


async def test_texte_etat_sans_dernier_evenement(hass, freezer):
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    assert centrale.etat_public()["dernier_evenement"] is None
    assert centrale.alerteur.texte_etat() == "Alarme arrêtée."


async def test_texte_etat_marche_et_dernier_evenement(hass, freezer):
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.ABSENT, code=None, source="panneau", sans_delai=True)
    await hass.async_block_till_done()
    assert centrale.alerteur.texte_etat() == (
        f"Alarme en marche Absent. Dernier événement : Marche Absent à {heure()}."
    )


async def test_texte_etat_jamais_une_contrainte(hass, freezer):
    entree, _ = await preparer_sip(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.ABSENT, code=None, source="panneau", sans_delai=True)
    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()
    assert [o["categorie"] for o in centrale.alerteur.ouvertes(publiques=False)] == [
        "contrainte"
    ]
    texte = centrale.alerteur.texte_etat()
    assert texte == f"Alarme arrêtée. Dernier événement : Arrêt par A à {heure()}."
    assert "contrainte" not in texte.lower() and "silencieuse" not in texte.lower()


async def test_appelants_personnes_avec_telephone(hass, freezer):
    entree, _ = await preparer_sip(hass, freezer, telephone_b=None)
    assert entree.runtime_data.alerteur.appelants() == {NUMERO_A: "A"}
