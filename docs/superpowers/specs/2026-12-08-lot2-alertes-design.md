# Lot 2 — Alertes (0.2.0) — conception

*Date : 08/12/2026. Statut : relue par un constructeur ; **validée par
l'utilisateur le 09/12/2026**.*

Conception générale : `2026-12-08-alarm-management-design.md` (appelée ici
« la conception générale »). Ce document la précise pour la version 0.2.0 ; en
cas de conflit, il l'emporte pour ce qui est écrit ici, et la conception
générale reste l'autorité pour le reste.

## 1. Intention

Jusqu'à la 0.1.1, l'alarme ne prévient personne à distance : un
déclenchement, une panique, une contrainte ou un défaut ne laissent qu'une
ligne au journal et un événement HA. La 0.2.0 **prévient les personnes**
(notification iPhone, appel vocal, cascade de contacts), **sait qu'elles ont
bien reçu l'alerte** (acquittement par la touche 1 ou le bouton de la
notification, jamais par un simple décroché) et **surveille sa propre chaîne
d'alerte** (app ha-sip-ng, ligne SIP), pour ne jamais rester muette sans le
dire.

Elle reprend aussi le **webhook de ha-sip-ng** et le **menu vocal entrant en
lecture seule**, aujourd'hui portés par `automation.menu_vocal_sur_appel_entrant`,
et rend inutile `script.appel_vocal`.

## 2. Objectifs, non-objectifs, anti-objectifs

**Objectifs de la 0.2.0**

1. Ouvrir une **alerte** pour chaque catégorie de la conception générale
   (§ 5.7) que la centrale du lot 1 sait produire (§ 5 ci-dessous).
2. **Cascade** pour les catégories graves : notification iPhone critique avec
   bouton d'acquittement, puis appel vocal, personne après personne.
3. **Acquittement** par la touche 1 pendant l'appel, par le bouton de la
   notification, par l'arrêt de l'alarme (hors contrainte), avec un code ou
   par une télécommande autorisée à arrêter, ou par l'action `acknowledge`
   avec un code.
4. **Appels vocaux** pilotés par l'intégration à travers ha-sip-ng : un seul à
   la fois, raccrochage de sécurité, corrélation sûre des événements.
