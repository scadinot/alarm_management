"""Enregistrement du panneau latéral « Alarme »."""
from __future__ import annotations

import json
import re
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.alarm_management.const import DOMAIN
from custom_components.alarm_management.frontend import JS_FILENAME, PANEL_URL_PATH
from test_centrale import installer

JS = (
    Path(__file__).parent.parent
    / "custom_components"
    / "alarm_management"
    / "frontend"
    / JS_FILENAME
)
REGISTER = "custom_components.alarm_management.frontend.panel_custom.async_register_panel"


@pytest.fixture(autouse=True)
async def decharger_a_la_fin(hass: HomeAssistant):
    yield
    for entree in hass.config_entries.async_entries(DOMAIN):
        if entree.state is ConfigEntryState.LOADED:
            await hass.config_entries.async_unload(entree.entry_id)
    await hass.async_block_till_done()


async def test_panneau_enregistre(hass):
    with patch(REGISTER, new=AsyncMock()) as register:
        await installer(hass)
    register.assert_called_once()
    kwargs = register.call_args.kwargs
    assert kwargs["frontend_url_path"] == "alarme"
    assert kwargs["webcomponent_name"] == "alarm-management-panel"
    assert kwargs["sidebar_title"] == "Alarme"
    assert kwargs["sidebar_icon"] == "mdi:shield-home"
    assert kwargs["require_admin"] is False
    manifest = json.loads((JS.parent.parent / "manifest.json").read_text(encoding="utf-8"))
    assert kwargs["module_url"] == (
        f"/alarm_management_static/{JS_FILENAME}?v={manifest['version']}"
    )
    # Aucun identifiant d'entité ni réglage dans la configuration du panneau.
    assert kwargs.get("config") in (None, {})


async def test_panneau_garde_au_rechargement(hass):
    entree = await installer(hass)
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]
    assert await hass.config_entries.async_reload(entree.entry_id)
    await hass.async_block_till_done()
    assert entree.state is ConfigEntryState.LOADED
    assert PANEL_URL_PATH in hass.data[frontend.DATA_PANELS]


async def test_panneau_retire_a_la_suppression(hass):
    entree = await installer(hass)
    assert await hass.config_entries.async_remove(entree.entry_id)
    await hass.async_block_till_done()
    assert PANEL_URL_PATH not in hass.data[frontend.DATA_PANELS]


async def test_panneau_d_un_autre_garde_a_la_suppression(hass):
    """Copilot 4845385462 : un panneau ``alarme`` existant (pas le nôtre) n'est
    ni remplacé ni retiré à la suppression de l'intégration."""
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "frontend", {})
    frontend.async_register_built_in_panel(
        hass,
        "iframe",
        "Autre",
        "mdi:web",
        frontend_url_path=PANEL_URL_PATH,
        config={"url": "https://exemple.test"},
    )
    autre = hass.data[frontend.DATA_PANELS][PANEL_URL_PATH]
    entree = await installer(hass)
    assert hass.data[frontend.DATA_PANELS][PANEL_URL_PATH] is autre
    assert await hass.config_entries.async_remove(entree.entry_id)
    await hass.async_block_till_done()
    assert hass.data[frontend.DATA_PANELS].get(PANEL_URL_PATH) is autre


def test_fichier_js_present():
    assert JS.is_file()
    texte = JS.read_text(encoding="utf-8")
    assert 'customElements.define("alarm-management-panel"' in texte
    assert "'use strict'" in texte


def test_panneau_carte_alerte():
    js = JS.read_text(encoding="utf-8")
    assert "titre-alerte" in js
    assert "notification:" in js and "appel:" in js
    assert "alarm_management/acquitter" in js and "alarm_management/essai_chaine" in js
    assert 'type="password"' in js
    for libelle in ("opérationnelle", "en défaut", "non vérifiable"):
        assert libelle in js


def _methode(js: str, nom: str) -> str:
    """Corps (approché) d'une méthode du panneau : jusqu'à la suivante."""
    trouve = re.search(rf"\n  (async )?{nom}\(", js)
    assert trouve is not None, nom
    debut = trouve.start()
    suite = re.search(r"\n  (async )?_?[a-zA-Z]+\(", js[debut + 1 :])
    return js[debut : debut + 1 + suite.start()] if suite else js[debut:]


