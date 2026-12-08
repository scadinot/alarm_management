# Alarm Management

[![Tests](https://github.com/scadinot/alarm_management/actions/workflows/tests.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/tests.yaml)
[![HACS](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20HACS.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20HACS.yaml)
[![Hassfest](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20Hassfest.yaml/badge.svg)](https://github.com/scadinot/alarm_management/actions/workflows/Validate%20Hassfest.yaml)

Intégration personnalisée Home Assistant (HACS) qui fait de Home Assistant la **centrale d'alarme** de la maison : modes **Absent**, **Nuit** et **Vacances**, délais de sortie et d'entrée, capteurs typés (ouvertures, mouvement, sabotage, fumée, fuite), codes par personne avec code sous contrainte, clavier et télécommandes Zigbee, sirène, journal et panneau latéral. L'état de l'alarme survit aux redémarrages.

> **Version 0.1.1 : lot 1, la centrale, avec les niveaux de pile dans le panneau.** Les alertes à distance (SMS, appels vocaux, cascade, acquittement), le menu vocal sur appel entrant et les compléments (caméras, éclairage, volets, annonces, carillon) arrivent dans les versions suivantes : voir la [feuille de route](ROADMAP.md). **Cette version ne prévient personne à distance** : elle ne sonne que la sirène et n'écrit que dans le journal, les événements et les notifications de proposition de mise en marche. N'abandonnez pas une centrale existante avant d'avoir fini le [rodage](#mode-rodage).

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

## Prérequis

- Home Assistant **2026.3.0** ou plus récent.
- Pour le clavier et les télécommandes Zigbee : l'intégration **ZHA**. Les capteurs sont de simples entités `binary_sensor` (ou `event`) : ils peuvent venir de n'importe quelle intégration.
- Pour les propositions de mise en marche par notification : l'application mobile Home Assistant, avec un service `notify.mobile_app_*`.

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

Valeurs par défaut :

| Section | Réglage | Défaut |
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
| Rodage | Mode rodage | **oui** |

Les délais et durées vont de 0 à 3 600 s. Un mode désactivé n'accepte aucune mise en marche et n'a pas de capteur « Prête ».

### Sous-entrée Personne

| Champ | Rôle |
|---|---|
| Nom | Titre de la sous-entrée, auteur affiché des commandes. |
| Code | 4 à 12 chiffres. **Vide : contact à prévenir, sans droit de commande** (prévu pour les alertes du lot 2). Jamais ré-affiché ; à la modification, un champ vide garde le code actuel. |
| Code sous contrainte | Facultatif, doit différer du code. Voir [Code sous contrainte](#code-sous-contrainte). Case « Supprimer le code sous contrainte » à la modification. |
| Peut arrêter l'alarme | Sinon la personne peut seulement mettre en marche. Toujours désactivé sans code. |
| Personne liée | Entité `person.*` : sert à la mise en marche automatique (départ de tous, heure de nuit). |
| Service de notification | Par exemple `notify.mobile_app_telephone` : reçoit les propositions de mise en marche. |
| Numéro de téléphone | Enregistré au format `0033…` (préparé pour les lots 2 et 3, sans effet en 0.1.0). |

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
| Boutons | Pour chaque action (Marche Absent, Marche Nuit, Arrêt, Panique), le type d'événement ou la commande ZHA ; vide = aucune. |
| Arrêt autorisé | Posséder la télécommande suffit pour arrêter, **sans code**. Désactivé par défaut. |
| Pile | Facultatif : entité `sensor` de classe batterie (en %) de la télécommande. Si le champ est laissé vide à la création, la pile est **proposée automatiquement** depuis le même appareil. Modifiable par la reconfiguration. |
| Ancienne centrale | Proposé **seulement en rodage** : voir [Mode rodage](#mode-rodage). |

Une télécommande se **reconfigure** (source, boutons, arrêt autorisé, pile) depuis sa sous-entrée.

### Sous-entrée Clavier

| Champ | Rôle |
|---|---|
| Nom | Auteur affiché des commandes du clavier. |
| Adresse IEEE Zigbee | 16 chiffres hexadécimaux (séparateurs `:` ou `-` acceptés). |
| Panneau d'alarme ZHA du clavier | Entité `alarm_control_panel` créée par ZHA, pour renvoyer l'état au clavier. |
| Code maître de ZHA | Le code réglé dans les options d'alarme de ZHA, **pas celui d'une personne**. Stocké dans l'entrée. |
| Pile | Facultatif : entité `sensor` de classe batterie (en %) du clavier. Laissée vide à la création, elle est **proposée automatiquement** depuis le même appareil. Modifiable par la reconfiguration. |

Sans panneau ZHA ou sans code maître, le clavier commande l'alarme mais ne reçoit aucun retour d'état. Un clavier se **reconfigure** depuis sa sous-entrée ; à la reconfiguration, le code maître laissé vide reste **inchangé** (il n'est jamais réaffiché).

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

En coulisses, la centrale inscrit une entrée **masquée** au journal (« Arrêt sous contrainte », avec une clé d'alerte unique). Cette entrée n'est visible nulle part : ni dans le panneau, ni dans les entités, ni sur le bus d'événements, ni dans le journal d'activité de Home Assistant. **En version 0.1.0, aucune alerte n'est encore envoyée aux autres personnes** : c'est le rôle du lot 2 (cascade silencieuse, sans sirène). Ne comptez donc pas encore sur le code sous contrainte pour prévenir quelqu'un. Le code sous contrainte doit différer du code de la personne et de tous les autres codes.

### Clavier et télécommandes

**Clavier ZHA** (frient KEPZB-110 visé, modèle à code transmis dans le `zha_event`) :

- La centrale reçoit les trames `zha_event` du clavier (adresse IEEE configurée) : `arm` avec le mode demandé et le code saisi, et `panic`, `emergency`, `fire` (tous traités comme une panique). « Arm all zones » met en marche Absent ; « Arm night » et « Arm day/home » mettent en marche Nuit. Le code saisi est **toujours vérifié par la centrale**, qui le compare aux codes des personnes. Une mise en marche sans code est acceptée et attribuée au clavier (son nom) ; un arrêt sans code est refusé.
- **Retour d'état** : quand le panneau ZHA et le code maître sont renseignés, chaque nouvel état stable est renvoyé au clavier (Absent, Nuit, arrêtée, déclenchée — sauf en rodage) ; rien n'est renvoyé pendant le délai de sortie ou d'entrée. Un renvoi sans réponse de ZHA est abandonné au bout de 10 s ; un renvoi en échec est retenté à la notification suivante de la centrale. Le mode Vacances est **affiché « absent »** au clavier, qui n'a pas de mode vacances.
- Les trames portant le code maître ZHA sont **ignorées** (ni vérifiées, ni comptées) pour éviter les boucles avec ZHA : ne tapez jamais le code maître au clavier, et aucune personne ne peut avoir ce code. Si vous le tapiez, ZHA changerait l'état de son propre panneau sans que la centrale bouge, et le clavier afficherait « en marche » à tort jusqu'au prochain changement d'état.

**Télécommandes** : un appui (nouvel horodatage d'une entité `event`, ou commande `zha_event`) déclenche l'action associée au bouton. La marche se fait sans code ; l'arrêt seulement si « Arrêt autorisé » est coché ; la panique toujours.

### Mise en marche automatique

Ces automatismes ne tournent que si au moins une personne a une **entité `person.*` liée**.

- **Départ de tous** : quand la dernière personne liée passe de `home` à `not_home` (ou une zone) et que la centrale est arrêtée, une notification « Tout le monde est parti. Mettre l'alarme en marche ? » avec un bouton part vers le service de notification de chaque personne (option « Proposer la marche au départ de tous »). Les états `unknown` et `unavailable` sont neutres. Le retour de n'importe qui annule la proposition. En option, la marche Absent se fait d'elle-même après N minutes si personne n'est revenu.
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
- le panneau affiche « Rodage : sirène bridée ». Les alertes à distance du lot 2 seront, en rodage, envoyées à un seul destinataire.

Sortie du rodage : décocher **Mode rodage** dans les options, une fois les capteurs Zigbee en place et la sirène essayée.

## Entités exposées

Un appareil **Alarme** regroupe :

| Entité | Rôle |
|---|---|
| `alarm_control_panel` « Alarme » | État et commandes. Marche Absent, Nuit, Vacances, arrêt, `alarm_trigger` (panique). Pas de code pour armer, code numérique pour arrêter. Attributs : `capteurs_ouverts`, `capteurs_exclus`, `par`, `delai` (secondes restantes), `dernier_declenchement`. |
| `binary_sensor` « Prête — Absent / Nuit / Vacances » | Un par mode actif : `on` quand la marche serait acceptée maintenant (avec le délai de sortie du mode : en Nuit, une porte ouverte la bloque). Attribut `capteurs_bloquants`. |
| `sensor` « Dernier événement » | Texte du dernier événement public (jamais l'alerte de contrainte). Attributs `type` et `horodatage`. |
| `button` « Essai de sirène » | Fait sonner les sirènes 2 secondes. |

Les identifiants d'entité dépendent de la langue de Home Assistant à la création ; relevez-les dans **Paramètres, Appareils et services**.

## Actions

| Action | Champs | Effet |
|---|---|---|
| `alarm_management.arm` | `mode` (`away`, `night`, `vacation`), `code` (facultatif), `force` (défaut non), `skip_delay` (défaut non) | Met en marche. Un code donné désigne l'auteur ; sans code, l'auteur est « service ». |
| `alarm_management.disarm` | `code` (obligatoire) | Arrête. |
| `alarm_management.skip_delay` | aucun | Termine tout de suite le délai de sortie en cours (pas le délai d'entrée). Refusé tant qu'une porte « marche à la fermeture » ou un capteur à délai de sortie est ouvert : le délai continue. |
| `alarm_management.test_siren` | aucun | Essai de sirène de 2 secondes ; refusé pendant une vraie sirène. |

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

Les valeurs de `capteur` sont des identifiants de sous-entrée. Il n'existe **aucun événement de contrainte**, volontairement.

## Panneau latéral

Le panneau **Alarme** (icône bouclier) apparaît dans la barre latérale pour tous les utilisateurs :

- **État** : arrêtée, mise en marche, en marche (avec le mode), délai d'entrée, déclenchée ; compte à rebours des délais, auteur, dernier événement, bandeau de rodage.
- **Commandes** : pavé de code. Arrêtée, un bouton par mode actif (le code est facultatif et indique qui met en marche) ; en marche, **Arrêter** (code obligatoire). Si des capteurs ouverts bloquent, une proposition de mise en marche forcée apparaît. La saisie du code est effacée à chaque envoi, et après 30 s d'inactivité.
- **Capteurs** : niveau de pile de chaque capteur (en orange et suivi de « faible » sous le seuil, « — » sans pile), puis Ouvert, Exclu, Injoignable, Fermé. Au panneau, **seuls les administrateurs** peuvent exclure ou réintégrer un capteur et lancer l'**essai de sirène**. Mettre en marche ou arrêter depuis le panneau demande le **droit de contrôle** sur l'entité du panneau d'alarme : un compte en lecture seule est refusé (son code n'est pas examiné).
- **Télécommandes et claviers** : une carte sous les capteurs, avec le nom et le niveau de pile de chaque appareil (en orange et suivi de « faible » sous le seuil, « — » sans pile) ; elle n'apparaît que s'il y en a.
- **Journal** des 100 dernières entrées, filtrable par type (marche et arrêt, alertes, capteurs, codes, sirène, maintenance, système). Les entrées masquées (contrainte) n'y figurent jamais.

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

- **Code dans une action ou le panneau** : le code passé à `alarm_management.arm` / `disarm` (et aux actions du panneau d'alarme) circule dans l'événement `call_service` et dans les traces d'automatisation, comme pour le panneau d'alarme natif de Home Assistant. Si vous le souhaitez, excluez aussi `call_service` du recorder, et **ne mettez jamais de code en clair dans une automatisation**.
- **Journal de débogage** : si vous activez le niveau `debug` pour `homeassistant.components.websocket_api`, Home Assistant écrit chaque message reçu en entier dans son journal, **code du panneau compris**. Ne laissez pas ce niveau actif.
- Le **code maître ZHA** d'un clavier est conservé en clair dans l'entrée (c'est celui de ZHA, pas un code de personne).

## Limites connues

- **Aucune alerte à distance en 0.1.0** : ni SMS, ni appel, ni notification d'intrusion, ni alerte de contrainte. La sirène, le journal, les événements et les entités sont les seuls signes. Le **carillon** (notification à l'ouverture d'une porte, alarme arrêtée) vient au lot 4.
- **ZHA marque un appareil sur pile injoignable après environ 2 heures** de silence. Un capteur Zigbee sur pile qui s'endort ne devient donc `unavailable` qu'après ce délai, et le délai de surveillance de l'intégration (15 min par défaut) s'y ajoute : un capteur mort peut rester non signalé plus de 2 heures.
- Les touches **panique, urgence et incendie** du clavier KEPZB-110 sont attendues en `zha_event` ; à vérifier sur l'appareil, sinon la panique au clavier n'atteint pas la centrale.
- Réglez `alarm_failed_tries` dans les options d'alarme de ZHA pour que les codes faux au clavier ne déclenchent pas le panneau ZHA lui-même.
- Une seule zone : la maison. Une seule instance.
- Les télécommandes et les claviers se modifient en les supprimant puis en les recréant.
- Le **code sous contrainte** n'envoie pas encore d'alerte (lot 2).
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
| Après un redémarrage, l'alarme ne réagit pas tout de suite | Normal : stabilisation de 30 s environ après le démarrage. |

## Feuille de route

Voir [ROADMAP.md](ROADMAP.md) : alertes (lot 2), téléphone entrant (lot 3), compléments dont le carillon (lot 4).

## Changelog

Voir [CHANGELOG.md](CHANGELOG.md).

## Licence

MIT, voir [LICENSE](LICENSE).
