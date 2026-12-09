"""Tests de l'Alerteur : alertes branchées sur la centrale (notifications,
secours, boutons, acquittement, contrainte, rechargement)."""
from __future__ import annotations

import asyncio
import json

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import HomeAssistantError, ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_mock_service,
)

from custom_components.alarm_management.codes import hacher
from custom_components.alarm_management.const import DOMAIN
from custom_components.alarm_management.machine import Etat, Mode
from test_centrale import (
    BAIE,
    CODE_A,
    CODE_FAUX,
    CONTRAINTE_A,
    EMPREINTE_A,
    EMPREINTE_B,
    EMPREINTE_CONTRAINTE_A,
    avancer,
    capteur,
    capturer_tout,
    installer,
    personne,
    stabiliser,
    telecommande,
    traces,
)

TELECOMMANDE = "event.telecommande_entree"
REPOS = "2026-01-01T00:00:00.000+00:00"
ACTION = "mobile_app_notification_action"


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


# --- Outils ---------------------------------------------------------------------


def contact(
    ident: str,
    nom: str,
    *,
    rang: int,
    notify: str | None,
    telephone: str | None = None,
    code: str | None = None,
    contrainte: str | None = None,
) -> dict:
    sous = personne(ident, nom, code, contrainte)
    sous["data"].update(
        notify=notify, telephone=telephone, rang=rang, canaux=["notification", "appel"]
    )
    return sous


def heure() -> str:
    return dt_util.as_local(dt_util.utcnow()).strftime("%H:%M")


async def preparer(
    hass, freezer, *autres: dict, notify_a: str = "notify.mobile_app_a", rodage: bool = False
):
    """A (rang 1, notification, téléphone, codes), B (rang 2), baie, secours."""
    services = {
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
            notify=notify_a,
            telephone="0033600000001",
            code=EMPREINTE_A,
            contrainte=EMPREINTE_CONTRAINTE_A,
        ),
        contact("b", "B", rang=2, notify="notify.mobile_app_b", code=EMPREINTE_B),
        *autres,
        rodage=rodage,
        secours="notify.secours",
    )
    await stabiliser(hass, freezer)
    return entree, services


async def declencher(hass, centrale) -> None:
    assert await centrale.async_armer(
        Mode.ABSENT, code=None, source="panneau", sans_delai=True
    )
    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.DECLENCHEE


def messages(appels) -> list[str]:
    return [a.data["message"] for a in appels]


# --- Déclenchement --------------------------------------------------------------


