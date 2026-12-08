# Piles dans le panneau (0.1.1) — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** afficher le niveau de pile de chaque capteur, télécommande et clavier dans le panneau, et suivre les piles des télécommandes et claviers comme celles des capteurs.

**Architecture:** `SuiviPiles` (capteurs.py) suit désormais toutes les sous-entrées qui ont une `entite_pile` et garde le dernier niveau lu ; la centrale publie ces niveaux dans `etat_public` et notifie à chaque changement. Les sous-entrées `telecommande` et `clavier` gagnent le champ `entite_pile` (proposé automatiquement à la création) et une étape de reconfiguration. Le panneau JS affiche les niveaux et une carte « Télécommandes et claviers ».

**Tech Stack:** Home Assistant ≥ 2026.3 (config subentries), Python 3.13+, pytest-homeassistant-custom-component, JS vanilla (web component du panneau).

**Spec:** `docs/superpowers/specs/2026-12-08-piles-panneau-design.md` (complète `docs/superpowers/specs/2026-12-08-alarm-management-design.md` § 5.3).

## Global Constraints

- Tests : sous WSL, `~/venvs/alarm_management/bin/pytest` depuis la racine du dépôt (`pytest.ini` : `pythonpath = .`). Toute la suite doit rester verte à chaque commit.
- Code, commentaires, messages, journal et libellés en français ; traductions `strings.json` = `translations/en.json` (anglais) et `translations/fr.json` (français) ; `test_traductions_completes` doit passer.
- Aucun code (code maître ZHA compris) n'est jamais prérempli ni renvoyé dans un formulaire réaffiché (Ruling 23 du lot 1).
- Un appareil sans entité de pile : aucune alerte, « — » dans le panneau.
- Sous-entrées existantes sans `entite_pile` : lues comme « pas de pile », aucune migration.
- `battery_low` garde la clé `capteur` et ajoute `appareil` (même identifiant).
- Une pile `binary_sensor` reste « faible / OK », sans pourcentage (`niveau: null`).
- Version 0.1.1. Commits : auteur `Stéphane Cadinot <scadinot@users.noreply.github.com>`, dernière ligne `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branche `claude/piles-panneau`, jamais de push sur `main`.

## Review Focus

1. Pile qui devient `unavailable` / `unknown` : aucun signal, le dernier niveau lu reste affiché (test en Tâche 1).
2. Même entité de pile désignée par deux sous-entrées : les deux appareils sont mis à jour (test en Tâche 1).
3. Redémarrage avec une télécommande déjà « pile faible » : pas de nouveau signal (restauration, test en Tâche 1).
4. Reconfiguration d'un clavier avec le code maître laissé vide : code inchangé, jamais suggéré dans le formulaire (test en Tâche 3).
5. Reconfiguration d'une télécommande avec le champ pile vidé : la pile n'est plus suivie, pas de reproposition automatique (test en Tâche 2).

---

### Task 1: Suivi des piles de tous les appareils et état public

**Files:**
- Modify: `custom_components/alarm_management/capteurs.py` (`SuiviPiles`)
- Modify: `custom_components/alarm_management/centrale.py` (`_capteurs` voisinage, `Centrale.__init__`, `etat_public`, `signaler_pile`)
- Test: `tests/test_centrale.py`

**Interfaces:**
- Produces :
  - `centrale._appareils(entry: ConfigEntry) -> tuple[dict[str, str], dict[str, str]]` : (noms `{subentry_id: title}` des sous-entrées `telecommande` et `clavier`, piles `{subentry_id: entite_pile}` de celles qui en ont une).
  - `Centrale.entites_piles: dict[str, str]` couvre capteurs + télécommandes + claviers.
  - `Centrale.nom_appareil(ident: str) -> str` : titre de la sous-entrée (capteur, télécommande ou clavier).
  - `Centrale.pile_mise_a_jour() -> None` (`@callback`) : notifie les écouteurs (pas de persistance).
  - `SuiviPiles.niveaux() -> dict[str, dict[str, Any]]` : `{ident: {"niveau": float | None, "faible": bool}}` pour chaque appareil dont la pile a été lue.
  - `etat_public()` ajoute `"telecommandes": {ident: nom}` (télécommandes et claviers, triés par ident) et `"piles": SuiviPiles.niveaux()` ; `"piles_faibles"` couvre tous les appareils.
  - Événement `alarm_management_battery_low` : `{"capteur": ident, "appareil": ident, "nom": nom, "niveau": niveau}` (+ `entity_id` ajouté par `_emettre`, inchangé).

- [ ] **Step 1: Écrire les tests (échouent)**

Dans `tests/test_centrale.py`, ajouter un outil `telecommande(ident, entite_event, **data)` qui construit une sous-entrée `telecommande` (données comme `TelecommandeFlow` : `source="event"`, `entite_event`, `ieee=None`, `actions` toutes vides sauf `disarm="disarm"`, `arret_autorise=False`, `ancienne_centrale=False`, `entite_pile=None`, surchargées par `**data` ; titre `ident.capitalize()`), puis :

```python
async def test_pile_faible_une_fois(hass, freezer):
    # existant : l'assertion des données devient
    assert [e.data for e in faibles] == [
        {"capteur": "porte", "appareil": "porte", "nom": "Porte", "niveau": 15.0, "entity_id": panneau}
    ]

