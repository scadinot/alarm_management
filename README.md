# Alarm Management

[![Tests](https://github.com/scadinot/alarm_management/actions/workflows/tests.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/tests.yaml)
[![HACS](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20HACS.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20HACS.yaml)
[![Hassfest](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20Hassfest.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20Hassfest.yaml)

Intégration personnalisée Home Assistant (HACS) qui fait de Home Assistant la **centrale d'alarme** de la maison : modes **Absent**, **Nuit** et **Vacances**, délais de sortie et d'entrée, capteurs typés (ouvertures, mouvement, sabotage, fumée, fuite), codes par personne avec code sous contrainte, clavier et télécommandes Zigbee, sirène, journal et panneau latéral. L'état de l'alarme survit aux redémarrages.

> **Version 0.2.10 : lot 2, les alertes, avec les réglages en menu et l'éditeur du message d'informations.** L'alarme **prévient les personnes** (notification iPhone critique, appel vocal, cascade de contacts), **sait qu'elles ont bien reçu l'alerte** (acquittement par la touche 1 ou le bouton de la notification, jamais par un simple décroché) et **surveille sa propre chaîne d'alerte** (app ha-sip-ng, ligne SIP). Elle reprend aussi le webhook de ha-sip-ng et le menu vocal sur appel entrant, en lecture seule. **Les SMS OVH arrivent en 0.2.11**, la marche et l'arrêt par téléphone au lot 3, les compléments (caméras, éclairage, volets, annonces, carillon) au lot 4 : voir la [feuille de route](ROADMAP.md). **La mise en service demande un ordre précis** : lisez [Mise en service de la 0.2.0](#mise-en-service-de-la-020) avant de mettre à jour. N'abandonnez pas une centrale existante avant d'avoir fini le [rodage](#mode-rodage).

## Table des matières

- [Fonctionnalités](#fonctionnalités)
- [Prérequis](#prérequis)
- [Installation](#installation)
- [Configuration](#configuration)
  - [Entrée principale et options](#entrée-principale-et-options)
  - [Sous-entrée Personne](#sous-entrée-personne)
  - [Sous-entrée Capteur](#sous-entrée-capteur)
  - [Sous-entrée Télécommande](#sous-entrée-télécommande)
  - [Sous-entrée Clavier](#sous-entrée-clavier)
- [Alertes](#alertes)
  - [Catégories](#catégories)
  - [Cascade](#cascade)
  - [Acquittement](#acquittement)
  - [Contrainte et invisibilité](#contrainte-et-invisibilité)
  - [Service de secours](#service-de-secours)
  - [Surveillance de la chaîne](#surveillance-de-la-chaîne)
  - [Alertes en rodage](#alertes-en-rodage)
  - [Notifications critiques sur iPhone](#notifications-critiques-sur-iphone)
- [Téléphone](#téléphone)
  - [Réglages de ha-sip-ng](#réglages-de-ha-sip-ng)
  - [Appels d'alerte](#appels-dalerte)
  - [Appel entrant et menu vocal](#appel-entrant-et-menu-vocal)
- [Mise en service de la 0.2.0](#mise-en-service-de-la-020)
- [Comportement](#comportement)
  - [États et modes](#états-et-modes)
  - [Délais et sirène](#délais-et-sirène)
  - [Capteurs](#capteurs)
  - [Codes](#codes)
  - [Code sous contrainte](#code-sous-contrainte)
  - [Clavier et télécommandes](#clavier-et-télécommandes)
  - [Mise en marche automatique](#mise-en-marche-automatique)
  - [Panique](#panique)
  - [Redémarrage](#redémarrage)
  - [Mode rodage](#mode-rodage)
- [Entités exposées](#entités-exposées)
- [Actions](#actions)
- [Événements](#événements)
- [Panneau latéral](#panneau-latéral)
- [Confidentialité des codes](#confidentialité-des-codes)
- [Limites connues](#limites-connues)
- [Dépannage](#dépannage)
- [Feuille de route](#feuille-de-route)
- [Changelog](#changelog)
- [Licence](#licence)

## Fonctionnalités

- **Trois modes** de marche (Absent, Nuit, Vacances), chacun avec son activation, son délai de sortie, son délai d'entrée et sa durée de sirène.
- **Capteurs typés** (porte, fenêtre, mouvement, sabotage, environnement) dont les réglages par défaut se déduisent du type et se modifient capteur par capteur : délais, modes surveillés, « ouvert permis », marche à la fermeture, exclusion automatique, groupes anti-fausse alerte, surveillance de l'injoignabilité, suivi de la pile.
- **Capteurs toujours actifs** : fumée, CO, gaz, chaleur (sirène) et fuite d'eau (sans sirène), dans tous les états.
- **Refus ou exclusion** des capteurs ouverts à la mise en marche, mise en marche forcée.
- **Personnes** avec code haché (scrypt), droit de marche seule ou de marche et d'arrêt, **code sous contrainte** invisible, blocage des sources qui multiplient les codes faux.
- **Clavier Zigbee** (frient KEPZB-110 visé) via ZHA, avec renvoi de l'état, et **télécommandes** (entités `event` ou commandes ZHA).
- **Sirènes** `siren.*` ou `switch.*`, essai de sirène de 2 secondes.
- **Mise en marche automatique** : proposition (ou marche) au départ de tous, proposition (ou marche) Nuit à heure fixe. **Jamais d'arrêt automatique.**
- **Panique** depuis le clavier, une télécommande ou `alarm_control_panel.alarm_trigger`.
- **Journal** de 90 jours (5 000 entrées au plus), **panneau latéral** « Alarme », état restauré au redémarrage.
- **Mode rodage** : sirène inhibée, l'ancienne centrale reste en service et ses télécommandes sont suivies.
- **Alertes** (0.2.0) : une alerte par catégorie (intrusion, incendie, fuite d'eau, panique, contrainte, défaut, maintenance, chaîne, mise en marche impossible), **cascade** de personnes par rang (notification critique, puis appel vocal), **acquittement** par la touche 1, le bouton de la notification, l'arrêt de l'alarme ou une action avec code.
- **Appels vocaux** par l'app ha-sip-ng, un seul à la fois, avec raccrochage de sécurité ; **menu vocal sur appel entrant** en lecture seule.
- **Surveillance de la chaîne d'alerte** (app ha-sip-ng démarrée, ligne SIP enregistrée) et **service de secours** (`notify` au choix) pour les alertes graves.

## Prérequis

- Home Assistant **2026.3.0** ou plus récent.
- Pour le clavier et les télécommandes Zigbee : l'intégration **ZHA**. Les capteurs sont de simples entités `binary_sensor` (ou `event`) : ils peuvent venir de n'importe quelle intégration.
- Pour les propositions de mise en marche et les alertes par notification : l'application mobile Home Assistant, avec un service `notify.mobile_app_*`. Sur iPhone, les notifications critiques demandent une autorisation : voir [Notifications critiques sur iPhone](#notifications-critiques-sur-iphone).
- Pour les appels vocaux et le menu entrant : l'app (ex-add-on) **ha-sip-ng**, installée et configurée avec votre compte SIP, et l'intégration Home Assistant **Supervisor** (`hassio`, présente avec Home Assistant OS).
- Facultatif, pour le service de secours : un service `notify.*` de votre choix.

## Installation

### Via HACS (recommandé)

1. HACS, menu **⋮**, **Dépôts personnalisés** : ajouter `https://github.com/scadinot/alarm_management`, catégorie **Intégration**.
2. Installer **Alarm Management**, puis redémarrer Home Assistant.
3. **Paramètres, Appareils et services, Ajouter une intégration**, chercher **Alarm Management**. L'entrée se crée sans aucun champ, avec les réglages par défaut. Une seule instance est possible.

### Installation manuelle

Copier `custom_components/alarm_management` dans le dossier `custom_components` de votre configuration, redémarrer, puis ajouter l'intégration comme ci-dessus.

## Configuration

Tout se fait par l'interface. Les options se règlent par **Configurer** sur l'entrée ; les personnes, capteurs, télécommandes et claviers sont des **sous-entrées** (bouton d'ajout sur l'entrée). Toute modification recharge l'entrée ; l'état de l'alarme est conservé, avec des réserves (voir [Redémarrage](#redémarrage)) : **évitez de modifier la configuration pendant que l'alarme est en marche**.

### Entrée principale et options

**Configurer** sur l'entrée ouvre le menu **Réglages de l'alarme** : six pages (Modes, Sirène, Surveillance, Automatismes, Alertes et téléphone, Rodage) et **Valider et enregistrer**. Chaque page s'ouvre pré-remplie et revient au menu une fois validée ; ses changements restent **en attente** jusqu'à « Valider et enregistrer », qui écrit tout d'un coup et ne recharge l'entrée qu'une fois. Fermer la fenêtre sans valider abandonne les changements.

Valeurs par défaut :

| Page | Réglage | Défaut |
|---|---|---|
| Modes | Absent : actif, délai de sortie, délai d'entrée | oui, 60 s, 30 s |
| Modes | Nuit : actif, délai de sortie, délai d'entrée | oui, 0 s, 30 s |
| Modes | Vacances : actif, délai de sortie, délai d'entrée | oui, 60 s, 30 s |
| Sirène | Sirènes (`siren.*` ou `switch.*`, plusieurs possibles) | aucune |
| Sirène | Durée de sirène par mode | 180 s |
| Sirène | Durée de sirène de panique (et d'incendie) | 180 s |
| Surveillance | Défaut d'un capteur injoignable après | 15 min |
| Surveillance | Seuil de pile faible | 20 % |
| Surveillance | Fenêtre des groupes | 60 s |
| Automatismes | Proposer la marche au départ de tous | oui |
| Automatismes | Marche Absent automatique après (0 = jamais) | 0 min |
| Automatismes | Heure de mise en marche Nuit (vide = aucune) | vide |
| Automatismes | À l'heure de nuit | Proposer la marche |
| Alertes et téléphone | App ha-sip-ng (identifiant), domaine SIP, numéro de compte SIP, identifiant du webhook global, capteur d'enregistrement SIP | vides, compte 1 |
| Alertes et téléphone | Service de notification de secours (`notify.*`) | aucun |
| Alertes et téléphone | Délai avant le premier appel, délai avant la personne suivante | 120 s, 180 s |
| Alertes et téléphone | Durée de sonnerie, durée maximale d'un appel d'alerte | 30 s, 60 s |
| Alertes et téléphone | Durée maximale d'un appel entrant | 300 s |
| Alertes et téléphone | Message d'informations du menu entrant, **mode expert** (modèle Jinja) | vide |
| Rodage | Mode rodage | **oui** |

Les délais et durées vont de 0 à 3 600 s. Un mode désactivé n'accepte aucune mise en marche et n'a pas de capteur « Prête ».

Page **Alertes et téléphone** : le délai avant le premier appel va de 0 à 3 600 s, la sonnerie de 10 à 120 s, la durée maximale d'un appel d'alerte de 20 à 300 s, celle d'un appel entrant de 60 à 1 800 s. Tant que l'app, le domaine SIP ou le webhook ne sont pas renseignés, les appels et le menu entrant sont désactivés et la chaîne d'alerte est indisponible ; **les notifications marchent quand même**. Le message d'informations en modèle Jinja n'est lu qu'en **mode expert** ; un modèle invalide est refusé dès la validation de la page. Le mode et le message par lignes se règlent dans le panneau (voir [Message d'informations](#message-dinformations-touche-5)). L'identifiant du webhook ne contient que des lettres, des chiffres, `-` et `_`.

### Sous-entrée Personne

| Champ | Rôle |
|---|---|
| Nom | Titre de la sous-entrée, auteur affiché des commandes. |
| Code | 4 à 12 chiffres. **Vide : contact à prévenir, sans droit de commande** (il peut entrer dans la cascade d'alertes). Jamais ré-affiché ; à la modification, la fiche dit seulement si un code est enregistré, et un champ vide le garde. |
| Code sous contrainte | Facultatif, doit différer du code. Voir [Code sous contrainte](#code-sous-contrainte). Case « Supprimer le code sous contrainte » à la modification : elle n'apparaît que si un tel code est enregistré. La fiche dit s'il y en a un, sans jamais le montrer. |
| Peut arrêter l'alarme | Sinon la personne peut seulement mettre en marche. Demande un code : sans lui, la case est ignorée à l'ajout et refusée à la modification. |
| Personne liée | Entité `person.*` : sert à la mise en marche automatique (départ de tous, heure de nuit). |
| Service de notification | Par exemple `notify.mobile_app_telephone` : reçoit les propositions de mise en marche et les alertes. |
| Numéro de téléphone | Enregistré au format `0033…` : numéro appelé par les alertes vocales, et numéro reconnu à l'appel entrant. |
| Rang dans la cascade d'appels | **0 = hors cascade** (défaut : une personne n'entre dans la cascade que si on l'y met) ; 1 est prévenu en premier. Plusieurs personnes au même rang sont prévenues ensemble. |
| Canaux d'alerte | **Notification** et/ou **Appel** (les deux par défaut). Le canal SMS viendra en 0.2.11. |

Deux personnes ne peuvent pas avoir le même code, ni un code égal au code maître d'un clavier.

### Sous-entrée Capteur

On choisit une entité `binary_sensor` ou `event` et un **type** ; les options sont pré-remplies selon le type. L'entité et le type ne changent plus ensuite (supprimer et recréer pour en changer). Le nom affiché est celui de l'entité.

| Type | Modes surveillés | Délai de sortie | Délai d'entrée | Toujours actif | Marche à la fermeture |
|---|---|---|---|---|---|
| Porte | tous | non | oui | non | oui |
| Fenêtre | tous | non | non | non | non |
| Mouvement | Absent, Vacances | oui | oui | non | non |
| Sabotage | tous | non | non | non | non |
| Environnement | aucun | non | non | oui | non |

Options communes :

- **Surveillé dans les modes**, **Utiliser le délai de sortie** (le capteur est ignoré pendant le délai de sortie ; ouvert alors qu'il n'y a pas de délai de sortie, il bloque la marche), **Utiliser le délai d'entrée**, **Délai d'entrée propre au capteur** (en secondes ; vide = délai du mode).
- **Toujours actif** : alerte technique dans tous les états.
- **Ouvert permis après la mise en marche** : la première activation après la mise en marche est ignorée (fenêtre laissée entrouverte).
- **Mise en marche terminée à la fermeture** : le délai de sortie s'achève quand ce capteur se ferme et reste fermé 5 s (anti-rebond) ; sinon à l'expiration du délai. Sans délai de sortie (mode Nuit par défaut, ou `skip_delay`), il n'y a pas de fermeture à attendre : ce capteur ouvert **bloque la marche** comme un capteur ordinaire.
- **Exclusion automatique si ouvert, dans les modes** : si le capteur est ouvert à la mise en marche, il est exclu au lieu de bloquer.
- **Déclencher si injoignable** : un capteur muet plus longtemps que le délai de surveillance compte comme activé.
- **Groupe** : un nom libre ; il faut **deux capteurs différents du même groupe** dans la fenêtre des groupes pour déclencher. Le premier est seulement journalisé.
- **Entité de pile** : proposée depuis le même appareil si elle existe ; seule une entité `sensor` de classe batterie (en %) est acceptée.

Un capteur d'environnement dont l'entité a la classe `smoke`, `gas`, `carbon_monoxide` ou `heat` (lue à la création) est un **détecteur d'incendie** ; les autres, par exemple une fuite d'eau, sont des alertes **fuite**.

Une entité `event` (télécommande de l'ancienne centrale, par exemple) compte comme une ouverture suivie aussitôt d'une fermeture à chaque nouvel horodatage ; elle n'est jamais « ouverte » durablement.

### Sous-entrée Télécommande

| Champ | Rôle |
|---|---|
| Source | **Entité event** (le bouton est l'attribut `event_type`) ou **Commande ZHA** (le bouton est la commande reçue dans `zha_event`, avec l'adresse IEEE de l'appareil). |
| Boutons | Pour chaque action (Marche Absent, Marche Nuit, Arrêt, Panique), le type d'événement ou la commande ZHA ; vide = aucune. Pour une **télécommande d'alarme Zigbee**, laissez les quatre champs vides : voir ci-dessous. |
| Arrêt autorisé | Posséder la télécommande suffit pour arrêter, **sans code**. Désactivé par défaut. |
| Pile | Facultatif : entité `sensor` de classe batterie (en %) de la télécommande. Si le champ est laissé vide à la création, la pile est **proposée automatiquement** depuis le même appareil. Modifiable par la reconfiguration. |
| Ancienne centrale | Proposé **seulement en rodage** : voir [Mode rodage](#mode-rodage). |

Une télécommande se **reconfigure** (source, boutons, arrêt autorisé, pile) depuis sa sous-entrée.

**Télécommande d'alarme Zigbee** (ADEO ZB-Keyfob-D0000 de Leroy Merlin, par exemple) : choisissez **Commande ZHA**, saisissez l'adresse IEEE de l'appareil et laissez les quatre boutons **vides** ; ils sont reconnus d'office. Pour changer une association, remplissez les champs ; seuls les champs remplis comptent alors.

| Bouton | Valeur à saisir | Reconnu d'office comme |
|---|---|---|
| Tout armer | `arm:Arm_All_Zones` | Marche Absent |
| Armer jour / maison | `arm:Arm_Day_Home_Only` | Marche Nuit |
| Armer nuit | `arm:Arm_Night_Sleep_Only` | Marche Nuit |
| Désarmer | `arm:Disarm` | Arrêt, si « Arrêt autorisé » est coché |
| SOS | `panic` | Panique |

Le **SOS** ne demande aucun réglage. ZHA ne publie pas d'événement pour ce bouton : il met en « déclenchée » le panneau d'alarme qu'il a créé pour l'appareil, et la centrale suit ce panneau. Elle le remet ensuite à « désarmée », sinon il resterait déclenché et cacherait les SOS suivants. Il lui faut pour cela le **code maître de ZHA** (celui de ses options d'alarme, pas celui d'une personne), qu'elle **lit elle-même dans les réglages de ZHA**. Laissez donc le champ **Code maître ZHA** vide ; il ne sert que de secours, si une mise à jour de ZHA rendait ce réglage illisible : le journal demande alors de le saisir. Un code enregistré dans ZHA prime toujours sur le code saisi. ZHA republie cette commande, code maître compris, dans `zha_event` : excluez cet événement de l'historique (voir [Confidentialité des codes](#confidentialité-des-codes)). Ce panneau ZHA reste donc « désarmée » même quand la maison est en marche ; vous pouvez le masquer, mais **ne le désactivez pas**. Les commandes données à ce panneau depuis Home Assistant n'arrêtent pas la centrale. Après l'appairage d'une nouvelle télécommande, ajoutez-la ici (ou rechargez l'intégration) pour que son panneau soit suivi.

### Sous-entrée Clavier

| Champ | Rôle |
|---|---|
| Nom | Auteur affiché des commandes du clavier. |
| Adresse IEEE Zigbee | 16 chiffres hexadécimaux (séparateurs `:` ou `-` acceptés). |
| Panneau d'alarme ZHA du clavier | Entité `alarm_control_panel` créée par ZHA, pour renvoyer l'état au clavier. |
| Code maître de ZHA | Le code réglé dans les options d'alarme de ZHA, **pas celui d'une personne**. Stocké dans l'entrée. |
| Pile | Facultatif : entité `sensor` de classe batterie (en %) du clavier. Laissée vide à la création, elle est **proposée automatiquement** depuis le même appareil. Modifiable par la reconfiguration. |

Sans panneau ZHA ou sans code maître, le clavier commande l'alarme mais ne reçoit aucun retour d'état. Un clavier se **reconfigure** depuis sa sous-entrée ; à la reconfiguration, le code maître laissé vide reste **inchangé** (il n'est jamais réaffiché).

## Alertes

Jusqu'à la 0.1.1, un déclenchement, une panique, une contrainte ou un défaut ne laissaient qu'une ligne au journal et un événement. Depuis la 0.2.0, ils ouvrent une **alerte** qui prévient les personnes. **Les SMS OVH (envoi, acquittement par réponse, crédit restant) arrivent en 0.2.11** : en attendant, le [service de secours](#service-de-secours) envoie une copie texte des alertes graves.

### Catégories

| Catégorie | Source | Traitement |
|---|---|---|
| Intrusion | déclenchement par un capteur | cascade |
| Incendie | capteur toujours actif (fumée, CO, gaz, chaleur) | cascade |
| Fuite d'eau | capteur toujours actif | cascade |
| Panique | clavier, télécommande ou `alarm_trigger` | cascade |
| Contrainte | code sous contrainte | cascade **silencieuse** |
| Défaut | capteur injoignable, source de codes bloquée | notification + secours |
| Maintenance | pile faible | notification |
| Chaîne d'alerte | app ou ligne SIP en défaut, envoi en échec | notification + secours |
| Mise en marche impossible | refus d'une marche demandée par une **télécommande** ou par l'**ancienne centrale** (rodage) | notification |

Une alerte **« mise en marche impossible »** n'est envoyée que lorsque la personne ne voit pas le refus : un refus au panneau, au clavier ou par une action se voit déjà sur place. La mise en marche automatique garde sa propre notification. Le délai d'entrée (`pending`) n'ouvre pas d'alerte : il est fait pour qu'un occupant arrête.

Une alerte « notification seule » (défaut, maintenance, mise en marche impossible, chaîne) est envoyée **aux personnes du premier rang** qui ont un service de notification, puis close aussitôt ; elle n'attend aucun acquittement. Les alertes d'un même capteur et d'une même catégorie ne se répètent pas plus d'une fois par heure.

Une alerte de cascade reste **ouverte jusqu'à son acquittement**, même une fois la cascade terminée. Il n'y a **qu'une alerte de cascade ouverte par catégorie** : un nouveau déclenchement d'intrusion pendant que la cascade tourne s'ajoute à l'alerte (journal et détail) sans la relancer ; s'il arrive après la fin de la cascade, il la **relance complètement**.

### Cascade

Chaque personne a un **rang** et des **canaux** (voir [Sous-entrée Personne](#sous-entrée-personne)). Pour chaque rang, dans l'ordre :

1. **notification** iPhone critique, avec le bouton « Acquitter », à chaque personne du rang ;
2. **appel vocal** après le *délai avant le premier appel* (2 min par défaut) ;
3. rang suivant après le *délai avant la personne suivante* (3 min par défaut, compté depuis la notification).

Une personne sans service de notification passe directement à l'appel ; une personne sans téléphone n'a que la notification. La cascade fait le tour une fois ; sans acquittement, elle **recommence une fois**, puis s'arrête et l'inscrit au journal (« Cascade terminée sans acquittement »). L'alerte reste ouverte.

**Personne dans la cascade** : si aucune personne de rang 1 ou plus n'a de notification ni d'appel, l'alerte n'est envoyée à personne. Elle est inscrite au journal (« Aucune personne dans la cascade ») et une **notification persistante** de Home Assistant le signale (pour une contrainte, seulement une entrée masquée du journal).

Une alerte de cascade ouverte **survit à un redémarrage** de Home Assistant : elle reprend où elle en était, et une échéance passée pendant l'arrêt est exécutée aussitôt. Le minuteur et le rattrapage des échéances attendent la fin du démarrage de Home Assistant. Un appel en cours reçoit un `hangup` au déchargement de l'intégration, ou au redémarrage s'il n'a pas pu être raccroché ; les appels du rang en cours qui n'avaient pas abouti (en file, ou celui qui vient d'être raccroché) sont **redemandés**.

### Acquittement

L'acquittement arrête la cascade (notifications et appels à venir, appel en file), **pas** la sirène ni l'alarme.

| Moyen | Condition |
|---|---|
| Touche **1** pendant un appel d'alerte | reçue sur le webhook de **cet** appel |
| Bouton « Acquitter » de la notification | propre à **cette** alerte et à **cette** personne ; un bouton d'une alerte déjà close est ignoré |
| Arrêt de l'alarme avec un code valide | toute alerte ouverte **sauf contrainte** |
| Arrêt **sans code** par une télécommande autorisée à arrêter, ou par l'ancienne centrale en rodage | toute alerte ouverte **sauf contrainte** (« arrêtée par Télécommande SC ») |
| Action `alarm_management.acknowledge` avec un code | code valide ; ferme aussi la contrainte ouverte par une **autre** personne |
| Bouton « Acquitter » du panneau, avec un code | code valide ; **alertes visibles seulement** : le panneau ne ferme jamais une contrainte |

**Un décroché n'acquitte jamais** : la messagerie d'un téléphone décroche d'elle-même. Seule la touche 1 compte. Après l'acquittement, une notification « Alerte … acquittée par X » part aux personnes déjà prévenues (et au secours si l'alerte y était allée), et les notifications en attente sont remplacées.

Le panneau est à la vue de tous : son bouton « Acquitter » n'acquitte que les alertes visibles, et un code sous contrainte y répond exactement comme le code normal. Avec l'action `acknowledge`, il rend aussi la même réponse que le code normal de la même personne, y compris quand seule la contrainte d'une autre personne est ouverte (le code normal l'acquitterait) ; il ne l'acquitte pas, elle reste ouverte en silence. Une contrainte ne se ferme que par un geste délibéré d'une autre personne : touche 1, bouton de sa notification, ou action `acknowledge` avec son code.

### Contrainte et invisibilité

Un code sous contrainte ouvre une alerte **silencieuse** : la personne qui l'a saisi est retirée de la cascade, aucune sirène, aucun envoi au service de secours (il pourrait aboutir sur son téléphone), aucun événement `alarm_management_*`. Elle ne s'acquitte que par une **autre** personne (touche 1, bouton, action avec son propre code) ; l'arrêt de l'alarme ne la ferme pas. Une fois close, ses entrées du journal sont démasquées.

Si le code sous contrainte est saisi alors qu'une alerte est déjà ouverte (un intrus déclenche, puis force un occupant à arrêter), tout se passe sur place comme un arrêt normal : l'alerte apparaît acquittée par cette personne, ses notifications cessent et **elle reçoit la notification « Alerte … acquittée par X »** qui remplace la notification critique, comme après un arrêt normal. Cette fin d'alerte ne part **qu'à elle** (et aux autres auteurs d'une contrainte en cours) : ni aux autres personnes, ni au secours. L'alerte est en effet fondue dans l'alerte de contrainte, dont la cascade part **en silence** vers les autres personnes, du premier rang hors l'auteur.

**Limite à connaître.** L'intégration ne montre jamais une contrainte dans ses événements, ses entités, son panneau ni le journal d'activité de Home Assistant. Mais le **cœur de Home Assistant garde une trace technique des appels de service `notify`** (événement `call_service`, enregistreur) que les alertes utilisent pour prévenir les autres personnes : un administrateur qui irait la chercher pourrait la trouver. Voir aussi [Confidentialité des codes](#confidentialité-des-codes).

### Service de secours

Un service `notify.*` au choix (facultatif, de préférence un canal indépendant des notifications iPhone). À l'ouverture d'une alerte de cascade (sauf contrainte), et pour les défauts et les alertes de chaîne, une **copie texte** y part aussitôt. Il tient la place des SMS en attendant la 0.2.11.

### Surveillance de la chaîne

- **App ha-sip-ng démarrée** : demandée au Supervisor toutes les minutes (son état réel, pas une copie en cache) ; un Supervisor qui ne répond pas en 10 s rend l'état illisible.
- **Ligne enregistrée** : le capteur d'enregistrement choisi dans les options doit valoir `registered` ; `unregistered` ou `failed` sont des défauts ; absent, `unknown` ou `unavailable` est **illisible**, de même qu'**aucun capteur choisi** (rien ne prouve alors que la ligne est enregistrée). Après un redémarrage de Home Assistant, ce capteur n'existe plus jusqu'au réenregistrement suivant de l'app (jusqu'à 10 min).
- L'entité **Chaîne d'alerte opérationnelle** vaut `on` si l'app est démarrée et la ligne enregistrée, `off` si l'une est en défaut, et **indisponible** si l'enregistrement est illisible : jamais « opérationnelle » sans preuve.
- Une **alerte de chaîne** part après 5 min de défaut, ou après **15 min** d'enregistrement illisible, puis « Chaîne d'alerte rétablie » au retour. Le compte court depuis le début du défaut, même si son genre change (ligne non enregistrée, puis capteur illisible…) : 5 min si un vrai défaut (app arrêtée, ligne non enregistrée) a été lu, 15 min sinon ; **une seule alerte** par période de défaut, puis une seule « rétablie ».
- Un envoi en échec (service `notify` en erreur, commande ha-sip-ng refusée) est inscrit au journal et ouvre une alerte de chaîne ; il **ne change pas** l'entité, qui ne reflète que l'app et la ligne. Pendant un défaut de chaîne, les appels sont tentés quand même.
- **Téléphone non configuré** (app, domaine SIP ou webhook vide) : les appels sont **désactivés**, et la chaîne n'est pas surveillée (entité indisponible). Un appel dû est seulement inscrit au journal (« Appel vers X non passé : téléphone non configuré »), **sans alerte de chaîne** ; les notifications partent normalement.

### Alertes en rodage

Pendant le [rodage](#mode-rodage), la cascade ne va **qu'au premier rang** et chaque message commence par « [Rodage] ». **Les appels ont lieu** : c'est ce qu'il faut éprouver. La sirène reste inhibée.

### Notifications critiques sur iPhone

Les notifications d'alerte sont envoyées en niveau d'interruption `critical`. Pour qu'elles **sonnent même en mode silencieux ou Ne pas déranger**, l'iPhone doit **autoriser les alertes critiques pour l'application Home Assistant Companion** (Réglages, Notifications, Home Assistant, Alertes critiques). Sans cette autorisation, elles arrivent comme des notifications ordinaires.

## Téléphone

### Réglages de ha-sip-ng

L'intégration pilote ha-sip-ng par `hassio.addon_stdin` (`dial`, `answer`, `hangup`). **Les réglages de l'app ne sont pas modifiés** : ils contiennent le mot de passe SIP, que vous seul saisissez.

- Dans les réglages de l'intégration, page **Alertes et téléphone** : identifiant de l'app, domaine SIP, numéro de compte, capteur d'enregistrement, et **webhook global**. Pour ce dernier, **reprenez l'identifiant du webhook global déjà configuré dans ha-sip-ng** : l'intégration l'enregistre à la place de l'automatisation qui le portait. Home Assistant refuse deux destinataires pour un même webhook : voir l'[ordre de la mise en service](#mise-en-service-de-la-020).
- La ligne OVH Découverte n'accepte **qu'un appel à la fois** : un appel entrant pendant un appel d'alerte trouve la ligne occupée.

### Appels d'alerte

- Numéro : celui de la personne, composé en `sip:<numéro>@<domaine SIP>`.
- **File d'appels** : un seul appel à la fois ; les appels d'alertes plus graves (contrainte, panique, intrusion, incendie, fuite) passent devant. Un appel en file dont l'alerte est acquittée entre-temps est retiré.
- Chaque appel reçoit son **webhook propre**, valable pour sa durée. Le webhook global ne sert qu'en complément : un événement d'appel sortant n'y est rattaché à l'appel en cours que si son numéro distant est celui qui a été composé.
- **Menu** de l'appel : le message de l'alerte, puis « Appuyez sur 1 pour acquitter » ; la touche 1 répond « Alerte acquittée. Au revoir. » et raccroche.
- **Raccrochage de sécurité** après *sonnerie* + *durée maximale* (30 s + 60 s par défaut), même si aucun événement n'arrive : aucun appel ne reste ouvert indéfiniment. Un raccrochage (sécurité ou annulation) ne libère la ligne qu'une fois accepté par l'app ou la fin de l'appel reçue ; refusé, il est retenté (3 essais à 15 s d'intervalle). Après le dernier refus, la ligne est libérée pour la suite de la cascade, le journal dit « raccrochage impossible », et l'appel est raccroché au démarrage suivant.
- Deux appels vers la même personne peuvent se chevaucher (tour suivant demandé avant la fin du précédent) : chaque issue revient sur son propre appel.
- Issue inscrite au journal : acquitté (touche 1), terminé sans touche 1, pas de réponse, échec. Un échec d'appel d'un téléphone configuré n'arrête pas la cascade et ouvre une alerte de chaîne. Le journal ne cite jamais un numéro en clair.
- Sans téléphone configuré (app, domaine SIP ou webhook vide), **aucun appel n'est passé** : voir [Surveillance de la chaîne](#surveillance-de-la-chaîne).
- Au déchargement de l'intégration (rechargement, désactivation, suppression), l'appel en cours (d'alerte ou entrant) reçoit un `hangup`, et un appel pas encore composé ou décroché ne part plus. Si ce raccrochage échoue, l'appel est noté en cours et reçoit un `hangup` au redémarrage suivant ; le journal dit « raccroché » si la commande est passée, « raccrochage impossible » sinon.
- Les événements de ha-sip-ng sont rattachés à leur appel par leur `call_id`, propre à chaque appel : une touche 1 tardive d'un appel précédent vers le même numéro n'acquitte pas la nouvelle alerte, et un appelant qui rappelle aussitôt est décroché de nouveau.

### Appel entrant et menu vocal

Un appel entrant est traité si son numéro est celui d'une personne (comparé sur les 9 derniers chiffres) ; l'appel est alors décroché sur un menu **en lecture seule**. Un appelant inconnu n'est pas décroché ; le journal note « Appel entrant refusé » avec les 2 derniers chiffres seulement. Rien n'est décroché pendant un appel d'alerte ni pendant un autre appel entrant. Un appel entrant en cours retient la file d'appels d'alerte jusqu'à sa fin, au plus la *durée maximale d'un appel entrant* (5 min par défaut).

Menu (numérotation conservée pour le lot 3) :

| Touche | Lecture |
|---|---|
| **1** | état de l'alarme et dernier événement public (jamais une contrainte) |
| **5** | informations maison : le message d'informations (par lignes, ou modèle Jinja en mode expert), composé au décroché ; sinon « Aucune information configurée. » |
| **0** | raccrocher |

Ce menu change les numéros de l'ancien menu (1 batteries, 2 alarme, 3 température). **Aucune commande n'est possible par téléphone en 0.2.x** (ni marche, ni arrêt, ni acquittement : lot 3).

#### Message d'informations (touche 5)

Depuis la 0.2.2, le message de la touche 5 s'écrit dans la carte **Informations (touche 5)** du panneau **Alarme**, réservée aux administrateurs, sous le journal. Fermée, elle montre le texte tel qu'il serait lu maintenant, avec un bouton **Modifier**. Ouverte, elle propose deux modes (**Lignes** et **Expert**), un aperçu en direct calculé par le même code que le téléphone, et les boutons **Enregistrer** et **Annuler**. L'enregistrement recharge l'intégration, comme les réglages. Fermée, la carte relit le message enregistré à chaque retour sur le panneau et recalcule le texte lu maintenant chaque minute.

Le rechargement couperait la sirène et raccrocherait un appel en cours : **Enregistrer** est donc grisé tant qu'une alerte est ouverte, que l'alarme est déclenchée ou qu'un délai d'entrée court, et la carte affiche « Enregistrement impossible pendant une alerte ou un déclenchement. ».

À l'enregistrement, seul le contenu du mode choisi doit être valide : au moins une ligne valide en mode Lignes, un modèle valide en mode Expert. Le contenu de l'autre mode n'est enregistré que s'il est valide lui aussi ; sinon, celui qui était enregistré reste. Un refus nomme la ligne (et le cas) en cause, par exemple « Ligne 2 : phrase invalide » ou « Ligne 1, cas 3 : contient invalide ».

**Mode lignes.** Chaque ligne donne une phrase à lire :

- une **entité**, et facultativement un **attribut** de cette entité ;
- le nombre de **décimales** (0 à 3, ou **Telles quelles** par défaut) : une valeur numérique est arrondie ; **une valeur texte avec des décimales demandées est traitée comme inconnue**, donc pour une valeur texte, laissez « Telles quelles » ;
- la **phrase**, où `{valeur}` est remplacé par la valeur ;
- **Si inconnu** : la phrase lue quand la valeur n'est pas disponible ;
- des **cas** « si la valeur contient… », avec leurs textes, pour dire autre chose selon la valeur (**Ajouter un cas**, **Supprimer le cas**). Les cas ne se déplacent pas : ajoutez-les dans l'ordre voulu, car le premier cas qui correspond l'emporte.

Les lignes se déplacent, se suppriment, et **Ajouter une ligne** en crée une (12 lignes au plus). Un texte fait 300 caractères au plus, et une phrase ne peut pas être vide ni faite d'espaces ; une ligne a 6 cas au plus, et un cas 6 textes au plus.

Règles du texte lu :

- un nombre est arrondi selon les décimales et écrit avec une virgule (20,5) ;
- « contient » ignore la casse, et le premier cas qui correspond l'emporte ;
- une valeur inconnue (`unknown`, `unavailable`, entité absente, ou non numérique quand des décimales sont demandées) donne la phrase **Si inconnu**, ou **omet la ligne** si cette phrase est vide ;
- les phrases ne passent jamais par le moteur de modèles : seul `{valeur}` est remplacé ;
- les lignes sont lues à la suite, séparées par une espace ;
- sans ligne, le message est « Aucune information configurée. » ; si toutes les lignes sont omises, « Informations indisponibles. ».

Exemple de message de trois lignes (entités génériques, à remplacer par les vôtres) :

| Ligne | Entité (attribut) | Décimales | Phrase | Cas |
|---|---|---|---|---|
| 1 | `sensor.batterie_soc` | 0 | « La batterie est à {valeur} pour cent. » | aucun |
| 2 | `sensor.onduleur_etat` | Telles quelles | « L'onduleur est {valeur}. » | contient « décharg » : « La maison est sur batterie. » ; contient « charg » : « L'onduleur charge la batterie. » ; contient « inject » : « L'onduleur injecte sur le réseau. » |
| 3 | `climate.salon` (`current_temperature`) | 1 | « Il fait {valeur} degrés dans le salon. » | aucun |

Avec 87 % de batterie, l'onduleur en « Charge » et 20,5 degrés au salon, le message lu est : « La batterie est à 87 pour cent. L'onduleur charge la batterie. Il fait 20,5 degrés dans le salon. » Le cas « décharg » est placé **avant** « charg » : « Décharge » contient aussi « charg », et le premier cas qui correspond l'emporte.

**Mode expert.** Le modèle Jinja des options, appelé **Message d'informations (mode expert)** dans la page **Alertes et téléphone**, n'est lu qu'en mode expert. Le mode et les lignes ne se règlent que dans le panneau. Le modèle s'écrit aux deux endroits : **Valider et enregistrer** n'écrit celui des réglages que s'il a été changé pendant ces réglages, sinon celui que le panneau a enregistré entre-temps est gardé.

**Mise à jour vers la 0.2.2.** Une installation dont le message Jinja n'est pas vide passe en mode expert : son message continue d'être lu tel quel. Sinon, elle passe en mode lignes, sans ligne. Pour une nouvelle mise en service, recopiez les textes batteries et température de l'automatisation actuelle sous forme de lignes : ils citent des entités de votre maison.

## Mise en service de la 0.2.0

**Respectez cet ordre.** L'automatisation `automation.menu_vocal_sur_appel_entrant` porte aujourd'hui le webhook de ha-sip-ng ; Home Assistant refuse deux destinataires pour un même webhook.

1. **Mettre à jour** l'intégration par HACS (sans redémarrer tout de suite).
2. **Supprimer** `automation.menu_vocal_sur_appel_entrant`, **avant** le redémarrage qui charge la 0.2.0.
3. **Redémarrer** Home Assistant.
4. **Régler** : dans les réglages, page **Alertes et téléphone** (app ha-sip-ng, domaine SIP, compte, webhook global repris de ha-sip-ng, capteur d'enregistrement, service de secours) ; le message d'informations de la touche 5 se règle dans la carte **Informations (touche 5)** du panneau (voir [Message d'informations](#message-dinformations-touche-5)) ; puis, sur chaque personne, son **rang** dans la cascade et ses **canaux**.
5. **Essayer**, en gardant le [mode rodage](#mode-rodage) actif au début :
   - le menu entrant (appelez depuis un numéro connu : touches 1, 5 et 0) ;
   - le bouton **Essai de la chaîne d'alerte** : notification et appel vers le premier rang, une fois en tapant 1, une fois sans répondre (messagerie) ;
   - une alerte en rodage (messages « [Rodage] ») et le bouton « Acquitter » de la notification.
6. **Seulement après ces essais réussis**, supprimer `script.appel_vocal`, devenu inutile.

Si vous avez redémarré sans supprimer l'automatisation, supprimez-la puis rechargez l'intégration : le webhook se libère.

## Comportement

### États et modes

États (ceux de `alarm_control_panel`) : `disarmed` (arrêtée), `arming` (mise en marche, délai de sortie), `armed_away` (Absent), `armed_night` (Nuit), `armed_vacation` (Vacances), `pending` (délai d'entrée) et `triggered` (déclenchée).

En version 0.1.0, le mode **Vacances** se comporte comme Absent pour les capteurs (par défaut, les mêmes) ; ses compléments propres (volets, simulation de présence) viennent au lot 4.

Une mise en marche est refusée si un capteur surveillé est ouvert, sauf s'il a « ouvert permis » ou « exclusion automatique » pour ce mode, s'il est exclu à la main, ou s'il a un délai de sortie ou « marche à la fermeture » **et** que la marche a un délai de sortie (un mode à 0 s comme Nuit, ou `skip_delay`, n'en a pas : la marche serait acquise porte ouverte, puis le délai d'entrée et la sirène suivraient). Le refus produit l'événement `alarm_management_failed_to_arm` (raison, capteurs) et une erreur côté commande. La mise en marche **forcée** exclut ces capteurs **jusqu'à l'arrêt**. Une mise en marche est aussi refusée si le mode est inactif ou si la centrale n'est pas arrêtée.

### Délais et sirène

- **Délai de sortie** : `arming`, puis l'état armé du mode. Délai nul : armé tout de suite (une porte ouverte bloque alors la marche, voir plus haut). Le service `skip_delay` (ou l'option `skip_delay` de `arm`) le termine ; il est **refusé tant qu'une porte « marche à la fermeture » ou un capteur à délai de sortie est ouvert** (le délai continue, le refus est journalisé).
- **Délai d'entrée** : un capteur qui l'utilise fait passer en `pending` pour le délai du mode (ou le délai propre du capteur). Un code valide arrête ; sinon, `triggered`. Un capteur sans délai d'entrée (fenêtre, sabotage) déclenche tout de suite.
- **Déclenchement** : sirène pour la durée du mode, puis **retour au mode armé** (événement `alarm_management_rearmed`). Les capteurs encore ouverts à ce moment sont **exclus jusqu'à l'arrêt**, pour éviter une sirène en boucle sur une porte forcée restée ouverte.
- **Arrêt** (code valide, ou télécommande autorisée) : depuis n'importe quel état ; coupe toute sirène, y compris d'incendie, et remet à zéro les exclusions. Chaque arrêt accepté renvoie la coupure aux sirènes, même si l'alarme est déjà arrêtée : un second arrêt recoupe une sirène restée allumée.
- **Sirène en échec** : un appel `turn_on` ou `turn_off` qui échoue ou reste sans réponse 10 s est inscrit au journal (type sirène) ; les autres sirènes ne sont pas touchées.

### Capteurs

- **Supervision** : un capteur `unavailable` ou `unknown` (ou une entité absente) depuis plus que le délai de surveillance (15 min par défaut) produit `alarm_management_sensor_fault` ; son retour produit `alarm_management_sensor_restored`. Un retour en ligne dans l'état d'avant n'est ni une ouverture ni une fermeture.
- **Capteur « Déclencher si injoignable »** : passé le délai, il compte comme activé et, tant qu'il est en défaut, **il bloque la mise en marche normale** comme un capteur ouvert. C'est voulu. Un capteur de ce type dont la pile est morte (donc injoignable) bloque donc la mise en marche : changez la pile, ou excluez le capteur, ou forcez.
- **Exclusion manuelle** (panneau, administrateurs) : valable dans tout état, jusqu'à l'arrêt. Réintégrer en marche un capteur encore ouvert suit les règles normales (délai d'entrée ou déclenchement).
- **Capteurs toujours actifs** : alerte technique dans tous les états, **sans changer l'état de la centrale**. Incendie : sirène pendant la durée de panique, événement `alarm_management_triggered` de catégorie `incendie`. Fuite : événement de catégorie `fuite`, pas de sirène.
- **Piles** : celles des capteurs, des télécommandes et des claviers sont suivies. Une pile est signalée une fois par passage sous le seuil (journal de type maintenance et événement `alarm_management_battery_low`, dont la clé `appareil` indique l'appareil concerné), pas de répétition après un redémarrage.

### Codes

- Un code compte **4 à 12 chiffres** et n'est jamais stocké en clair : seule une empreinte `scrypt` salée est conservée. Il ne peut pas être relu ; pour le changer, on en saisit un nouveau.
- Une commande avec code (action, panneau, clavier) **désigne son auteur** : la personne dont c'est le code.
- **Blocage par source** : 5 codes faux en 10 minutes bloquent la source 10 minutes. Les sources sont le clavier (chaque clavier), le panneau (**tous les utilisateurs du panneau partagent la même source**) et les actions (source « service »). Une source bloquée est refusée sans dire si le code était bon, et ces essais ne comptent pas comme erreurs.
- Le **clavier n'est jamais bloqué** : au-delà de 5 erreurs, 30 s d'attente sont imposées entre deux essais.
- Un code faux produit l'événement `alarm_management_wrong_code` (la source seulement) et une ligne de journal « Code erroné (source : …) ».
- Le droit d'arrêt se règle par personne. Une personne qui n'a que la marche voit son arrêt refusé (et journalisé).

### Code sous contrainte

Un code sous contrainte est un second code, personnel, à taper sous la menace. Pour la personne qui le tape, **il se comporte exactement comme un arrêt normal** : la sirène est coupée, l'état passe à `disarmed`, rien de différent n'apparaît au clavier, dans le panneau, dans les entités, ni parmi les événements. Il arrête même une personne qui n'a que le droit de marche.

En coulisses, ce code ouvre une **alerte de contrainte silencieuse** vers les autres personnes de la cascade (voir [Contrainte et invisibilité](#contrainte-et-invisibilité)), dont les entrées du journal sont **masquées** sous une clé d'alerte unique jusqu'à sa fermeture. Si cette alerte ne pouvait pas s'ouvrir (erreur interne), une entrée masquée « Arrêt sous contrainte » la remplace, comme en 0.1.1 : la trace n'est jamais perdue. Ces entrées ne sont visibles nulle part : ni dans le panneau, ni dans les entités, ni sur le bus d'événements, ni dans le journal d'activité de Home Assistant. Le code sous contrainte doit différer du code de la personne et de tous les autres codes.

### Clavier et télécommandes

**Clavier ZHA** (frient KEPZB-110 visé, modèle à code transmis dans le `zha_event`) :

- La centrale reçoit les trames `zha_event` du clavier (adresse IEEE configurée) : `arm` avec le mode demandé et le code saisi, et `panic`, `emergency`, `fire` (tous traités comme une panique). « Arm all zones » met en marche Absent ; « Arm night » et « Arm day/home » mettent en marche Nuit. Le code saisi est **toujours vérifié par la centrale**, qui le compare aux codes des personnes. Une mise en marche sans code est acceptée et attribuée au clavier (son nom) ; un arrêt sans code est refusé.
- **Retour d'état** : quand le panneau ZHA et le code maître sont renseignés, chaque nouvel état stable est renvoyé au clavier (Absent, Nuit, arrêtée, déclenchée — sauf en rodage) ; rien n'est renvoyé pendant le délai de sortie ou d'entrée. Un renvoi sans réponse de ZHA est abandonné au bout de 10 s ; un renvoi en échec est retenté à la notification suivante de la centrale. Le mode Vacances est **affiché « absent »** au clavier, qui n'a pas de mode vacances.
- Les trames portant le code maître ZHA sont **ignorées** (ni vérifiées, ni comptées) pour éviter les boucles avec ZHA : ne tapez jamais le code maître au clavier, et aucune personne ne peut avoir ce code. Si vous le tapiez, ZHA changerait l'état de son propre panneau sans que la centrale bouge, et le clavier afficherait « en marche » à tort jusqu'au prochain changement d'état.

**Télécommandes** : un appui (nouvel horodatage d'une entité `event`, ou commande `zha_event`) déclenche l'action associée au bouton. La marche se fait sans code ; l'arrêt seulement si « Arrêt autorisé » est coché ; la panique toujours.

### Mise en marche automatique

Ces automatismes ne tournent que si au moins une personne a une **entité `person.*` liée**.

**À la maison** veut dire : état `home`, ou le nom d'une **zone du domicile**, c'est-à-dire une zone dont le centre est dans le cercle de la zone Maison (`zone.home`). Une zone « Domicile » plus petite tracée sur la maison compte donc comme la maison : Home Assistant affiche alors son nom à la place de `home`. Une zone plus lointaine (« Travail ») compte comme une absence.

- **Départ de tous** : quand la dernière personne liée quitte la maison (vers `not_home` ou une zone hors du domicile) et que la centrale est arrêtée, une notification « Tout le monde est parti. Mettre l'alarme en marche ? » avec un bouton part vers le service de notification de chaque personne (option « Proposer la marche au départ de tous »). Les états `unknown` et `unavailable` sont neutres. Le retour de n'importe qui annule la proposition. En option, la marche Absent se fait d'elle-même après N minutes si personne n'est revenu.
- **Heure de nuit** : à l'heure choisie, si la centrale est arrêtée et qu'une personne liée est à la maison, la marche Nuit est soit **proposée** par notification, soit **faite** directement (option « À l'heure de nuit »).
- Une marche automatique ou demandée par le bouton d'une notification et **refusée** (capteur ouvert) n'est ni forcée ni retentée : une notification « Mise en marche Absent impossible : <capteurs ouverts> » part vers les mêmes téléphones. Une action de notification tardive est ignorée.
- **Jamais d'arrêt automatique** : aucune présence, aucun téléphone n'arrête l'alarme.

### Panique

Déclenchement immédiat de la sirène pour la durée de panique, **quel que soit l'état**, depuis le clavier, une télécommande ou `alarm_control_panel.alarm_trigger`. À la fin, la centrale **revient à l'état d'avant** : une panique ne met jamais la maison en marche. Un code valide l'arrête à tout moment.

### Redémarrage

L'état est enregistré après chaque changement et restauré :

- un mode armé reste armé ; une mise en marche reprend son délai de sortie en entier ; un délai d'entrée interrompu devient un déclenchement ; un déclenchement ou une panique en cours relancent leur sirène pour le temps restant ;
- au démarrage de Home Assistant, la centrale **attend la stabilisation des capteurs** : environ 30 secondes après la fin du démarrage (jamais plus de 2 minutes après la mise en place), sans décision ; puis **tous les capteurs sont réévalués** selon leurs règles, de sorte qu'une porte forcée pendant l'arrêt de Home Assistant n'est pas ignorée ;
- un simple rechargement de l'entrée (modification d'une option ou d'une sous-entrée) réévalue les capteurs tout de suite, sans stabilisation. Il n'est pas neutre pour autant : **pendant un délai d'entrée, il déclenche l'alarme** (le délai interrompu devient un déclenchement), pendant un délai de sortie **le délai repart à zéro**, et le temps de surveillance d'un capteur hors ligne repart de zéro. Modifiez la configuration alarme arrêtée ;
- un état enregistré illisible remet la centrale **à l'arrêt** : une notification persistante « Alarme » le signale, à vérifier. Un fichier corrompu est signalé par la réparation de Home Assistant, l'alarme repart arrêtée.

Le journal et les compteurs de codes faux sont conservés.

### Mode rodage

Activé par défaut. Pendant le rodage :

- la **sirène est inhibée** : un déclenchement, une panique ou un essai sont seulement inscrits au journal (« Sirène inhibée (rodage) ») ; le clavier ne reçoit pas l'état déclenché (il sonnerait), les autres états lui sont renvoyés ;
- une télécommande peut être marquée **Ancienne centrale** : ses commandes sont alors suivies (marche → Absent, arrêt **sans code**, panique) pour que la famille n'ait qu'un système à manipuler. Cet arrêt sans code et rejouable n'est acceptable que parce que, en rodage, l'intégration ne protège encore rien. **Dès que le rodage est coupé, ces commandes sont refusées** (inscrit au journal) ;
- le panneau affiche « Rodage : sirène bridée » ;
- les alertes à distance ne vont **qu'au premier rang** de la cascade et chaque message commence par « [Rodage] » : voir [Alertes en rodage](#alertes-en-rodage).

Sortie du rodage : décocher **Mode rodage** dans les options, une fois les capteurs Zigbee en place et la sirène essayée.

## Entités exposées

Un appareil **Alarme** regroupe :

| Entité | Rôle |
|---|---|
| `alarm_control_panel` « Alarme » | État et commandes. Marche Absent, Nuit, Vacances, arrêt, `alarm_trigger` (panique). Pas de code pour armer, code numérique pour arrêter. Attributs : `capteurs_ouverts`, `capteurs_exclus`, `par`, `delai` (secondes restantes), `dernier_declenchement`. |
| `binary_sensor` « Prête — Absent / Nuit / Vacances » | Un par mode actif : `on` quand la marche serait acceptée maintenant (avec le délai de sortie du mode : en Nuit, une porte ouverte la bloque). Attribut `capteurs_bloquants`. |
| `sensor` « Dernier événement » | Texte du dernier événement public (jamais l'alerte de contrainte). Attributs `type` et `horodatage`. |
| `button` « Essai de sirène » | Fait sonner les sirènes 2 secondes. |
| `sensor` « Alerte en cours » | Catégorie de l'alerte de cascade ouverte la plus grave, ou « Aucune ». Attributs : `ouverte_a`, `tour`, `rang`, `prevenus`. **Jamais une contrainte.** |
| `binary_sensor` « Chaîne d'alerte opérationnelle » | `on` si l'app ha-sip-ng est démarrée et la ligne SIP enregistrée ; indisponible si l'enregistrement est illisible. |
| `button` « Essai de la chaîne d'alerte » | Notification et appel d'essai (« Essai, appuyez sur 1 ») vers le premier rang de la cascade ; résultat au journal. |

Les identifiants d'entité dépendent de la langue de Home Assistant à la création ; relevez-les dans **Paramètres, Appareils et services**.

## Actions

| Action | Champs | Effet |
|---|---|---|
| `alarm_management.arm` | `mode` (`away`, `night`, `vacation`), `code` (facultatif), `force` (défaut non), `skip_delay` (défaut non) | Met en marche. Un code donné désigne l'auteur ; sans code, l'auteur est « service ». |
| `alarm_management.disarm` | `code` (obligatoire) | Arrête. |
| `alarm_management.skip_delay` | aucun | Termine tout de suite le délai de sortie en cours (pas le délai d'entrée). Refusé tant qu'une porte « marche à la fermeture » ou un capteur à délai de sortie est ouvert : le délai continue. |
| `alarm_management.test_siren` | aucun | Essai de sirène de 2 secondes ; refusé pendant une vraie sirène. |
| `alarm_management.acknowledge` | `code` (obligatoire) | Acquitte les alertes ouvertes que la personne du code peut acquitter (y compris la contrainte ouverte par une autre personne ; le panneau, lui, ne ferme jamais une contrainte). |
| `alarm_management.test_alert_chain` | `personne` (facultatif) | Essai de la chaîne d'alerte, vers la personne indiquée ou le premier rang. |

Les actions `arm` et `disarm` lèvent une erreur explicite en cas de refus (code erroné, source bloquée, capteurs ouverts avec leur liste, mode inactif, droit d'arrêt absent…). Les actions standard du panneau `alarm_control_panel.*` passent par la même vérification. Appelées par un utilisateur, les actions `alarm_management.*` (`arm`, `disarm`, `skip_delay`, `test_siren`) demandent le **droit de contrôle** sur l'entité du panneau d'alarme (un administrateur l'a toujours) ; une automatisation ou un script sans utilisateur passe.

## Événements

Publiés sur le bus, avec l'entité du panneau dans `entity_id` :

| Événement | Données |
|---|---|
| `alarm_management_arming` | `mode`, `delai`, `par` |
| `alarm_management_armed` | `mode`, `par`, `exclus` |
| `alarm_management_failed_to_arm` | `mode`, `raison`, `capteurs` |
| `alarm_management_disarmed` | `par` |
| `alarm_management_pending` | `mode`, `delai`, `capteur` |
| `alarm_management_triggered` | intrusion : `mode`, `categorie` (`intrusion`), `capteur` ; capteur toujours actif : `categorie` (`incendie` ou `fuite`), `capteur`, `nom` |
| `alarm_management_rearmed` | `mode`, `exclus` |
| `alarm_management_panic` | `par` |
| `alarm_management_group_first` | `groupe`, `capteur` |
| `alarm_management_sensor_fault` / `_sensor_restored` | `capteur`, `nom` |
| `alarm_management_battery_low` | `capteur`, `appareil`, `nom`, `niveau` |
| `alarm_management_wrong_code` | `source` seulement |
| `alarm_management_alert_opened` / `_alert_acknowledged` / `_alert_closed` | catégorie, message, heure ; l'acquittement ajoute qui et comment. **Jamais pour une contrainte avant sa fermeture.** |

Les valeurs de `capteur` sont des identifiants de sous-entrée. Il n'existe **aucun événement de contrainte**, volontairement : les événements d'alerte ne sont jamais publiés pour une contrainte avant sa fermeture.

## Panneau latéral

Le panneau **Alarme** (icône bouclier) apparaît dans la barre latérale pour tous les utilisateurs :

- **État** : arrêtée, mise en marche, en marche (avec le mode), délai d'entrée, déclenchée ; compte à rebours des délais, auteur, dernier événement, bandeau de rodage.
- **Commandes** : pavé de code. Arrêtée, un bouton par mode actif (le code est facultatif et indique qui met en marche) ; en marche, **Arrêter** (code obligatoire). Si des capteurs ouverts bloquent, une proposition de mise en marche forcée apparaît. La saisie du code est effacée à chaque envoi, et après 30 s d'inactivité.
- **Capteurs** : niveau de pile de chaque capteur (en orange et suivi de « faible » sous le seuil, « — » sans pile), puis Ouvert, Exclu, Injoignable, Fermé. Au panneau, **seuls les administrateurs** peuvent exclure ou réintégrer un capteur et lancer l'**essai de sirène**. Mettre en marche ou arrêter depuis le panneau demande le **droit de contrôle** sur l'entité du panneau d'alarme : un compte en lecture seule est refusé (son code n'est pas examiné).
- **Alerte en cours** : une carte apparaît tant qu'une alerte de cascade est ouverte (catégorie, heure, étapes, qui a été prévenu, appels et leur issue), avec un champ de code et le bouton **Acquitter**. Une contrainte n'y figure jamais.
- **Chaîne d'alerte** : son état (opérationnelle, en défaut, indisponible) et le bouton **Essai de la chaîne**.
- **Télécommandes et claviers** : une carte sous les capteurs, avec le nom et le niveau de pile de chaque appareil (en orange et suivi de « faible » sous le seuil, « — » sans pile) ; elle n'apparaît que s'il y en a.
- **Journal** des 100 dernières entrées, filtrable par type (marche et arrêt, alertes, notifications, appels, capteurs, codes, sirène, maintenance, système). Les entrées masquées (contrainte) n'y figurent jamais.

Un « Centrale indisponible » qui dure une fraction de seconde pendant un rechargement de l'intégration est normal ; le panneau se reconnecte seul toutes les 10 s si la centrale est déchargée.

## Confidentialité des codes

Ni la configuration, ni le journal, ni les événements propres de l'intégration ne contiennent un code. Mais Home Assistant lui-même peut garder des traces :

- **Clavier ZHA** : ZHA publie dans l'événement `zha_event` les touches tapées au clavier, **en clair**. Excluez cet événement de l'historique :

  ```yaml
  recorder:
    exclude:
      event_types:
        - zha_event
  ```

- **Code dans une action ou le panneau** : le code passé à `alarm_management.arm` / `disarm` / `acknowledge` (et aux actions du panneau d'alarme) circule dans l'événement `call_service` et dans les traces d'automatisation, comme pour le panneau d'alarme natif de Home Assistant. Si vous le souhaitez, excluez aussi `call_service` du recorder, et **ne mettez jamais de code en clair dans une automatisation**.
- **Journal de débogage** : si vous activez le niveau `debug` pour `homeassistant.components.websocket_api`, Home Assistant écrit chaque message reçu en entier dans son journal, **code du panneau compris**. Ne laissez pas ce niveau actif.
- **Appels de service `notify`** : les notifications d'alerte, y compris celles d'une contrainte vers les autres personnes, passent par des appels de service que Home Assistant trace lui-même (événement `call_service`, enregistreur). Ils ne se voient ni dans le journal d'activité ni dans le panneau, mais un administrateur peut les retrouver. Voir [Contrainte et invisibilité](#contrainte-et-invisibilité).
- Le **code maître ZHA** d'un clavier, ou celui saisi en secours pour une télécommande, est conservé en clair dans l'entrée (c'est celui de ZHA, pas un code de personne).

## Limites connues

- **Pas encore de SMS** : les SMS OVH (et leur crédit, et l'acquittement par réponse) arrivent en 0.2.11 ; le service de secours est un pis-aller. Le **carillon** (notification à l'ouverture d'une porte, alarme arrêtée) vient au lot 4.
- **Un seul appel à la fois** (ligne OVH Découverte) : un appel entrant pendant un appel d'alerte trouve la ligne occupée, et les appels d'alerte attendent la fin d'un appel entrant.
- Le menu entrant est en **lecture seule** : pas de marche, d'arrêt ni d'acquittement par téléphone avant le lot 3.
- Les **notifications critiques** ne sonnent en mode silencieux que si l'iPhone l'autorise pour l'application Companion.
- **Fiche d'une personne** : elle dit à un administrateur si un code sous contrainte est enregistré (jamais lequel). Sous la menace, évitez de l'ouvrir.
- **Contrainte** : invisible dans l'intégration, mais pas dans la trace technique des appels `notify` de Home Assistant (voir [Contrainte et invisibilité](#contrainte-et-invisibilité)).
- **ZHA marque un appareil sur pile injoignable après environ 2 heures** de silence. Un capteur Zigbee sur pile qui s'endort ne devient donc `unavailable` qu'après ce délai, et le délai de surveillance de l'intégration (15 min par défaut) s'y ajoute : un capteur mort peut rester non signalé plus de 2 heures.
- Les touches **panique, urgence et incendie** d'un **clavier** sont attendues en `zha_event`, que ZHA 2.5 ne publie plus pour elles : la panique au clavier n'atteint pas la centrale avec cette version (celle d'une télécommande, si).
- Réglez `alarm_failed_tries` dans les options d'alarme de ZHA pour que les codes faux au clavier ne déclenchent pas le panneau ZHA lui-même.
- Une seule zone : la maison. Une seule instance.
- Les télécommandes et les claviers se modifient en les supprimant puis en les recréant.
- Une commande de **télécommande** refusée (marche avec un capteur ouvert, par exemple) n'a aucun retour sur la télécommande : seul le journal le dit.
- Les **bips de délai** de sortie et d'entrée (sirène ou clavier), le **ton et le volume** de la sirène (spec § 5.6) ne sont pas faits en 0.1.0 : la sirène sonne avec ses réglages par défaut. Prévu avant la sortie du rodage ([ROADMAP](ROADMAP.md)).
- L'état des sirènes (indisponible, pile) n'est pas surveillé : seul un appel en échec est journalisé. Faites un essai de sirène de temps en temps.

## Dépannage

| Symptôme | Piste |
|---|---|
| La mise en marche est refusée, « capteurs ouverts » | Le message nomme les capteurs : fermez-les, excluez-les, ou forcez. Un capteur « Déclencher si injoignable » en défaut compte comme ouvert : changez sa pile ou excluez-le. |
| Un capteur apparaît « Injoignable » | Sa pile, sa portée Zigbee (relais), puis la page de l'appareil dans ZHA. Voir aussi la limite des 2 heures. |
| Rien ne sonne | Vérifiez que le **mode rodage** est coupé et que des sirènes sont choisies dans les options ; essayez le bouton « Essai de sirène » (le journal dit « Sirène inhibée (rodage) » si le rodage est actif). |
| Le clavier affiche « en marche » alors que l'alarme est arrêtée | Le code maître ZHA a été tapé au clavier : tapez un code de personne ; l'état se resynchronise au changement suivant. |
| Les touches du clavier ne font rien | Vérifiez l'adresse IEEE, et que ZHA émet bien des `zha_event` (Outils de développement, Événements, écouter `zha_event`). |
| « Trop de codes erronés » au panneau | Le panneau est une source partagée : attendez 10 minutes. Le clavier, lui, impose seulement 30 s entre deux essais. |
| L'arrêt est refusé pour une personne | Elle n'a que le droit de marche : cochez « Peut arrêter l'alarme ». |
| Une télécommande de l'ancienne centrale ne fait plus rien | Le rodage est coupé : ces commandes sont refusées (le journal l'indique). |
| Le panneau ne se charge pas | Videz le cache du navigateur ; l'adresse du fichier du panneau porte la version. |
| Le webhook de ha-sip-ng est refusé au chargement | `automation.menu_vocal_sur_appel_entrant` existe encore : supprimez-la, puis rechargez l'intégration. |
| « Chaîne d'alerte opérationnelle » est indisponible | L'enregistrement SIP est illisible : vérifiez qu'un capteur d'enregistrement est choisi dans les options, et qu'il existe. Après un redémarrage, il réapparaît au réenregistrement suivant de l'app (jusqu'à 10 min). |
| Aucun appel ne part | L'app, le domaine SIP et le webhook doivent être renseignés dans les options ; vérifiez que l'app ha-sip-ng est démarrée et la ligne enregistrée, et que la personne a un téléphone, le canal Appel et un rang supérieur à 0. |
| La notification d'alerte ne sonne pas en silencieux | Autorisez les alertes critiques pour l'application Home Assistant Companion sur l'iPhone. |
| Après un redémarrage, l'alarme ne réagit pas tout de suite | Normal : stabilisation de 30 s environ après le démarrage. |

## Feuille de route

Voir [ROADMAP.md](ROADMAP.md) : SMS OVH (0.2.11), téléphone entrant complet (lot 3), compléments dont le carillon (lot 4).

## Changelog

Voir [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT, voir [LICENSE](LICENSE).
