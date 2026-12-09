# Éditeur du message d'informations — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal :** composer le message lu au choix 5 du menu entrant par lignes (sans Jinja) ou en mode expert, depuis une carte du panneau « Alarme » avec aperçu en direct.

**Architecture :** un module pur `informations.py` calcule le texte à partir des lignes (et rend le Jinja du mode expert) ; l'Alerteur l'appelle au téléphone, trois commandes WebSocket réservées aux administrateurs l'appellent pour lire, prévisualiser et enregistrer ; le panneau ajoute une carte éditeur hors de la zone qu'il redessine.

**Tech Stack :** Python 3.14, Home Assistant (config entries, websocket_api, voluptuous, Template), JavaScript sans bibliothèque (panneau existant), pytest + pytest-homeassistant-custom-component.

**Spec :** [docs/superpowers/specs/2026-12-09-editeur-informations-design.md](../specs/2026-12-09-editeur-informations-design.md)

## Global Constraints

- Clés d'options : `informations_mode` (`"lignes"` | `"expert"`, défaut `"lignes"`), `informations_lignes` (liste, défaut `[]`) ; `informations` (Jinja) inchangée.
- Ligne : `entite` (obligatoire, `domaine.objet`), `attribut` (facultatif), `decimales` (0 à 3, facultatif), `cas` (liste de `{contient: [textes], phrase}`), `phrase` (obligatoire, non vide), `si_inconnu` (facultatif).
- Limites strictes à l'enregistrement : au plus 12 lignes (au moins 1 si le mode est `lignes`), textes ≤ 300 caractères, ≤ 6 cas par ligne, ≤ 6 textes par cas. Une entité absente n'est pas refusée.
- Textes du téléphone : « Aucune information configurée. » (aucune ligne / modèle vide), « Informations indisponibles. » (toutes les lignes omises, ou modèle en erreur).
- Les phrases ne passent jamais par le moteur de modèles ; seul `{valeur}` est remplacé.
- Migration 1.2 → 1.3 : mode `"expert"` si `informations` non vide, sinon `"lignes"` ; `MINOR_VERSION = 3`.
- Commandes `alarm_management/informations`, `alarm_management/apercu_informations`, `alarm_management/enregistrer_informations` : `require_admin`.
- Carte « Informations (touche 5) » visible seulement si `_estAdmin()`.
- Version 0.2.2 ; les SMS OVH passent en 0.2.3.
- Documentation : entités d'exemple génériques, jamais de numéro, webhook, domaine SIP réel.
- Tests : `wsl -e bash -lc 'cd "/mnt/d/sources/Home Assistant/HA Integration/alarm_management" && ~/venvs/alarm_management/bin/pytest -q'`.
- Commits : auteur `Stéphane Cadinot <scadinot@users.noreply.github.com>`, dernière ligne `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.

## Review Focus

1. Le panneau se redessine à chaque changement d'état de l'alarme : pendant qu'on tape dans l'éditeur, le champ garde le focus, le curseur et la saisie (Tâche 4).
2. Un état numérique en texte (`"87.46"`) avec `decimales: 0` donne `87`, avec `1` donne `87,5` ; un état `"on"` avec `decimales` est « inconnu » (Tâche 1).
3. Une ligne en défaut (entité supprimée, attribut absent) n'empêche pas les autres d'être lues (Tâche 1).
4. Les réglages ouverts pendant qu'on enregistre dans le panneau n'écrasent pas les lignes en validant ensuite (Tâche 2).
5. Une phrase contenant `{{ states('x') }}` est lue telle quelle, sans rendu (Tâche 1).

---

### Tâche 1 : module `informations.py`

**Files :**
- Create : `custom_components/alarm_management/informations.py`
- Modify : `custom_components/alarm_management/alerteur.py` (déplacer `INFORMATIONS_ABSENTES` et `INFORMATIONS_EN_ERREUR` dans `informations.py`, les importer dans `alerteur.py`)
- Test : `tests/test_informations.py`

**Interfaces :**
- Produces :
  - `INFORMATIONS_ABSENTES = "Aucune information configurée."`, `INFORMATIONS_EN_ERREUR = "Informations indisponibles."`
  - `Lecteur = Callable[[str, str | None], Any]` — valeur brute de l'état (attribut `None`) ou de l'attribut, `None` si l'entité ou l'attribut manque.
  - `@dataclass(frozen=True) class RenduLigne: valeur: str | None; phrase: str | None; erreur: str | None = None`
  - `def rendre_lignes(lignes: list[dict[str, Any]], lire: Lecteur) -> list[RenduLigne]` — tolérant : une ligne sans `entite` au format `domaine.objet` → `erreur="entite_invalide"`, sans phrase non vide → `erreur="phrase_vide"` ; dans les deux cas `phrase=None`. `valeur` est la valeur mise en forme (ou `None` si inconnue).
  - `def composer(lignes: list[dict[str, Any]], lire: Lecteur) -> str`
  - `def lecteur_hass(hass: HomeAssistant) -> Lecteur`
  - `def rendre_modele(hass: HomeAssistant, modele: str) -> str` — `Template(modele, hass).async_render(parse_result=False)` rendu et nettoyé ; lève `TemplateError` ; vide → `INFORMATIONS_ABSENTES`.
  - `SCHEMA_LIGNES: vol.Schema` — liste stricte (limites des Global Constraints, `decimales` `vol.All(int, vol.Range(0, 3))`, clés inconnues refusées).

- [ ] **Étape 1 : tests**

```python
def lire_depuis(valeurs):  # {(entite, attribut): valeur}
    return lambda e, a: valeurs.get((e, a))

