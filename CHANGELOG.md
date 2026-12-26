# Changelog

Toutes les évolutions notables de cette intégration sont consignées dans ce fichier.

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

## [Non publié]

## [0.2.10] — 2026-12-26

La fiche d'une personne dit si un code sous contrainte est enregistré. Les SMS OVH passent en 0.2.11.

### Modifié

- **La fiche d'une personne dit si un code sous contrainte est enregistré**, et la case « Supprimer le code sous contrainte » n'apparaît que s'il y en a un. La case toujours présente laissait croire que la suppression avait échoué. En contrepartie, un administrateur qui ouvre la fiche sait maintenant si ce code existe ; le code lui-même n'est jamais montré.

## [0.2.9] — 2026-12-26

La suppression du code sous contrainte est confirmée. Les SMS OVH passent en 0.2.10.

### Modifié

- **Suppression du code sous contrainte confirmée** : la fiche garde le même aspect après la suppression, qui semblait donc sans effet. La fin de la modification dit maintenant « Cette personne n'a plus de code sous contrainte », même s'il n'y en avait pas, pour ne rien révéler.

### Corrigé

- Un nouveau code sous contrainte saisi avec « Supprimer le code sous contrainte » coché était ignoré sans rien dire. La fiche le refuse maintenant avec une explication.

## [0.2.8] — 2026-12-26

La fiche d'une personne dit si un code est enregistré. Les SMS OVH passent en 0.2.9.

### Ajouté

- **La fiche d'une personne dit si un code est enregistré** : « Un code est enregistré » ou « Aucun code enregistré » sous le champ Code, sans jamais montrer le code. Rien n'est dit du code sous contrainte, dont l'existence doit rester cachée.

### Corrigé

- À la modification d'une personne sans code, la case **Peut arrêter l'alarme** était décochée sans rien dire. Elle est maintenant refusée avec une explication. Un code refusé puis oublié à la validation suivante ne passe donc plus inaperçu.
- Le texte d'aide du code sous contrainte affirmait que personne n'était prévenu, ce qui n'est plus vrai depuis la 0.2.0.

## [0.2.7] — 2026-12-22

Corrections, dont un SOS qui pouvait être manqué. Les SMS OVH passent en 0.2.8.

### Corrigé

- **SOS suivant manqué** avec une télécommande d'alarme Zigbee : le panneau ZHA était désarmé pendant que ZHA annonçait encore son changement. ZHA n'annonçait alors plus le même changement la fois d'après, et un deuxième SOS pouvait passer inaperçu. Le journal pouvait aussi signaler à tort un code maître refusé.
- L'attribut `dernier_declenchement` de l'alarme prenait la date de n'importe quelle alerte : marche refusée, pile faible, essai, acquittement, délai d'entrée. Il ne suit plus que les vrais déclenchements : intrusion, panique, incendie et fuite.
- Une fonction que Home Assistant retire en 2027.8 n'est plus utilisée pour retrouver un appareil Zigbee. Les versions plus anciennes restent prises en charge.

## [0.2.6] — 2026-12-22

SOS des télécommandes d'alarme Zigbee sans code à saisir. Les SMS OVH passent en 0.2.7.

### Modifié

- **Code maître de ZHA lu automatiquement** pour une télécommande d'alarme Zigbee : la centrale le prend dans les réglages de ZHA à chaque remise en état du panneau ZHA, sans l'enregistrer ni l'afficher. Un code changé dans ZHA est pris en compte aussitôt. Le champ **Code maître ZHA** de la télécommande reste facultatif, en secours si ce réglage devenait illisible. Le clavier Zigbee n'est pas concerné : son code maître se saisit toujours.
- Les SMS OVH passent de la 0.2.6 à la 0.2.7.

## [0.2.5] — 2026-12-21

Télécommandes d'alarme Zigbee. Les SMS OVH passent en 0.2.6.

### Ajouté