async def test_declenchement_notifie_et_secours(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    ouvertes = async_capture_events(hass, f"{DOMAIN}_alert_opened")
    await declencher(hass, centrale)
    texte = f"Intrusion : Baie à {heure()}, alarme en Absent"

    assert len(ouvertes) == 1
    cle = ouvertes[0].data["cle"]
    assert ouvertes[0].data["categorie"] == "intrusion"
    assert ouvertes[0].data["message"] == texte

    (appel,) = services["mobile_app_a"]
    assert appel.data["title"] == "Intrusion"
    assert appel.data["message"] == texte
    donnees = appel.data["data"]
    assert donnees["tag"] == f"alarm_management_{cle}"
    assert donnees["push"]["interruption-level"] == "critical"
    assert donnees["push"]["sound"] == {"name": "default", "critical": 1, "volume": 1.0}
    assert donnees["actions"] == [
        {"action": f"ALARM_MANAGEMENT_ACK_{cle}_a", "title": "Acquitter"}
    ]
    assert messages(services["secours"]) == [texte]
    assert services["mobile_app_b"] == []  # rang 2 : après le délai

    publiques = centrale.etat_public()["alertes"]
    assert [a["cle"] for a in publiques] == [cle]


async def test_envois_d_un_service_dans_l_ordre(hass, freezer):
    """La fin d'alerte (même tag) ne passe jamais avant la notification
    critique qu'elle remplace, même si celle-ci est lente."""
    entree, _ = await preparer(hass, freezer)
    alerteur = entree.runtime_data.alerteur
    recus: list[str] = []

    async def lent(appel) -> None:
        if appel.data["message"] == "critique":
            for _ in range(10):  # lente : cède la boucle (horloge figée par freezer)
                await asyncio.sleep(0)
        recus.append(appel.data["message"])

    hass.services.async_register("notify", "ordre", lent)
    alerteur._lancer("ordre", {"message": "critique"}, "échec", "k", False)
    alerteur._lancer("ordre", {"message": "fin"}, "échec", "k", False)
    await hass.async_block_till_done()
    assert recus == ["critique", "fin"]


async def test_notification_en_attente_jamais_vers_un_auteur_de_la_contrainte(hass, freezer):
    """Une notification de la contrainte attend le verrou de son service ; son
    destinataire saisit entre-temps son propre code sous contrainte : il en
    devient auteur, la notification ne part pas. Les autres la reçoivent."""
    services_c = async_mock_service(hass, "notify", "mobile_app_c")
    entree, services = await preparer(
        hass,
        freezer,
        contact(
            "c", "C", rang=2, notify="notify.mobile_app_c",
            code=hacher("26481937"), contrainte=hacher("64193728"),
        ),
    )
    centrale = entree.runtime_data
    alerteur = centrale.alerteur
    assert await centrale.async_acquitter(CONTRAINTE_A, "test") is False
    await hass.async_block_till_done()
    (cle,) = [o["cle"] for o in alerteur.ouvertes(publiques=False)]

    verrou = alerteur._verrous_envoi.setdefault("mobile_app_c", asyncio.Lock())
    await verrou.acquire()  # un envoi précédent vers C est en cours
    alerteur._lancer(
        "mobile_app_c", {"message": "envoi en attente"}, "échec", cle, True, contact="c"
    )
    alerteur._lancer(
        "mobile_app_b", {"message": "envoi en attente"}, "échec", cle, True, contact="b"
    )
    # C sous contrainte : même réponse que son code normal (qui fermerait celle de A).
    assert await centrale.async_acquitter("64193728", "test") is True
    assert alerteur._alertes.auteur_de(cle, "c")
    verrou.release()
    await hass.async_block_till_done()
    assert "envoi en attente" not in messages(services_c)
    assert messages(services["mobile_app_b"]).count("envoi en attente") == 1


async def test_echec_tardif_apres_fermeture_de_la_contrainte_visible(hass, freezer):
    """Un envoi d'une contrainte qui échoue après sa fermeture (déjà démasquée)
    est inscrit en clair : il ne reste pas caché pour toujours."""
    entree, _ = await preparer(hass, freezer)
    centrale = entree.runtime_data

    async def en_erreur(appel) -> None:
        raise HomeAssistantError("injoignable")

    hass.services.async_register("notify", "en_erreur", en_erreur)
    centrale.alerteur._lancer(
        "en_erreur", {"message": "m"}, "Notification impossible vers B", "close", True
    )
    await hass.async_block_till_done()
    (echec,) = [e for e in centrale.journal.lire(avec_masques=True) if e.alerte == "close"]
    assert not echec.masque


# --- Acquittement ----------------------------------------------------------------


async def test_bouton_acquitte(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    acquittees = async_capture_events(hass, f"{DOMAIN}_alert_acknowledged")
    closes = async_capture_events(hass, f"{DOMAIN}_alert_closed")
    await declencher(hass, centrale)
    cle = centrale.etat_public()["alertes"][0]["cle"]

    # Action d'une autre alerte, ou d'une autre application : ignorée.
    hass.bus.async_fire(ACTION, {"action": "ALARM_MANAGEMENT_ACK_inconnue_a"})
    hass.bus.async_fire(ACTION, {"action": "ALARM_MANAGEMENT_ARM_AWAY"})
    await hass.async_block_till_done()
    assert acquittees == []

    hass.bus.async_fire(ACTION, {"action": f"ALARM_MANAGEMENT_ACK_{cle}_a"})
    await hass.async_block_till_done()
    assert len(acquittees) == 1
    assert acquittees[0].data["par"] == "A"
    assert acquittees[0].data["moyen"] == "bouton"
    assert [e.data["cle"] for e in closes] == [cle]
    assert centrale.etat_public()["alertes"] == []
    # Fin d'alerte à la personne notifiée et au secours, même tag.
    fin = services["mobile_app_a"][-1].data
    assert fin["message"].startswith("Alerte Intrusion acquittée par A")
    assert fin["data"]["tag"] == f"alarm_management_{cle}"
    assert messages(services["secours"])[-1].startswith("Alerte Intrusion acquittée par A")

    notifications = len(services["mobile_app_a"])
    hass.bus.async_fire(ACTION, {"action": f"ALARM_MANAGEMENT_ACK_{cle}_a"})
    await hass.async_block_till_done()
    assert len(acquittees) == 1
    assert len(services["mobile_app_a"]) == notifications

    # La cascade est arrêtée : plus rien vers B ni vers A.
    await avancer(hass, freezer, 400)
    assert services["mobile_app_b"] == []
    assert len(services["mobile_app_a"]) == notifications


async def test_arret_avec_code_et_sans_code_acquitte(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    acquittees = async_capture_events(hass, f"{DOMAIN}_alert_acknowledged")

    await declencher(hass, centrale)
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "arret")]
    assert centrale.etat_public()["alertes"] == []

    hass.states.async_set(BAIE, "off")
    await hass.async_block_till_done()
    await declencher(hass, centrale)
    assert len(centrale.etat_public()["alertes"]) == 1
    assert await centrale.async_desarmer(
        code=None, source="telecommande", sans_code_par="Télécommande SC"
    )
    await hass.async_block_till_done()
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [
        ("A", "arret"),
        ("Télécommande SC", "arret"),
    ]
    assert centrale.etat_public()["alertes"] == []
    await avancer(hass, freezer, 400)
    assert services["mobile_app_b"] == []


async def test_acquitter_par_code(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    acquittees = async_capture_events(hass, f"{DOMAIN}_alert_acknowledged")
    assert not await centrale.async_acquitter(CODE_A, "service")  # rien d'ouvert
    await declencher(hass, centrale)
    assert not await centrale.async_acquitter(CODE_FAUX, "service")
    assert centrale.dernier_refus["raison"] == "code_faux"
    assert await centrale.async_acquitter(CODE_A, "service")
    await hass.async_block_till_done()
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "code")]
    assert centrale.machine.etat is Etat.DECLENCHEE  # la sirène continue