5. **Webhook** de ha-sip-ng repris par l'intégration, **menu entrant en
   lecture seule** (état de l'alarme, informations maison).
6. **Surveillance de la chaîne** : app ha-sip-ng démarrée, ligne SIP
   enregistrée ; entité « chaîne d'alerte opérationnelle ».
7. **Service de secours** (`notify` au choix, chez l'utilisateur
   `notify.notification_free`) : copie texte des alertes graves et des
   alertes de chaîne, en attendant les SMS OVH.
8. Panneau : carte « Alerte en cours » (étapes, qui a été prévenu, qui a
   acquitté) ; essai de la chaîne d'alerte.
9. Persistance : une alerte ouverte reprend sa cascade après un redémarrage.

**Non-objectifs de la 0.2.0** (décision de l'utilisateur, 08/12/2026 : choix B)

- **SMS OVH** (envoi, acquittement par réponse `OK <code>`, crédit restant,
  alerte de crédit bas) : **version 0.2.1**, quand le pack OVH sera commandé
  et les clés créées. La 0.2.0 laisse la place prévue (canal SMS d'une
  personne, catégories « notification + SMS ») sans rien envoyer par OVH.
- Marche, arrêt, acquittement par le téléphone, commandes par SMS : lot 3.
- Photo de caméra dans la notification, éclairage, volets, annonces, essai
  mensuel automatique : lot 4.

**Anti-objectifs** (repris de la conception générale, et précisés)

- **Un décroché n'acquitte jamais** : la messagerie décroche vers 17 s
  (essai du 07/12/2026). Seuls `dtmf_digit` = `1` dans l'appel d'une alerte,
  le bouton de notification, l'arrêt de l'alarme et l'action `acknowledge`
  avec code acquittent.
- **Une contrainte ne se voit jamais** là où l'agresseur pourrait regarder
  (conception générale § 5.4) : ni panneau, ni entités, ni événements
  `alarm_management_*`, ni journal d'activité de HA, ni notification ou appel
  vers la personne qui a saisi le code sous contrainte, ni service de secours
  (il peut aboutir sur son téléphone). Les appels de service que HA trace
  lui-même (`call_service` vers `notify.*` ou `hassio.addon_stdin`, gardés par
  l'enregistreur) sont acceptés : ils ne se voient ni dans le journal
  d'activité ni dans le panneau. *Choix du concepteur.*
- **Aucun appel ouvert indéfiniment** : tout appel a son raccrochage de
  sécurité, y compris après un redémarrage de HA en plein appel.
- **Rester muette** : un échec d'envoi (service `notify` en erreur, app
  ha-sip-ng arrêtée, ligne non enregistrée) se voit au journal, dans l'entité
  de chaîne et par le service de secours.
- Aucun vrai appel ni aucune vraie notification dans les tests.
- Aucun code en clair (configuration, journal, traces, messages).

## 3. Contraintes

- Celles de la conception générale § 3 (socle, circuit PR, HA 2026.3.0, pas
  d'identifiant d'entité en dur, ne jamais renommer une entité existante).
- **ha-sip-ng** (documentation du dépôt `arnonym/ha-plugins`, lue le
  08/12/2026, et essais du 07/12/2026) :
  - commandes par `hassio.addon_stdin` (`addon` = slug, `input` = commande) :
    `dial` (`number`, `ring_timeout`, `sip_account`, `menu`,
    `webhook_to_call`), `answer` (`number` = `internal_id` de l'appel entrant,
    `menu`, `webhook_to_call`), `hangup` (`number`) ;
  - **`webhook_to_call`** (par appel) : identifiants de webhook HA appelés
    pour `ring_timeout`, `call_established`, `entered_menu`, `timeout`,
    `dtmf_digit`, `call_disconnected`, `playback_done` de **cet** appel ;
  - les événements portent `event`, `internal_id`, `call_direction`,
    `parsed_remote_uri`, `sip_account`, `call_id` ; `dtmf_digit` porte
    `digit` ; `incoming_call` va au webhook **global** (un seul, réglé dans
    l'app : `ha_sip_41aa95d02c131f793f27511f` chez l'utilisateur) ;
  - **vérifié le 07/12/2026** sur un vrai appel entrant : `incoming_call`
    porte `parsed_caller` au format `0033XXXXXXXXX` (présentation +33
    réécrite en 0033), et `internal_id`, que `answer` reprend dans `number`.
    C'est `parsed_caller` qui identifie l'appelant ; l'automatisation
    actuelle le compare à des numéros `0033…`. Le constructeur garde aussi
    `parsed_remote_uri` en repli s'il le juge utile ;
  - un `dial` vers un numéro qui a déjà un appel sortant actif est ignoré ;
  - le timeout de menu ne se déclenche jamais avec `post_action:
    repeat_message` ; un `hangup` sur un appel fini est sans effet ;
  - essai du 07/12 : `dtmf_digit` `1` reçu pendant un menu dont `1` est un
    choix ;
  - capteur `sensor.<préfixe>_registration_<n>` : état `registered`,
    `unregistered`, `failed` ou `unknown`, attribut `status_code`. **Constaté
    le 08/12/2026** : après un redémarrage de HA, ce capteur **n'existe plus**
    jusqu'au réenregistrement suivant de l'app (jusqu'à 10 min) ; l'app le
    pousse, HA ne le garde pas.
- **Ligne OVH Découverte** : un seul appel à la fois. Un appel entrant
  pendant un appel d'alerte trouve la ligne occupée.
- **Home Assistant refuse deux destinataires pour un même webhook** :
  l'intégration ne peut prendre le webhook global qu'une fois
  `automation.menu_vocal_sur_appel_entrant` supprimée. Les réglages de
  l'app ha-sip-ng ne sont pas modifiés (ils contiennent le mot de passe SIP,
  que seul l'utilisateur saisit) : l'intégration **réutilise l'identifiant de
  webhook existant**.
- Notifications iPhone : `notify.mobile_app_*` de l'application compagnon ;
  boutons par `data.actions`, réponses par l'événement
  `mobile_app_notification_action` (mécanique déjà utilisée par
  `automatismes.py` pour « Mettre en marche ? ») ; notification critique
  par `data.push.interruption-level: critical` (l'utilisateur autorise les
  alertes critiques sur son iPhone ; la documentation le dit).

## 4. Approches

| | Approche | Pour | Contre |
|---|---|---|---|
| **A** | **Tout dans l'intégration** : moteur de cascade pur `alertes.py` (sans HA, testé avec horloge simulée, comme `machine.py`), adaptateur `ha_sip.py` (file d'appels, webhooks, raccrochage), branchés par `centrale.py` | tout testé par pytest, état persisté, reprise après redémarrage ; découpage prévu par la conception générale | le plus de code |
| B | L'intégration décide, `script.appel_vocal` passe les appels | moins de code | script hors du dépôt et sans tests ; le webhook doit quand même être pris ; la conception générale prévoit de retirer le script |

Les automatisations qui font la cascade elles-mêmes (approche C de la
conception générale) restent écartées.

**Choix de l'utilisateur (08/12/2026) : A.**

## 5. Alertes

### 5.1 Sources et catégories

Une alerte naît d'un événement de la centrale du lot 1 :

| Événement de la centrale | Catégorie | Traitement |
|---|---|---|
| `triggered` (`categorie` intrusion) | Intrusion | cascade |
| `triggered` (`categorie` incendie) | Incendie | cascade |
| `triggered` (`categorie` fuite) | Fuite d'eau | cascade |
| `panic` | Panique | cascade |
| contrainte (entrée masquée du journal, clé d'alerte) | Contrainte | cascade **silencieuse** |
| `sensor_fault` | Défaut | notification + secours |
| source de code bloquée (5 codes faux) | Défaut | notification + secours |
| `battery_low` | Maintenance | notification |
| `failed_to_arm` | Mise en marche impossible | notification |
| chaîne (§ 7) | Chaîne | notification + secours |

**Mise en marche impossible** : seulement quand la personne qui a demandé la
marche ne voit pas le refus, c'est-à-dire une **télécommande** ou, en rodage,
**l'ancienne centrale** (les deux centrales divergent alors). Un refus au
panneau, au clavier ou par une action se voit déjà sur place. La mise en
marche automatique garde sa propre notification (`Automatismes`), inchangée.
*Choix du concepteur.*

**Destinataires des alertes « notification seule »** : les personnes du
**premier rang** de la cascade qui ont un service de notification (et le
secours pour les catégories « + secours »). *Choix du concepteur : ces
alertes techniques vont aux premiers contacts, pas aux voisins ni à la
famille éloignée.* En rodage, même règle, préfixe « [Rodage] ».

`pending` n'ouvre pas d'alerte (le délai d'entrée est fait pour qu'un
occupant arrête). La catégorie *Sabotage* « alarme arrêtée » n'est pas
produite par le lot 1 : elle reste hors 0.2.0 (un capteur de sabotage déclenche
déjà comme une intrusion quand l'alarme est en marche).

*Le constructeur vérifie* comment la centrale signale aujourd'hui une source
bloquée (`REFUS_BLOQUE`, vérificateur) et ajoute l'événement s'il manque.

### 5.2 Une alerte

Une alerte a : une **clé** unique (la clé `alerte` déjà portée par le journal
pour la contrainte), une catégorie, un message, une heure d'ouverture, l'origine
(capteur, personne), son **étape de cascade**, la liste de qui a été prévenu
par quel canal et quand, et son issue (acquittée par qui et comment, ou close
sans acquittement).

- **Cascade** : l'alerte reste **ouverte** jusqu'à l'acquittement, même une
  fois la cascade terminée.
- **Notification seule** (défaut, maintenance, mise en marche impossible,
  chaîne) : l'alerte est envoyée puis **close aussitôt** ; elle n'attend pas
  d'acquittement.
- **Une seule alerte de cascade ouverte par catégorie** : un nouveau
  `triggered` d'intrusion pendant que la cascade d'une alerte d'intrusion
  **tourne encore** s'ajoute à celle-ci (journal et détail), sans la
  relancer. S'il arrive **après la fin** de sa cascade (deux tours sans
  acquittement), il **relance une cascade complète** sur la même alerte :
  un nouvel événement n'est jamais muet. Une alerte d'une autre catégorie
  ouvre sa propre cascade. *Choix du concepteur, après relecture.*
- Une alerte de cascade se ferme par un acquittement (§ 5.4) ; il n'y a pas
  d'expiration. L'arrêt avec code acquitte aussi les alertes incendie et
  fuite ouvertes alarme arrêtée.
- Les alertes « notification seule » d'un même capteur et d'une même
  catégorie ne se répètent pas plus d'une fois par heure. *Choix du
  concepteur.*

### 5.3 Cascade

Reprise de la conception générale § 5.7, validée par l'utilisateur :

- **Liste ordonnée de personnes** : la sous-entrée `personne` gagne un
  **rang dans la cascade** (0 = hors cascade) et ses **canaux** (notification,
  appel ; SMS en 0.2.1). Plusieurs personnes au même rang sont prévenues
  ensemble. Rien n'est figé dans le code.
- Pour chaque rang, dans l'ordre : **notification** (critique, bouton
  « Acquitter ») à chaque personne du rang, puis **appel** après le *délai
  avant appel* (défaut 2 min), puis rang suivant après le *délai avant la
  personne suivante* (défaut 3 min, compté depuis la notification). Délais
  réglables.
- Une personne sans service de notification passe directement à l'appel ;
  une personne sans téléphone n'a que la notification.
- La cascade fait le tour une fois ; sans acquittement, elle **recommence une
  fois** puis s'arrête, et l'inscrit au journal (« Cascade terminée sans
  acquittement »). L'alerte reste ouverte.
- **Secours** : à l'ouverture d'une alerte de cascade (sauf contrainte), une
  copie texte part aussitôt au service de secours. *Choix du concepteur :
  en 0.2.0, le secours tient la place du SMS.*
- **Contrainte** : la personne qui a saisi le code sous contrainte est
  **retirée** de la cascade ; ni secours ni événement sur le bus. S'il ne
  reste personne, l'alerte reste ouverte et masquée au journal.
- **Rodage** : la cascade ne va **qu'au premier rang** et chaque message
  commence par « [Rodage] ». Les appels ont lieu (c'est ce qu'on veut
  éprouver). *Choix du concepteur.*

### 5.4 Acquittement

L'acquittement arrête la cascade (notifications et appels à venir, appel en
file), **pas** la sirène ni l'alarme.

| Moyen | Condition | Attribué à |
|---|---|---|
| Touche **1** pendant un appel d'alerte | `dtmf_digit` `1` reçu sur le webhook de **cet** appel | la personne appelée |
| Bouton « Acquitter » de la notification | `mobile_app_notification_action` portant l'action de **cette** alerte et de **cette** personne | la personne notifiée |
| Arrêt de l'alarme avec un code valide | toute alerte ouverte **sauf contrainte** | la personne du code |
| Arrêt **sans code** : télécommande autorisée à arrêter, ou ancienne centrale suivie en rodage | toute alerte ouverte **sauf contrainte** | la télécommande ou l'ancienne centrale (« arrêtée par Télécommande SC ») |
| Action `acknowledge` (code) | code valide | la personne du code |

- Une **contrainte** ne s'acquitte que par une **autre** personne que celle
  qui l'a ouverte (touche 1, bouton, action avec son propre code) ; l'arrêt
  de l'alarme ne la ferme pas. Une fois close, ses entrées du journal sont
  démasquées (`Journal.demasquer`).
- **Arrêt avec le code sous contrainte alors qu'une alerte est ouverte**
  (cas type : un intrus déclenche, puis force un occupant à arrêter). Sur
  place, tout se passe comme un arrêt normal : l'alerte ouverte apparaît
  acquittée par cette personne dans le panneau, les entités et les
  événements, et ses notifications et appels vers **cette** personne
  cessent. Mais sa cascade **continue en silence** vers les autres
  personnes, fondue dans l'alerte *contrainte* (le message cite l'alerte
  d'origine : « Alerte silencieuse : code sous contrainte saisi par X à
  03:14, après Intrusion : Baie Salon à 03:12 »). Pas de « fin d'alerte »
  envoyée aux autres. *Choix du concepteur, déduit de la conception
  générale § 5.4 (« se comporte comme un arrêt normal localement »).*