def test_trois_lignes_du_message_actuel():
    lignes = [
        {"entite": "sensor.soc", "decimales": 0, "phrase": "Batteries à {valeur} pour cent.",
         "si_inconnu": "Charge des batteries inconnue."},
        {"entite": "sensor.ond", "phrase": "État des onduleurs : {valeur}.",
         "si_inconnu": "État des onduleurs inconnu.",
         "cas": [{"contient": ["Bypass"], "phrase": "Les onduleurs sont sur le réseau EDF."},
                 {"contient": ["Discharg", "Battery"], "phrase": "La maison est sur batterie."}]},
        {"entite": "climate.sejour", "attribut": "current_temperature",
         "phrase": "Il fait {valeur} degrés dans le séjour.",
         "si_inconnu": "Température du séjour inconnue."},
    ]
    lire = lire_depuis({("sensor.soc", None): "87.46", ("sensor.ond", None): "bypass mode",
                        ("climate.sejour", "current_temperature"): 20.5})
    assert composer(lignes, lire) == ("Batteries à 87 pour cent. Les onduleurs sont sur le "
                                      "réseau EDF. Il fait 20,5 degrés dans le séjour.")

@pytest.mark.parametrize(("brut", "decimales", "attendu"), [
    ("87.46", 0, "87"), ("87.46", 1, "87,5"), (20.5, None, "20,5"), ("12", None, "12"),
    ("on", None, "on"), (True, None, "True"), ([1, 2], None, "[1, 2]"),
])
def test_mise_en_forme(brut, decimales, attendu): ...  # une ligne "{valeur}" → attendu

@pytest.mark.parametrize("brut", [None, "unknown", "unavailable", "  "])
def test_inconnu_donne_si_inconnu(brut): ...

def test_non_numerique_avec_decimales_est_inconnu(): ...  # "on" + decimales 0 → si_inconnu
def test_inconnu_sans_si_inconnu_omet_la_ligne(): ...     # deux lignes, la 1re omise → texte de la 2e seul
def test_toutes_omises():  # → "Informations indisponibles."
def test_aucune_ligne():   # composer([], ...) == "Aucune information configurée."
def test_cas_sans_majuscules_et_premier_gagne(): ...      # "DISCHARGING" + cas ["discharg"] ; deux cas qui matchent → le 1er
def test_phrase_jamais_rendue():  # phrase "{{ 1 + 1 }} {valeur}" → "{{ 1 + 1 }} 5"
def test_ligne_en_defaut_n_empeche_pas_les_autres():
    # ligne 1 : entite "pas une entité" ; ligne 2 valide → composer == phrase de la 2e ;
    # rendre_lignes(...)[0] == RenduLigne(None, None, "entite_invalide")
