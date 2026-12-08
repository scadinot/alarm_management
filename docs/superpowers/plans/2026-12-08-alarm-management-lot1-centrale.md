# Alarm Management 0.1.0 (lot 1 — Centrale) Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** livrer la centrale d'alarme `alarm_management` 0.1.0 : modes, délais,
capteurs, codes, clavier et télécommandes, sirène, journal, persistance,
panneau et mode rodage, sans alerte à distance (lot 2).

**Architecture:** une machine d'états pure (`machine.py`, sans HA, horloge
injectée) décide de tout et renvoie des *effets* ; une couche HA
(`centrale.py`) lui donne les changements d'état des capteurs, les commandes
et les échéances, exécute les effets (sirène, événements, journal) et
persiste l'état. Configuration : une entrée principale (options) et des
sous-entrées `personne`, `capteur`, `telecommande`, `clavier`. Panneau
latéral en Web Component sans dépendance, alimenté par WebSocket, comme
`energy_cost`.

**Tech Stack:** Python 3.14, Home Assistant ≥ 2026.3.0,
`pytest-homeassistant-custom-component==0.13.375`, `hashlib.scrypt`,
Web Component JS sans dépendance.

**Spec:** `docs/superpowers/specs/2026-12-08-alarm-management-design.md`
(lire § 2, § 5.2 à § 5.6, § 5.9, § 5.11, § 5.12, § 6 et § 7 avant de
commencer).

## Global Constraints

- Domaine `alarm_management`, nom « Alarm Management », version `0.1.0`,
  `config_flow: true`, `single_config_entry: true`, `requirements: []`.
- `hacs.json` : `"homeassistant": "2026.3.0"`, `content_in_root: false`,
  `render_readme: true`.
- Python 3.14 ; tests `pytest-homeassistant-custom-component==0.13.375`,
  `pytest-cov>=5.0`, `pytest.ini` identique à `energy_cost`
  (`asyncio_mode = auto`).
- Commentaires, docstrings, README et textes affichés en **français** ;
  identifiants de code en français comme `energy_cost` (modules, classes,
  fonctions), sauf les noms d'actions HA (`arm`, `disarm`, `skip_delay`,
  `test_siren`) et d'événements (`alarm_management_*`) fixés par la spec.
- **Aucun identifiant d'entité en dur** dans le code : tout vient de la
  configuration.
- **Un code n'est jamais écrit en clair** : ni dans `.storage`, ni dans le
  journal, ni dans les traces (`_LOGGER`), ni dans les événements. Seule
  exception : le code maître ZHA d'un clavier (§ Task 6), qui n'est pas le
  code d'une personne.
- **Jamais d'arrêt sans code** sauf télécommande avec « arrêt autorisé », et
  télécommande « ancienne centrale » **uniquement en rodage**.
- Une alerte de **contrainte** n'apparaît dans aucune entité, aucun
  événement HA public, ni dans le panneau tant qu'elle n'est pas close
  (§ 5.4).
- Circuit : branche `claude/lot1-centrale`, PR vers `main`, relecture
  Copilot (la demander avec `gh pr edit <n> --add-reviewer "@copilot"` si elle
  ne part pas seule), CI verte ; tag `v0.1.0` après fusion.
- Commits : message en français, terminé par
  `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`.
- Environnement local : `py -3.14 -m venv .venv` puis
  `.venv/Scripts/python -m pip install -r requirements_test.txt` ; toutes les
  commandes de test ci-dessous sont lancées avec `.venv/Scripts/python -m
  pytest`.

## Valeurs par défaut fixées (choix du plan, dans l'esprit de la spec)

| Réglage | Clé d'options | Défaut |
|---|---|---|
| Rodage | `rodage` | `True` |
| Absent : sortie / entrée / sirène (s) | `modes.armed_away` | actif, 60 / 30 / 180 |
| Nuit | `modes.armed_night` | actif, 0 / 30 / 180 |
| Vacances | `modes.armed_vacation` | actif, 60 / 30 / 180 |
| Sirènes | `sirenes` | `[]` |
| Durée de sirène de panique (s) | `duree_panique` | 180 |
| Supervision (min) | `supervision_minutes` | 15 |
| Seuil de pile (%) | `seuil_pile` | 20 |
| Fenêtre des groupes (s) | `fenetre_groupe` | 60 |
| Proposer la marche au départ de tous | `proposer_au_depart` | `True` |
| Marche Absent automatique après (min, 0 = jamais) | `marche_auto_minutes` | 0 |
| Heure de mise en marche Nuit (`HH:MM` ou vide) | `heure_nuit` | vide |
| Action à l'heure de nuit | `action_nuit` | `"proposer"` (`"proposer"` ou `"armer"`) |
| Journal | — | 90 jours ou 5 000 entrées |
| Stabilisation au démarrage | — | fin du démarrage HA + 30 s, au plus 120 s |
| Anti-rebond « marche à la fermeture » | — | 5 s |
| Codes faux | — | 5 en 10 min par source → source bloquée 10 min ; clavier : 30 s entre essais |