- Les actions des boutons sont propres à chaque alerte et à chaque
  personne (le constructeur choisit le format) ; un bouton d'une alerte déjà
  close est ignoré.
- Après l'acquittement, **fin d'alerte** : une notification « Alerte
  acquittée par X » aux personnes déjà prévenues (et au secours si l'alerte
  y était allée), et les notifications en attente sont remplacées par le
  même `tag`.

### 5.5 Messages

- Texte : catégorie, capteur, heure, mode. Exemple : « Intrusion : Baie
  Salon à 03:12, alarme en Absent ». Contrainte : « Alerte silencieuse :
  code sous contrainte saisi par X à 03:12 ».
- Voix : le même texte, puis « Appuyez sur 1 pour acquitter. »
- Fin d'alerte : « Alerte <catégorie> acquittée par X à 03:15 ».
- Langue française ; textes construits par l'intégration (pas de modèle
  Jinja dans la 0.2.0, sauf les informations maison du menu entrant).

## 6. Appels vocaux (`ha_sip.py`)

- **Numéro** : téléphone de la personne (déjà normalisé au format
  international par la sous-entrée), composé en
  `sip:00<indicatif><numéro>@<domaine SIP>`, comme `script.appel_vocal`.
- **File d'appels** : un seul appel à la fois (ligne Découverte). Un appel
  demandé pendant un autre attend `call_disconnected` (ou la fin de son
  raccrochage de sécurité). Un appel en file dont l'alerte est acquittée
  entre-temps est retiré. Les appels d'alertes plus graves passent devant
  (contrainte, panique, intrusion, incendie, fuite). *Choix du concepteur.*