async def test_acquitter_par_code_sous_contrainte(hass, freezer):
    """Le code sous contrainte de l'action d'acquittement paraît un
    acquittement par code ; l'alerte silencieuse part vers B."""
    tous = capturer_tout(hass)
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    assert await centrale.async_acquitter(CONTRAINTE_A, "service")
    await hass.async_block_till_done()
    acquittees = [e for e in tous if e.event_type == f"{DOMAIN}_alert_acknowledged"]
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "code")]
    assert centrale.machine.etat is Etat.DECLENCHEE
    assert centrale.etat_public()["alertes"] == []
    assert "Alerte silencieuse" in services["mobile_app_b"][-1].data["message"]
    # Comme le code normal : la fin d'alerte remplace la notification critique
    # chez A (même tag) ; ruling 12 : ni B ni le secours ne la reçoivent.
    critique, fin = services["mobile_app_a"]
    assert fin.data["message"].startswith("Alerte Intrusion acquittée par A")
    assert fin.data["data"]["tag"] == critique.data["data"]["tag"]
    assert "push" not in fin.data["data"] and "actions" not in fin.data["data"]
    assert not [m for m in messages(services["mobile_app_b"]) if "acquittée" in m]
    assert len(services["secours"]) == 1


async def test_acquitter_sous_contrainte_sans_alerte(hass, freezer):
    """Rien d'ouvert : faux, comme le code normal ; la contrainte est ouverte."""
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    assert not await centrale.async_acquitter(CONTRAINTE_A, "service")
    await hass.async_block_till_done()
    assert centrale.dernier_refus is None
    assert [o["categorie"] for o in centrale.alerteur.ouvertes(publiques=False)] == [
        "contrainte"
    ]
    assert len(services["mobile_app_b"]) == 1 and services["mobile_app_a"] == []


# --- Contrainte ------------------------------------------------------------------


