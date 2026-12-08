# Alarm Management — conception

*Date : 08/12/2026. Statut : relue par un constructeur et par Copilot ;
**validée par l'utilisateur le 08/12/2026**.*

## 1. Objectif et raison d'être

Intégration Home Assistant `alarm_management` (« Alarm Management ») qui fait de
Home Assistant **la centrale d'alarme de la maison**, de la détection jusqu'à
l'alerte des personnes.

Aujourd'hui, la maison est protégée par une centrale radio **Meiantech**
(433 MHz) indépendante. Home Assistant l'écoute par un **RFXtrx** : il voit le
clavier (`event.alarme_clavier`), deux télécommandes (`event.alarme_sc`,
`event.alarme_bc`), 8 contacts d'ouverture et 3 détecteurs de mouvement, mais ne
commande rien et ne voit pas la sirène. La centrale ne prévient personne à
distance.

L'utilisateur a décidé que :

- **la centrale Meiantech sera retirée** et les périphériques remplacés par des
  modèles **Zigbee** (réseau ZHA existant), avec une sirène ;
- **`alarm_management` fait tout** : la logique de centrale (modes, délais,
  capteurs, codes, sirène) **et** les alertes (SMS, appels, cascade,
  acquittement) **et** le téléphone entrant (menu vocal, commandes) ;
- elle s'inspire des fonctions d'**Alarmo** (intégration HACS de référence) sans
  se limiter aux usages actuels, mais **n'en dépend pas** ;
- elle est **spécialisée pour l'alarme** (pas une boîte à outils d'alerte
  générique pour la pompe de relevage ou les batteries).

Briques déjà en place et vérifiées le 07/12/2026, que l'intégration reprend :

- **ligne SIP OVH Découverte** `0033972213719`, domaine `sip-domain.io`,
  enregistrée par l'app **ha-sip-ng** (`c7744bff_ha-sip-ng`, 10.0-rc1) ;
- appel sortant avec menu « Appuyez sur 1 pour acquitter » (`script.appel_vocal`),
  raccrochage de sécurité ;
- menu vocal sur appel entrant (`automation.menu_vocal_sur_appel_entrant`) ;
- choix des **SMS OVH** (prépayés, sans abonnement, crédits sans expiration),
  pack non encore commandé.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs (tout le catalogue validé le 08/12/2026, livré par lots, § 7)**

1. *Centrale* : modes Absent, Nuit, Vacances ; délais de sortie, d'entrée et
   durée de sirène par mode ; capteurs typés avec options ; refus ou exclusion
   des capteurs ouverts ; capteurs toujours actifs (fumée, fuite) ; supervision
   des capteurs muets ; piles faibles ; groupes anti-fausse alerte ; carillon ;
   personnes avec code chiffré ; code sous contrainte ; clavier et télécommandes
   Zigbee ; mise en marche automatique (départ de tous, heure fixe de nuit) ;
   sirène et essai de sirène ; journal ; panneau ; état retrouvé après
   redémarrage.
2. *Alertes* : SMS OVH, appels vocaux, cascade de contacts, acquittement (touche
   1, réponse SMS avec code, bouton de notification), notifications iPhone avec
   boutons et photo de caméra, surveillance de la chaîne (ligne SIP, app
   ha-sip-ng, crédit SMS), canal de secours.
3. *Téléphone entrant* : menu vocal (état, marche, arrêt, acquittement,
   informations maison), commandes par SMS.
4. *Compléments* : éclairage et volets sur déclenchement, annonces vocales,
   lien avec `shutters_management` en mode Vacances, essai mensuel de la chaîne
   d'alerte.

**Non-objectifs**