- **Corrélation** : chaque appel sortant reçoit un **identifiant de webhook
  unique**, enregistré par l'intégration pour la durée de l'appel
  (`local_only`) et passé dans `webhook_to_call` pour `call_established`,
  `dtmf_digit`, `call_disconnected`, `ring_timeout`. Tout événement reçu sur
  ce webhook appartient à cet appel. *Le constructeur vérifie* sur un vrai
  appel que `webhook_to_call` est bien honoré par ha-sip-ng 10.0-rc1 ; sinon,
  repli sur le webhook global, l'appel en cours étant unique (`call_id`
  du premier événement ; l'`internal_id` de ha-sip-ng est l'URI appelée,
  réutilisée d'un appel à l'autre vers le même numéro, et ne sert qu'aux
  commandes).
- **Menu** de l'appel : message de l'alerte + « Appuyez sur 1 pour
  acquitter », `post_action: repeat_message`, choix `1` → « Alerte
  acquittée. Au revoir. » puis `hangup`.
- **Raccrochage de sécurité** : `hangup` après *sonnerie* + *durée maximale*
  (défauts 30 s + 60 s, comme le script), même si aucun événement n'arrive.
  Au redémarrage de HA, un appel noté « en cours » reçoit un `hangup` et la
  ligne est considérée libre.