def test_phrase_vide_signalee(): ...                      # rendre_lignes → erreur "phrase_vide"
def test_schema_strict():  # 13 lignes, phrase vide, decimales 4, texte de 301 car., 7 cas, clé inconnue → vol.Invalid ; 12 lignes valides passent ; entité absente de HA passe
async def test_lecteur_hass_et_rendre_modele(hass):
    # lecteur_hass : état, attribut, entité absente → None, attribut absent → None
    # rendre_modele(hass, "Il fait {{ 19 + 1 }} degrés.") == "Il fait 20 degrés." ; "{{ 1 / 0 }}" lève TemplateError ; "  " → INFORMATIONS_ABSENTES
```

- [ ] **Étape 2 :** lancer `pytest tests/test_informations.py` → échec à l'import.
- [ ] **Étape 3 : implémenter** selon la section « Calcul du texte » de la spec. Nombre = `int`/`float` (pas `bool`) ou texte que `float()` accepte et fini ; `decimales` d → `f"{round(x, d):.{d}f}"`, sans `decimales` → `str(brut)` ; puis `.` → `,` pour un nombre. Les cas cherchent (en `casefold`) dans la valeur mise en forme ; textes vides ignorés.
- [ ] **Étape 4 :** `pytest tests/test_informations.py tests/test_alerteur.py tests/test_ha_sip.py` → tout passe.
- [ ] **Étape 5 :** commit `feat: calcul du message d'informations par lignes`.

### Tâche 2 : options, migration, Alerteur, réglages

**Files :**
- Modify : `const.py` (`CONF_INFORMATIONS_MODE`, `CONF_INFORMATIONS_LIGNES`, `MODE_LIGNES`, `MODE_EXPERT`, défauts dans `OPTIONS_PAR_DEFAUT`), `__init__.py` (`async_migrate_entry`), `config_flow.py` (`MINOR_VERSION = 3`, `async_step_enregistrer`), `alerteur.py` (`texte_informations`), `strings.json`, `translations/en.json`, `translations/fr.json`
- Test : `tests/test_config_flow.py`, `tests/test_ha_sip.py`

**Interfaces :**
- Consumes : `composer`, `lecteur_hass`, `rendre_modele`, constantes de la Tâche 1.
- Produces : `CONF_INFORMATIONS_MODE = "informations_mode"`, `CONF_INFORMATIONS_LIGNES = "informations_lignes"`, `MODE_LIGNES = "lignes"`, `MODE_EXPERT = "expert"` (dans `const.py`).

- [ ] **Étape 1 : tests**
  - `test_migration_complete_les_options` : l'entrée 1.1 arrive en `minor_version == 3` ; ses options ont `informations_mode == "lignes"` (son `informations` est vide) et `informations_lignes == []`.
  - `test_migration_garde_le_modele_en_expert` : entrée 1.2 avec `informations="Il fait {{ 1 }}."` → `minor_version == 3`, mode `"expert"`, `informations` inchangé.
  - `test_options_enregistrer_garde_les_lignes_du_panneau` : ouvrir les réglages, passer par une page, puis `hass.config_entries.async_update_entry(entree, options={**entree.options, "informations_mode": "lignes", "informations_lignes": [LIGNE]})`, puis « enregistrer » → les options finales ont encore ces deux valeurs.
  - `test_libelle_informations_mode_expert` : `options.step.alertes.data.informations` vaut « Message d'informations (mode expert) » en fr et "Information message (expert mode)" en en (et strings.json == en.json).
  - Dans `test_ha_sip.py` : les tests qui passent `informations=` à `preparer_sip` passent aussi `informations_mode="expert"` ; ajouter `test_informations_en_lignes` (mode lignes, une ligne sur `sensor.soc` posé à `"42"` → `texte_informations() == "Batteries à 42 pour cent."`) et `test_informations_lignes_vides` (mode lignes, `[]` → « Aucune information configurée. »).