- **Télécommande d'alarme Zigbee** (ADEO ZB-Keyfob-D0000 et autres télécommandes « IAS ACE » suivies par ZHA) : tous ses boutons envoient la même commande `arm`, seul le mode change, et la centrale ne pouvait pas les distinguer. Avec la source **Commande ZHA** et les quatre boutons laissés vides, ils sont reconnus d'office : tout armer → Absent, jour ou nuit → Nuit, désarmer → Arrêt (seulement avec « Arrêt autorisé »), SOS → Panique.
- **SOS d'une télécommande d'alarme** : ZHA ne publie aucun événement pour ce bouton, il met seulement son propre panneau en « déclenchée ». La centrale suit ce panneau, écarte les déclenchements dus à des arrêts sans le code maître de ZHA, et le remet à « désarmée ». Nouveau champ **Code maître ZHA** de la télécommande : sans lui, le panneau ZHA reste déclenché et cache les SOS suivants (le journal le signale).
- Ces boutons peuvent aussi être associés à la main : `arm:Arm_All_Zones`, `arm:Arm_Day_Home_Only`, `arm:Arm_Night_Sleep_Only`, `arm:Disarm`, `panic`.

### Corrigé

- **Clavier et télécommandes avec ZHA 2.x** : le mode et le code d'une trame sont dans `params`, et non plus dans `args`, que la centrale lisait seul. Un clavier n'aurait pu ni armer ni désarmer. Les deux formats sont lus.

### Modifié

- Pour une télécommande ZHA, `arm` seul ne correspond plus à une trame qui porte un mode : il aurait mis en marche avec le bouton d'arrêt.
- Une trame `arm` portant un code est ignorée pour une télécommande : elle vient du panneau ZHA de l'appareil, commandé depuis Home Assistant, et ne doit pas arrêter l'alarme sans code.
- Les SMS OVH passent de la 0.2.5 à la 0.2.6.

## [0.2.4] — 2026-12-16

Correctif des automatismes de présence. Les SMS OVH passent en 0.2.5.

### Corrigé

- **« Tout le monde est parti » au retour à la maison** : une personne dans une zone tracée sur la maison (par exemple « Domicile », plus petite que la zone Maison) était comptée comme partie. En rentrant, l'état passe à `home` puis au nom de cette zone : ce passage était pris pour un départ, et la proposition de marche partait alors que tout le monde était là. Une zone dont le centre est dans le cercle de `zone.home` compte désormais comme la maison.
- Du même coup, la proposition au **vrai départ** (depuis cette zone) part de nouveau, un retour dans cette zone l'annule, et l'**heure de nuit** voit une personne présente dans cette zone.

### Modifié

- Les SMS OVH passent de la 0.2.4 à la 0.2.5.

## [0.2.3] — 2026-12-10

Correctif du panneau. Les SMS OVH passent en 0.2.4.

### Corrigé

- Après **Enregistrer** dans la carte « Informations (touche 5) », la page du panneau ne remonte plus en haut. Le rechargement de l'intégration réduisait un instant le contenu à une ligne ; il garde maintenant sa hauteur jusqu'au retour de l'état (15 s au plus si la centrale reste absente).

### Modifié

- Les SMS OVH passent de la 0.2.3 à la 0.2.4.

## [0.2.2] — 2026-12-09

Le message d'informations de la touche 5 s'écrit dans le panneau. Les SMS OVH passent en 0.2.3.

### Ajouté

