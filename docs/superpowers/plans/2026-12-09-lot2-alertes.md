# Lot 2 — Alertes (0.2.0) — plan d'implémentation

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** prévenir les personnes quand l'alarme se déclenche (notification iPhone, appel vocal par ha-sip-ng, cascade, acquittement), surveiller la chaîne d'alerte et reprendre le webhook et le menu vocal entrant de ha-sip-ng.

**Architecture:** un moteur pur `alertes.py` (sans HA, effets renvoyés comme `machine.py`) tient les alertes, la cascade et les acquittements ; `alerteur.py` le branche sur HA (notifications, secours, boutons, minuterie, persistance) et sur la centrale ; `ha_sip.py` pilote ha-sip-ng (file d'appels, webhooks, menu entrant) ; `chaine.py` surveille l'app et la ligne. Les entités, les actions, le WebSocket et le panneau exposent l'alerte en cours et l'état de la chaîne.

**Tech Stack:** Home Assistant ≥ 2026.3 (config subentries, `webhook`, `hassio.addon_stdin`, `mobile_app`), Python 3.13+, pytest-homeassistant-custom-component, JS vanilla (panneau).

**Spec:** `docs/superpowers/specs/2026-12-08-lot2-alertes-design.md` (précise `docs/superpowers/specs/2026-12-08-alarm-management-design.md` § 5.7, § 5.8, § 6).

## Global Constraints

- Tests : sous WSL, `wsl -e bash -lc 'cd "/mnt/d/sources/Home Assistant/HA Integration/alarm_management" && ~/venvs/alarm_management/bin/pytest -q'`. Toute la suite reste verte à chaque commit.
- Code, commentaires, messages, journal et libellés en français ; `strings.json` = `translations/en.json` (anglais) et `translations/fr.json` (français) ; `test_traductions_completes` doit passer.
- **Aucun vrai appel, aucune vraie notification** dans les tests : `hassio.addon_stdin` et les `notify.*` sont des services simulés (`async_mock_service`).
- **Contrainte invisible** : jamais dans `etat_public`, les entités, les événements `alarm_management_*` (avant sa fermeture), le journal non masqué, ni vers la personne qui l'a ouverte, ni vers le secours.
- **Seul acquittent** : `dtmf_digit` = `"1"` sur l'appel de l'alerte, le bouton de la notification de cette alerte et de cette personne, l'arrêt de l'alarme (avec code, ou sans code par télécommande autorisée / ancienne centrale en rodage ; jamais pour une contrainte), l'action `acknowledge` avec code. **Jamais `call_established`.**
- Défauts : délai avant appel **120 s**, délai avant la personne suivante **180 s**, sonnerie **30 s**, durée maximale d'un appel d'alerte **60 s**, durée maximale d'un appel entrant **300 s**, compte SIP **1**, anti-répétition **3600 s**, défaut de chaîne **300 s**, enregistrement illisible **900 s**, lecture de la chaîne toutes les **60 s**.
- Numéros : stockés au format `0033…` (`normaliser_telephone`) ; composés `sip:<numéro>@<domaine>` ; appelant entrant reconnu par `parsed_caller` (format `0033…`) ; numéro inconnu écrit masqué sauf ses 2 derniers chiffres.
- Rodage : cascade et alertes « notification seule » vers le **premier rang** seulement ; chaque message commence par `"[Rodage] "`.
- Sous-entrées `personne` existantes sans `rang` / `canaux` : lues `rang = 0`, `canaux = ["notification", "appel"]` ; entrée existante sans les nouvelles options : complétée par la migration (Tâche 3).
- Version **0.2.0**. Commits : auteur `Stéphane Cadinot <scadinot@users.noreply.github.com>`, dernière ligne `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Branche `claude/lot2-alertes`, jamais de push sur `main`.

## Review Focus

1. Redémarrage de HA pendant un appel d'alerte : `hangup` envoyé au démarrage, ligne libre, la cascade reprend (test en Tâche 6).
2. Le même événement d'appel reçu deux fois (webhook de l'appel et webhook global) : un seul acquittement, une seule issue (test en Tâche 6).
3. Rechargement de l'entrée (options ou sous-entrée modifiées) pendant une alerte ouverte : l'alerte reprend, aucune notification déjà faite n'est renvoyée (test en Tâche 4).
4. Personne supprimée ou passée au rang 0 pendant une alerte : la restauration l'ignore, la cascade continue avec les autres (test en Tâche 2).
5. Service de notification d'une personne disparu (`notify.x` inexistant) : échec inscrit, alerte *chaîne*, la cascade continue (appel) (test en Tâche 4).

---

### Task 1: Moteur d'alertes — modèle, ouverture, alertes « notification seule », instantané

**Files:**
- Create: `custom_components/alarm_management/alertes.py`
- Test: `tests/test_alertes.py`

**Interfaces:**
- Produces (tout dans `alertes.py`, sans import de `homeassistant`) :
  - `class Categorie(StrEnum)` : `INTRUSION="intrusion"`, `INCENDIE="incendie"`, `FUITE="fuite"`, `PANIQUE="panique"`, `CONTRAINTE="contrainte"`, `DEFAUT="defaut"`, `MAINTENANCE="maintenance"`, `MARCHE_IMPOSSIBLE="marche_impossible"`, `CHAINE="chaine"`, `ESSAI="essai"`.
  - `CASCADE: frozenset[Categorie]` = contrainte, panique, intrusion, incendie, fuite ; `AVEC_SECOURS` = défaut, chaîne ; `PRIORITE: tuple[Categorie, ...]` = (contrainte, panique, intrusion, incendie, fuite, essai) ; `LIBELLES: dict[Categorie, str]` = « Intrusion », « Incendie », « Fuite d'eau », « Panique », « Contrainte », « Défaut », « Maintenance », « Mise en marche impossible », « Chaîne d'alerte », « Essai ».
  - `@dataclass(frozen=True) class Contact` : `ident: str`, `nom: str`, `rang: int`, `notification: bool` (canal coché **et** service présent), `appel: bool` (canal coché **et** téléphone présent).
  - `@dataclass(frozen=True) class ReglagesAlertes` : `delai_appel: float = 120`, `delai_suivant: float = 180`, `rodage: bool = False`, `anti_repetition: float = 3600`.
  - Effets (dataclasses figées) : `Notifier(cle, contact, titre, message, critique: bool, bouton: bool)`, `Secours(cle, message)`, `Appeler(cle, contact, message, priorite: int)`, `AnnulerAppels(cle, contact: str | None = None)`, `Inscrire(cle, message, masque: bool)`, `Publier(nom, donnees: dict)` ; `EffetAlerte` = leur union. `Publier.nom` ∈ `"alert_opened"`, `"alert_acknowledged"`, `"alert_closed"`.
  - `class Alertes(reglages: ReglagesAlertes, contacts: Sequence[Contact], format_heure: Callable[[float], str])` :
    - `ouvrir(categorie, texte: str, maintenant: float, *, capteur: str | None = None, repetition: str | None = None, auteur: str | None = None) -> list[EffetAlerte]` ; `repetition` : clé d'anti-répétition (None = aucune) ; `auteur` : contact exclu (contrainte).
    - `ouvertes(*, publiques: bool = True) -> list[dict[str, Any]]` : `{"cle", "categorie", "libelle", "message", "ouverte_a", "tour", "rang", "prevenus": [{"contact", "nom", "canal", "a", "issue"}], "terminee": bool}` ; `publiques=True` exclut la contrainte ; triées par `PRIORITE`.
    - `instantane() -> dict[str, Any]` (JSON pur) ; `@classmethod restaurer(donnees, reglages, contacts, format_heure) -> Alertes` (tolère clés absentes, contacts inconnus ignorés).
    - `prochaine_echeance() -> float | None` ; `tic(maintenant) -> list[EffetAlerte]` (Tâche 2 la remplit).

- [ ] **Step 1: Écrire les tests (échouent)**

Dans `tests/test_alertes.py`, outil `fabrique(rodage=False, contacts=None)` avec par défaut `A = Contact("a", "Anne", 1, True, True)`, `B = Contact("b", "Bruno", 2, True, True)`, `V = Contact("v", "Voisin", 0, True, True)`, `format_heure=lambda t: "03:12"`.

```python
def test_notification_seule_premier_rang_et_close():
    al = fabrique()
    effets = al.ouvrir(Categorie.MAINTENANCE, "Pile faible : Porte", 0.0, capteur="porte", repetition="porte")
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]
    assert not [e for e in effets if isinstance(e, (Appeler, Secours))]
    assert al.ouvertes() == []
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_opened", "alert_closed"]