- [ ] **Étape 2 :** lancer ces tests → échecs attendus.
- [ ] **Étape 3 : implémenter.**
  - Migration : un second `if entry.version == 1 and entry.minor_version < 3:` **après** celui de 1.2, qui lit `informations` dans les options (déjà complétées) et écrit les deux clés seulement si elles manquent.
  - `async_step_enregistrer` : avant `async_create_entry`, recopier `informations_mode` et `informations_lignes` depuis `self.config_entry.options` (copie profonde) s'ils y sont.
  - `Alerteur` : lire `informations_mode` et `informations_lignes` à la construction ; `texte_informations()` → mode lignes : `composer(self._lignes, lecteur_hass(self._hass))` dans un `try/except Exception` qui trace un avertissement et rend `INFORMATIONS_EN_ERREUR` ; mode expert : comportement actuel via `rendre_modele`.
  - Traductions : libellé et aide du champ `informations` (fr : aide « Modèle Jinja lu à la personne qui décroche, seulement en mode expert. Le mode et le message en lignes se règlent dans la carte « Informations (touche 5) » du panneau Alarme. »).
- [ ] **Étape 4 :** suite complète → tout passe.
- [ ] **Étape 5 :** commit `feat: mode lignes du message d'informations et migration 1.3`.

### Tâche 3 : commandes WebSocket

**Files :**
- Modify : `custom_components/alarm_management/websocket.py`
- Test : `tests/test_websocket.py`

**Interfaces :**
- Consumes : Tâches 1 et 2.
- Produces (pour le panneau) :
  - `informations` → `{"mode": str, "lignes": list, "modele": str}`.
  - `apercu_informations` (`mode` dans les deux modes, `lignes` : liste de dictionnaires, `modele` : texte) → mode lignes : `{"texte": str, "lignes": [{"valeur", "phrase", "erreur"}]}` ; mode expert : `{"texte": str}` ou `{"erreur": str}` (message de `TemplateError`).
  - `enregistrer_informations` (mêmes champs) → succès sans données ; erreurs `lignes_invalides` (message de voluptuous), `modele_invalide`, `pas_de_centrale`.

- [ ] **Étape 1 : tests**
  - `test_ws_informations_refusees_non_admin` : les trois commandes rendent `unauthorized` avec `hass_read_only_access_token`.
  - `test_ws_apercu_informations_lignes` : un état posé, une ligne valide et une ligne à phrase vide → `texte` de la ligne valide, `lignes[1]["erreur"] == "phrase_vide"`.
  - `test_ws_apercu_informations_expert` : `"{{ 19 + 1 }}"` → `{"texte": "20"}` ; `"{{ 19 + }}"` → clé `erreur`.
  - `test_ws_enregistrer_informations` : enregistre `lignes` en mode lignes → après rechargement, `informations` rend les mêmes valeurs, les autres options (`seuil_pile`, `informations`) sont inchangées et `alerteur.texte_informations()` rend la phrase.
  - `test_ws_enregistrer_informations_refuse` : 13 lignes → `lignes_invalides` ; mode `lignes` sans ligne → `lignes_invalides` ; mode expert avec `"{{ 19 + }}"` → `modele_invalide` ; options inchangées.
- [ ] **Étape 2 :** lancer → échecs.
- [ ] **Étape 3 : implémenter** les trois commandes (`require_admin`, `async_response`), ajoutées à `COMMANDES`. Validation du modèle : `Template(modele, hass).ensure_valid()`. Écriture : `hass.config_entries.async_update_entry(entree, options={**entree.options, mode, lignes, modele})` puis `send_result`.
- [ ] **Étape 4 :** suite complète → tout passe.
- [ ] **Étape 5 :** commit `feat: commandes du panneau pour le message d'informations`.

### Tâche 4 : carte du panneau

**Files :**
- Modify : `custom_components/alarm_management/frontend/alarm_management_panel.js`
- Test : `tests/test_frontend.py`