Le **carillon** (§ 5.3) glisse au lot 4 (la spec l'autorise, § 7) : il a
besoin des annonces vocales.

## Review Focus

1. **Capteur qui papillonne pendant le délai de sortie** (porte ouverte,
   fermée, rouverte en 3 s) : la marche doit aboutir une seule fois, sans
   déclenchement fantôme → test `test_rebond_marche_a_la_fermeture` (Task 3).
2. **Entité de capteur supprimée ou renommée** dans HA : son état devient
   absent ; elle doit être traitée comme injoignable (supervision), pas
   ignorée → test `test_entite_absente_est_injoignable` (Task 8).
3. **Redémarrage de HA pendant `arming`, `pending` ou `triggered`** → tests
   `test_restaurer_*` (Task 4) et `test_redemarrage_porte_ouverte_declenche`
   (Task 8).
4. **Codes en collision** : deux personnes, ou code et code sous contrainte
   identiques → refus dans le formulaire, test
   `test_personne_code_deja_utilise` (Task 6).
5. **Événement de clavier inattendu** : mode d'armement inconnu, code absent,
   code à zéro initial (`"0123"`) → tests `test_clavier_*` (Task 9).

---

## Structure des fichiers

```
custom_components/alarm_management/
  __init__.py            # setup/unload, runtime_data = Centrale
  manifest.json
  const.py               # DOMAIN, clés de configuration, défauts, types
  machine.py             # machine d'états pure + effets
  codes.py               # hachage, vérification, blocage par source
  config_flow.py         # entrée principale, options, 4 sous-entrées
  stockage.py            # Store état + journal
  capteurs.py            # normalisation des états HA → EtatCapteur, piles
  sirene.py              # pilotage des sirènes (siren/switch)
  centrale.py            # liaison HA ↔ machine (minuteries, effets, persistance)
  commandes.py           # clavier ZHA, télécommandes, ancienne centrale
  automatismes.py        # départ de tous, heure de nuit
  alarm_control_panel.py, binary_sensor.py, sensor.py, button.py
  services.py, services.yaml
  websocket.py, frontend.py, frontend/alarm_management_panel.js
  strings.json, translations/fr.json, translations/en.json, icons.json
  brand/icon.png (256×256), brand/icon@2x.png (512×512)
tests/
  conftest.py, test_manifest.py, test_machine_*.py, test_codes.py,
  test_config_flow.py, test_stockage.py, test_centrale.py,
  test_commandes.py, test_entites.py, test_services.py,
  test_automatismes.py, test_websocket.py, test_frontend.py
.github/workflows/tests.yaml, "Validate HACS.yaml", "Validate Hassfest.yaml"
hacs.json, pytest.ini, requirements_test.txt, CHANGELOG.md, ROADMAP.md, README.md
```

---

### Task 1: Squelette, CI et entrée principale

**Files:**
- Create: `custom_components/alarm_management/{__init__.py,manifest.json,const.py,config_flow.py,strings.json,translations/fr.json,translations/en.json,brand/icon.png,brand/icon@2x.png}`
- Create: `hacs.json`, `pytest.ini`, `requirements_test.txt`, `.github/workflows/{tests.yaml,Validate HACS.yaml,Validate Hassfest.yaml}`
- Test: `tests/conftest.py`, `tests/test_manifest.py`, `tests/test_config_flow.py`

**Interfaces:**
- Produces: `const.DOMAIN = "alarm_management"`, `const.TITRE = "Alarme"`,
  les clés d'options du tableau ci-dessus (`CONF_RODAGE = "rodage"`,
  `CONF_MODES = "modes"`, `CONF_SIRENES = "sirenes"`, `CONF_DUREE_PANIQUE`,
  `CONF_SUPERVISION`, `CONF_SEUIL_PILE`, `CONF_FENETRE_GROUPE`,
  `CONF_PROPOSER_DEPART`, `CONF_MARCHE_AUTO`, `CONF_HEURE_NUIT`,
  `CONF_ACTION_NUIT`), `const.OPTIONS_PAR_DEFAUT: dict`, et les types de
  sous-entrée `SOUS_ENTREE_PERSONNE = "personne"`, `SOUS_ENTREE_CAPTEUR =
  "capteur"`, `SOUS_ENTREE_TELECOMMANDE = "telecommande"`,
  `SOUS_ENTREE_CLAVIER = "clavier"`.
- `AlarmManagementConfigFlow(ConfigFlow, domain=DOMAIN)`, `VERSION = 1`,
  `async_step_user` sans champ : crée l'entrée `title=TITRE`, `data={}`,
  `options=OPTIONS_PAR_DEFAUT`, `unique_id=DOMAIN`.