async def test_niveaux_publies_et_notifies(hass, freezer):
    pile = "sensor.porte_entree_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "80")
    entree = await installer(hass, capteur("porte", PORTE, entite_pile=pile), capteur("baie", BAIE))
    centrale = entree.runtime_data
    assert centrale.etat_public()["piles"] == {"porte": {"niveau": 80.0, "faible": False}}
    appels = []
    centrale.ecouter(lambda: appels.append(1))
    hass.states.async_set(pile, "70")          # changement sans franchir le seuil
    await hass.async_block_till_done()
    assert appels and centrale.etat_public()["piles"]["porte"] == {"niveau": 70.0, "faible": False}
    hass.states.async_set(pile, "unavailable") # pas lisible : dernier niveau gardé
    await hass.async_block_till_done()
    assert centrale.etat_public()["piles"]["porte"] == {"niveau": 70.0, "faible": False}

async def test_pile_telecommande_suivie(hass, freezer):
    pile = "sensor.alarme_sc_batterie"
    hass.states.async_set("event.alarme_sc", "2026-12-08T19:00:00.000+00:00", {"event_type": "disarm"})
    hass.states.async_set(pile, "100")
    entree = await installer(hass, telecommande("sc", "event.alarme_sc", entite_pile=pile))
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    hass.states.async_set(pile, "10")
    await hass.async_block_till_done()
    etat = entree.runtime_data.etat_public()
    assert etat["telecommandes"] == {"sc": "Sc"}
    assert etat["piles"] == {"sc": {"niveau": 10.0, "faible": True}}
    assert etat["piles_faibles"] == ["sc"]
    assert [(e.data["appareil"], e.data["nom"]) for e in faibles] == [("sc", "Sc")]
    assert entree.runtime_data.journal.lire(types={"maintenance"})[0]["message"] == "Pile faible (10 %) : Sc"

async def test_pile_binaire_sans_pourcentage(hass, freezer):
    pile = "binary_sensor.clavier_batterie"
    hass.states.async_set(pile, "on")
    entree = await installer(hass, telecommande("t", "event.t", entite_pile=pile))
    assert entree.runtime_data.etat_public()["piles"] == {"t": {"niveau": None, "faible": True}}

async def test_meme_pile_deux_appareils(hass, freezer):
    pile = "sensor.commune_batterie"
    hass.states.async_set(PORTE, "off")
    hass.states.async_set(pile, "50")
    entree = await installer(
        hass, capteur("porte", PORTE, entite_pile=pile), telecommande("t", "event.t", entite_pile=pile)
    )
    hass.states.async_set(pile, "40")
    await hass.async_block_till_done()
    piles = entree.runtime_data.etat_public()["piles"]
    assert piles["porte"]["niveau"] == piles["t"]["niveau"] == 40.0