**Interfaces :**
- Consumes : les trois commandes de la Tâche 3.
- Produces : méthodes `_rendreInformations()`, `_ouvrirInformations()`, `_demanderApercu()`, `_enregistrerInformations()` ; zone `.zone-informations`.

Décision : `_rendre()` remplace aujourd'hui tout le `shadowRoot`, ce qui ferait perdre la saisie. Il construit désormais un squelette une seule fois (style, barre, `<main>` avec `.contenu` puis `.zone-informations`) et ne réécrit ensuite que `.contenu`. La carte est donc **après le Journal** (écart à la spec, qui la plaçait avant : c'est ce qui la sort de la zone redessinée).

- [ ] **Étape 1 : tests** (même style que les tests existants, par lecture du fichier) :
  - `test_panneau_informations_admin_seulement` : `_rendreInformations` contient `_estAdmin()` et `titre-informations`.
  - `test_panneau_informations_hors_zone_redessinee` : `_rendre` écrit dans `.contenu` et ne contient plus `this.shadowRoot.innerHTML =` hors construction du squelette (vérifier `_squelette` ou équivalent) ; `.zone-informations` n'est écrite que par `_rendreInformations`.
  - `test_panneau_informations_commandes` : le fichier contient les trois types `alarm_management/informations`, `apercu_informations`, `enregistrer_informations` ; `_demanderApercu` contient `setTimeout` et `400`.
  - `test_panneau_informations_libelles` : « Informations (touche 5) », « Lignes », « Expert », « Si inconnu », « Ajouter une ligne », « Ajouter un cas », « Valeur actuelle », « Enregistrer », « Annuler ».
- [ ] **Étape 2 :** lancer → échecs.
- [ ] **Étape 3 : implémenter** selon la section « Carte du panneau » de la spec, avec ces règles :
  - La saisie (`input`) met à jour `this._infos` **sans** redessiner la carte ; seuls les gestes de structure (ajouter, supprimer, monter, descendre, changer de mode, ouvrir, fermer) la redessinent.
  - L'aperçu met à jour seulement `.apercu` et, par ligne, `.valeur-ligne` (« Valeur actuelle : … → phrase », ou l'erreur).
  - Listes de choix : `<datalist>` des entités (`Object.keys(this._hass.states).sort()`), et des attributs de l'entité choisie.
  - Tout texte inséré passe par `esc()`.
  - Carte repliée : au premier rendu pour un administrateur, `informations` puis `apercu_informations` donnent le texte qui serait lu maintenant (rafraîchi à chaque ouverture et après enregistrement, pas à chaque changement d'état).
  - Après « Enregistrer » réussi : carte repliée, avis « Message d'informations enregistré. » ; en erreur, l'avis montre le message dans la carte.
- [ ] **Étape 4 :** suite complète → tout passe ; vérification à la main dans Home Assistant (Tâche 5).
- [ ] **Étape 5 :** commit `feat: carte d'édition du message d'informations dans le panneau`.

### Tâche 5 : documentation et version 0.2.2

**Files :**
- Modify : `manifest.json` (`"version": "0.2.2"`), `tests/test_manifest.py`, `README.md`, `CHANGELOG.md`, `ROADMAP.md`, `const.py` (commentaire « sms réservé à la 0.2.3 »)

- [ ] **Étape 1 :** `test_manifest` attend `0.2.2` ; le lancer → échec.
- [ ] **Étape 2 :** version ; CHANGELOG `## [0.2.2] — <date>` (Ajouté : éditeur ; Modifié : champ Jinja « mode expert », migration 1.3) ; README : section du choix 5 (carte, lignes, mode expert, exemple des trois lignes avec entités génériques), table des réglages, bandeau de version ; ROADMAP : 0.2.2 livrée, SMS OVH en 0.2.3 ; toutes les mentions « SMS … 0.2.2 » → 0.2.3.
- [ ] **Étape 3 :** suite complète → tout passe ; `git grep -n "0\.2\.2"` ne montre plus de SMS annoncés en 0.2.2.
- [ ] **Étape 4 :** commit `docs: éditeur du message d'informations, version 0.2.2`.