- **Éditeur du message d'informations** : carte « Informations (touche 5) » dans le panneau Alarme (administrateurs), sous le journal. Fermée, elle montre le texte qui serait lu maintenant. Ouverte, elle propose un mode **Lignes** (entité, attribut facultatif, décimales de 0 à 3, phrase avec `{valeur}`, phrase « Si inconnu », cas « si la valeur contient… ») et un mode **Expert**, avec un aperçu en direct calculé par le même code que le téléphone. L'enregistrement recharge l'intégration.
- Règles du texte : nombres arrondis et écrits avec une virgule, « contient » sans casse (le premier cas l'emporte), ligne omise si la valeur est inconnue et la phrase « Si inconnu » vide, phrases jamais passées au moteur de modèles. Limites : 12 lignes, 300 caractères par texte, 6 cas par ligne, 6 textes par cas.
- Enregistrement : seul le contenu du mode choisi doit être valide (celui de l'autre mode n'est écrit que s'il l'est aussi) ; un refus nomme en français la ligne et le champ en cause. **Enregistrer** est grisé pendant une alerte, un déclenchement ou un délai d'entrée, car le rechargement couperait la sirène et l'appel.

### Modifié

- Le modèle Jinja des options devient le **message d'informations (mode expert)** : il n'est lu qu'en mode expert. Le mode et les lignes ne se règlent que dans le panneau.
- **Migration 1.3** : une installation dont le message Jinja n'est pas vide passe en mode expert, et son message est donc lu sans changement ; sinon elle passe en mode lignes, sans ligne.
- Les SMS OVH passent de la 0.2.2 à la 0.2.3.

## [0.2.1] — 2026-12-09

Les réglages de l'alarme passent en menu de pages. Les SMS OVH, annoncés en 0.2.1, passent en 0.2.2.

### Modifié

- **Réglages de l'alarme en menu** : **Configurer** ouvre un menu de six pages (Modes, Sirène, Surveillance, Automatismes, Alertes et téléphone, Rodage) au lieu d'un formulaire unique en sections. Les changements des pages restent en attente jusqu'à **Valider et enregistrer**, qui écrit tout d'un coup ; fermer sans valider ne change rien. Les réglages enregistrés ne changent pas de format.

### Corrigé

- L'aide du **mode rodage** disait encore « aucune alerte à distance en 0.1.0 » : elle décrit maintenant les alertes en rodage (premier rang seulement, messages « [Rodage] »).
- Accord du journal à l'acquittement : « Essai acquitté », « Incendie acquitté » (au lieu de « acquittée »).

## [0.2.0] — 2026-12-09

Lot 2 : les alertes. L'alarme prévient les personnes, sait qu'elles ont reçu l'alerte et surveille sa propre chaîne d'alerte. Les SMS OVH sont reportés en 0.2.1.

### Ajouté — alertes

- **Moteur d'alertes** pur, sans dépendance à Home Assistant : une alerte par catégorie (intrusion, incendie, fuite d'eau, panique, contrainte, défaut, maintenance, chaîne d'alerte, mise en marche impossible), une seule alerte de cascade ouverte par catégorie, anti-répétition d'une heure pour les alertes « notification seule ».
- **Cascade** : personnes ordonnées par rang, notification iPhone critique avec bouton « Acquitter », puis appel vocal après le délai avant appel, puis rang suivant ; un tour, puis un second, puis arrêt noté au journal ; l'alerte reste ouverte jusqu'à son acquittement. Une cascade **sans aucun destinataire** (personne de rang 1 ou plus avec notification ou appel) est inscrite au journal (« Aucune personne dans la cascade ») et signalée par une notification persistante.
- **Acquittement** par la touche 1 pendant l'appel, le bouton de la notification, l'arrêt de l'alarme (avec code, ou par une télécommande autorisée ou l'ancienne centrale en rodage), l'action `acknowledge` ou le bouton du panneau (alertes visibles seulement : le panneau ne ferme jamais une contrainte) ; un décroché n'acquitte jamais. Notification « Alerte acquittée par X » aux personnes prévenues.
- **Alerte de contrainte silencieuse** vers les autres personnes : la personne qui a saisi le code est retirée de la cascade, ni sirène, ni secours, ni événement ; elle ne se ferme que par une autre personne, qui démasque alors ses entrées du journal. Saisi pendant une alerte, le code sous contrainte donne à son auteur la même fin d'alerte qu'un arrêt normal, à lui seul. Si l'alerte silencieuse ne peut s'ouvrir, une entrée masquée « Arrêt sous contrainte » la garde au journal.
- **Service de secours** (`notify` au choix) : copie texte des alertes graves et des alertes de chaîne.
- **Envois dans l'ordre** : les notifications vers un même service partent une à une, dans l'ordre ; la fin d'alerte ne peut pas devancer la notification critique qu'elle remplace. Un échec d'envoi d'une contrainte déjà close est inscrit en clair au journal.
- **Alerte « mise en marche impossible »** pour un vrai refus venu d'une télécommande ou de l'ancienne centrale.
- **Persistance** des alertes ouvertes : reprise de la cascade après un redémarrage (appels du rang en cours redemandés), échéances passées traitées une fois Home Assistant démarré ; une erreur interne ne cale jamais la cascade, et un rechargement pendant un arrêt ou un code sous contrainte ne perd rien.
- **Mode rodage** : cascade limitée au premier rang, messages préfixés « [Rodage] ».