- **Issue** notée au journal et dans l'alerte : acquitté, terminé sans touche
  1, pas de réponse (`ring_timeout`), échec (app arrêtée, commande refusée).
  Un échec d'appel n'arrête pas la cascade et ouvre une alerte *chaîne*.
- `ring_timeout` envoyé à ha-sip-ng = *sonnerie*.

## 7. Surveillance de la chaîne

- **App ha-sip-ng démarrée** : lue auprès du Supervisor (`hassio`) toutes les
  minutes.
- **Ligne enregistrée** : capteur d'enregistrement choisi dans la
  configuration (chez l'utilisateur `sensor.ha_sip_registration_1`) :
  `registered` = bon ; `unregistered`, `failed` = défaut ; **absent,
  `unknown` ou `unavailable` = illisible**.
- **Chaîne d'alerte opérationnelle** (`binary_sensor`) : `on` si l'app est
  démarrée et la ligne `registered` ; `off` si l'une est en défaut ;
  **indisponible** si l'enregistrement est illisible (jamais « opérationnelle »
  sans preuve, conception générale § 5.7).
- **Alerte chaîne** : défaut de l'un ou l'autre plus de 5 min, ou
  enregistrement illisible plus de **15 min** (le capteur disparaît au
  redémarrage jusqu'au réenregistrement suivant, toutes les 10 min) ; une
  fois par défaut, puis « Chaîne rétablie » au retour.
- Pendant un défaut de chaîne, les appels sont tentés quand même (le défaut
  peut être celui du capteur) et les notifications partent.
- Un envoi en échec (service `notify` en erreur, `hassio.addon_stdin`
  refusé) **ne change pas** l'entité : il est inscrit au journal et ouvre
  une alerte *chaîne* (anti-répétition du § 5.2). L'entité ne reflète que
  l'app et la ligne. *Choix du concepteur.*

## 8. Téléphone entrant (lecture seule)

- L'intégration enregistre le **webhook global** (identifiant saisi dans la
  configuration, `local_only`) et reçoit `incoming_call`.