- **Zones séparées** et centrale maîtresse (écarté par l'utilisateur) : une
  seule zone, la maison.
- Télésurveillance professionnelle, levée de doute par un tiers.
- Piloter ou imiter la centrale Meiantech : elle sera retirée.
- Gérer des périphériques par marque : l'intégration ne voit que des entités HA
  (`binary_sensor`, `siren`, `event`, `alarm_control_panel` de clavier…).
- Alertes non liées à l'alarme (pompe, batteries Docan, onduleurs).

**Anti-objectifs (échec même si « ça marche »)**

- **Arrêter l'alarme sans code** par un moyen distant : présence d'un téléphone,
  numéro appelant, notification non authentifiée. **Jamais d'arrêt automatique
  par présence** (un téléphone volé suffirait).
- **Prendre un décroché pour un acquittement** : la messagerie décroche à 17 s
  (essai du 07/12). Seuls la touche 1, un SMS avec code ou un bouton de
  notification acquittent.
- **Rester muette** : un capteur injoignable, une ligne SIP tombée ou un crédit
  SMS épuisé ne doivent jamais passer inaperçus.
- **Perdre l'état** au redémarrage : une alarme en marche le reste ; une alerte
  en cours reprend.
- **Laisser un appel ouvert** indéfiniment (le timeout de menu de ha-sip-ng ne
  raccroche pas avec `repeat_message`).
- Écrire un code en clair dans la configuration, le journal ou les traces.

## 3. Contraintes

- Même socle que les autres intégrations de l'utilisateur : dépôt
  `scadinot/alarm_management`, HACS, `config_flow`, une seule instance,
  Home Assistant **2026.3.0** minimum (`hacs.json`), Python 3.14, tests
  `pytest-homeassistant-custom-component`, CI tests + HACS + Hassfest, relecture
  Copilot en français, README et documentation en français, conception dans
  `docs/superpowers/specs`, plans dans `docs/superpowers/plans`.
- Circuit : branche `claude/…`, PR vers `main`, relecture Copilot, CI verte ;
  `main` protégé. Une release se tague après fusion.
- **ha-sip-ng reste indispensable** pour la voix : l'intégration le pilote par
  `hassio.addon_stdin` (commandes `dial`, `answer`, `hangup`) et reçoit ses
  événements par **son webhook** (`incoming_call`, `call_established`,
  `entered_menu`, `playback_done`, `dtmf_digit`, `call_disconnected`). ha-sip-ng
  n'a **qu'un webhook** : l'intégration le prend, et
  `automation.menu_vocal_sur_appel_entrant` doit être supprimée le jour même.
- Ligne Découverte : **un seul appel simultané**. Les appels sortants sont mis en
  file ; un appel entrant pendant une alerte trouve la ligne occupée.
- ha-sip-ng, constatés le 07/12 : le timeout de menu ne se déclenche jamais avec
  `post_action: repeat_message` ; une `action` HA n'est documentée qu'au niveau
  d'un menu ; un `hangup` sur un appel fini est sans effet ; l'appel entrant se
  décroche par `answer` avec `number` = `internal_id` reçu.
- **SMS OVH** : API REST signée (clé d'application, secret, clé de
  consommateur ; signature `$1$` + SHA-1). Option `senderForResponse` : le SMS
  part d'un numéro court OVH et **le destinataire peut répondre pendant
  48 h**, en France métropolitaine seulement. Réponses lues par
  `GET /sms/{service}/incoming` (le rappel HTTP d'OVH est réputé peu fiable).
  Crédit lu par `GET /sms/{service}`.
- Le **numéro appelant est falsifiable** : toute action sensible (arrêt,
  acquittement par SMS) exige un code.
- **Aucun identifiant d'entité en dur** : tout se choisit dans la configuration.
- Ne jamais renommer une entité HA existante.
- Le matériel Zigbee (contacts, détecteurs, clavier, télécommandes, sirène)
  **n'est pas encore choisi ni acheté**. La sirène actuelle (Meian, reliée à
  l'ancienne centrale) n'est pas vue par HA et **sera remplacée** par une
  sirène Zigbee.
- Le serveur HA, le coordinateur Zigbee et la box sont **secourus** en cas de
  coupure de courant (réponse de l'utilisateur, 08/12/2026) : l'intégration ne
  gère pas la coupure elle-même ; le constructeur peut ajouter, s'il le juge
  utile, une alerte *maintenance* sur un `binary_sensor` de coupure secteur
  choisi dans la configuration.
- En attendant le Zigbee, l'intégration doit fonctionner avec les **capteurs
  Meiantech actuels** (entités RFXtrx), pour la mettre au point en parallèle de
  l'ancienne centrale.

## 4. Approches

| | Approche | Pour | Contre |
|---|---|---|---|
| **A** | **Une seule intégration complète** : centrale Python, alertes et téléphone, configuration par entrée principale + sous-entrées, panneau latéral | tout au même endroit, tout testé par pytest, rien d'extérieur à maintenir | le plus gros travail |
| B | Deux intégrations : `alarm_management` (centrale) + une intégration « téléphone » réutilisable | la partie téléphone servirait à la pompe, aux batteries | deux dépôts, un contrat entre eux ; contraire au choix « spécialisée pour l'alarme » |
| C | Centrale native `manual` + automatisations et blueprints | rien à développer pour la centrale | pas de codes par personne, pas d'exclusion de capteurs, rien de testable |

Alarmo + une intégration d'alertes a aussi été écarté : l'utilisateur veut que
`alarm_management` fasse tout.

**Choix de l'utilisateur (08/12/2026) : A, livrée par lots dans l'ordre
Centrale → Alertes → Téléphone entrant → Compléments.**

## 5. Conception

### 5.1 Découpage

Modules indicatifs (le constructeur peut les regrouper autrement) :

| Module | Rôle |
|---|---|
| `machine.py` | machine d'états **pure** (sans HA) : états, transitions, délais, décisions ; testée à part |
| `capteurs.py` | abonnement aux entités, normalisation ouvert / fermé / injoignable, supervision, groupes |
| `codes.py` | hachage et vérification des codes, code sous contrainte, limitation des essais |
| `commandes.py` | clavier, télécommandes, présence, mise en marche automatique |
| `sirene.py` | sirène, carillon, essai |
| `alertes.py` | catégories d'alerte, cascade, acquittement |
| `ha_sip.py` | adaptateur ha-sip-ng : file d'appels, menus, webhook, raccrochage de sécurité |
| `ovh_sms.py` | client API OVH signé : envoi, réponses, crédit |
| `entrant.py` | menu vocal entrant, commandes DTMF, commandes SMS |
| `stockage.py` | `Store` HA : état, exclusions, alertes ouvertes, journal |
| `config_flow.py` | entrée principale + sous-entrées |
| `panel.py`, `websocket.py`, `frontend/` | panneau latéral |
| `alarm_control_panel.py`, `sensor.py`, `binary_sensor.py`, `button.py` | entités |
| `services.py`, `services.yaml` | actions |

### 5.2 États et modes

États (ceux de `alarm_control_panel`) : `disarmed`, `arming`, `armed_away`,
`armed_night`, `armed_vacation`, `pending`, `triggered`.

| Mode | Usage | Capteurs surveillés par défaut |
|---|---|---|
| Absent (`armed_away`) | maison vide | tous |
| Nuit (`armed_night`) | occupants couchés | ouvertures et sabotage, pas le mouvement |
| Vacances (`armed_vacation`) | absence longue | comme Absent ; déclenche en plus les compléments du mode Vacances (§ 5.10) |

Chaque mode a : activé oui / non, **délai de sortie**, **délai d'entrée**,
**durée de sirène**, et sa liste de capteurs (dérivée des types, modifiable).

Transitions :

- `disarmed` → `arming` (délai de sortie) → `armed_*`. Délai nul : directement
  armé.
- `armed_*` → `pending` (délai d'entrée, capteur avec « délai d'entrée ») ou
  directement `triggered` (capteur immédiat).
- `pending` → `disarmed` (code valide) ou `triggered` (délai écoulé).
- `triggered` : sirène pendant la durée du mode, puis **retour au mode armé
  précédent** ; le ou les capteurs encore ouverts sont **exclus jusqu'à
  l'arrêt** (évite une sirène en boucle sur une porte forcée restée ouverte).
  L'alerte, elle, reste ouverte jusqu'à acquittement (§ 5.7). *Choix du
  concepteur, à confirmer.*
- Tout état → `disarmed` : code valide (ou télécommande autorisée, § 5.5).
- Capteurs toujours actifs : déclenchent une **alerte technique** dans tous les
  états, sans changer l'état de la centrale (§ 5.7).

Mise en marche refusée si un capteur surveillé est ouvert et n'a ni « exclusion
automatique » ni « ouvert permis » : événement `alarm_management_failed_to_arm`
avec la liste, sauf **mise en marche forcée** (le capteur est exclu jusqu'à
l'arrêt).

### 5.3 Capteurs

Ajoutés un par un en sous-entrée `capteur` (entité, type, options). Entités
acceptées : `binary_sensor` (tout `device_class` de sécurité) ; le constructeur
juge s'il faut accepter aussi `event` pour les détecteurs Meiantech qui n'ont
pas de `binary_sensor`.

Types et réglages par défaut (repris d'Alarmo) :

| Type | Modes | Défauts |
|---|---|---|
| Porte | Absent, Nuit, Vacances | délai d'entrée, mise en marche à la fermeture |
| Fenêtre | Absent, Nuit, Vacances | immédiat |
| Mouvement | Absent, Vacances | délai de sortie, délai d'entrée |
| Sabotage | tous | immédiat |
| Environnement (fumée, CO, gaz, fuite d'eau, chaleur) | — | toujours actif |

Options par capteur : utiliser le délai de sortie ; utiliser le délai d'entrée
(et délai d'entrée propre au capteur) ; toujours actif ; ouvert permis après la
mise en marche (la 1ʳᵉ activation est ignorée) ; mise en marche terminée à la
fermeture (anti-rebond 5 s) ; exclusion automatique si ouvert, par mode ;
**déclencher si injoignable** ; carillon.

**Supervision** : un capteur `unavailable` (ou `unknown`) plus de N minutes
(défaut 15 min, réglable) ouvre une **alerte de défaut**, quel que soit l'état ;
s'il est surveillé dans le mode armé et a « déclencher si injoignable », il
déclenche. ZHA ne marque un appareil sur pile injoignable qu'après son délai
propre (2 h par défaut) : la documentation le dira, l'intégration ne le
contourne pas.

**Piles** : la sous-entrée peut désigner l'entité de pile du même appareil
(proposée automatiquement depuis le registre des appareils) ; sous le seuil
(défaut 20 %), alerte de maintenance.

**Groupes anti-fausse alerte** : deux capteurs différents d'un même groupe dans
une fenêtre de temps (défaut 60 s) pour déclencher ; un seul ne fait qu'inscrire
au journal.

**Carillon** : à l'ouverture d'un capteur « carillon » alarme arrêtée, son de
la sirène (si elle le permet) ou annonce sur les enceintes, avec plage horaire
de silence.

### 5.4 Personnes et codes

Sous-entrée `personne` : nom, **code** (4 chiffres minimum), **code sous
contrainte** (facultatif), entité `person.*` liée, numéro de téléphone,
service de notification (`notify.mobile_app_*`), droits (*marche seule* ou
*marche et arrêt*), et place dans la **cascade** (§ 5.7) avec ses canaux.
Un contact à prévenir **sans code** (voisin, famille) est une personne sans
droit de commande.

Codes : stockés **hachés avec sel** (`hashlib.scrypt` ou PBKDF2, au choix du
constructeur), jamais relus ; changement possible, pas de récupération.
Après **5 codes faux** en 10 minutes **depuis une même source**, cette source
seule est bloquée 10 minutes et une alerte « essais de code » part. Les sources
sont : le clavier, le panneau, et chaque numéro appelant (téléphone ou SMS).
Le **clavier physique n'est jamais bloqué** (un faux numéro distant ne doit pas
empêcher un occupant d'arrêter la sirène) : au-delà de 5 erreurs, il impose
seulement 30 s d'attente entre deux essais. *Choix du concepteur, après
relecture.*

**Code sous contrainte** : se comporte comme un arrêt normal **localement**
(sirène coupée, état `disarmed`, rien de visible au clavier ni dans le
panneau), mais ouvre une **alerte silencieuse** de catégorie *contrainte*
envoyée aux autres personnes de la cascade. Cette alerte est **invisible
partout où un agresseur pourrait regarder** : ni dans le panneau (alerte en
cours, cascade, journal), ni dans les entités (« dernier événement »,
« alerte en cours »), ni dans le journal d'activité de HA, ni au clavier. Elle
est inscrite au journal de l'intégration avec un drapeau *masqué* et n'y
apparaît qu'une fois close par une **autre** personne (acquittement par la
touche 1, un SMS ou un bouton de notification). *Correction après relecture
Copilot.*

### 5.5 Commandes

- **Clavier Zigbee** (modèle non choisi) : ZHA crée un `alarm_control_panel`
  par clavier IAS ACE. L'intégration **suit les commandes** de ce clavier
  (marche par mode, arrêt avec code, panique) et lui **renvoie l'état** (bips de
  délai, armé, arrêté) ; le constructeur vérifie comment ZHA transmet le code
  saisi (attributs, `zha_event`) et ce qui est possible pour renvoyer l'état.
  Repli : clavier vu comme une suite d'événements.
  **Décision de l'utilisateur (08/12/2026) : le clavier sera choisi pour que
  les codes par personne et le code sous contrainte marchent au clavier.**
  Critère d'achat : sous ZHA, le clavier doit **transmettre le code saisi**
  dans son `zha_event` (`args.code`, commande `arm` avec le mode demandé), que
  l'intégration vérifie elle-même. Le code maître de ZHA (Configurer → options
  du panneau d'alarme) ne sert alors qu'à faire émettre l'événement. Modèles
  cités par la communauté HA avec ce fonctionnement : **frient KEPZB-110**
  (certifié *Works with Home Assistant*), Xfinity XHK1-UE, Centralite 3400 ;
  témoignages de forum, à vérifier sur l'appareil avant de généraliser.
- **Télécommandes** : entités `event` ou déclencheurs d'appareil ; une
  sous-entrée `telecommande` associe chaque bouton à : marche Absent, marche
  Nuit, arrêt, panique. L'arrêt par télécommande est **une option par
  télécommande** (possession = preuve, comme aujourd'hui avec SC et BC),
  désactivée par défaut.
- **Panique** : déclenchement immédiat, sirène et alerte *panique*, quel que
  soit l'état. Elle a sa **propre durée de sirène** (réglage, défaut 3 min),
  indépendante des modes ; à la fin, la centrale revient à **l'état d'avant la
  panique** : arrêtée si elle l'était (jamais de mise en marche par une
  panique), dans le même mode armé sinon. Un code valide coupe la sirène et
  la remet à l'arrêt à tout moment. *Correction après relecture Copilot.*
- **Mise en marche automatique** :
  - *départ de tous* : quand toutes les `person.*` liées passent `not_home`,
    notification « Mettre en marche ? » avec bouton ; en option, mise en marche
    Absent automatique après N minutes sans réponse (désactivée par défaut) ;
  - *nuit* : à une heure fixe, si la centrale est arrêtée et quelqu'un est
    présent, mise en marche Nuit ou simple proposition (réglage).
  - **jamais d'arrêt automatique** (anti-objectif).
- Commandes depuis le panneau, les services, la carte d'alarme de HA, le
  téléphone (§ 5.8) : toutes passent par la même vérification de code.

### 5.6 Sirène

Entités `siren.*` (ZHA IAS WD) ou, à défaut, `switch.*` ; plusieurs possibles.
La sirène Meian actuelle sera remplacée par une sirène Zigbee ; critère
d'achat : exposée par ZHA comme `siren` IAS WD, avec ton et volume réglables,
et alimentation secourue (pile ou batterie) pour sonner malgré une coupure.
Sur `triggered` : marche pour la durée du mode, avec ton et volume si l'entité
les offre. Bips de délai de sortie et d'entrée si la sirène ou le clavier le
permettent. Pas de sirène pour *contrainte* ; sirène pour *panique* et
*incendie* ; pas de sirène pour fuite d'eau. **Essai de sirène** (bouton,
service) : 2 secondes, inscrit au journal. **Mode rodage** (§ 7) : sirène
inhibée.

### 5.7 Alertes

Catégories :

| Catégorie | Origine | Sirène | Urgence |
|---|---|---|---|
| Intrusion | déclenchement | oui | cascade complète |
| Panique | bouton panique, clavier | oui | cascade complète |
| Contrainte | code sous contrainte | **non** | cascade complète, silencieuse |
| Incendie | fumée, CO, gaz, chaleur | oui | cascade complète |
| Fuite d'eau | capteur de fuite | non | cascade complète |
| Sabotage | capteur sabotage, alarme arrêtée | non | notification + SMS |
| Défaut | capteur injoignable, essais de code | non | notification + SMS |
| Maintenance | pile faible, crédit SMS bas | non | notification seule |
| Chaîne | ligne SIP tombée, app ha-sip-ng arrêtée, échec d'envoi SMS | non | notification + SMS (ou secours) |
| Mise en marche impossible | capteur ouvert | non | notification |

**Cascade** (catégories « cascade complète ») : liste ordonnée de personnes.
Pour chaque personne, dans l'ordre : notification iPhone (critique, avec
boutons) + SMS, puis **appel** après un délai (défaut 2 min), puis personne
suivante après un délai (défaut 3 min). Délais réglables. La cascade fait le
tour une fois ; à la fin sans acquittement, elle **recommence une fois** puis
s'arrête et l'inscrit. *Choix du concepteur.*

**Acquittement** (arrête la cascade, pas la sirène ni l'alarme) :

- **touche 1** pendant l'appel (`dtmf_digit`) — jamais `call_established` ;
- **réponse SMS** `OK <code>` au numéro court (dans les 48 h), code de la
  personne ;
- **bouton** de la notification iPhone (application authentifiée).

L'**arrêt** de l'alarme avec un code valide acquitte aussi les alertes **hors
contrainte** et envoie un SMS « fin d'alerte » à ceux qui ont déjà été prévenus.
Une alerte *contrainte* reste ouverte jusqu'à l'acquittement par une **autre**
personne, selon le § 5.4. Chaque étape est inscrite au
journal et visible dans le panneau.

**Contenu** : catégorie, capteur et pièce, heure, mode (« Intrusion : Baie
Salon ouverte à 03:12, alarme en Absent »). SMS ≤ 160 caractères (1 crédit),
sans accents si nécessaire pour rester en GSM 7 bits. Notification : photo de la
caméra choisie (en Lot 4).

**Appels** : `dial` vers `sip:<numéro international>@<domaine>`, menu avec
message et « Appuyez sur 1 pour acquitter », `repeat_message`, raccrochage de
sécurité après sonnerie + durée maximale (défauts 30 s + 60 s) ; **file
d'appels** (un seul à la fois) ; l'appel est corrélé aux événements du webhook
(le constructeur vérifie la clé de corrélation fournie par ha-sip-ng pour un
appel sortant).

**SMS** : `POST /sms/{service}/jobs` avec `senderForResponse: true` ; échec
d'envoi → alerte *chaîne* et **secours** par un service `notify` choisi
(chez l'utilisateur `notify.notification_free`, SMS vers son propre 06).

**Surveillance de la chaîne** :

- ligne SIP : deux contrôles séparés, **l'app ha-sip-ng démarrée** (`hassio`)
  **et la ligne enregistrée** (capteur exposé par ha-sip-ng ; le constructeur
  vérifie lequel donne l'état d'enregistrement). Défaut de l'un ou l'autre
  plus de 5 min → alerte *chaîne*. Une app démarrée ne prouve pas la ligne :
  si l'enregistrement ne peut pas être lu de façon fiable, la chaîne est
  déclarée **« supervision indisponible »**, jamais « opérationnelle ».
  *Correction après relecture Copilot.*
- crédit SMS : lu toutes les heures, seuil bas (défaut 20) → *maintenance* ;
- réponses SMS : `GET /sms/{service}/incoming` **toutes les 60 s** tant qu'une
  alerte est ouverte ou qu'un SMS avec réponse possible a moins de 48 h.

### 5.8 Téléphone entrant

L'intégration reçoit le webhook de ha-sip-ng. Sur `incoming_call` :

- appelant **inconnu** (absent des personnes) : ne décroche pas ;
- appelant connu : `answer` avec un menu vocal :
  - **1** état de l'alarme et dernier événement ;
  - **2** mettre en marche (Absent) → saisir le code puis `#` ;
  - **3** arrêter → code puis `#` (personnes avec le droit d'arrêt) ;
  - **4** acquitter l'alerte en cours → code puis `#` ;
  - **5** informations maison : textes configurables (modèles Jinja), qui
    reprennent ceux du menu actuel (batteries, température) ;
  - **0** raccrocher.
- Raccrochage de sécurité (défaut 5 min). Le code est saisi chiffre par
  chiffre : l'intégration **cumule les `dtmf_digit`** reçus par le webhook ; le
  constructeur vérifie que ha-sip-ng les transmet pendant un menu sans les
  consommer comme choix, sinon il choisit une autre mécanique (menu imbriqué par
  chiffre…) et le note.

**Commandes par SMS** (`ETAT`, `MARCHE <code>`, `ARRET <code>`,
`OK <code>`) depuis un numéro de personne connu, réponse par SMS. Limite
OVH : un SMS ne peut arriver au numéro court qu'en réponse à un SMS envoyé dans
les 48 h. **Décision de l'utilisateur (08/12/2026) : commandes par SMS en
réponse seulement**, pas de numéro virtuel. Elles ne valent donc que dans les
48 h qui suivent un SMS de l'intégration (alerte, fin d'alerte, essai) ; le
reste du temps, la commande à distance passe par le téléphone (§ 5.8) ou
l'application. La documentation le dit clairement.

### 5.9 Panneau et entités

**Panneau latéral** « Alarme » (comme `energy_cost`) :

- état, mode, délai en cours, boutons de mise en marche et d'arrêt avec code ;
- capteurs : ouverts, exclus, injoignables, piles ;
- alerte en cours : étapes de la cascade, qui a été prévenu, acquittement ;
- journal filtrable (90 jours) ;
- essais : sirène, chaîne d'alerte (SMS + appel vers une personne choisie).

La **configuration** reste dans le config flow (entrée principale +
sous-entrées `personne`, `capteur`, `telecommande`) ; le panneau ne fait que la
montrer, sauf les exclusions de capteurs.

**Entités** (noms de domaine et d'entités au choix du constructeur, en français
pour les noms affichés) :

- `alarm_control_panel` « Alarme » (attributs : capteurs ouverts, exclus,
  changé par, délai, dernier déclenchement) ;
- `binary_sensor` « prête à la mise en marche » par mode activé ;
- `binary_sensor` « chaîne d'alerte opérationnelle » (indisponible quand
  l'enregistrement SIP ne peut pas être lu, § 5.7) ;
- `sensor` crédit SMS restant, dernier événement, alerte en cours ;
- `button` essai de sirène, essai de la chaîne d'alerte.

**Actions** : `arm` (mode, code, forcer, sans délai), `disarm` (code),
`skip_delay`, `acknowledge`, `test_siren`, `test_alert_chain`.
**Événements** : marche réussie, échec de marche (raison, capteurs),
déclenchement, alerte ouverte / acquittée / close, code faux.

### 5.10 Compléments (lot 4)

- **Caméras** : instantané d'une ou plusieurs `camera.*` joint à la
  notification d'intrusion (chez l'utilisateur, seule `camera.c6cn` du séjour
  donne une image).
- **Éclairage** : sur intrusion, allumer une liste de `light` / `switch`
  (chez l'utilisateur `shelly_pro2_1` sorties 0 et 1).
- **Volets** : sur intrusion, ouvrir une liste de `cover` (réglage par
  catégorie).
- **Annonces vocales** : `tts.speak` sur des `media_player` choisis : début du
  délai de sortie, délai d'entrée (« Alarme en marche, saisissez votre code »),
  déclenchement.
- **`shutters_management`** : le mode **Vacances** active sa simulation de
  présence ; le constructeur lit le dépôt voisin pour trouver l'entité ou
  l'action à utiliser.
- **Essai mensuel** : le 1er du mois à 11:00 (réglable), SMS + appel d'essai
  vers la première personne, « Essai, appuyez sur 1 » ; sans acquittement dans
  10 min → alerte *chaîne* par le secours.

### 5.11 Persistance et redémarrage

`Store` HA : état et mode, exclusions, alertes ouvertes avec leur étape de
cascade, compteur d'essais de code, journal (90 jours, ou 5 000 entrées).
Au redémarrage : un mode armé est restauré ; `arming` reprend à zéro son délai ;
`pending` et `triggered` sont restaurés en `triggered` et la cascade reprend où
elle en était. Après le démarrage, une **stabilisation bornée** (fin du
démarrage de HA + 30 s, au plus 2 min) laisse les entités publier leur état ;
pendant ce temps, aucun passage `unknown` → ouvert ne déclenche. À la fin,
l'intégration **réévalue tous les capteurs** selon leurs règles normales : un
capteur surveillé dans le mode armé, non exclu et ouvert déclenche (avec son
délai d'entrée s'il en a un) ; un capteur toujours actif (fumée, fuite) actif
ouvre son alerte ; un capteur encore `unknown` ou `unavailable` relève de la
supervision. Une porte forcée pendant l'arrêt de HA n'est donc pas ignorée.
*Choix du concepteur, corrigé après relecture Copilot.*

### 5.12 Configuration

**Entrée principale** (une seule) : nom ; ha-sip-ng (slug de l'app, domaine
SIP, `sip_account`, identifiant du webhook) ; OVH (point d'accès `ovh-eu`, clé
d'application, secret, clé de consommateur, nom du service SMS) ; service de
secours ; délais par mode ; durées de sirène ; supervision ; seuils ; options
de mise en marche automatique ; **mode rodage**. Les identifiants OVH sont
saisis par l'utilisateur dans le formulaire et stockés dans l'entrée (comme
toute intégration HA). L'utilisateur crée lui-même ses clés OVH avec des droits
limités à `/sms/*`.

**Sous-entrées** : `personne`, `capteur`, `telecommande` (et `sirene` si le
constructeur le préfère à une liste dans l'entrée principale).

## 6. Bascule depuis l'existant

1. Lot 1 en **mode rodage** : capteurs Meiantech actuels (entités RFXtrx),
   sirène inhibée, alertes vers l'utilisateur seul ; l'ancienne centrale reste
   en service. En rodage seulement, l'intégration **suit les commandes de
   l'ancienne centrale** (`event.alarme_clavier`, `_sc`, `_bc` : marche totale
   → Absent, arrêt → arrêt), pour que la famille n'ait qu'un système à
   manipuler. Ces commandes radio arrivent **sans code** et peuvent être
   rejouées : ce suivi est **refusé hors rodage** (l'option disparaît quand le
   rodage est coupé). Il ne contredit pas l'anti-objectif, puisqu'en rodage
   l'intégration ne protège encore rien. *Choix du concepteur, après
   relecture.*
2. Lot 2 livré : `script.appel_vocal` remplacé ; le supprimer après
   vérification. Le lot 2 a besoin du webhook (touche 1 = `dtmf_digit`, ligne
   libre = `call_disconnected`) : **l'intégration prend le webhook dès le
   lot 2** et reprend tel quel le menu entrant actuel, en lecture seule
   (batteries, alarme, température). **`automation.menu_vocal_sur_appel_entrant`
   est supprimée le jour de la mise en service du lot 2.** *Choix du
   concepteur, après relecture.*
3. Lot 3 livré : le menu entrant gagne la marche, l'arrêt, l'acquittement et
   les commandes SMS.
4. Arrivée du Zigbee : capteurs remplacés un par un dans la configuration,
   sirène ajoutée, sortie du mode rodage, retrait de la Meiantech.

## 7. Lots et versions

| Version | Lot | Contenu |
|---|---|---|
| 0.1.0 | 1 — Centrale | squelette, CI, config flow, machine d'états, capteurs, codes, commandes, sirène, journal, persistance, panneau (état, capteurs, journal, essai sirène), mode rodage |
| 0.2.0 | 2 — Alertes | catégories, cascade, ha-sip-ng sortant, **webhook ha-sip-ng et menu entrant actuel en lecture seule**, OVH SMS, acquittement, notifications iPhone, surveillance de la chaîne, secours |
| 0.3.0 | 3 — Téléphone entrant | menu vocal complet, marche / arrêt / acquittement par téléphone, commandes SMS |
| 0.4.0 | 4 — Compléments | caméras, éclairage, volets, annonces, carillon, `shutters_management`, essai mensuel |

Chaque lot : un plan dans `docs/superpowers/plans`, une PR, une release
taguée. Le carillon et les groupes anti-fausse alerte peuvent glisser du lot 1
au lot 4 si le lot 1 devient trop gros (au jugement du constructeur).

## 8. Tests

- `machine.py` testée sans HA : toutes les transitions, délais (horloge
  simulée), exclusions, groupes, redémarrage.
- Intégration testée avec `pytest-homeassistant-custom-component` : config
  flow et sous-entrées, entités, services, persistance.
- ha-sip-ng **simulé** : appels à `hassio.addon_stdin` capturés, webhook
  alimenté par des charges JSON reprises des essais du 07/12/2026.
- OVH **simulé** (`aioclient_mock`) : signature vérifiée sur un exemple de la
  documentation, envoi, réponses, crédit, erreurs.
- Aucun test ne doit appeler un vrai numéro ni consommer un crédit SMS.

## 9. Laissé au constructeur

- Découpage exact des modules, noms des clés de configuration et des entités.
- Algorithme de hachage des codes (scrypt ou PBKDF2).
- Clé de corrélation des appels sortants ha-sip-ng ; mécanique de saisie d'un
  code DTMF multi-chiffres (§ 5.8).
- Prise en charge du clavier ZHA (lecture du code, renvoi de l'état).
- Accepter ou non les entités `event` comme capteurs (transition Meiantech).
- Bibliothèque `ovh` ou signature écrite à la main (préférer la main si elle
  évite une dépendance).

## 10. Décisions de l'utilisateur après relecture (08/12/2026)

- **Clavier** : choisi pour transmettre le code saisi (§ 5.5).
- **Coupure de courant** : serveur HA, coordinateur Zigbee et box secourus (§ 3).
- **Commandes par SMS** : en réponse seulement, pas de numéro virtuel (§ 5.8).
- **Cascade** : retenue telle que décrite (§ 5.7) ; les personnes et leur ordre
  se saisissent dans la configuration, rien n'est figé dans le code.
- **Sirène** : la Meian actuelle sera remplacée par une sirène Zigbee (§ 5.6).