- [ ] **Step 1: Créer `.venv`, `requirements_test.txt` et `pytest.ini`** (contenu d'`energy_cost`, sans `home-assistant-frontend`), puis installer.
- [ ] **Step 2: Écrire les tests qui échouent**

```python
# tests/test_manifest.py
def test_manifest():
    data = json.loads(MANIFEST.read_text(encoding="utf-8"))
    assert data["domain"] == "alarm_management"
    assert data["name"] == "Alarm Management"
    assert data["version"] == "0.1.0"
    assert data["single_config_entry"] is True and data["config_flow"] is True
    assert data["requirements"] == []
    assert {"http", "frontend", "panel_custom", "websocket_api"} <= set(data["dependencies"])

def test_hacs():
    data = json.loads((RACINE / "hacs.json").read_text(encoding="utf-8"))
    assert data == {"name": "Alarm Management", "content_in_root": False,
                    "render_readme": True, "homeassistant": "2026.3.0"}

# tests/test_config_flow.py
async def test_creation_entree(hass):
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Alarme"
    assert result["options"] == OPTIONS_PAR_DEFAUT
    assert result["options"]["rodage"] is True

async def test_une_seule_entree(hass, entree):  # fixture `entree` de conftest
    entree.add_to_hass(hass)
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.ABORT
    assert result["reason"] == "single_instance_allowed"
```

- [ ] **Step 3: Lancer** `.venv/Scripts/python -m pytest tests/test_manifest.py tests/test_config_flow.py -v` → FAIL (module absent).
- [ ] **Step 4: Écrire le squelette.** `manifest.json` : `integration_type: "service"`, `iot_class: "calculated"`, `dependencies: ["http","frontend","panel_custom","websocket_api"]`, `after_dependencies: ["zha","mobile_app","person"]`, `codeowners: ["@scadinot"]`, liens `documentation`/`issue_tracker` vers le dépôt. `__init__.py` : `async_setup_entry` / `async_unload_entry` qui ne font rien d'autre que renvoyer `True` (complétés en Task 8). Icônes : bouclier d'alarme sur fond transparent, dessinées avec Pillow (outil local, pas une dépendance). Workflows : copies d'`energy_cost` avec `--cov=custom_components.alarm_management`. `strings.json` en anglais, `translations/fr.json` en français.
- [ ] **Step 5: Relancer** → PASS.
- [ ] **Step 6: Commit** `feat: squelette d'alarm_management et CI`.

---

### Task 2: Machine d'états — modes, délais, marche et arrêt

**Files:**
- Create: `custom_components/alarm_management/machine.py`
- Test: `tests/test_machine_modes.py`

**Interfaces:**
- Produces (tous dans `machine.py`) :
  - `class Etat(StrEnum)`: `ARRETEE="disarmed"`, `MISE_EN_MARCHE="arming"`,
    `ABSENT="armed_away"`, `NUIT="armed_night"`, `VACANCES="armed_vacation"`,
    `EN_ATTENTE="pending"`, `DECLENCHEE="triggered"`.
  - `class Mode(StrEnum)`: `ABSENT="armed_away"`, `NUIT="armed_night"`,
    `VACANCES="armed_vacation"` (mêmes valeurs que les états armés).
  - `@dataclass(frozen=True) class ReglagesMode`: `actif: bool`,
    `delai_sortie: int`, `delai_entree: int`, `duree_sirene: int`.
  - `@dataclass(frozen=True) class Reglages`: `modes: dict[Mode, ReglagesMode]`,
    `duree_panique: int`, `supervision: int` (secondes), `fenetre_groupe: int`,
    `rodage: bool`. `Reglages.depuis_options(options: Mapping) -> Reglages`.
  - Effets : `@dataclass(frozen=True) class Sirene: marche: bool; duree: int | None = None`
    et `@dataclass(frozen=True) class Evenement: nom: str; donnees: dict`
    (`Effet = Sirene | Evenement`).
  - Noms d'événements (constantes `EV_*`) : `"armed"`, `"arming"`,
    `"disarmed"`, `"failed_to_arm"`, `"pending"`, `"triggered"`, `"panic"`,
    `"duress"`, `"sensor_fault"`, `"sensor_restored"`, `"group_first"`,
    `"rearmed"`.
  - `class Machine`, constructeur `Machine(reglages: Reglages, capteurs: Mapping[str, Capteur])`
    (`Capteur` défini en Task 3 ; ici un dict vide suffit), attributs lus
    publiquement : `etat: Etat`, `mode: Mode | None`, `echeance: float | None`,
    `par: str | None`, `exclus: set[str]`, `declencheurs: list[str]`.
  - Méthodes (toutes prennent `maintenant: float`, secondes epoch, et
    renvoient `list[Effet]`) :
    `armer(mode, maintenant, *, par=None, forcer=False, sans_delai=False)`,
    `desarmer(maintenant, *, par=None, contrainte=False)`,
    `panique(maintenant, *, par=None)`, `passer_delai(maintenant)`,
    `tic(maintenant)`. Et `prochaine_echeance() -> float | None`.

- [ ] **Step 1: Écrire les tests qui échouent**

```python
R = Reglages.depuis_options(OPTIONS_PAR_DEFAUT)

def test_marche_absent_avec_delai():
    m = Machine(R, {})
    eff = m.armer(Mode.ABSENT, 1000.0, par="Stéphane")
    assert m.etat is Etat.MISE_EN_MARCHE and m.echeance == 1060.0
    assert Evenement("arming", {"mode": "armed_away", "delai": 60, "par": "Stéphane"}) in eff
    assert m.tic(1059.9) == [] and m.etat is Etat.MISE_EN_MARCHE
    eff = m.tic(1060.0)
    assert m.etat is Etat.ABSENT and any(e.nom == "armed" for e in eff)

def test_marche_nuit_sans_delai_directe():
    m = Machine(R, {}); m.armer(Mode.NUIT, 0.0)
    assert m.etat is Etat.NUIT and m.echeance is None

def test_sans_delai_et_passer_delai():
    m = Machine(R, {}); m.armer(Mode.ABSENT, 0.0, sans_delai=True)
    assert m.etat is Etat.ABSENT
    m2 = Machine(R, {}); m2.armer(Mode.VACANCES, 0.0); m2.passer_delai(5.0)
    assert m2.etat is Etat.VACANCES

def test_mode_desactive_refuse():
    r = replace(R, modes={**R.modes, Mode.VACANCES: replace(R.modes[Mode.VACANCES], actif=False)})
    m = Machine(r, {}); eff = m.armer(Mode.VACANCES, 0.0)
    assert m.etat is Etat.ARRETEE
    assert Evenement("failed_to_arm", {"mode": "armed_vacation", "raison": "mode_inactif", "capteurs": []}) in eff

def test_arret_depuis_tout_etat():
    for preparer in (lambda m: m.armer(Mode.ABSENT, 0.0), lambda m: m.armer(Mode.NUIT, 0.0)):
        m = Machine(R, {}); preparer(m); eff = m.desarmer(10.0, par="Béatrice")
        assert m.etat is Etat.ARRETEE and m.par == "Béatrice"
        assert any(e.nom == "disarmed" for e in eff)

def test_panique_depuis_arret_revient_a_l_arret():
    m = Machine(R, {}); eff = m.panique(0.0, par="clavier")
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    eff = m.tic(180.0)
    assert m.etat is Etat.ARRETEE and Sirene(False) in eff

def test_panique_en_marche_revient_au_mode():
    m = Machine(R, {}); m.armer(Mode.NUIT, 0.0); m.panique(1.0)
    m.tic(181.0); assert m.etat is Etat.NUIT

def test_contrainte_arrete_et_emet_duress_seulement():
    m = Machine(R, {}); m.armer(Mode.NUIT, 0.0)
    eff = m.desarmer(5.0, par="Stéphane", contrainte=True)
    assert m.etat is Etat.ARRETEE
    noms = [e.nom for e in eff if isinstance(e, Evenement)]
    assert noms == ["disarmed", "duress"]
```

- [ ] **Step 2: Lancer** `pytest tests/test_machine_modes.py -v` → FAIL.
- [ ] **Step 3: Implémenter** les classes et méthodes ci-dessus. `desarmer(contrainte=True)` produit exactement les mêmes effets qu'un arrêt normal **plus** `Evenement("duress", {"par": ...})` ; c'est `centrale.py` qui le masque (Task 8). Une panique mémorise l'état d'avant (`_avant_panique`) et y revient à `tic` quand `echeance` est atteinte.
- [ ] **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: machine d'états, modes et délais`.

---

### Task 3: Machine d'états — capteurs, options, supervision, groupes

**Files:**
- Modify: `custom_components/alarm_management/machine.py`
- Test: `tests/test_machine_capteurs.py`

**Interfaces:**
- Produces :
  - `class TypeCapteur(StrEnum)`: `PORTE="porte"`, `FENETRE="fenetre"`,
    `MOUVEMENT="mouvement"`, `SABOTAGE="sabotage"`, `ENVIRONNEMENT="environnement"`.
  - `class EtatCapteur(StrEnum)`: `OUVERT`, `FERME`, `INJOIGNABLE`, `INCONNU`.
  - `@dataclass(frozen=True) class Capteur`: `ident: str` (id de sous-entrée),
    `nom: str`, `type: TypeCapteur`, `modes: frozenset[Mode]`,
    `delai_sortie: bool`, `delai_entree: bool`, `delai_entree_propre: int | None`,
    `toujours_actif: bool`, `ouvert_permis: bool`, `marche_fermeture: bool`,
    `exclusion_auto: frozenset[Mode]`, `si_injoignable: bool`,
    `groupe: str | None`, `incendie: bool` (vrai pour un capteur
    d'environnement dont le `device_class` est `smoke`, `gas`,
    `carbon_monoxide` ou `heat` ; calculé par la configuration, Task 6).
  - `DEFAUTS_PAR_TYPE: dict[TypeCapteur, dict]` (tableau § 5.3 de la spec :
    Porte = Absent/Nuit/Vacances + délai d'entrée + marche à la fermeture ;
    Fenêtre = Absent/Nuit/Vacances, immédiat ; Mouvement = Absent/Vacances +
    délais de sortie et d'entrée ; Sabotage = tous, immédiat ;
    Environnement = toujours actif, aucun mode).
  - `Machine.capteur(ident: str, etat: EtatCapteur, maintenant: float) -> list[Effet]`.
  - `Machine.pret(mode: Mode) -> list[str]` : idents des capteurs qui
    empêcheraient la marche (vide = prête).

Règles à implémenter (spec § 5.2, § 5.3) :
- marche refusée (`failed_to_arm`, `raison="capteurs_ouverts"`, liste) si un
  capteur surveillé dans le mode est ouvert, sans `delai_sortie`, sans
  `ouvert_permis` et sans `exclusion_auto` pour ce mode ; `forcer=True`
  exclut ces capteurs jusqu'à l'arrêt ;
- `exclusion_auto` : le capteur ouvert est exclu (événement `armed` avec
  `exclus`) ;
- `ouvert_permis` : la 1ʳᵉ activation après la marche est ignorée, la
  suivante (après une fermeture) compte ;
- `marche_fermeture` : la fermeture pendant `arming` termine la marche
  **après 5 s sans réouverture** ; ouverture pendant `arming` d'un capteur
  avec `delai_sortie` : ignorée ;
- armé : activation d'un capteur surveillé non exclu → `pending`
  (`delai_entree_propre` sinon délai d'entrée du mode) si `delai_entree`,
  sinon `triggered` ; en `pending`, un capteur immédiat déclenche tout de
  suite ;
- `triggered` : `Sirene(True, duree_sirene)` ; à l'échéance, `Sirene(False)`,
  retour au mode armé, événement `rearmed`, et **exclusion jusqu'à l'arrêt**
  des capteurs encore ouverts ;
- `toujours_actif` : ouverture → `Evenement("triggered", {"categorie": "incendie" | "fuite", ...})`
  sans changer `etat` ; si `incendie`, `Sirene(True, duree_panique)` puis
  `Sirene(False)` à l'échéance (spec § 5.6 : sirène pour l'incendie, pas
  pour la fuite) ;
- injoignable : `sensor_fault` après `supervision` secondes continues
  d'`INJOIGNABLE`/`INCONNU` ; `sensor_restored` au retour ; si armé, surveillé
  et `si_injoignable` → traité comme une activation au moment où il devient
  injoignable ;
- groupes : une activation d'un capteur de groupe → `group_first`, pas de
  déclenchement ; un **autre** capteur du même groupe dans `fenetre_groupe`
  secondes → règles normales.

- [ ] **Step 1: Écrire les tests qui échouent** (un test par règle, noms imposés) :
  `test_refus_capteur_ouvert`, `test_forcer_exclut_jusqu_a_l_arret`,
  `test_exclusion_auto`, `test_ouvert_permis_premiere_activation_ignoree`,
  `test_marche_a_la_fermeture`, `test_rebond_marche_a_la_fermeture`
  (ouvert→fermé→ouvert en 3 s pendant `arming` : pas de marche anticipée, un
  seul `armed` à l'échéance), `test_delai_entree_puis_declenchement`,
  `test_delai_entree_propre`, `test_immediat_pendant_attente`,
  `test_nuit_ignore_mouvement`, `test_retour_en_marche_apres_sirene_et_exclusion`,
  `test_toujours_actif_ne_change_pas_l_etat`,
  `test_incendie_sirene_fuite_sans_sirene`,
  `test_supervision_apres_15_minutes` (899 s : rien ; 900 s : `sensor_fault`),
  `test_injoignable_declenche_si_option`, `test_groupe_deux_capteurs`,
  `test_groupe_meme_capteur_deux_fois_ne_declenche_pas`, `test_pret`.

```python
def test_retour_en_marche_apres_sirene_et_exclusion():
    m = Machine(R, {"baie": capteur("baie", TypeCapteur.FENETRE)})
    m.armer(Mode.NUIT, 0.0)
    eff = m.capteur("baie", EtatCapteur.OUVERT, 10.0)
    assert m.etat is Etat.DECLENCHEE and Sirene(True, 180) in eff
    eff = m.tic(190.0)
    assert m.etat is Etat.NUIT and "baie" in m.exclus and Sirene(False) in eff
    assert m.capteur("baie", EtatCapteur.FERME, 200.0) == []
    assert m.capteur("baie", EtatCapteur.OUVERT, 210.0) == []   # exclu jusqu'à l'arrêt
```

- [ ] **Step 2: Lancer** `pytest tests/test_machine_capteurs.py -v` → FAIL.
- [ ] **Step 3: Implémenter** dans `machine.py`. `prochaine_echeance()` renvoie le minimum de : `echeance`, fin de l'anti-rebond, fin de supervision de chaque capteur injoignable, fin de fenêtre de chaque groupe ouvert.
- [ ] **Step 4: Relancer** `pytest tests/test_machine_*.py -v` → PASS.
- [ ] **Step 5: Commit** `feat: capteurs, options, supervision et groupes`.

---

### Task 4: Machine d'états — instantané, restauration, stabilisation

**Files:**
- Modify: `custom_components/alarm_management/machine.py`
- Test: `tests/test_machine_restauration.py`

**Interfaces:**
- Produces : `Machine.instantane() -> dict` (JSON pur : `etat`, `mode`,
  `echeance`, `par`, `exclus`, `declencheurs`, `avant_panique`,
  `injoignables_depuis`) ;
  `Machine.restaurer(donnees: dict, reglages, capteurs, maintenant: float) -> Machine` (classmethod) ;
  `Machine.demarrer(maintenant: float, etats: Mapping[str, EtatCapteur], *, fin: float) -> list[Effet]`
  qui pose la stabilisation jusqu'à `fin` ; pendant la stabilisation,
  `capteur()` met à jour l'état connu sans rien décider ; à `fin`, `tic()`
  appelle `_reevaluer(maintenant)`.

Règles (spec § 5.11) : armé → restauré ; `arming` → délai de sortie relancé
en entier ; `pending` ou `triggered` → `triggered`, sirène relancée pour le
reste de son échéance si elle est encore dans le futur, sinon retour au
mode ; un capteur exclu le reste ; un identifiant de capteur disparu de la
configuration est ignoré. Réévaluation : surveillé + non exclu + ouvert →
règles normales (délai d'entrée compris) ; toujours actif ouvert →
événement ; injoignable → supervision qui démarre à `maintenant`.

- [ ] **Step 1: Tests** `test_instantane_aller_retour`, `test_restaurer_arme`,
  `test_restaurer_mise_en_marche_relance_le_delai`,
  `test_restaurer_attente_devient_declenchee`,
  `test_restaurer_declenchee_echeance_passee_revient_au_mode`,
  `test_restaurer_capteur_disparu_ignore`,
  `test_stabilisation_ignore_inconnu_vers_ouvert`,
  `test_reevaluation_porte_ouverte_declenche_avec_delai`,
  `test_reevaluation_fumee_active`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: persistance et redémarrage de la machine`.

---

### Task 5: Codes

**Files:**
- Create: `custom_components/alarm_management/codes.py`
- Test: `tests/test_codes.py`

**Interfaces:**
- Produces :
  - `hacher(code: str) -> str` : `hashlib.scrypt` (n=2**14, r=8, p=1,
    sel 16 octets `os.urandom`), format `"scrypt$<n>$<r>$<p>$<sel hex>$<empreinte hex>"`.
  - `verifier(code: str, empreinte: str) -> bool` : `hmac.compare_digest`.
  - `code_valide(code: str) -> bool` : 4 à 12 chiffres.
  - `@dataclass(frozen=True) class Personne`: `ident`, `nom`, `empreinte`,
    `empreinte_contrainte: str | None`, `arret_permis: bool`,
    `entite_personne: str | None`, `notify: str | None`, `telephone: str | None`.
  - `@dataclass(frozen=True) class Resultat`: `personne: Personne | None`,
    `contrainte: bool`, `bloque: bool`, `attente: float` (secondes avant
    nouvel essai, clavier).
  - `class Verificateur(personnes: Sequence[Personne])` :
    `verifier(source: str, code: str, maintenant: float) -> Resultat`,
    `instantane() -> dict`, `restaurer(donnees: dict) -> None`.
    Sources : `"clavier:<ieee>"` (jamais bloquée, 30 s entre essais après
    5 erreurs), `"panneau"`, `"service"`, `"telephone:<numero>"`,
    `"sms:<numero>"` (lots 2-3).
  - `SOURCE_CLAVIER = "clavier:"` (préfixe).

- [ ] **Step 1: Tests**

```python
def test_hachage_ne_contient_pas_le_code():
    e = hacher("4821"); assert "4821" not in e and verifier("4821", e) and not verifier("4822", e)

def test_code_zero_initial():
    assert verifier("0123", hacher("0123")) and not verifier("123", hacher("0123"))

def test_contrainte_reconnue():
    p = personne(code="1111", contrainte="9999")
    r = Verificateur([p]).verifier("panneau", "9999", 0.0)
    assert r.personne == p and r.contrainte is True

def test_blocage_par_source_isolee():
    v = Verificateur([personne(code="1111")])
    for i in range(5): assert v.verifier("sms:0033600000000", "0000", float(i)).personne is None
    assert v.verifier("sms:0033600000000", "1111", 10.0).bloque is True
    assert v.verifier("panneau", "1111", 10.0).personne is not None
    assert v.verifier("sms:0033600000000", "1111", 611.0).personne is not None

def test_clavier_jamais_bloque_mais_ralenti():
    v = Verificateur([personne(code="1111")]); s = "clavier:00:11"
    for i in range(5): v.verifier(s, "0000", float(i))
    r = v.verifier(s, "1111", 10.0); assert r.personne is None and r.attente == pytest.approx(24.0)
    assert v.verifier(s, "1111", 34.0).personne is not None
```
  plus `test_code_valide` (`"123"` faux, `"1234"` vrai, `"12a4"` faux) et
  `test_verificateur_instantane`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: codes hachés et blocage par source`.

---

### Task 6: Configuration — options et sous-entrées

**Files:**
- Modify: `custom_components/alarm_management/config_flow.py`, `const.py`, `strings.json`, `translations/*.json`
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Consumes : `codes.hacher`, `codes.verifier`, `codes.code_valide` ;
  `machine.TypeCapteur`, `machine.Mode`, `machine.DEFAUTS_PAR_TYPE`.
- Produces :
  - **Options** (`OptionsFlow`, une étape `init` en sections HA
    `data_entry_flow.section` : *Modes*, *Sirène*, *Surveillance*,
    *Automatismes*, *Rodage*) qui écrit exactement les clés de
    `OPTIONS_PAR_DEFAUT`.
  - Sous-entrée **`personne`** (`ConfigSubentryFlow`, étapes `user` et
    `reconfigure`), `data` : `code` (empreinte), `contrainte` (empreinte ou
    `None`), `arret_permis: bool`, `entite_personne`, `notify`,
    `telephone` (format `0033…`) ; titre = nom. En reconfiguration, champ de
    code vide = code inchangé. Erreurs : `code_invalide`,
    `code_deja_utilise` (le code ou le code sous contrainte vérifie une
    empreinte existante d'une autre personne), `contrainte_egale_code`.
  - Sous-entrée **`capteur`**, `data` : `entite`, `type`, `modes`,
    `delai_sortie`, `delai_entree`, `delai_entree_propre`, `toujours_actif`,
    `ouvert_permis`, `marche_fermeture`, `exclusion_auto`, `si_injoignable`,
    `groupe`, `entite_pile`, `incendie` (déduit du `device_class` de
    l'entité, non saisi). Deux étapes : `user` (entité `binary_sensor`
    ou `event`, type) puis `options` pré-remplie avec
    `DEFAUTS_PAR_TYPE[type]` et l'entité de pile proposée (entité
    `sensor` de `device_class: battery` du même appareil, via les registres).
    Titre = nom affiché de l'entité.
  - Sous-entrée **`telecommande`**, `data` : `source` (`"event"` ou
    `"zha"`), `entite_event`, `ieee`, `actions: {"armed_away": str,
    "armed_night": str, "disarm": str, "panic": str}` (vide = aucune),
    `arret_autorise: bool` (défaut `False`), `ancienne_centrale: bool`
    (défaut `False`, libellé « Ancienne centrale (rodage seulement) »).
  - Sous-entrée **`clavier`**, `data` : `ieee`, `entite_zha`
    (`alarm_control_panel` du clavier ou vide), `code_maitre_zha` (texte ;
    c'est le code de ZHA, pas celui d'une personne).
  - Toute modification d'options ou de sous-entrée recharge l'entrée
    (`add_update_listener` posé en Task 8).

- [ ] **Step 1: Tests** (par flux, noms imposés) :
  `test_options_ecrit_toutes_les_cles`, `test_personne_code_hache`
  (l'empreinte stockée ne contient pas le code ; `verifier` la valide),
  `test_personne_code_invalide`, `test_personne_code_deja_utilise`,
  `test_personne_contrainte_egale_code`,
  `test_personne_reconfigure_code_vide_inchange`,
  `test_capteur_defauts_par_type` (Porte → `delai_entree` et
  `marche_fermeture` cochés), `test_capteur_pile_proposee`
  (appareil avec une entité batterie → champ pré-rempli),
  `test_telecommande_ancienne_centrale_par_defaut_faux`,
  `test_clavier_cree`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter**, libellés en français dans `translations/fr.json`. **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: configuration, personnes, capteurs, télécommandes, claviers`.

---

### Task 7: Stockage et journal

**Files:**
- Create: `custom_components/alarm_management/stockage.py`
- Test: `tests/test_stockage.py`

**Interfaces:**
- Produces :
  - `class Stockage(hass)` : `async_charger() -> dict` (instantanés machine et
    vérificateur, `{}` si absent ou illisible), `planifier(instantane: dict)`
    (`Store.async_delay_save`, 1 s), `async_ecrire_maintenant(instantane)`.
    Clé `alarm_management.etat`, version 1.
  - `@dataclass class Entree`: `horodatage: str` (ISO UTC), `type: str`,
    `message: str`, `par: str | None = None`, `capteur: str | None = None`,
    `masque: bool = False`, `alerte: str | None = None`.
  - `class Journal(hass)` : `async_charger()`, `ajouter(entree: Entree)`,
    `lire(*, types: set[str] | None = None, limite: int = 200, avec_masques: bool = False) -> list[Entree]`
    (plus récent d'abord), `demasquer(alerte: str)` ; purge à l'ajout :
    plus de 90 jours ou au-delà de 5 000 entrées. Clé
    `alarm_management.journal`.

- [ ] **Step 1: Tests** `test_etat_aller_retour`, `test_etat_illisible_donne_vide`,
  `test_journal_ordre_et_filtre`, `test_journal_purge_90_jours`,
  `test_journal_purge_5000`, `test_journal_masque_invisible_puis_demasque`,
  `test_journal_ne_contient_jamais_de_code` (ajout d'une entrée de code faux :
  le texte stocké ne contient pas le code saisi — le message est construit
  par l'appelant, ce test fixe le contrat avec `centrale.message_code_faux()`
  de la Task 8 ; l'écrire ici avec une chaîne et le compléter en Task 8).
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: stockage de l'état et journal`.

---

### Task 8: Centrale — liaison HA, capteurs, sirène, redémarrage, rodage

**Files:**
- Create: `custom_components/alarm_management/{centrale.py,capteurs.py,sirene.py}`
- Modify: `custom_components/alarm_management/__init__.py`
- Test: `tests/test_centrale.py`

**Interfaces:**
- Consumes : `Machine`, `Reglages`, `Capteur`, `EtatCapteur`, effets (Tasks
  2-4) ; `Verificateur`, `Personne` (Task 5) ; `Stockage`, `Journal`,
  `Entree` (Task 7) ; données des sous-entrées (Task 6).
- Produces :
  - `capteurs.normaliser(state: State | None, *, inverse: bool = False) -> EtatCapteur` :
    `None` (entité absente) et `unavailable` → `INJOIGNABLE` ; `unknown` →
    `INCONNU` ; `on` → `OUVERT` ; `off` → `FERME` ; entité `event` : tout
    nouvel horodatage → `OUVERT` suivi immédiatement de `FERME`.
  - `capteurs.SuiviPiles(hass, centrale)` : sous le seuil → entrée de journal
    `maintenance` et événement `alarm_management_battery_low` une fois par
    franchissement.
  - `sirene.Sirenes(hass, entites: list[str], rodage: bool)` :
    `async_marche(duree: int | None)`, `async_arret()`, `async_essai()`
    (2 s) ; `siren.turn_on` avec `duration` si l'entité le permet, sinon
    `turn_on` puis arrêt programmé ; `switch.*` : `turn_on`/`turn_off`. En
    rodage : aucun appel, journal « sirène inhibée (rodage) ».
  - `class Centrale` (stockée en `entry.runtime_data`) :
    `async_demarrer()`, `async_arreter()`,
    `async_armer(mode: Mode, *, code: str | None, source: str, forcer=False, sans_delai=False) -> bool`,
    `async_desarmer(*, code: str | None, source: str, sans_code_par: str | None = None) -> bool`,
    `async_panique(*, par: str)`, `async_passer_delai()`,
    `async_essai_sirene()`, `async_exclure(ident: str, exclure: bool)`,
    `etat_public() -> dict` (état, mode, délai restant, capteurs ouverts /
    exclus / injoignables / piles, dernier événement **non masqué**),
    `ecouter(rappel) -> Callable` (pour entités et WebSocket),
    propriété `machine`, propriété `journal`.
  - Événements HA émis : `alarm_management_<nom>` pour chaque `Evenement` de
    la machine **sauf `duress`**, jamais émis sur le bus (seulement journal
    masqué, clé d'alerte unique, conservée pour le lot 2), avec
    `donnees` + `entity_id` du panneau d'alarme ; `alarm_management_wrong_code`
    (`source`, sans le code).
  - Arrêt avec code : `Verificateur.verifier` ; personne sans
    `arret_permis` → refus `not_allowed` ; contrainte → `machine.desarmer(contrainte=True)`.
  - Démarrage : `Machine.restaurer` depuis `Stockage`, puis
    `machine.demarrer(..., fin=<EVENT_HOMEASSISTANT_STARTED> + 30 s, au plus 120 s)` ;
    une seule minuterie (`async_track_point_in_utc_time`) reposée sur
    `prochaine_echeance()` après chaque appel à la machine ; instantané
    persisté après chaque changement d'état.
  - Rechargement de l'entrée à chaque modification d'options ou de
    sous-entrée (`entry.add_update_listener`).

- [ ] **Step 1: Tests** (HA réel de test, entités `binary_sensor` simulées par `hass.states.async_set`, `siren` par `async_mock_service`) :
  `test_entite_absente_est_injoignable`,
  `test_marche_puis_intrusion_sirene`, `test_rodage_aucun_appel_sirene`,
  `test_arret_code_faux_emet_wrong_code_sans_code`,
  `test_arret_personne_sans_droit_refuse`,
  `test_contrainte_invisible_bus_et_etat_public` (aucun événement
  `alarm_management_duress`, `etat_public()["dernier_evenement"]` ne la montre
  pas, journal `lire()` sans masques ne la contient pas),
  `test_redemarrage_porte_ouverte_declenche` (armé, porte ouverte pendant
  l'arrêt : après démarrage + stabilisation, `pending` puis `triggered`),
  `test_redemarrage_restaure_le_mode`, `test_pile_faible_une_fois`,
  `test_essai_sirene_2_secondes`, `test_rechargement_sur_modification_sous_entree`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** `pytest -v` (toute la suite) → PASS.
- [ ] **Step 5: Commit** `feat: centrale, sirène, piles et redémarrage`.

---

### Task 9: Commandes — clavier ZHA, télécommandes, ancienne centrale, panique

**Files:**
- Create: `custom_components/alarm_management/commandes.py`
- Modify: `custom_components/alarm_management/centrale.py` (démarrage des écoutes)
- Test: `tests/test_commandes.py`

**Interfaces:**
- Consumes : `Centrale.async_armer`, `async_desarmer`, `async_panique` (Task 8).
- Produces : `class Commandes(hass, centrale, claviers, telecommandes, rodage)` avec
  `async_demarrer() -> None` et `arreter() -> None`.
  - **Clavier** : écoute `zha_event` dont `device_ieee` est un clavier
    configuré. `command == "arm"` : `args.arm_mode_description`
    `"Disarm"` → arrêt avec `args.code` ; `"Arm_All_Zones"` → Absent ;
    `"Arm_Night_Sleep_Only"` et `"Arm_Day_Home_Only"` → Nuit ; autre valeur →
    journal « mode de clavier inconnu » sans action. `command` `"panic"`,
    `"emergency"` ou `"fire"` → panique. Le code est **toujours traité comme
    une chaîne** (zéros initiaux conservés). Source = `"clavier:<ieee>"`.
    Retour d'état : si `entite_zha` et `code_maitre_zha` sont renseignés,
    après chaque changement d'état de la centrale, appel de
    `alarm_control_panel.alarm_arm_away` / `alarm_arm_night` /
    `alarm_disarm` / `alarm_trigger` sur `entite_zha` avec le code maître,
    sans boucle (ignorer l'état que l'on vient soi-même d'envoyer).
  - **Télécommande** `source="event"` : changement d'état de `entite_event`,
    `event_type` comparé aux `actions` ; `source="zha"` : `zha_event` de
    `ieee`, `command` comparé. Marche sans code ; arrêt seulement si
    `arret_autorise` (`sans_code_par=<titre>`) ; panique toujours.
  - **Ancienne centrale** (`ancienne_centrale=True`) : ignorée hors rodage
    (journal « commande de l'ancienne centrale ignorée, rodage coupé »).

- [ ] **Step 1: Tests** `test_clavier_arm_all_zones_absent`,
  `test_clavier_disarm_code_zero_initial` (`"0123"`),
  `test_clavier_mode_inconnu_journalise`, `test_clavier_code_absent_refuse`,
  `test_clavier_ieee_inconnu_ignore`, `test_clavier_retour_etat_sans_boucle`,
  `test_telecommande_event_marche_nuit`,
  `test_telecommande_arret_interdit_par_defaut`,
  `test_telecommande_arret_autorise`, `test_telecommande_zha_panique`,
  `test_ancienne_centrale_suivie_en_rodage`,
  `test_ancienne_centrale_ignoree_hors_rodage`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: clavier, télécommandes et suivi de l'ancienne centrale`.

---

### Task 10: Entités et actions

**Files:**
- Create: `custom_components/alarm_management/{alarm_control_panel.py,binary_sensor.py,sensor.py,button.py,services.py,services.yaml,icons.json}`
- Modify: `__init__.py` (plateformes, actions), `strings.json`, `translations/*.json`
- Test: `tests/test_entites.py`, `tests/test_services.py`

**Interfaces:**
- Consumes : `Centrale` (Task 8).
- Produces :
  - `alarm_control_panel` « Alarme » (unique_id `<entry_id>_alarme`) :
    `supported_features` ARM_AWAY | ARM_NIGHT | ARM_VACATION | TRIGGER,
    `code_format = CodeFormat.NUMBER`, `code_arm_required = False` ;
    attributs `capteurs_ouverts`, `capteurs_exclus`, `par`, `delai`,
    `dernier_declenchement` ; `alarm_trigger` = panique ;
    source `"service"`.
  - 3 `binary_sensor` « Prête — Absent / Nuit / Vacances » (unique_id
    `<entry_id>_prete_<mode>`), vrai si `machine.pret(mode) == []`, absents
    pour un mode inactif.
  - `sensor` « Dernier événement » (`<entry_id>_dernier_evenement`), texte
    du dernier événement non masqué.
  - `button` « Essai de sirène » (`<entry_id>_essai_sirene`).
  - Actions `alarm_management.arm` (`mode`: `away`/`night`/`vacation`,
    `code` facultatif, `force`, `skip_delay`), `alarm_management.disarm`
    (`code`), `alarm_management.skip_delay`, `alarm_management.test_siren`,
    déclarées dans `services.yaml` avec libellés français.

- [ ] **Step 1: Tests** `test_panneau_etats_suivent_la_machine`,
  `test_panneau_arret_code_faux_leve_erreur` (`ServiceValidationError`),
  `test_prete_suit_les_capteurs`, `test_prete_absente_si_mode_inactif`,
  `test_dernier_evenement_masque_contrainte`, `test_bouton_essai_sirene`,
  `test_action_arm_force`, `test_action_skip_delay`,
  `test_action_disarm_code`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: entités et actions`.

---

### Task 11: Automatismes — départ de tous, heure de nuit

**Files:**
- Create: `custom_components/alarm_management/automatismes.py`
- Modify: `centrale.py` (démarrage)
- Test: `tests/test_automatismes.py`

**Interfaces:**
- Consumes : `Centrale.async_armer`, personnes (`entite_personne`,
  `notify`) ; options `proposer_au_depart`, `marche_auto_minutes`,
  `heure_nuit`, `action_nuit`.
- Produces : `class Automatismes(hass, centrale, personnes, options)` avec
  `async_demarrer()` / `arreter()`.
  - Quand **toutes** les `person.*` liées passent `not_home` et que la
    centrale est arrêtée : notification à chaque personne ayant un
    `notify` (« Tout le monde est parti. Mettre l'alarme en marche ? »,
    action `ALARM_MANAGEMENT_ARM_AWAY`) ; l'événement
    `mobile_app_notification_action` avec cette action → marche Absent
    (source `"notification"`, sans code). Si `marche_auto_minutes > 0` et
    personne n'est revenu ni n'a mis en marche : marche Absent à
    l'échéance. Retour d'une personne → proposition annulée.
  - À `heure_nuit`, si arrêtée et au moins une personne liée `home` :
    `action_nuit == "armer"` → marche Nuit ; `"proposer"` → notification
    avec action `ALARM_MANAGEMENT_ARM_NIGHT`.
  - **Aucun arrêt automatique**, quelle que soit la présence (test dédié).

- [ ] **Step 1: Tests** `test_depart_de_tous_propose`,
  `test_depart_partiel_ne_propose_pas`, `test_action_notification_arme`,
  `test_marche_auto_apres_delai`, `test_retour_annule_la_marche_auto`,
  `test_heure_nuit_armer`, `test_heure_nuit_proposer`,
  `test_heure_nuit_personne_absente_rien`,
  `test_jamais_d_arret_automatique` (arrivée de tous alors qu'armée :
  l'état ne change pas).
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter.** **Step 4: Relancer** → PASS.
- [ ] **Step 5: Commit** `feat: mise en marche automatique`.

---

### Task 12: Panneau latéral

**Files:**
- Create: `custom_components/alarm_management/{frontend.py,websocket.py,frontend/alarm_management_panel.js}`
- Modify: `__init__.py`
- Test: `tests/test_frontend.py`, `tests/test_websocket.py`

**Interfaces:**
- Consumes : `Centrale.etat_public`, `ecouter`, `journal.lire`,
  `async_armer`, `async_desarmer`, `async_exclure`, `async_essai_sirene`.
- Produces :
  - `frontend.py` sur le modèle d'`energy_cost` : `PANEL_URL_PATH = "alarme"`,
    `PANEL_TITLE = "Alarme"`, `PANEL_ICON = "mdi:shield-home"`,
    `PANEL_NAME = "alarm-management-panel"`, `STATIC_PATH = "/alarm_management_static"`,
    version dans l'adresse du module, `require_admin=False`.
  - WebSocket : `alarm_management/etat` (réponse `etat_public()`),
    `alarm_management/abonner` (abonnement : un message à chaque
    changement), `alarm_management/journal` (`types`, `limite` ≤ 500),
    `alarm_management/armer` (`mode`, `code` facultatif, `forcer`),
    `alarm_management/desarmer` (`code`, requis), `alarm_management/exclure`
    (`capteur`, `exclure`, **administrateur seulement**),
    `alarm_management/essai_sirene` (administrateur). Les erreurs reprennent
    les raisons de la centrale (`code_faux`, `bloque`, `not_allowed`,
    `capteurs_ouverts` avec la liste).
  - Panneau : état et mode en gros, compte à rebours de délai, boutons de
    marche (modes actifs) et pavé de code pour l'arrêt ; liste des capteurs
    (ouverts, exclus, injoignables, piles) avec bouton d'exclusion ;
    journal filtrable par type ; bouton d'essai de sirène. Rien sur une
    contrainte non close (le serveur ne l'envoie pas). Thème clair et
    sombre via les variables CSS de HA.

- [ ] **Step 1: Tests** `test_panneau_enregistre` (comme `energy_cost`),
  `test_ws_etat`, `test_ws_abonnement_recoit_changement`,
  `test_ws_journal_filtre_et_limite`, `test_ws_desarmer_code_faux`,
  `test_ws_armer_capteurs_ouverts_renvoie_liste`,
  `test_ws_exclure_refuse_non_admin`, `test_ws_ne_montre_pas_la_contrainte`.
- [ ] **Step 2: Lancer** → FAIL. **Step 3: Implémenter** (JS : Web Component sans dépendance, `'use strict'`, même structure qu'`energy_cost_panel.js`). **Step 4: Relancer** → PASS.
- [ ] **Step 5: Vérifier à la main** le panneau avec un HA de développement ou, à défaut, à l'installation (Task 13).
- [ ] **Step 6: Commit** `feat: panneau latéral Alarme`.

---

### Task 13: Documentation, version 0.1.0, PR et mise en service en rodage

**Files:**
- Modify: `README.md`, `custom_components/alarm_management/manifest.json`
- Create: `CHANGELOG.md`, `ROADMAP.md`

- [ ] **Step 1: README** en français sur le modèle de `shutters_management` : fonctionnalités, prérequis, installation HACS, configuration (entrée, options, 4 sous-entrées), comportement (états, modes, délais, capteurs, codes, contrainte, rodage), entités, actions, événements, panneau, limites (ZHA marque un appareil sur pile injoignable après 2 h ; carillon et alertes à distance à venir), dépannage.
- [ ] **Step 2: CHANGELOG** (0.1.0, date) et **ROADMAP** (lots 2, 3, 4 de la spec ; carillon au lot 4).
- [ ] **Step 3: Suite complète** `.venv/Scripts/python -m pytest --cov=custom_components.alarm_management -q` → tout passe.
- [ ] **Step 4: Pousser** `claude/lot1-centrale`, ouvrir la PR vers `main`, demander Copilot, corriger ses remarques, CI verte (Tests, HACS, Hassfest).
- [ ] **Step 5: Après fusion par l'utilisateur**, tag `v0.1.0` et release GitHub.
- [ ] **Step 6: Mise en service, avec l'accord de l'utilisateur** : dépôt ajouté à HACS en dépôt personnalisé, installation, redémarrage, entrée créée (rodage actif), capteurs Meiantech actuels ajoutés (8 contacts, 3 détecteurs de mouvement), télécommandes `event.alarme_clavier`, `event.alarme_sc`, `event.alarme_bc` en « ancienne centrale », personnes. **Vérifier par une mesure** : mise en marche par l'ancien clavier → l'état de `alarm_control_panel` suit ; ouverture d'une porte en marche → `pending` puis `triggered` au journal, aucun appel de sirène (rodage).