### Ajouté — téléphone

- **Appels d'alerte** par l'app ha-sip-ng (`hassio.addon_stdin`) : un seul appel à la fois, file triée par gravité, webhook propre à chaque appel, menu « Appuyez sur 1 pour acquitter », raccrochage de sécurité, `hangup` au déchargement de l'intégration et, à défaut, au redémarrage (« raccrochage impossible » au journal si l'app ne répond pas). Événements rattachés à leur appel par le `call_id` de ha-sip-ng (l'`internal_id` est l'URI appelée, la même d'un appel à l'autre). Un raccrochage refusé par l'app est retenté (3 essais) avant de libérer la ligne, puis repris au démarrage suivant. Chaque issue revient sur sa propre tentative d'appel, même quand deux appels vers la même personne se chevauchent. Sans téléphone configuré (app, domaine ou webhook vide), les appels sont désactivés : un appel dû est seulement inscrit, sans alerte de chaîne.
- **Webhook global** de ha-sip-ng repris par l'intégration : un événement d'appel sortant n'y est rattaché à l'appel en cours que si son numéro distant est celui qui a été composé.
- **Menu vocal sur appel entrant** en lecture seule : 1 état de l'alarme, 5 informations maison (modèle Jinja), 0 raccrocher ; appelant inconnu non décroché ; un appel entrant en cours est raccroché au déchargement de l'intégration ou, à défaut, au redémarrage.
- **Surveillance de la chaîne d'alerte** (téléphone configuré) : app ha-sip-ng démarrée (état demandé au Supervisor à chaque lecture), ligne SIP enregistrée (sans capteur d'enregistrement choisi : illisible, jamais « opérationnelle » sans preuve) ; alerte après 5 min de défaut ou 15 min d'enregistrement illisible, compte gardé si le genre du défaut change, une alerte par défaut, puis « rétablie ».

### Ajouté — configuration, entités, interface

