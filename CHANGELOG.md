# Changelog

Toutes les évolutions notables de cette intégration sont consignées dans ce fichier.

Le format suit [Keep a Changelog](https://keepachangelog.com/fr/1.1.0/) et le projet adhère au [Semantic Versioning](https://semver.org/lang/fr/).

## [Non publié]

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