def test_defaut_avec_secours():
    effets = fabrique().ouvrir(Categorie.DEFAUT, "Capteur injoignable : Porte", 0.0, repetition="porte")
    assert [e.message for e in effets if isinstance(e, Secours)] == ["Capteur injoignable : Porte"]

def test_anti_repetition_une_heure():
    al = fabrique()
    al.ouvrir(Categorie.DEFAUT, "x", 0.0, repetition="porte")
    assert al.ouvrir(Categorie.DEFAUT, "x", 3599.0, repetition="porte") == []
    assert al.ouvrir(Categorie.DEFAUT, "x", 3600.0, repetition="porte") != []
    assert al.ouvrir(Categorie.DEFAUT, "y", 10.0, repetition="baie") != []

def test_rodage_prefixe():
    effets = fabrique(rodage=True).ouvrir(Categorie.MAINTENANCE, "Pile faible : Porte", 0.0)
    assert all(e.message.startswith("[Rodage] ") for e in effets if isinstance(e, Notifier))

def test_cascade_ouverte_notifie_rang_1_et_secours():
    al = fabrique()
    effets = al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie Salon à 03:12, alarme en Absent", 0.0, capteur="baie")
    notifs = [e for e in effets if isinstance(e, Notifier)]
    assert [(n.contact, n.critique, n.bouton) for n in notifs] == [("a", True, True)]
    assert [e.message for e in effets if isinstance(e, Secours)] == ["Intrusion : Baie Salon à 03:12, alarme en Absent"]
    assert [o["categorie"] for o in al.ouvertes()] == ["intrusion"]

def test_instantane_restaure_et_contact_inconnu_ignore():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    donnees = json.loads(json.dumps(al.instantane()))
    al2 = Alertes.restaurer(donnees, ReglagesAlertes(), [B], lambda t: "03:12")
    assert [o["categorie"] for o in al2.ouvertes()] == ["intrusion"]
    assert [p["contact"] for p in al2.ouvertes()[0]["prevenus"]] == ["a"]  # l'historique reste
    assert Alertes.restaurer({"alertes": "illisible"}, ReglagesAlertes(), [A], str).ouvertes() == []
```

- [ ] **Step 2: Lancer, vérifier l'échec** — `pytest tests/test_alertes.py -q` : `ModuleNotFoundError`.
- [ ] **Step 3: Implémenter `alertes.py`** (modèle, `ouvrir` pour les catégories « notification seule » et l'ouverture d'une cascade au rang 1, anti-répétition sur `(categorie, repetition)`, préfixe rodage, `ouvertes`, `instantane`, `restaurer`). Clé d'alerte : `uuid4().hex`. Les rangs utilisés sont ceux > 0 ; le « premier rang » est le plus petit d'entre eux ; en rodage, seul ce rang existe pour la cascade.
- [ ] **Step 4: Lancer, vérifier le succès** — `pytest tests/test_alertes.py -q` : PASS ; puis toute la suite.
- [ ] **Step 5: Commit** — `feat: moteur d'alertes (modèle, ouverture, instantané)`.

---