- Section d'options **Alertes et téléphone** : app, domaine SIP, compte, webhook global, capteur d'enregistrement, service de secours, délais, sonnerie, durée maximale d'un appel d'alerte et d'un appel entrant, message d'informations.
- Champs **Rang dans la cascade d'appels** et **Canaux d'alerte** (notification, appel) dans la sous-entrée Personne ; rang 0 par défaut (hors cascade).
- Entités : `sensor` « Alerte en cours », `binary_sensor` « Chaîne d'alerte opérationnelle », `button` « Essai de la chaîne d'alerte ».
- Actions `acknowledge` et `test_alert_chain` ; événements `alarm_management_alert_opened`, `_alert_acknowledged` et `_alert_closed` (jamais pour une contrainte avant sa fermeture).
- Panneau : carte **Alerte en cours** (étapes, personnes prévenues, appels et leur issue, acquittement avec code, oublié après 30 s comme le pavé, erreur d'acquittement affichée dans la carte), état de la chaîne, bouton d'essai (« Essai refusé » si un essai est en cours ou si personne n'est joignable) ; nouveaux types d'entrée du journal (notifications, appels).

### Modifié

- Le **menu entrant** change de numérotation (1 état de l'alarme, 5 informations maison, 0 raccrocher) ; il remplace l'ancien menu (1 batteries, 2 alarme, 3 température).
- Les textes d'aide du rodage et du code sous contrainte ne disent plus qu'aucune alerte n'est envoyée.
- **Mise en service** : `automation.menu_vocal_sur_appel_entrant` doit être supprimée **avant** le redémarrage qui charge la 0.2.0 (Home Assistant refuse deux destinataires pour un même webhook) ; `script.appel_vocal` ne se supprime qu'après les essais.

### Limites connues

- Pas de SMS (0.2.1) ; une seule ligne, donc un appel à la fois.
- Une contrainte reste invisible dans l'intégration, mais Home Assistant garde une trace technique des appels de service `notify`.

## [0.1.1] — 2026-12-08

Les piles des télécommandes et des claviers sont suivies comme celles des capteurs, et les niveaux s'affichent dans le panneau.

### Ajouté

- **Suivi de la pile des télécommandes et des claviers** : alerte de pile faible, entrée au journal de maintenance et événement `alarm_management_battery_low`.
- **Clé `appareil`** dans l'événement `alarm_management_battery_low`, pour identifier l'appareil concerné.
- **Champ Pile** des sous-entrées Télécommande et Clavier, proposé automatiquement depuis le même appareil à la création, et **reconfiguration** de ces deux sous-entrées (code maître du clavier laissé vide = inchangé).
- **Niveaux de pile dans le panneau**, et nouvelle carte **Télécommandes et claviers**.

### Modifié

- La marque « Pile faible » du panneau est remplacée par le niveau de pile, en orange et suivi de « faible » sous le seuil (« — » sans pile).

## [0.1.0] — 2026-12-08

Première version : **lot 1, la centrale**. Home Assistant devient la centrale d'alarme de la maison. Cette version ne prévient personne à distance : les alertes (SMS, appels, cascade) arrivent au lot 2.

### Ajouté — la centrale

- **Machine d'états** pure, sans dépendance à Home Assistant : arrêtée, mise en marche, Absent, Nuit, Vacances, délai d'entrée, déclenchée. Délais de sortie et d'entrée et durée de sirène par mode ; retour au mode armé après la sirène, capteurs encore ouverts exclus jusqu'à l'arrêt.
- **Capteurs typés** (porte, fenêtre, mouvement, sabotage, environnement) avec réglages par défaut selon le type : délai de sortie et d'entrée, délai d'entrée propre, « ouvert permis », mise en marche à la fermeture (anti-rebond de 5 s), exclusion automatique, groupes anti-fausse alerte, « déclencher si injoignable », suivi de la pile.
- **Refus ou exclusion** des capteurs ouverts à la mise en marche, mise en marche forcée, exclusion manuelle d'un capteur dans tout état. Sans délai de sortie (Nuit par défaut, ou `skip_delay`), une porte « marche à la fermeture » ou un capteur à délai de sortie ouvert bloque la marche ; la fin du délai demandée est refusée tant qu'il est ouvert.
- **Capteurs toujours actifs** : incendie (fumée, CO, gaz, chaleur) avec sirène, fuite d'eau sans sirène, sans changer l'état de la centrale.
- **Supervision** des capteurs injoignables (15 min par défaut) et des piles faibles (20 % par défaut).
- **Panique** depuis le clavier, une télécommande ou `alarm_control_panel.alarm_trigger`, avec retour à l'état d'avant.
- **Persistance et redémarrage** : état restauré, stabilisation des capteurs après le démarrage de Home Assistant, réévaluation de tous les capteurs ensuite ; un état enregistré illisible remet la centrale à l'arrêt et ouvre une notification persistante (un fichier JSON corrompu est signalé par la réparation de Home Assistant).

### Ajouté — codes, clavier, télécommandes

- **Personnes** avec code de 4 à 12 chiffres haché (`scrypt`), droit de marche seule ou de marche et d'arrêt, personne `person.*` liée, service de notification, numéro de téléphone ; un contact sans code n'a aucun droit de commande.
- **Code sous contrainte** : se comporte comme un arrêt normal, entrée masquée au journal, invisible partout (alerte à distance au lot 2).
- **Blocage par source** : 5 codes faux en 10 minutes bloquent une source 10 minutes ; le clavier n'est jamais bloqué (30 s d'attente au-delà de 5 erreurs).
- **Clavier Zigbee** via ZHA (frient KEPZB-110 visé) : mise en marche par mode, arrêt avec code, panique, renvoi de l'état au clavier (borné à 10 s, sans l'état déclenché en rodage) ; le nom du clavier est l'auteur affiché de ses commandes.
- **Télécommandes** (entité `event` ou commande ZHA) : marche Absent, marche Nuit, arrêt (option par télécommande), panique.
- **Mise en marche automatique** : proposition ou marche au départ de tous, proposition ou marche Nuit à heure fixe ; une marche refusée est notifiée, jamais forcée ; jamais d'arrêt automatique.

### Ajouté — sirène, rodage, interface

- **Sirènes** `siren.*` ou `switch.*`, essai de sirène de 2 s ; chaque arrêt recoupe les sirènes ; un appel en échec ou sans réponse est journalisé.
- **Mode rodage** (actif par défaut) : sirène inhibée, suivi des télécommandes de l'ancienne centrale (arrêt sans code, refusé dès que le rodage est coupé).
- **Journal** de 90 jours (5 000 entrées au plus), entrées masquées comprises.
- **Panneau latéral « Alarme »** : état, pavé de code, capteurs, exclusions et essai de sirène (administrateurs), journal filtrable.
- **Entités** : `alarm_control_panel`, capteurs « Prête » par mode actif, « Dernier événement », bouton « Essai de sirène ».
- **Actions** `arm`, `disarm`, `skip_delay`, `test_siren` ; **événements** `alarm_management_*` pour les changements d'état, les capteurs, les piles et les codes faux.
- Configuration par l'interface : entrée unique, options en sections, sous-entrées personne, capteur, télécommande et clavier. Traductions françaises et anglaises.

### Corrections après relecture

- **Droits** : armer et désarmer au panneau, ainsi que les actions `arm`, `disarm`, `skip_delay` et `test_siren` appelées par un utilisateur, demandent le droit de contrôle sur le panneau d'alarme (un administrateur l'a toujours ; une automatisation passe).
- **Sirène** : un essai est coupé au déchargement même pendant un `turn_on` lent ; l'arrêt programmé est une tâche suivie, annulée au déchargement.
- **État illisible** : une lecture en échec ou un contenu qui n'est pas un dictionnaire n'est plus pris pour un premier démarrage (centrale à l'arrêt, notification « Alarme ») ; un fichier JSON corrompu reste signalé par la réparation de Home Assistant seule ; une ligne de pile malformée est ignorée.
- **Renvoi au clavier** : un renvoi en échec n'est plus tenu pour reçu et le même état est renvoyé ensuite.
- **Durée des codes** : code normal, code sous contrainte et code faux font le même nombre de calculs.
- **Textes** : aides du rodage et du code sous contrainte sans promesse d'alerte en 0.1.0 ; refus de `skip_delay` avec son propre message ; échec de publication tracé avec sa pile (jamais pour la contrainte).
- **CI** : `pytest` lancé directement trouve l'intégration.