async def test_contrainte_invisible(hass, freezer):
    tous = capturer_tout(hass)
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    intrusion = f"Intrusion : Baie à {heure()}, alarme en Absent"
    vers_a = len(services["mobile_app_a"])
    vers_secours = len(services["secours"])
    assert vers_a == 1 and vers_secours == 1

    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    assert centrale.etat_public()["alertes"] == []

    # Vu de l'extérieur : l'intrusion paraît acquittée par A, comme un arrêt.
    acquittees = [e for e in tous if e.event_type == f"{DOMAIN}_alert_acknowledged"]
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "arret")]

    # La cascade continue en silence vers B, fondue dans la contrainte.
    (vers_b,) = services["mobile_app_b"]
    assert "Alerte silencieuse" in vers_b.data["message"]
    assert f"après {intrusion}" in vers_b.data["message"]
    # Ruling 12 : chez A, la fin d'alerte de l'intrusion remplace la critique
    # (même tag), comme un arrêt normal ; personne d'autre ne la reçoit.
    fin = services["mobile_app_a"][-1].data
    assert fin["message"].startswith("Alerte Intrusion acquittée par A")
    assert fin["data"]["tag"] == services["mobile_app_a"][0].data["data"]["tag"]
    assert len(services["mobile_app_a"]) == vers_a + 1
    assert len(services["secours"]) == vers_secours

    await avancer(hass, freezer, 400)
    assert len(services["mobile_app_a"]) == vers_a + 1
    assert not [m for m in messages(services["mobile_app_b"]) if "acquittée" in m]
    assert len(services["secours"]) == vers_secours
    assert len(services["mobile_app_b"]) == 2  # second tour
    assert centrale.etat_public()["alertes"] == []

    bus = json.dumps(
        [(e.event_type, dict(e.data)) for e in tous], ensure_ascii=False, default=str
    ).lower()
    assert "contrainte" not in bus and "silencieuse" not in bus and "duress" not in bus
    visibles = " ".join(e.message for e in centrale.journal.lire()).lower()
    assert "contrainte" not in visibles and "silencieuse" not in visibles
    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert masquees and all(e.alerte for e in masquees)

    # B acquitte avec son bouton : la contrainte se ferme et se démasque.
    contrainte = centrale._alerteur.ouvertes(publiques=False)[0]["cle"]
    hass.bus.async_fire(ACTION, {"action": f"ALARM_MANAGEMENT_ACK_{contrainte}_a"})
    await hass.async_block_till_done()
    assert centrale._alerteur.ouvertes(publiques=False) != []  # pas par son auteur
    hass.bus.async_fire(ACTION, {"action": f"ALARM_MANAGEMENT_ACK_{contrainte}_b"})
    await hass.async_block_till_done()
    assert centrale._alerteur.ouvertes(publiques=False) == []
    assert not [e for e in centrale.journal.lire(avec_masques=True) if e.masque]


# --- Mise en marche impossible, source bloquée ----------------------------------


async def test_marche_impossible_telecommande(hass, freezer):
    hass.states.async_set(TELECOMMANDE, REPOS, {"event_type": "repos"})
    entree, services = await preparer(
        hass,
        freezer,
        telecommande(
            "entree",
            TELECOMMANDE,
            actions={"armed_away": "absent", "armed_night": "", "disarm": "", "panic": ""},
        ),
    )
    centrale = entree.runtime_data
    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()

    # Refus au panneau : vu sur place, aucune notification.
    assert not await centrale.async_armer(Mode.ABSENT, code=None, source="panneau")
    await hass.async_block_till_done()
    assert services["mobile_app_a"] == []

    # Refus d'une télécommande : notifié au premier rang (sans secours).
    freezer.tick(1)
    hass.states.async_set(TELECOMMANDE, dt_util.utcnow().isoformat(), {"event_type": "absent"})
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    (appel,) = services["mobile_app_a"]
    assert appel.data["message"] == "Mise en marche Absent refusée (Entree) : ouverts : Baie"
    assert "push" not in appel.data["data"] and "actions" not in appel.data["data"]
    assert services["mobile_app_b"] == [] and services["secours"] == []


async def appuyer(hass, freezer, bouton: str) -> None:
    freezer.tick(1)
    hass.states.async_set(TELECOMMANDE, dt_util.utcnow().isoformat(), {"event_type": bouton})
    await hass.async_block_till_done()


async def test_double_appui_sans_alerte(hass, freezer):
    """Déjà en marche (délai de sortie ou marche) dans le mode demandé : pas
    d'échec, pas d'alerte ; un vrai refus suivant de la même télécommande
    n'est pas absorbé par l'anti-répétition."""
    hass.states.async_set(TELECOMMANDE, REPOS, {"event_type": "repos"})
    entree, services = await preparer(
        hass,
        freezer,
        telecommande(
            "entree",
            TELECOMMANDE,
            actions={"armed_away": "absent", "armed_night": "", "disarm": "", "panic": ""},
        ),
    )
    centrale = entree.runtime_data
    await appuyer(hass, freezer, "absent")
    assert centrale.machine.etat is Etat.MISE_EN_MARCHE
    await appuyer(hass, freezer, "absent")  # pendant le délai de sortie
    await avancer(hass, freezer, 61)
    assert centrale.machine.etat is Etat.ABSENT
    await appuyer(hass, freezer, "absent")  # déjà en marche Absent
    assert services["mobile_app_a"] == []

    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    hass.states.async_set(BAIE, "on")
    await hass.async_block_till_done()
    await appuyer(hass, freezer, "absent")
    assert messages(services["mobile_app_a"]) == [
        "Mise en marche Absent refusée (Entree) : ouverts : Baie"
    ]