async def test_pile_telecommande_restauree_sans_nouveau_signal(hass, freezer, hass_storage):
    pile = "sensor.alarme_sc_batterie"
    hass.states.async_set(pile, "10")
    hass_storage[CLE_ETAT] = {"version": 1, "minor_version": 1, "key": CLE_ETAT, "data": {"piles": ["sc"]}}
    faibles = async_capture_events(hass, "alarm_management_battery_low")
    entree = await installer(hass, telecommande("sc", "event.alarme_sc", entite_pile=pile))
    assert entree.runtime_data.etat_public()["piles_faibles"] == ["sc"]
    assert faibles == []

async def test_telecommande_sans_pile_absente_des_piles(hass, freezer):
    entree = await installer(hass, telecommande("t", "event.t"))
    etat = entree.runtime_data.etat_public()
    assert etat["telecommandes"] == {"t": "T"} and etat["piles"] == {}
```

Ajuster aussi `tests/test_websocket.py::test_ws_etat` si elle compare l'état complet (nouvelles clés `telecommandes` et `piles`).

- [ ] **Step 2: Lancer les tests, vérifier qu'ils échouent**

Run: `~/venvs/alarm_management/bin/pytest tests/test_centrale.py -k "pile or niveaux" -q`
Expected: FAIL (`KeyError: 'piles'`, clé `appareil` absente, télécommande non suivie).

- [ ] **Step 3: Implémenter**

- `_appareils(entry)` à côté de `_capteurs` ; dans `Centrale.__init__`, fusionner ses piles dans `self.entites_piles` et garder ses noms (`self._noms_appareils`).
- `nom_appareil(ident)` : nom du capteur sinon de la télécommande/clavier ; `signaler_pile` l'utilise et ajoute `"appareil": ident` à l'événement.
- `SuiviPiles` : un dict `_niveaux` mis à jour dans `_evaluer` à chaque lecture lisible ; s'il change sans franchissement, appeler `centrale.pile_mise_a_jour()` (le franchissement notifie déjà via `signaler_pile`). `restaurer` reste filtré par `entites_piles` (couvre maintenant les télécommandes).
- `etat_public` : clés `telecommandes` et `piles` (voir Interfaces).

- [ ] **Step 4: Lancer toute la suite**

Run: `~/venvs/alarm_management/bin/pytest -q`
Expected: tout PASS.

- [ ] **Step 5: Commit**

```bash
git add custom_components/alarm_management/capteurs.py custom_components/alarm_management/centrale.py tests/test_centrale.py tests/test_websocket.py
git commit -m "feat: piles des télécommandes et claviers suivies, niveaux publiés"
```

---

### Task 2: Champ pile et reconfiguration de la télécommande

**Files:**
- Modify: `custom_components/alarm_management/config_flow_sousentrees.py` (`pile_proposee`, `TelecommandeFlow`)
- Modify: `custom_components/alarm_management/strings.json`, `translations/en.json`, `translations/fr.json` (`config_subentries.telecommande`)
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Consumes : `CONF_ENTITE_PILE` (const.py, existant).
- Produces :
  - `pile_de_l_appareil(hass: HomeAssistant, *, entite: str | None = None, ieee: str | None = None) -> str | None` : appareil de `entite` (registre des entités) sinon appareil ZHA de `ieee` (`dr.async_get(hass).async_get_device(connections={(dr.CONNECTION_ZIGBEE, ieee)})`) ; renvoie la première entité `sensor` de classe `battery` de cet appareil. `pile_proposee(hass, entite)` devient `pile_de_l_appareil(hass, entite=entite)` (le flux capteur garde son comportement).
  - Données de la sous-entrée `telecommande` : clé `entite_pile: str | None` en plus.
  - `TelecommandeFlow.async_step_reconfigure` (step_id `reconfigure`).

- [ ] **Step 1: Écrire les tests (échouent)**

```python
async def test_telecommande_pile_proposee_a_la_creation(hass, entree):
    entree.add_to_hass(hass)
    # appareil portant event.porte_cles et sensor.porte_cles_batterie (classe battery),
    # construit comme _appareil_porte
    ...
    await _sous_entree(hass, entree, "telecommande",
        {"nom": "Porte-clés", "source": "event", "entite_event": "event.porte_cles", "actions": {}})
    (t,) = _sous_entrees(entree, "telecommande")
    assert t.data["entite_pile"] == "sensor.porte_cles_batterie"