def test_panneau_code_d_alerte_oublie_apres_30_s():
    """Relecture finale : le champ de code d'acquittement est vidé après
    OUBLI_CODE_MS, comme le code du pavé."""
    js = JS.read_text(encoding="utf-8")
    assert "addEventListener('input'" in js
    saisie = _methode(js, "_surSaisie")
    assert "code-alerte" in saisie and "OUBLI_CODE_MS" in saisie
    assert "_oublierCodeAlerte" in _methode(js, "disconnectedCallback")
    oubli = _methode(js, "_oublierCodeAlerte")
    assert "value = ''" in oubli and "clearTimeout" in oubli


def test_panneau_erreur_d_acquittement_dans_la_carte_d_alerte():
    js = JS.read_text(encoding="utf-8")
    acquitter = _methode(js, "_acquitter")
    assert "this._avisAlerte = { type: 'erreur'" in acquitter
    assert "this._avis = { type: 'erreur'" not in acquitter
    assert "this._avisAlerte" in _methode(js, "_rendreAlerte")


def test_panneau_essai_chaine_refuse():
    js = JS.read_text(encoding="utf-8")
    assert "Essai refusé" in js
    essai = _methode(js, "_essaiChaine")
    assert "alarm_management/essai_chaine" in essai and "r.ok" in essai


def test_panneau_informations_admin_seulement():
    js = JS.read_text(encoding="utf-8")
    carte = _methode(js, "_rendreInformations")
    assert "_estAdmin()" in carte
    assert "titre-informations" in carte


def test_panneau_informations_hors_zone_redessinee():
    """La carte d'informations est hors de la zone redessinée à chaque état :
    le squelette est construit une fois, ``_rendre`` n'écrit que ``.contenu``."""
    js = JS.read_text(encoding="utf-8")
    rendre = _methode(js, "_rendre")
    assert ".contenu" in rendre
    assert "this.shadowRoot.innerHTML =" not in rendre
    assert "zone-informations" not in rendre
    # Une seule écriture du shadowRoot entier : la construction du squelette.
    assert js.count("this.shadowRoot.innerHTML =") == 1
    squelette = _methode(js, "_squelette")
    assert "this.shadowRoot.innerHTML =" in squelette
    assert "contenu" in squelette and "zone-informations" in squelette
    assert squelette.index("contenu") < squelette.index("zone-informations")
    # La zone n'est écrite que par _rendreInformations.
    assert js.count("querySelector('.zone-informations')") == 1
    assert "querySelector('.zone-informations')" in _methode(js, "_rendreInformations")


def test_panneau_informations_commandes():
    js = JS.read_text(encoding="utf-8")
    for commande in (
        "alarm_management/informations",
        "alarm_management/apercu_informations",
        "alarm_management/enregistrer_informations",
    ):
        assert f"'{commande}'" in js
    apercu = _methode(js, "_demanderApercu")
    assert "setTimeout" in apercu and "400" in apercu
    assert "alarm_management/enregistrer_informations" in _methode(
        js, "_enregistrerInformations"
    )
    # Ouverture : relecture du message enregistré avant d'ouvrir le brouillon.
    assert "_lireInformations(true)" in _methode(js, "_ouvrirInformations")
    assert "'alarm_management/informations'" in _methode(js, "_lireInformations")
    # Minuteur de l'aperçu annulé quand le panneau est retiré.
    assert "_attenteApercu" in _methode(js, "disconnectedCallback")


def test_panneau_informations_libelles():
    js = JS.read_text(encoding="utf-8")
    for libelle in (
        "Informations (touche 5)",
        "Lignes",
        "Expert",
        "Si inconnu",
        "Ajouter une ligne",
        "Ajouter un cas",
        "Valeur actuelle",
        "Enregistrer",
        "Annuler",
        "Modifier",
        "Message d'informations enregistré.",
    ):
        assert libelle in js, libelle