async def test_ancienne_centrale_divergente_alerte(hass, freezer):
    """Rodage : l'ancienne centrale demande Absent alors que la nouvelle est en
    Nuit : les deux divergent, le premier rang est prévenu."""
    hass.states.async_set(TELECOMMANDE, REPOS, {"event_type": "repos"})
    entree, services = await preparer(
        hass,
        freezer,
        telecommande(
            "ancienne",
            TELECOMMANDE,
            ancienne_centrale=True,
            actions={"armed_away": "absent", "armed_night": "", "disarm": "", "panic": ""},
        ),
        rodage=True,
    )
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    await appuyer(hass, freezer, "absent")
    assert centrale.machine.etat is Etat.NUIT
    assert messages(services["mobile_app_a"]) == [
        "[Rodage] Mise en marche Absent refusée (Ancienne) : centrale déjà en marche"
    ]


async def test_source_bloquee_alerte_defaut(hass, freezer):
    entree, services = await preparer(hass, freezer)
    for _ in range(4):
        with pytest.raises(ServiceValidationError):
            await hass.services.async_call(
                DOMAIN, "disarm", {"code": CODE_FAUX}, blocking=True
            )
    await hass.async_block_till_done()
    assert services["mobile_app_a"] == []
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "disarm", {"code": CODE_FAUX}, blocking=True)
    await hass.async_block_till_done()
    texte = "Essais de code : source service bloquée 10 min"
    assert messages(services["mobile_app_a"]) == [texte]
    assert messages(services["secours"]) == [texte]
    # Essais suivants (source bloquée) : pas de nouvelle alerte.
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "disarm", {"code": CODE_FAUX}, blocking=True)
    await hass.async_block_till_done()
    assert len(services["mobile_app_a"]) == 1


# --- Rechargement, service absent ----------------------------------------------


async def test_rechargement_pendant_alerte(hass, freezer):
    entree, services = await preparer(hass, freezer)
    await declencher(hass, entree.runtime_data)
    cle = entree.runtime_data.etat_public()["alertes"][0]["cle"]
    assert len(services["mobile_app_a"]) == 1

    await avancer(hass, freezer, 10)
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    assert [a["cle"] for a in centrale.etat_public()["alertes"]] == [cle]
    assert len(services["mobile_app_a"]) == 1  # pas de nouvelle notification
    assert len(services["secours"]) == 1

    await avancer(hass, freezer, 160)  # t0 + 170 s
    assert services["mobile_app_b"] == []
    await avancer(hass, freezer, 10)  # t0 + 180 s
    (vers_b,) = services["mobile_app_b"]
    assert vers_b.data["message"].startswith("Intrusion : Baie")
    # Vers A : l'intrusion une seule fois.
    assert [m for m in messages(services["mobile_app_a"]) if m.startswith("Intrusion")] == [
        messages(services["mobile_app_a"])[0]
    ]


async def test_echeance_passee_pendant_l_arret(hass, freezer):
    """Spec § 11 : une échéance passée pendant l'arrêt s'exécute au retour, sans
    rejouer l'ouverture."""
    entree, services = await preparer(hass, freezer)
    await declencher(hass, entree.runtime_data)
    cle = entree.runtime_data.etat_public()["alertes"][0]["cle"]
    assert await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()

    freezer.tick(200)  # t0 + 200 s : l'appel de A et le rang 2 sont dus
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    centrale = entree.runtime_data
    assert [a["cle"] for a in centrale.etat_public()["alertes"]] == [cle]
    (vers_b,) = services["mobile_app_b"]
    assert vers_b.data["message"].startswith("Intrusion : Baie")
    assert [e for e in centrale.journal.lire() if "téléphone non configuré" in e.message]
    ouvertures = [
        e
        for e in centrale.journal.lire()
        if e.alerte == cle and e.message.startswith("Intrusion : Baie")
    ]
    assert len(ouvertures) == 1
    # Le secours : l'intrusion une seule fois.
    assert [m for m in messages(services["secours"]) if m.startswith("Intrusion")] == [
        messages(services["secours"])[0]
    ]