async def test_telecommande_zha_pile_proposee_par_ieee(hass, entree):
    # appareil enregistré avec connections={("zigbee", "00:15:8d:00:01:a2:b3:c4")} et un sensor battery
    ...
    assert t.data["entite_pile"] == "sensor.telecommande_batterie"

async def test_telecommande_pile_choisie_gardee(hass, entree):
    # entite_pile saisie explicitement : gardée telle quelle, même si l'appareil en propose une autre
    ...

async def test_telecommande_reconfigure(hass, entree):
    # création, puis reconfiguration : formulaire prérempli (nom, entite_event, actions),
    # step_id "reconfigure", nouvelle entite_pile enregistrée, titre modifiable,
    # résultat ABORT reason "reconfigure_successful"
    ...

async def test_telecommande_reconfigure_pile_videe(hass, entree):
    # pile proposée à la création, puis reconfiguration avec entite_pile absente :
    # data["entite_pile"] is None (pas de reproposition)
    ...
```

`test_telecommande_ancienne_centrale_par_defaut_faux` : le dictionnaire attendu gagne `"entite_pile": None`.

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `~/venvs/alarm_management/bin/pytest tests/test_config_flow.py -k telecommande -q`
Expected: FAIL.

- [ ] **Step 3: Implémenter**

Factoriser le schéma et la validation de `TelecommandeFlow.async_step_user` pour les partager avec `async_step_reconfigure` (préremplissage par `add_suggested_values_to_schema` à partir de `subentry.data` + `nom = subentry.title` ; mise à jour par `self.async_update_and_abort(entry, subentry, title=..., data=...)`). Champ `vol.Optional(CONF_ENTITE_PILE)` avec le même sélecteur que le capteur (`sensor`, classe `battery`). Proposition automatique **seulement à la création** quand le champ est vide. Règle `ancienne_centrale` inchangée (faux hors rodage). Traductions : libellé et aide du champ pile, étape `reconfigure`, abort `reconfigure_successful` (comme `capteur`).

- [ ] **Step 4: Lancer toute la suite**

Run: `~/venvs/alarm_management/bin/pytest -q`
Expected: tout PASS (dont `test_traductions_completes`, `test_formulaires_serialisables`).

- [ ] **Step 5: Commit**

```bash
git add custom_components/alarm_management/config_flow_sousentrees.py custom_components/alarm_management/strings.json custom_components/alarm_management/translations tests/test_config_flow.py
git commit -m "feat: pile et reconfiguration des télécommandes"
```

---

### Task 3: Champ pile et reconfiguration du clavier

**Files:**
- Modify: `custom_components/alarm_management/config_flow_sousentrees.py` (`ClavierFlow`)
- Modify: `strings.json`, `translations/en.json`, `translations/fr.json` (`config_subentries.clavier`)
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Consumes : `pile_de_l_appareil` (Tâche 2).
- Produces : données `clavier` avec `entite_pile: str | None` ; `ClavierFlow.async_step_reconfigure`.

- [ ] **Step 1: Écrire les tests (échouent)**

```python
async def test_clavier_pile_proposee(hass, entree):
    # appareil ZHA par IEEE avec sensor battery -> data["entite_pile"] proposé ;
    # sans appareil par IEEE mais entite_zha sur un appareil avec pile -> celle-là
    ...

async def test_clavier_reconfigure_code_maitre_vide_inchange(hass, entree):
    # création avec code_maitre_zha "4321" ; reconfiguration sans code :
    # _suggere(formulaire["data_schema"], "code_maitre_zha") is None
    # et data["code_maitre_zha"] == "4321" ; nouvelle entite_pile enregistrée
    ...

async def test_clavier_reconfigure_nouveau_code_controle(hass, entree):
    # nouveau code égal au code d'une personne -> errors {"code_maitre_zha": "code_deja_utilise"}
    # nouveau code libre -> enregistré
    ...