### Task 2: Moteur d'alertes — cascade, acquittements, contrainte, essai

**Files:**
- Modify: `custom_components/alarm_management/alertes.py`
- Test: `tests/test_alertes.py`

**Interfaces:**
- Consumes : Tâche 1.
- Produces (méthodes de `Alertes`) :
  - `tic(maintenant) -> list[EffetAlerte]` ; `prochaine_echeance() -> float | None` (après `tic(t)`, absente ou > t).
  - `class Moyen(StrEnum)` : `TOUCHE="touche"`, `BOUTON="bouton"`, `CODE="code"`, `ARRET="arret"`.
  - `acquitter(cle: str, maintenant, *, par: str, contact: str | None, moyen: Moyen) -> list[EffetAlerte]` : `[]` si l'alerte est close, inconnue, ou si c'est une contrainte acquittée par son auteur ou par `Moyen.ARRET`.
  - `arret(maintenant, *, par: str) -> list[EffetAlerte]` : acquitte toutes les alertes ouvertes sauf contrainte (`Moyen.ARRET`).
  - `contrainte(maintenant, *, contact: str, par: str, texte: str) -> list[EffetAlerte]` : fusion (spec § 5.4).
  - `essai(maintenant, *, contact: str | None = None) -> list[EffetAlerte]` : catégorie `ESSAI` vers `contact` ou le premier rang.
  - `issue_appel(cle: str, contact: str, issue: str, maintenant) -> list[EffetAlerte]` ; `issue` ∈ `"acquitte"`, `"sans_touche"`, `"sans_reponse"`, `"echec"`.

Règles (spec § 5.3, § 5.4) : rang notifié à `t0` (contacts `notification`), appel à `t0 + delai_appel` (contacts `appel` ; à `t0` pour un contact sans notification), rang suivant à `t0 + delai_suivant` ; après le dernier rang, deuxième tour, puis `Inscrire("Cascade terminée sans acquittement")`, `terminee = True`, alerte toujours ouverte. Une nouvelle `ouvrir` de la même catégorie : fusion (`Inscrire`) si la cascade tourne, nouvelle cascade complète (tour 1, rang 1) si elle est terminée. Acquittement : `AnnulerAppels(cle)`, `Inscrire("<Libellé> acquittée par X (moyen) à HH:MM")`, `Publier(alert_acknowledged {cle, categorie, par, moyen})` puis `Publier(alert_closed {cle, categorie})`, et fin d'alerte : `Notifier(critique=False, bouton=False, message="Alerte <libellé> acquittée par X à HH:MM")` à chaque contact déjà notifié + `Secours` si le secours avait été prévenu. Contrainte : aucun `Secours`, auteur exclu, `Inscrire(masque=True)` et aucun `Publier` jusqu'à la fermeture. Essai : notification **et** appel tout de suite, message `"Essai de la chaîne d'alerte. Appuyez sur 1 pour acquitter."` côté voix, un seul tour, fermée par l'acquittement ou à `t0 + delai_suivant` avec `Inscrire("Essai sans acquittement")`. Voix de chaque appel = message + `" Appuyez sur 1 pour acquitter."`. `Appeler.priorite` = index dans `PRIORITE`.

- [ ] **Step 1: Écrire les tests (échouent)**

```python
def test_cascade_temps():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    assert al.prochaine_echeance() == 120.0
    assert [(type(e).__name__, e.contact) for e in al.tic(120.0) if isinstance(e, Appeler)] == [("Appeler", "a")]
    effets = al.tic(180.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["b"]
    al.tic(300.0); al.tic(360.0)  # appel b, puis tour 2 rang 1
    assert al.ouvertes()[0]["tour"] == 2

def test_cascade_terminee_reste_ouverte_puis_relancee():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    for t in range(0, 2000, 30):
        al.tic(float(t))
    assert al.ouvertes()[0]["terminee"] is True and al.prochaine_echeance() is None
    effets = al.ouvrir(Categorie.INTRUSION, "y", 2000.0)
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["a"]

def test_fusion_pendant_cascade():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    effets = al.ouvrir(Categorie.INTRUSION, "y", 10.0)
    assert not [e for e in effets if isinstance(e, (Notifier, Appeler))]
    assert len(al.ouvertes()) == 1

def test_contact_sans_notification_appele_tout_de_suite():
    al = fabrique(contacts=[Contact("a", "Anne", 1, False, True)])
    effets = al.ouvrir(Categorie.PANIQUE, "x", 0.0)
    assert [e.contact for e in effets if isinstance(e, Appeler)] == ["a"]

def test_acquittement_touche_fin_d_alerte_idempotent():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    cle = al.ouvertes()[0]["cle"]
    effets = al.acquitter(cle, 130.0, par="Anne", contact="a", moyen=Moyen.TOUCHE)
    assert AnnulerAppels(cle) in effets
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]
    assert [e.contact for e in effets if isinstance(e, Notifier) and not e.critique] == ["a"]
    assert al.acquitter(cle, 131.0, par="Anne", contact="a", moyen=Moyen.BOUTON) == []
    assert al.ouvertes() == [] and al.prochaine_echeance() is None

def test_arret_acquitte_sauf_contrainte():
    al = fabrique()
    al.contrainte(0.0, contact="b", par="Bruno", texte="Alerte silencieuse")
    al.ouvrir(Categorie.FUITE, "x", 5.0)
    al.arret(10.0, par="Télécommande SC")
    assert [o["categorie"] for o in al.ouvertes(publiques=False)] == ["contrainte"]

def test_contrainte_fusionne_et_reste_invisible():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "Intrusion : Baie", 0.0)
    effets = al.contrainte(30.0, contact="a", par="Anne", texte="Alerte silencieuse : code sous contrainte saisi par Anne à 03:12")
    assert [e.nom for e in effets if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]  # l'intrusion, vue de l'extérieur
    assert not [e for e in effets if isinstance(e, Secours)]
    assert all(e.contact != "a" for e in effets if isinstance(e, (Notifier, Appeler)))
    assert not [e for e in effets if isinstance(e, Notifier) and not e.critique]  # pas de fin d'alerte
    assert [e.contact for e in effets if isinstance(e, Notifier)] == ["b"]
    assert "Intrusion : Baie" in next(e.message for e in effets if isinstance(e, Notifier))
    assert al.ouvertes() == [] and [o["categorie"] for o in al.ouvertes(publiques=False)] == ["contrainte"]
    assert all(e.masque for e in effets if isinstance(e, Inscrire) and e.cle == al.ouvertes(publiques=False)[0]["cle"])

def test_contrainte_pas_acquittee_par_son_auteur():
    al = fabrique()
    al.contrainte(0.0, contact="a", par="Anne", texte="t")
    cle = al.ouvertes(publiques=False)[0]["cle"]
    assert al.acquitter(cle, 1.0, par="Anne", contact="a", moyen=Moyen.CODE) == []
    assert [e.nom for e in al.acquitter(cle, 2.0, par="Bruno", contact="b", moyen=Moyen.TOUCHE) if isinstance(e, Publier)] == ["alert_acknowledged", "alert_closed"]

def test_rodage_cascade_premier_rang_seulement():
    al = fabrique(rodage=True)
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    contactes = {e.contact for t in range(0, 2000, 30) for e in al.tic(float(t)) if isinstance(e, (Notifier, Appeler))}
    assert contactes <= {"a"}

def test_essai_ferme_sans_acquittement():
    al = fabrique()
    effets = al.essai(0.0)
    assert [type(e).__name__ for e in effets if isinstance(e, (Notifier, Appeler))] == ["Notifier", "Appeler"]
    al.tic(180.0)
    assert al.ouvertes() == []

def test_restauration_personne_retiree_continue():
    al = fabrique()
    al.ouvrir(Categorie.INTRUSION, "x", 0.0)
    al2 = Alertes.restaurer(json.loads(json.dumps(al.instantane())), ReglagesAlertes(), [B], lambda t: "03:12")
    contactes = {e.contact for t in range(0, 2000, 30) for e in al2.tic(float(t)) if isinstance(e, (Notifier, Appeler))}
    assert contactes == {"b"}
```

- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter** cascade, `tic`, `acquitter`, `arret`, `contrainte`, `essai`, `issue_appel` (issue inscrite et ajoutée à `prevenus` ; `"acquitte"` ne ferme pas l'alerte : la touche passe par `acquitter`), et l'état de cascade dans `instantane` / `restaurer`. Une échéance passée pendant un arrêt s'exécute au premier `tic`.
- [ ] **Step 4: Lancer, vérifier le succès** (fichier puis suite complète).
- [ ] **Step 5: Commit** — `feat: cascade, acquittements et contrainte des alertes`.

---

### Task 3: Configuration — section « Alertes et téléphone », personnes, migration

**Files:**
- Modify: `custom_components/alarm_management/const.py`, `config_flow.py`, `config_flow_sousentrees.py` (`PersonneFlow`), `codes.py` (`Personne`), `centrale.py` (`_personnes`), `__init__.py` (migration), `strings.json`, `translations/en.json`, `translations/fr.json`
- Test: `tests/test_config_flow.py`

**Interfaces:**
- Produces :
  - `const.py` : `CONF_SIP_APP="sip_app"` (défaut `""`), `CONF_SIP_DOMAINE="sip_domaine"` (`""`), `CONF_SIP_COMPTE="sip_compte"` (1), `CONF_SIP_WEBHOOK="sip_webhook"` (`""`), `CONF_SIP_ENREGISTREMENT="sip_enregistrement"` (None), `CONF_SECOURS="secours"` (None), `CONF_DELAI_APPEL="delai_appel"` (120), `CONF_DELAI_SUIVANT="delai_suivant"` (180), `CONF_SONNERIE="sonnerie"` (30), `CONF_DUREE_APPEL="duree_appel"` (60), `CONF_DUREE_ENTRANT="duree_entrant"` (300), `CONF_INFORMATIONS="informations"` (`""`), tous dans `OPTIONS_PAR_DEFAUT` ; `CONF_RANG="rang"`, `CONF_CANAUX="canaux"`, `CANAL_NOTIFICATION="notification"`, `CANAL_APPEL="appel"`, `CANAL_SMS="sms"` (réservé 0.2.1, non proposé).
  - Formulaire d'options : nouvelle section `SECTION_ALERTES = "alertes"` (repliée par défaut) avec ces champs ; app = texte ; capteur d'enregistrement = `EntitySelector(domain="sensor")` ; secours = liste des `notify.*` (comme `PersonneFlow`) ; modèle = `TemplateSelector`. Erreurs : `webhook_invalide` (identifiant hors `[A-Za-z0-9_-]+`), `modele_invalide` (syntaxe Jinja refusée).
  - `Personne` (codes.py) gagne `rang: int = 0` et `canaux: frozenset[str] = frozenset({"notification", "appel"})` ; `_personnes` les lit avec ces défauts.
  - `PersonneFlow` (création et reconfiguration) : `rang` (0 à 9, défaut 0, aide « 0 = hors cascade ») et `canaux` (sélection multiple notification / appel, défaut les deux).
  - `AlarmManagementConfigFlow.MINOR_VERSION = 2` ; `async_migrate_entry` (`__init__.py`) complète les options absentes depuis `OPTIONS_PAR_DEFAUT` sans toucher aux présentes.

- [ ] **Step 1: Écrire les tests (échouent)** — dans `tests/test_config_flow.py` :
  - `test_options_alertes_enregistrees` : soumettre le formulaire avec `alertes: {sip_app: "c7744bff_ha-sip-ng", sip_domaine: "sip-domain.io", sip_compte: 1, sip_webhook: "ha_sip_abc", sip_enregistrement: "sensor.ha_sip_registration_1", secours: "notify.notification_free", delai_appel: 120, delai_suivant: 180, sonnerie: 30, duree_appel: 60, duree_entrant: 300, informations: "Il fait {{ 20 }} degrés."}` → `entry.options` contient ces valeurs à plat.
  - `test_options_webhook_invalide` (`"ha sip!"` → erreur `webhook_invalide`) et `test_options_modele_invalide` (`"{{ 1 +"` → `modele_invalide`).
  - `test_personne_rang_et_canaux` : création avec `rang: 1, canaux: ["appel"]` → données stockées ; reconfiguration : valeurs suggérées = valeurs stockées.
  - `test_migration_complete_les_options` : entrée `MockConfigEntry(version=1, minor_version=1, options=<OPTIONS_PAR_DEFAUT sans les clés de la 0.2.0>)` installée → `minor_version == 2`, `options["delai_appel"] == 120`, autres options inchangées.
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter** (constantes, schéma et lecture du formulaire, `PersonneFlow`, `Personne`, migration, traductions des champs, aides et erreurs).
- [ ] **Step 4: Lancer, vérifier le succès** (fichier puis suite complète, `test_traductions_completes` compris).
- [ ] **Step 5: Commit** — `feat: réglages des alertes et place des personnes dans la cascade`.

---

### Task 4: Alerteur — branchement sur la centrale, notifications, secours, boutons

**Files:**
- Create: `custom_components/alarm_management/alerteur.py`
- Modify: `custom_components/alarm_management/centrale.py`, `commandes.py` (télécommandes : `distante=True`), `codes.py` (`Resultat.vient_de_bloquer`)
- Test: `tests/test_alerteur.py`

**Interfaces:**
- Consumes : Tâches 1 à 3.
- Produces :
  - `class Alerteur(hass, centrale, personnes: list[Personne], options: Mapping[str, Any])` :
    - `restaurer(donnees: Mapping | None) -> None`, `instantane() -> dict`, `demarrer() -> None` (écoute `mobile_app_notification_action`, pose la minuterie), `arreter() -> None` ;
    - `@callback sur_evenement(evenement: Evenement) -> None` (événements de la machine, appelé par `Centrale._appliquer` après la publication) ;
    - `@callback arret(par: str) -> None`, `@callback contrainte(personne: Personne) -> None`, `@callback ouvrir(categorie, texte, *, capteur=None, repetition=None) -> None`, `@callback acquitter_par(personne: Personne, cle: str | None = None) -> bool` (toutes les alertes qu'elle peut acquitter si `cle` est None), `@callback essai(personne: Personne | None) -> bool`, `@callback touche(cle: str, contact: str) -> None`, `@callback issue_appel(cle, contact, issue) -> None` ;
    - `ouvertes() -> list[dict]` (publiques) ;
    - `telephone` : attribut (`TelephoneSip | None`, posé par la Tâche 6 ; tant qu'il est None, un `Appeler` est inscrit « appel impossible : téléphone non configuré » et ouvre une alerte *chaîne*).
  - Notification (`Notifier`) : `notify.<service de la personne>` avec `{"title", "message", "data": {"tag": f"alarm_management_{cle}", "push": {"interruption-level": "critical", "sound": {"name": "default", "critical": 1, "volume": 1.0}} si critique, "actions": [{"action": f"ALARM_MANAGEMENT_ACK_{cle}_{contact}", "title": "Acquitter"}] si bouton}}`. Secours : `notify.<secours>` avec `{"message"}`. Un appel de service en erreur (y compris service absent) : `Inscrire` « Notification impossible vers X » et `ouvrir(CHAINE, ..., repetition="envoi")`, sans arrêter la cascade.
  - Journal : `Inscrire` → `centrale._journaliser(J_ALERTE, message, masque=..., alerte=cle)` ; à la fermeture d'une contrainte : `journal.demasquer(cle)`. `Publier` → `centrale._emettre(f"alert_{...}")` (événements `alarm_management_alert_opened`, `_alert_acknowledged`, `_alert_closed`).
  - Textes (heure locale `HH:MM`, `NOMS_MODES`) : intrusion `"Intrusion : {capteur} à {HH:MM}, alarme en {mode}"` ; incendie / fuite `"Incendie : {nom} à {HH:MM}"` / `"Fuite d'eau : {nom} à {HH:MM}"` ; panique `"Panique ({par}) à {HH:MM}"` ; contrainte `"Alerte silencieuse : code sous contrainte saisi par {nom} à {HH:MM}"` (+ `", après " + messages des alertes fondues`) ; injoignable `"Capteur injoignable : {nom} à {HH:MM}"` (repetition = capteur) ; pile : message de `signaler_pile` (repetition = appareil) ; source bloquée `"Essais de code : source {nom} bloquée 10 min"` (repetition = `f"code_{source}"`) ; marche impossible `"Mise en marche {mode} refusée ({source}) : ouverts : {capteurs}"` (repetition = source).
  - Centrale : `self._alerteur` créé dans `__init__`, restauré depuis `donnees.get("alertes")`, inclus dans `_instantane()["alertes"]`, démarré à la fin de `async_demarrer`, arrêté dans `async_arreter` ; `async_desarmer` : arrêt sans code → `alerteur.arret(sans_code_par)` ; code normal → `alerteur.arret(personne.nom)` ; code sous contrainte → `alerteur.contrainte(personne)` (l'entrée masquée « Arrêt sous contrainte » actuelle est remplacée par celles de l'alerte) ; `async_armer(..., distante: bool = False)` : un refus avec `distante` ouvre `MARCHE_IMPOSSIBLE` ; `Commandes` passe `distante=True` pour les télécommandes (ancienne centrale comprise) ; `Resultat.vient_de_bloquer = True` quand l'essai fait bloquer la source → `DEFAUT` ; nouvelle méthode `async_acquitter(code: str, source: str) -> bool` (code normal → `acquitter_par`, code sous contrainte → `contrainte`, code faux → refus comme `async_desarmer`). `etat_public()` ajoute `"alertes": alerteur.ouvertes()`.

- [ ] **Step 1: Écrire les tests (échouent)** — `tests/test_alerteur.py`, avec une personne A (rang 1, `notify.mobile_app_a`, téléphone `0033600000001`, code), B (rang 2), services simulés `notify.mobile_app_a`, `notify.mobile_app_b`, `notify.secours` :
  - `test_declenchement_notifie_et_secours` : déclenchement d'une intrusion → appel `notify.mobile_app_a` avec `interruption-level: critical`, action `ALARM_MANAGEMENT_ACK_<cle>_<A>` ; `notify.secours` reçoit le texte ; événement `alarm_management_alert_opened`.
  - `test_bouton_acquitte` : `hass.bus.async_fire("mobile_app_notification_action", {"action": "ALARM_MANAGEMENT_ACK_<cle>_<A>"})` → `alarm_management_alert_acknowledged` avec `par == "A"`, `moyen == "bouton"` ; un deuxième clic ne fait rien.
  - `test_arret_avec_code_et_sans_code_acquitte` (code de A ; puis télécommande autorisée `sans_code_par="Télécommande SC"`).
  - `test_contrainte_invisible` : intrusion puis arrêt avec le code sous contrainte de A → rien vers `notify.mobile_app_a` ni `notify.secours` après l'arrêt ; B reçoit un message contenant « Alerte silencieuse » ; `etat_public()["alertes"] == []` ; aucun événement `alarm_management_*` ne cite la contrainte ; journal lu sans masqués : pas de « contrainte ».
  - `test_marche_impossible_telecommande` (refus d'une marche par télécommande → notification ; refus au panneau → aucune).
  - `test_source_bloquee_alerte_defaut` (5 codes faux par le service → notification « Essais de code »).
  - `test_rechargement_pendant_alerte` *(Review Focus 3)* : intrusion, avance de 10 s, `async_reload` → aucune nouvelle notification au rang 1 ; à `t0 + 180 s`, B est notifié.
  - `test_service_notify_absent` *(Review Focus 5)* : A a `notify.inexistant` → journal « Notification impossible », alerte *chaîne* vers le secours, l'appel `Appeler` de A est quand même demandé à `t0 + 120 s` (téléphone non configuré → inscrit).
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter** `alerteur.py` et le branchement (une seule minuterie sur `prochaine_echeance()`, persistance par `centrale._persister()` après chaque changement, appels de service en tâches suivies de l'entrée).
- [ ] **Step 4: Lancer, vérifier le succès** (fichier puis suite complète ; les tests existants de la contrainte et du journal sont adaptés si l'entrée masquée change de texte).
- [ ] **Step 5: Commit** — `feat: alertes branchées sur la centrale (notifications, secours, acquittement)`.

---

### Task 5: Actions `acknowledge` et `test_alert_chain`

**Files:**
- Modify: `custom_components/alarm_management/services.py`, `services.yaml`, `strings.json`, `translations/*.json`
- Test: `tests/test_services.py`

**Interfaces:**
- Consumes : `Centrale.async_acquitter(code, source)`, `Alerteur.essai(personne)`.
- Produces : action `alarm_management.acknowledge` (`code` requis) → `ServiceValidationError` (`translation_key="rien_a_acquitter"`) si aucune alerte n'a été acquittée, refus de code comme `disarm` ; action `alarm_management.test_alert_chain` (`personne` facultatif : nom d'une personne) → `ServiceValidationError` (`personne_inconnue`, `essai_impossible` si aucune personne au rang ≥ 1 ou essai déjà en cours).

- [ ] **Step 1: Tests (échouent)** : `test_acknowledge_code_valide`, `test_acknowledge_code_faux`, `test_acknowledge_rien_a_acquitter`, `test_test_alert_chain_premier_rang`, `test_test_alert_chain_personne_inconnue`.
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter** (schémas, `services.yaml`, traductions).
- [ ] **Step 4: Lancer, vérifier le succès.**
- [ ] **Step 5: Commit** — `feat: actions d'acquittement et d'essai de la chaîne`.

---

### Task 6: Appels sortants par ha-sip-ng

**Files:**
- Create: `custom_components/alarm_management/ha_sip.py`
- Modify: `alerteur.py` (pose `telephone`), `centrale.py` (persistance de l'appel en cours), `manifest.json` (`"dependencies"` + `"webhook"`, `"after_dependencies"` + `"hassio"`)
- Test: `tests/test_ha_sip.py`

**Interfaces:**
- Consumes : `Alerteur.touche(cle, contact)`, `Alerteur.issue_appel(cle, contact, issue)`.
- Produces :
  - `class TelephoneSip(hass, entry, *, slug: str, domaine: str, compte: int, webhook_global: str, sonnerie: int, duree_max: int, duree_entrant: int, sur_touche: Callable[[str, str], None], sur_issue: Callable[[str, str, str], None], journaliser: Callable[[str], None])` ;
  - `async_demarrer(appel_en_cours: Mapping | None) -> None` (enregistre le webhook global ; si `appel_en_cours`, envoie `hangup` à son numéro et libère la ligne), `async_arreter() -> None` (désenregistre les webhooks, annule les minuteries) ;
  - `appeler(cle: str, contact: str, numero: str, message: str, priorite: int) -> None` (file triée par priorité puis ordre d'arrivée) ; `annuler(cle: str, contact: str | None = None) -> None` ; `instantane() -> dict | None` (`{"numero", "cle", "contact"}` de l'appel en cours) ; `occupe: bool`.
  - `dial` envoyé par `hassio.addon_stdin` : `{"addon": slug, "input": {"command": "dial", "number": f"sip:{numero}@{domaine}", "ring_timeout": sonnerie, "sip_account": compte, "webhook_to_call": {cle_ev: id_appel for cle_ev in ("ring_timeout", "call_established", "dtmf_digit", "call_disconnected")}, "menu": {"id": "alerte", "message": message, "language": "fr-FR", "timeout": 60, "post_action": "repeat_message", "choices": {"1": {"id": "acquitte", "message": "Alerte acquittée. Au revoir.", "post_action": "hangup"}}}}}`. `id_appel` = `f"alarm_management_appel_{uuid4().hex}"`, enregistré (`webhook.async_register`, `local_only=True`, `allowed_methods=["POST"]`) pour la durée de l'appel.
  - Issues : `dtmf_digit` `"1"` → `sur_touche` puis issue `"acquitte"` ; `ring_timeout` → `"sans_reponse"` ; `call_disconnected` sans touche 1 → `"sans_touche"` ; raccrochage de sécurité à `sonnerie + duree_max` s → `hangup` (`{"command": "hangup", "number": f"sip:{numero}@{domaine}"}`) ; service `hassio.addon_stdin` en erreur ou app non configurée → `"echec"`. Ligne libérée à `call_disconnected`, `ring_timeout`, échec ou raccrochage de sécurité ; puis appel suivant de la file. Événements d'un appel sortant reçus aussi sur le webhook global (`call_direction == "outgoing"`) : routés vers l'appel en cours, chaque issue traitée une seule fois.

- [ ] **Step 1: Tests (échouent)** — `tests/test_ha_sip.py` (service `hassio.addon_stdin` simulé ; webhooks alimentés par `hass_client_no_auth().post(f"/api/webhook/{id}", json=...)` avec des charges `{"event": "dtmf_digit", "digit": "1", "internal_id": 7, "call_direction": "outgoing", ...}`) :
  - `test_dial_contenu` (numéro, compte, menu, `webhook_to_call`) ;
  - `test_touche_1_acquitte` / `test_decroche_sans_touche_n_acquitte_pas` (`call_established` puis `call_disconnected`) ;
  - `test_file_un_seul_appel_et_priorite` (deux alertes : le deuxième `dial` part après `call_disconnected`, la contrainte passe devant une fuite) ;
  - `test_raccrochage_securite` (aucun événement → `hangup` à 90 s, appel suivant) ;
  - `test_annulation_retire_de_la_file` ;
  - `test_evenement_double_traite_une_fois` *(Review Focus 2)* (même `dtmf_digit` sur le webhook de l'appel et le global → un seul `sur_touche`) ;
  - `test_redemarrage_pendant_appel` *(Review Focus 1)* (instantané avec appel en cours → `hangup` envoyé à `async_demarrer`, `occupe is False`, file reprise) ;
  - `test_app_non_configuree_echec`.
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter** `ha_sip.py` et le branchement (`Alerteur` crée `TelephoneSip` si app, domaine et webhook sont renseignés ; `Appeler` → `telephone.appeler(...)` avec le téléphone de la personne ; `AnnulerAppels` → `annuler` ; instantané `"appel"` dans celui de la centrale).
- [ ] **Step 4: Lancer, vérifier le succès.**
- [ ] **Step 5: Commit** — `feat: appels d'alerte par ha-sip-ng`.

---

### Task 7: Menu vocal entrant en lecture seule

**Files:**
- Modify: `custom_components/alarm_management/ha_sip.py`, `alerteur.py`
- Test: `tests/test_ha_sip.py`

**Interfaces:**
- Consumes : Tâche 6.
- Produces : `TelephoneSip` reçoit en plus `appelants: Callable[[], Mapping[str, str]]` (numéro `0033…` → nom de personne), `texte_etat: Callable[[], str]`, `texte_informations: Callable[[], str]` (modèle rendu au décroché ; vide → `"Aucune information configurée."`). Sur `incoming_call` (webhook global) :
  - appelant absent d'`appelants` ou ligne occupée par un appel sortant → pas de décroché ; inconnu : journal `"Appel entrant refusé (…NN)"` (2 derniers chiffres).
  - connu → `{"command": "answer", "number": internal_id, "webhook_to_call": {"call_disconnected": id}, "menu": {"id": "accueil", "message": "Bonjour. Tapez 1 pour l'état de l'alarme, 5 pour les informations, 0 pour raccrocher.", "language": "fr-FR", "timeout": 60, "post_action": "repeat_message", "choices": {"1": {"id": "etat", "message": texte_etat(), "post_action": "return"}, "5": {"id": "informations", "message": texte_informations(), "post_action": "return"}, "0": {"id": "fin", "message": "Au revoir.", "post_action": "hangup"}}}}` ; journal `"Appel entrant de {nom}"` ; raccrochage de sécurité à `duree_entrant` s (`hangup` avec `number` = `internal_id`) ; la file d'appels sortants attend sa fin.
  - `texte_etat()` (dans `Alerteur`) : `"Alarme {état lisible}. Dernier événement : {message} à {HH:MM}."` depuis `etat_public()` (jamais une contrainte).

- [ ] **Step 1: Tests (échouent)** : `test_entrant_connu_decroche_menu`, `test_entrant_inconnu_refuse_numero_masque`, `test_entrant_raccrochage_securite`, `test_entrant_retarde_la_file` (alerte pendant l'appel entrant : `dial` après `call_disconnected`), `test_informations_modele_rendu` (`"Il fait {{ 19 + 1 }} degrés."` → `"Il fait 20 degrés."`), `test_entrant_pendant_appel_sortant_ignore`.
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer, vérifier le succès.**
- [ ] **Step 5: Commit** — `feat: menu vocal entrant en lecture seule`.

---

### Task 8: Surveillance de la chaîne d'alerte

**Files:**
- Create: `custom_components/alarm_management/chaine.py`
- Modify: `alerteur.py`, `binary_sensor.py`, `strings.json`, `translations/*.json`
- Test: `tests/test_chaine.py`

**Interfaces:**
- Produces :
  - Partie pure : `class EtatChaine` avec `evaluer(app: bool | None, enregistrement: str | None, maintenant: float) -> list[str]` (messages d'alerte à ouvrir : défaut app ou ligne > 300 s → `"Chaîne d'alerte : app ha-sip-ng arrêtée"` / `"Chaîne d'alerte : ligne SIP non enregistrée ({état})"` ; illisible > 900 s → `"Chaîne d'alerte : enregistrement SIP illisible"` ; retour → `"Chaîne d'alerte rétablie"`, une fois par défaut) et `operationnelle -> bool | None` (`True` app démarrée et `registered` ; `False` défaut ; `None` illisible ou non configurée) ; le compte ne démarre qu'à `debut` (fin de stabilisation de la centrale).
  - Partie HA : `class SurveillanceChaine(hass, slug, capteur, sur_alerte: Callable[[str], None], sur_changement: Callable[[], None])` ; lecture de l'app isolée dans `async etat_app(hass, slug) -> bool | None` (Supervisor ; `None` si indisponible), patchée dans les tests ; lecture toutes les 60 s et à chaque changement d'état du capteur ; `sur_alerte` → `Alerteur.ouvrir(CHAINE, message)` (sans clé d'anti-répétition).
  - `binary_sensor` « Chaîne d'alerte opérationnelle » (`translation_key="chaine"`, clé `chaine`), indisponible quand `operationnelle is None` ; `etat_public()["chaine"] = {"operationnelle": bool | None}`.

- [ ] **Step 1: Tests (échouent)** : pures `test_defaut_ligne_apres_5_min`, `test_illisible_apres_15_min_pas_avant` (capteur absent au démarrage puis `registered` à 10 min : aucune alerte), `test_retablie_une_fois` ; HA `test_entite_chaine_indisponible_puis_on`, `test_alerte_chaine_vers_secours`.
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer, vérifier le succès.**
- [ ] **Step 5: Commit** — `feat: surveillance de la chaîne d'alerte`.

---

### Task 9: Entités, WebSocket et panneau

**Files:**
- Modify: `sensor.py`, `button.py`, `websocket.py`, `frontend/alarm_management_panel.js`, `strings.json`, `translations/*.json`, `centrale.py` (types de journal)
- Test: `tests/test_entites.py`, `tests/test_websocket.py`, `tests/test_frontend.py`

**Interfaces:**
- Produces :
  - `sensor` « Alerte en cours » (clé `alerte_en_cours`, `translation_key="alerte_en_cours"`) : état = `libelle` de la première alerte de `etat_public()["alertes"]` dont la catégorie est dans `CASCADE` (sinon `"Aucune"`) ; attributs `ouverte_a`, `tour`, `rang`, `prevenus` (noms).
  - `button` « Essai de la chaîne d'alerte » (clé `essai_chaine`) → `Alerteur.essai(None)`, `lever_essai_refuse()` si refusé.
  - WebSocket : `alarm_management/acquitter` (`code`) → `{"ok": bool}` + refus comme `desarmer` ; `alarm_management/essai_chaine` → `{"ok": bool}` ; `etat` / `abonner` transportent `alertes` et `chaine` (déjà dans `etat_public`).
  - Journal : nouveaux types `J_NOTIFICATION = "notification"`, `J_APPEL = "appel"` (notifications, issues d'appel, appels entrants) ; `TYPES` du panneau les liste (« Notifications », « Appels »).
  - Panneau : carte « Alerte en cours » en tête (catégorie, message, ouverte à, tour et rang, liste des prévenus avec canal, heure et issue ; champ code + bouton « Acquitter ») affichée seulement s'il y a une alerte ; ligne « Chaîne d'alerte : opérationnelle / en défaut / non vérifiable » et bouton « Essai de la chaîne » dans la carte des commandes.

- [ ] **Step 1: Tests (échouent)** : `test_capteur_alerte_en_cours` (Aucune → Intrusion → Aucune après acquittement ; jamais Contrainte), `test_bouton_essai_chaine`, `test_ws_acquitter_code_faux_et_bon`, `test_ws_etat_contient_alertes_sans_contrainte`, `test_panneau_carte_alerte` (le JS contient `titre-alerte` et les types `notification`, `appel`).
- [ ] **Step 2: Lancer, vérifier l'échec.**
- [ ] **Step 3: Implémenter.**
- [ ] **Step 4: Lancer, vérifier le succès.**
- [ ] **Step 5: Commit** — `feat: alerte en cours et chaîne dans les entités et le panneau`.

---

### Task 10: Version 0.2.0 et documentation

**Files:**
- Modify: `custom_components/alarm_management/manifest.json` (`"version": "0.2.0"`), `tests/test_manifest.py`, `README.md`, `CHANGELOG.md`, `ROADMAP.md`

- [ ] **Step 1: Test (échoue)** : `test_manifest.py` attend `0.2.0`.
- [ ] **Step 2: Implémenter** : version ; README (bandeau 0.2.0 ; section « Alertes » : catégories, cascade, acquittement, secours, rodage, autorisation des alertes critiques sur l'iPhone ; section « Téléphone » : réglages ha-sip-ng, webhook repris, menu 1 / 5 / 0, ligne à un seul appel ; section « Mise en service de la 0.2.0 » reprenant la spec § 12 : supprimer `automation.menu_vocal_sur_appel_entrant` **avant** le redémarrage, puis régler, essayer, et seulement ensuite supprimer `script.appel_vocal` ; SMS OVH annoncés en 0.2.1) ; CHANGELOG `## [0.2.0] — <date>` (Ajouté / Modifié) ; ROADMAP (0.2.0 livrée, 0.2.1 SMS OVH).
- [ ] **Step 3: Lancer la suite complète, vérifier le succès.**
- [ ] **Step 4: Commit** — `docs: version 0.2.0 (alertes)`.