async def test_rattrapage_attend_le_demarrage_de_ha(hass, freezer):
    """Démarrage à froid : les échéances passées attendent la fin du démarrage
    de HA (services notify.* pas encore là), puis s'exécutent."""
    entree, services = await preparer(hass, freezer)
    await declencher(hass, entree.runtime_data)
    assert await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()

    freezer.tick(200)
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert services["mobile_app_b"] == []
    assert not [e for e in entree.runtime_data.journal.lire() if "impossible" in e.message]

    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    (vers_b,) = services["mobile_app_b"]
    assert vers_b.data["message"].startswith("Intrusion : Baie")


async def test_service_notify_absent(hass, freezer):
    entree, services = await preparer(hass, freezer, notify_a="notify.inexistant")
    centrale = entree.runtime_data
    ouvertes = async_capture_events(hass, f"{DOMAIN}_alert_opened")
    await declencher(hass, centrale)

    echecs = [
        e for e in centrale.journal.lire() if e.message == "Notification impossible vers A"
    ]
    # L'intrusion, puis la chaîne, dont la notification vers A échoue aussi.
    assert len(echecs) == 2 and all(e.type == "notification" for e in echecs)
    # Une seule alerte « chaîne » (anti-répétition) : pas de boucle.
    assert [e.data["categorie"] for e in ouvertes] == ["intrusion", "chaine"]
    assert messages(services["secours"])[-1] == (
        "Chaîne d'alerte : notification impossible vers A"
    )

    await avancer(hass, freezer, 119)
    assert not [e for e in centrale.journal.lire() if "téléphone non configuré" in e.message]
    await avancer(hass, freezer, 1)  # t0 + 120 s : l'appel de A est demandé
    assert [
        e for e in centrale.journal.lire() if "téléphone non configuré" in e.message
    ]
    # Appels désactivés (ruling 13) : pas d'alerte chaîne pour le téléphone.
    assert messages(services["secours"])[-1] == (
        "Chaîne d'alerte : notification impossible vers A"
    )
    prevenus = centrale.etat_public()["alertes"][0]["prevenus"]
    assert {"contact": "a", "canal": "appel"}.items() <= next(
        p for p in prevenus if p["canal"] == "appel"
    ).items()
    # La cascade continue : B au rang 2.
    await avancer(hass, freezer, 60)
    assert len(services["mobile_app_b"]) == 1


# --- Relecture finale : cascade sans destinataire (ruling 14) ----------------------


def notifications_persistantes(hass) -> dict:
    from homeassistant.components import persistent_notification

    return persistent_notification._async_get_or_create_notifications(hass)


async def test_cascade_sans_destinataire_notification_persistante(hass, freezer):
    """Personne au rang ≥ 1 : « Aucune personne dans la cascade » au journal
    et une notification persistante propre à l'entrée."""
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass,
        capteur("baie", BAIE, "fenetre"),
        contact("v", "V", rang=0, notify="notify.mobile_app_v"),
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    cle = centrale.etat_public()["alertes"][0]["cle"]
    assert [
        e for e in centrale.journal.lire()
        if e.message == "Aucune personne dans la cascade" and e.alerte == cle and not e.masque
    ]
    notification = notifications_persistantes(hass)[
        f"{DOMAIN}_{entree.entry_id}_sans_destinataire"
    ]
    assert notification["title"] == "Alarme : aucune personne dans la cascade"
    assert f"Intrusion : Baie à {heure()}" in notification["message"]