```

`test_clavier_cree` : le dictionnaire attendu gagne `"entite_pile": None`.

- [ ] **Step 2: Lancer, vérifier l'échec**

Run: `~/venvs/alarm_management/bin/pytest tests/test_config_flow.py -k clavier -q`
Expected: FAIL.

- [ ] **Step 3: Implémenter**

Même factorisation que la Tâche 2. Proposition à la création : `pile_de_l_appareil(hass, ieee=ieee)` puis, à défaut, `pile_de_l_appareil(hass, entite=entite_zha)`. Reconfiguration : code maître jamais suggéré ; vide = valeur actuelle gardée ; saisi = contrôlé contre les codes des personnes comme à la création.

- [ ] **Step 4: Lancer toute la suite**

Run: `~/venvs/alarm_management/bin/pytest -q`
Expected: tout PASS.

- [ ] **Step 5: Commit**

```bash
git add custom_components/alarm_management/config_flow_sousentrees.py custom_components/alarm_management/strings.json custom_components/alarm_management/translations tests/test_config_flow.py
git commit -m "feat: pile et reconfiguration des claviers"
```

---

### Task 4: Panneau, version 0.1.1 et documentation

**Files:**
- Modify: `custom_components/alarm_management/frontend/alarm_management_panel.js` (`_rendreCapteurs`, nouvelle `_rendreTelecommandes`, CSS)
- Modify: `custom_components/alarm_management/manifest.json` (`"version": "0.1.1"`), `tests/test_manifest.py`
- Modify: `README.md` (bandeau de version, section piles, reconfiguration télécommandes/claviers), `CHANGELOG.md` (entrée 0.1.1)

**Interfaces:**
- Consumes : `etat_public` → `telecommandes`, `piles`, `piles_faibles`, et `seuil` implicite via `faible`.

- [ ] **Step 1: Test du manifeste (échoue)**

`test_manifest` attend `"0.1.1"`. Run: `~/venvs/alarm_management/bin/pytest tests/test_manifest.py -q` → FAIL.

- [ ] **Step 2: Panneau**

Fonction `_pile(ident, e)` qui rend : `🔋 NN %` (entier arrondi) si `niveau` est un nombre ; `Faible` / `OK` si `niveau` est `null` ; `—` si l'ident est absent de `e.piles`. Classe CSS orange (`m-pile`) quand `faible`. Dans `_rendreCapteurs`, la pile s'affiche entre le nom et les marques ; la marque « Pile faible » est retirée (remplacée par l'affichage orange). Nouvelle carte « Télécommandes et claviers » (`aria-labelledby="titre-telecommandes"`), sous « Capteurs », listant `e.telecommandes` avec la même pile, sans bouton ; carte absente si `e.telecommandes` est vide. Tout texte passe par `esc()`.

- [ ] **Step 3: Version et documentation**

Manifeste 0.1.1 ; README : bandeau « Version 0.1.1 », la pile des télécommandes et claviers (champ, proposition automatique, reconfiguration, code maître vide = inchangé) et l'affichage dans le panneau ; CHANGELOG : entrée 0.1.1 datée du 08/12/2026.

- [ ] **Step 4: Lancer toute la suite**

Run: `~/venvs/alarm_management/bin/pytest -q`
Expected: tout PASS.

- [ ] **Step 5: Commit**

```bash
git add custom_components/alarm_management/frontend custom_components/alarm_management/manifest.json tests/test_manifest.py README.md CHANGELOG.md
git commit -m "feat: niveaux de pile dans le panneau, version 0.1.1"
```

---

## Après les tâches (hors plan, avec l'utilisateur)

PR vers `main`, relecture Copilot en français, fusion par l'utilisateur, tag `v0.1.1` ; mise à jour HACS dans HA ; reconfiguration des trois télécommandes existantes pour leur pile (`sensor.alarme_sc_battery_numeric`, `sensor.alarme_bc_battery_numeric`, `sensor.alarme_clavier_battery_numeric`) ; contrôle visuel du panneau.