- Appelant **inconnu** (numéro absent des personnes) : ne décroche pas, note
  au journal « Appel entrant refusé » avec le numéro masqué sauf les 2
  derniers chiffres. *Choix du concepteur.*
- Appelant connu : `answer` avec un menu ; raccrochage de sécurité à
  *durée maximale d'appel entrant* (défaut 5 min).
- Menu de la 0.2.0, **numérotation du lot 3** pour ne rien changer ensuite
  (conception générale § 5.8) :
  - **1** état de l'alarme et dernier événement public (jamais une
    contrainte) ;
  - **5** informations maison : un modèle Jinja de la configuration, rendu au
    décroché ; vide par défaut (« Aucune information configurée. »). À la
    mise en service, on y recopie les textes batteries et température de
    l'automatisation actuelle (ils citent des entités de la maison et
    n'ont pas leur place dans le dépôt) ;
  - **0** raccrocher.
  *Choix du concepteur : le menu actuel (1 batteries, 2 alarme, 3
  température) change de numéros.*
- Pendant un appel d'alerte, la ligne est occupée : l'appel entrant n'arrive
  pas. Un appel entrant en cours retarde les appels d'alerte en file jusqu'à
  sa fin (au plus sa durée maximale).

## 9. Configuration

**Entrée principale** (options), nouvelle section « Alertes et téléphone » :

- app ha-sip-ng (slug, choisi parmi les apps installées ou saisi), domaine
  SIP, compte SIP (`sip_account`, défaut 1), identifiant du webhook global,
  capteur d'enregistrement ;
- service de secours (`notify.*`, facultatif) ;
- délai avant appel (2 min), délai avant la personne suivante (3 min),
  sonnerie (30 s), durée maximale d'un appel d'alerte (60 s), durée maximale
  d'un appel entrant (5 min) ;
- modèle Jinja « informations maison ».

Tant que l'app, le domaine ou le webhook ne sont pas renseignés, les appels et
le menu entrant sont désactivés et l'entité de chaîne est indisponible ; les
notifications marchent quand même.