async def test_contrainte_sans_destinataire_ni_notification_persistante(hass, freezer):
    """A seule dans la cascade, code sous contrainte : entrée masquée seulement."""
    hass.states.async_set(BAIE, "off")
    entree = await installer(
        hass,
        capteur("baie", BAIE, "fenetre"),
        contact(
            "a", "A", rang=1, notify="notify.mobile_app_a",
            code=EMPREINTE_A, contrainte=EMPREINTE_CONTRAINTE_A,
        ),
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    async_mock_service(hass, "notify", "mobile_app_a")
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()
    assert not [n for n in notifications_persistantes(hass) if "sans_destinataire" in n]
    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert "Aucune personne dans la cascade" in [e.message for e in masquees]
    assert not [e for e in centrale.journal.lire() if "Aucune personne" in e.message]


# --- Relecture finale : course au déchargement ---------------------------------------


async def desarmer_pendant_le_dechargement(hass, entree, code: str) -> None:
    """Code vérifié lentement ; le déchargement commence pendant la
    vérification et attend la fin de la section."""
    centrale = entree.runtime_data
    attente, entre = asyncio.Event(), asyncio.Event()
    original = centrale._async_verifier

    async def verifier_lentement(*args, **kwargs):
        entre.set()
        await attente.wait()
        return await original(*args, **kwargs)

    centrale._async_verifier = verifier_lentement
    desarmer = hass.async_create_task(centrale.async_desarmer(code=code, source="panneau"))
    await entre.wait()
    decharger = hass.async_create_task(hass.config_entries.async_unload(entree.entry_id))
    while not centrale._arretee:
        await asyncio.sleep(0)
    for _ in range(20):
        await asyncio.sleep(0)
    attente.set()
    assert await desarmer
    assert await decharger
    await hass.async_block_till_done()


async def test_contrainte_pendant_le_dechargement_non_perdue(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    await desarmer_pendant_le_dechargement(hass, entree, CONTRAINTE_A)
    assert centrale.machine.etat is Etat.ARRETEE
    assert "Alerte silencieuse" in services["mobile_app_b"][-1].data["message"]

    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert [o["categorie"] for o in entree.runtime_data.alerteur.ouvertes(publiques=False)] == [
        "contrainte"
    ]


async def test_arret_pendant_le_dechargement_acquitte(hass, freezer):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    acquittees = async_capture_events(hass, f"{DOMAIN}_alert_acknowledged")
    await declencher(hass, centrale)
    await desarmer_pendant_le_dechargement(hass, entree, CODE_A)
    assert [(e.data["par"], e.data["moyen"]) for e in acquittees] == [("A", "arret")]

    assert await hass.config_entries.async_setup(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.runtime_data.alerteur.ouvertes(publiques=False) == []
    await avancer(hass, freezer, 400)
    assert services["mobile_app_b"] == []


# --- Relecture finale : appels au moteur protégés -----------------------------------


async def test_moteur_en_echec_la_cascade_reprend(hass, freezer, caplog):
    """Une exception du moteur au réveil ne cale pas la cascade : la minuterie
    est reposée (relance), la trace ne cite pas l'alerte."""
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)
    moteur = centrale.alerteur._alertes
    original = moteur.tic
    echecs: list[float] = []

    def tic(maintenant: float):
        if not echecs:
            echecs.append(maintenant)
            raise RuntimeError("Intrusion : Baie")
        return original(maintenant)

    moteur.tic = tic
    await avancer(hass, freezer, 120)  # appel de A dû : le moteur échoue
    assert echecs
    await avancer(hass, freezer, 30)
    await avancer(hass, freezer, 30)  # t0 + 180 s : rang 2
    (vers_b,) = services["mobile_app_b"]
    assert vers_b.data["message"].startswith("Intrusion : Baie")
    assert "Moteur d'alertes en échec (RuntimeError)" in traces(caplog)
    assert "Intrusion : Baie" not in traces(caplog)


async def test_contrainte_en_echec_entree_masquee_et_arret_normal(hass, freezer, caplog):
    """Si l'alerte silencieuse ne peut s'ouvrir, l'arrêt reste normal pour
    l'appelant et une entrée masquée « Arrêt sous contrainte » la garde
    (comme en 0.1.1)."""
    tous = capturer_tout(hass)
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data

    def en_echec(*args, **kwargs):
        raise RuntimeError("contrainte")

    centrale.alerteur._alertes.contrainte = en_echec
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    (masquee,) = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert masquee.message == "Arrêt sous contrainte" and masquee.alerte and masquee.par == "A"
    assert not [e for e in centrale.journal.lire() if "contrainte" in e.message.lower()]
    bus = json.dumps([(e.event_type, dict(e.data)) for e in tous], default=str).lower()
    assert "contrainte" not in bus and "duress" not in bus
    assert "contrainte" not in traces(caplog).lower()

    # Par l'action d'acquittement : même retour que le code normal.
    await declencher(hass, centrale)
    assert await centrale.async_acquitter(CONTRAINTE_A, "service")
    masquees = [e for e in centrale.journal.lire(avec_masques=True) if e.masque]
    assert sorted(e.message for e in masquees) == [
        "Acquittement sous contrainte",
        "Arrêt sous contrainte",
    ]
    assert len({e.alerte for e in masquees}) == 2


async def test_arret_en_echec_du_cote_des_alertes_arret_normal(hass, freezer, caplog):
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    await declencher(hass, centrale)

    def en_echec(*args, **kwargs):
        raise RuntimeError("arret")

    centrale.alerteur._alertes.arret = en_echec
    assert await centrale.async_desarmer(code=CODE_A, source="panneau")
    await hass.async_block_till_done()
    assert centrale.machine.etat is Etat.ARRETEE
    assert "Moteur d'alertes en échec (RuntimeError)" in traces(caplog)


# --- Relecture finale : téléphone non configuré (ruling 13) -------------------------


async def test_telephone_non_configure_appels_desactives(hass, freezer):
    """App, domaine ou webhook vide : appels désactivés. L'appel dû est inscrit
    (J_APPEL), sans alerte chaîne ni message au secours."""
    entree, services = await preparer(hass, freezer)
    centrale = entree.runtime_data
    ouvertes = async_capture_events(hass, f"{DOMAIN}_alert_opened")
    await declencher(hass, centrale)
    await avancer(hass, freezer, 120)  # appel de A dû
    (entree_appel,) = [e for e in centrale.journal.lire() if "téléphone non configuré" in e.message]
    assert entree_appel.type == "appel" and not entree_appel.masque
    assert entree_appel.message == "Appel vers A non passé : téléphone non configuré"
    assert [e.data["categorie"] for e in ouvertes] == ["intrusion"]
    assert not [m for m in messages(services["secours"]) if m.startswith("Chaîne")]
    assert not [m for m in messages(services["mobile_app_a"]) if m.startswith("Chaîne")]


async def test_telephone_non_configure_contrainte_masquee(hass, freezer):
    entree, services = await preparer(
        hass, freezer, contact("c", "C", rang=2, notify=None, telephone="0033600000003")
    )
    centrale = entree.runtime_data
    assert not await centrale.async_acquitter(CONTRAINTE_A, "service")
    await hass.async_block_till_done()  # C (rang 2, sans notification) : appel dû aussitôt
    (entree_appel,) = [
        e for e in centrale.journal.lire(avec_masques=True) if "téléphone non configuré" in e.message
    ]
    assert entree_appel.masque and entree_appel.alerte
    assert services["secours"] == []


async def test_echec_d_envoi_pendant_une_contrainte(hass, freezer):
    """Notification de la contrainte en échec : entrée masquée, ni alerte
    chaîne ni secours ; démasquée à la fermeture."""
    tous = capturer_tout(hass)
    services = {nom: async_mock_service(hass, "notify", nom) for nom in ("mobile_app_a", "secours")}
    entree = await installer(
        hass,
        contact(
            "a", "A", rang=1, notify="notify.mobile_app_a",
            code=EMPREINTE_A, contrainte=EMPREINTE_CONTRAINTE_A,
        ),
        contact("b", "B", rang=2, notify="notify.inexistant", code=EMPREINTE_B),
        secours="notify.secours",
    )
    await stabiliser(hass, freezer)
    centrale = entree.runtime_data
    assert await centrale.async_armer(Mode.NUIT, code=None, source="panneau")
    assert await centrale.async_desarmer(code=CONTRAINTE_A, source="panneau")
    await hass.async_block_till_done()

    (echec,) = [
        e for e in centrale.journal.lire(avec_masques=True)
        if e.message == "Notification impossible vers B"
    ]
    assert echec.masque and echec.type == "notification" and echec.alerte
    assert not [e for e in centrale.journal.lire() if "impossible" in e.message]
    assert not [e for e in tous if e.event_type == f"{DOMAIN}_alert_opened"]
    assert services["secours"] == [] and services["mobile_app_a"] == []

    # B acquitte avec son bouton : la contrainte se ferme, l'échec se démasque.
    hass.bus.async_fire(ACTION, {"action": f"ALARM_MANAGEMENT_ACK_{echec.alerte}_b"})
    await hass.async_block_till_done()
    assert centrale.alerteur.ouvertes(publiques=False) == []
    assert [
        e for e in centrale.journal.lire()
        if e.message == "Notification impossible vers B" and e.alerte == echec.alerte
    ]