def test_panneau_informations_copie_locale_du_serveur():
    """Relecture finale : la copie locale est le triplet que le serveur dit avoir
    enregistré, pas la commande envoyée ; le message d'erreur vient du serveur
    (déjà en français, ligne numérotée) et n'est pas complété par le panneau."""
    js = JS.read_text(encoding="utf-8")
    enregistrer = _methode(js, "_enregistrerInformations")
    assert "const enregistre = await this._hass.callWS(" in enregistrer
    assert "this._versBrouillon(enregistre)" in enregistrer
    assert "this._versBrouillon(commande)" not in enregistrer
    assert "data\\[" not in js
    assert "Enregistrement refusé : ${texteErreur(e)}" in enregistrer


def test_panneau_informations_ligne_invalide_traduite():
    js = JS.read_text(encoding="utf-8")
    assert "ligne_invalide: 'Ligne invalide.'," in js


def test_panneau_informations_carte_fermee_rafraichie():
    """Carte fermée : relue au retour sur le panneau, aperçu recalculé toutes
    les 60 s tant que le panneau est affiché."""
    js = JS.read_text(encoding="utf-8")
    assert "const RAFRAICHIR_INFOS_MS = 60 * 1000;" in js
    connecte = _methode(js, "connectedCallback")
    assert "this._lireInformations(false)" in connecte
    assert "setInterval(() => this._rafraichirInformations(), RAFRAICHIR_INFOS_MS)" in connecte
    assert "clearInterval(this._minuterieInfos)" in _methode(js, "disconnectedCallback")
    rafraichir = _methode(js, "_rafraichirInformations")
    assert "!this._infos" in rafraichir and "this._calculerApercu()" in rafraichir
    assert "Texte lu maintenant à la touche 5 :" in js


def test_panneau_informations_enregistrement_bloque_pendant_une_alerte():
    """« Enregistrer » recharge l'intégration (sirène coupée, appel raccroché) :
    impossible pendant une alerte, un déclenchement ou un délai d'entrée."""
    js = JS.read_text(encoding="utf-8")
    assert "Enregistrement impossible pendant une alerte ou un déclenchement." in js
    bloque = _methode(js, "_enregistrementBloque")
    for indice in ("this._etat", ".alertes", "'triggered'", "'pending'"):
        assert indice in bloque, indice
    assert "this._enregistrementBloque()" in _methode(js, "_enregistrerInformations")
    blocage = _methode(js, "_rendreBlocage")
    assert "infos-enregistrer" in blocage and ".disabled" in blocage
    # Mis à jour à chaque état reçu, sans redessiner la carte (saisie gardée).
    sur_etat = _methode(js, "_surEtat")
    assert "this._rendreBlocage()" in sur_etat
    assert "_rendreInformations(" not in sur_etat
    assert "this._rendreBlocage()" in _methode(js, "_rendreInformations")


def test_panneau_garde_sa_hauteur_pendant_un_rechargement():
    """Rechargement de l'intégration (après « Enregistrer ») : le contenu garde sa
    hauteur tant que l'état manque, pour que la page ne remonte pas en haut."""
    js = JS.read_text(encoding="utf-8")
    assert "const GARDE_HAUTEUR_MS = 15 * 1000;" in js
    garder = _methode(js, "_garderHauteur")
    assert "zone.offsetHeight" in garder and "zone.style.minHeight" in garder
    assert "setTimeout(() => this._relacherHauteur(), GARDE_HAUTEUR_MS)" in garder
    relacher = _methode(js, "_relacherHauteur")
    assert "clearTimeout(this._gardeHauteur)" in relacher
    assert "zone.style.minHeight = ''" in relacher
    rendre = _methode(js, "_rendre")
    # Mesure avant de remplacer le contenu, sinon la hauteur est déjà perdue.
    assert rendre.index("this._garderHauteur(zone)") < rendre.index("zone.innerHTML = contenu")
    assert "if (this._etat) this._relacherHauteur();" in rendre
    assert "this._relacherHauteur()" in _methode(js, "disconnectedCallback")