**Sous-entrée `personne`** : rang dans la cascade (0 = hors cascade),
canaux (notification, appel). Les personnes existantes gardent leurs
données ; par défaut rang 0 (une personne n'entre dans la cascade que si on
l'y met). *Choix du concepteur.*

## 10. Entités, actions, événements, panneau

- `sensor` « Alerte en cours » : catégorie de l'alerte de cascade ouverte la
  plus grave, ou « Aucune » ; attributs : ouverte à, étape, prévenus.
  **Jamais une contrainte.**
- `binary_sensor` « Chaîne d'alerte opérationnelle » (§ 7).
- `button` « Essai de la chaîne d'alerte » : notification + appel « Essai,
  appuyez sur 1 » vers le premier rang de la cascade ; résultat au journal.
- Actions : `acknowledge` (code), `test_alert_chain` (personne facultative).
- Événements : `alarm_management_alert_opened`, `_alert_acknowledged`,
  `_alert_closed` (jamais pour une contrainte avant sa fermeture).
- Panneau : carte « Alerte en cours » (catégorie, heure, étapes, prévenus,
  appels et leur issue, bouton d'acquittement avec code) ; bouton d'essai de
  la chaîne ; état de la chaîne. Journal : nouveaux types d'entrée pour les
  alertes, notifications et appels.

## 11. Persistance et redémarrage

Le `Store` garde les alertes ouvertes (clé, catégorie, étape, échéances,
prévenus, appel en cours) et les alertes closes récentes (pour l'anti-répétition
du § 5.2). Au redémarrage :

- une alerte ouverte reprend sa cascade **où elle en était** ; une échéance
  passée pendant l'arrêt s'exécute aussitôt ;
- un appel noté « en cours » reçoit un `hangup` (§ 6) ;
- la surveillance de la chaîne attend la fin de la stabilisation de la
  centrale avant de compter un défaut.

## 12. Mise en service (bascule)

1. L'utilisateur relit les personnes : rang et canaux.
2. **Juste avant** le redémarrage qui charge la 0.2.0 : suppression de
   `automation.menu_vocal_sur_appel_entrant` (avec l'accord de
   l'utilisateur), pour libérer le webhook.
3. Configuration de la section « Alertes et téléphone ».
4. Essais : menu entrant (1, 5, 0), essai de la chaîne (touche 1 ; puis sans
   réponse, messagerie), alerte en rodage, bouton de notification.
5. Après vérification : suppression de `script.appel_vocal` (avec l'accord
   de l'utilisateur).

## 13. Tests

- `alertes.py` sans HA, horloge simulée : ouverture par catégorie, cascade
  (rangs, délais, personnes sans canal, tour répété, fin), acquittements
  (chaque moyen, contrainte par une autre personne seulement, bouton tardif),
  anti-répétition, rodage, restauration.
- `ha_sip.py` : commandes `hassio.addon_stdin` capturées ; webhooks alimentés
  par les charges des essais du 07/12/2026 ; file d'appels, priorité,
  corrélation, raccrochage de sécurité, `hangup` au redémarrage.
- Menu entrant : appelant connu, inconnu, choix 1, 5, 0, raccrochage.
- Chaîne : app arrêtée, `failed`, capteur absent puis présent.
- Aucun vrai appel, aucune vraie notification.

## 14. Laissé au constructeur

- Découpage exact, noms des clés et des entités (français pour l'affiché).
- Format des actions de bouton ; forme exacte des messages.
- Lecture de l'état de l'app auprès du Supervisor.
- Vérification de `webhook_to_call` et repli (§ 6), et de l'événement de
  source bloquée (§ 5.1).
- Le **découpage en tâches** et l'ordre ; la 0.2.0 peut être livrée en
  plusieurs PR si le constructeur le juge utile.

## 15. Décisions de l'utilisateur

- **08/12/2026** : SMS OVH reportés en 0.2.1 (choix B) ; approche A (tout
  dans l'intégration).
- **09/12/2026** : un arrêt **sans code** (télécommande autorisée à arrêter,
  ancienne centrale en rodage) **acquitte** les alertes ouvertes hors
  contrainte (§ 5.4).
