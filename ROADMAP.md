# Feuille de route — Alarm Management

Ce document recense les lots à venir. Le contenu détaillé de chacun est dans la conception, [docs/superpowers/specs/2026-12-08-alarm-management-design.md](docs/superpowers/specs/2026-12-08-alarm-management-design.md) ; chaque lot a son plan dans `docs/superpowers/plans`, sa pull request et sa version taguée.

## Vue d'ensemble

| Version | Lot | Contenu | État |
|---|---|---|---|
| 0.1.0 | 1 — Centrale | modes, délais, capteurs, codes, clavier et télécommandes, sirène, journal, panneau, rodage | **livré** |
| 0.1.1 | 1 — Centrale | piles des télécommandes et des claviers suivies, niveaux de pile dans le panneau | **livré** |
| 0.2.0 | 2 — Alertes | catégories, cascade, appels, acquittement, notifications, surveillance de la chaîne, secours, webhook ha-sip-ng et menu entrant en lecture seule | **livré** |
| 0.2.1 | 2 — Alertes | réglages de l'alarme en menu de pages | **livré** |
| 0.2.2 | 2 — Alertes | éditeur du message d'informations du menu entrant (carte du panneau, mode lignes et mode expert) | **livré** |
| 0.2.3 | 2 — Alertes | panneau : la page reste en place après l'enregistrement du message d'informations | **livré** |
| 0.2.4 | 2 — Alertes | automatismes : une zone tracée sur la maison (« Domicile ») compte comme la maison | **livré** |
| 0.2.5 | 2 — Alertes | télécommandes d'alarme Zigbee (ADEO ZB-Keyfob-D0000) reconnues par ZHA | **livré** |
| 0.2.6 | 2 — Alertes | SOS des télécommandes d'alarme Zigbee sans code à saisir | **livré** |
| 0.2.7 | 2 — Alertes | SOS suivant manqué avec une télécommande d'alarme Zigbee, date du dernier déclenchement | **livré** |
| 0.2.8 | 2 — Alertes | la fiche d'une personne dit si un code est enregistré, droit d'arrêt refusé sans code | **livré** |
| 0.2.9 | 2 — Alertes | suppression du code sous contrainte confirmée | **livré** |
| 0.2.10 | 2 — Alertes | la fiche d'une personne dit si un code sous contrainte est enregistré | **livré** |
| 0.2.11 | 2 — Alertes | SMS OVH : envoi, acquittement par réponse `OK <code>`, crédit restant, alerte de crédit bas | à venir |
| 0.3.0 | 3 — Téléphone entrant | menu vocal complet, marche, arrêt et acquittement par téléphone, commandes par SMS | à venir |
| 0.4.0 | 4 — Compléments | caméras, éclairage, volets, annonces, carillon, `shutters_management`, essai mensuel | à venir |

## Statut actuel

La version courante est **0.2.10**. Voir le [README](README.md) pour ce qu'elle fait et le [CHANGELOG](CHANGELOG.md) pour l'historique.

## Avant la sortie du rodage (0.1.x)

Points relevés à la relecture de la 0.1.0, à faire avant de couper le mode rodage :

- **Bips de délai** de sortie et d'entrée, par la sirène ou le clavier quand ils le permettent (spec § 5.6).
- **Ton et volume de la sirène** sur déclenchement, quand l'entité les offre (spec § 5.6).
- **Surveillance de l'état des sirènes** : sirène indisponible, pile faible (aujourd'hui seul un appel en échec est journalisé).
- **Anti-rebond de la « marche à la fermeture » avec plusieurs portes** : la fermeture d'une porte termine la marche même si une autre porte « marche à la fermeture » est encore ouverte, ou si le capteur fermé est exclu ou non surveillé dans le mode.
- **Vérifications matérielles du clavier KEPZB-110** : les touches panique, urgence et incendie arrivent-elles en `zha_event`, et le buzzer réagit-il à l'état « In alarm » renvoyé ?

## Avant le lot 2

- **Numéros `+33 (0)6…`** : la normalisation garde le `0` et produit un numéro faux ; le retirer ou refuser la saisie.
- **`dernier_refus`** : la raison d'un refus est lue dans un attribut partagé de la centrale ; la renvoyer par la commande elle-même (les commandes du lot 2 et 3 seront concurrentes).

## Lot 2 — Alertes (0.2.0 à 0.2.10 livrées, 0.2.11 à venir)

**0.2.0 (2026-12-09)** : catégories d'alerte, cascade par rang (notification critique, puis appel), alerte de contrainte silencieuse, appels vocaux par ha-sip-ng, acquittement (touche 1, bouton, arrêt, action `acknowledge`), service de secours, webhook ha-sip-ng repris avec menu entrant en lecture seule (1 état, 5 informations, 0 raccrocher), surveillance de la chaîne, entités et panneau. Détail dans le [CHANGELOG](CHANGELOG.md).

**0.2.1 (2026-12-09)** : réglages de l'alarme en menu de pages (comme Energy Management), aide du rodage à jour, accord du journal à l'acquittement.

**0.2.2 (2026-12-09)** : **éditeur du message d'informations** : carte « Informations (touche 5) » dans le panneau (lignes avec entité, attribut, décimales, phrase et cas, aperçu en direct) et mode expert pour le modèle Jinja.

**0.2.3 (2026-12-10)** : après **Enregistrer** dans la carte « Informations (touche 5) », la page du panneau ne remonte plus en haut.

**0.2.4 (2026-12-16)** : une zone tracée sur la maison (« Domicile ») compte comme la maison pour le départ de tous et l'heure de nuit ; plus de « Tout le monde est parti » au retour.

**0.2.5 (2026-12-21)** : les boutons d'une **télécommande d'alarme Zigbee** (ADEO ZB-Keyfob-D0000) sont reconnus d'office par la source Commande ZHA.

**0.2.6 (2026-12-22)** : le **code maître de ZHA**, nécessaire au SOS de ces télécommandes, est lu dans les réglages de ZHA ; plus rien à saisir.

**0.2.7 (2026-12-22)** : corrections. Un **deuxième SOS** d'une télécommande d'alarme Zigbee n'est plus manqué, et la date du dernier déclenchement ne suit plus que les vrais déclenchements.

**0.2.8 (2026-12-26)** : la **fiche d'une personne** dit si un code est enregistré, sans le montrer, et refuse le droit d'arrêt sans code.

**0.2.9 (2026-12-26)** : la **suppression du code sous contrainte** est confirmée à la fin de la modification, et un nouveau code saisi en même temps est refusé.

**0.2.10 (2026-12-26)** : la **fiche d'une personne** dit si un code sous contrainte est enregistré, et ne propose de le supprimer que dans ce cas.

**0.2.11 (à venir)** : **SMS OVH**, quand le pack sera commandé et les clés créées.

- Envoi des SMS par la cascade (canal SMS d'une personne, catégories « notification + SMS ») et acquittement par réponse `OK <code>`.
- **Crédit SMS restant** (entité) et alerte de crédit bas ; surveillance des réponses SMS dans la chaîne d'alerte.
- Le service de secours reste le filet en cas d'échec d'envoi.

## Lot 3 — Téléphone entrant (0.3.0)

- **Menu vocal complet** sur appel entrant (la 0.2.0 en livre la version en lecture seule : 1 état, 5 informations, 0 raccrocher) d'un numéro connu : état, mise en marche, arrêt, acquittement, informations maison (message par lignes ou modèle Jinja en mode expert), raccrochage de sécurité.
- **Saisie du code** chiffre par chiffre, avec la même vérification et le même blocage par numéro appelant.
- **Commandes par SMS** (`ETAT`, `MARCHE <code>`, `ARRET <code>`, `OK <code>`) en réponse seulement, dans les 48 h qui suivent un SMS de l'intégration.

## Lot 4 — Compléments (0.4.0)

- **Carillon** : notification ou son à l'ouverture d'une porte, alarme arrêtée.
- **Caméras** : instantané joint à la notification d'intrusion.
- **Éclairage** et **volets** sur intrusion, listes réglables par catégorie.
- **Annonces vocales** (`tts.speak`) : début du délai de sortie, délai d'entrée, déclenchement.
- **`shutters_management`** : le mode Vacances active sa simulation de présence.
- **Essai mensuel** de la chaîne d'alerte : SMS et appel d'essai vers la première personne, alerte *chaîne* par le secours si personne ne répond.

## Hors périmètre

- Zones séparées : une seule zone, la maison.
- Télésurveillance professionnelle.
- **Arrêt automatique par présence, jamais.**

## Contribuer à cette feuille de route

Ouvrez une **issue** décrivant le besoin avant de proposer une pull request depuis une branche basée sur `main`. Chaque PR fonctionnelle incrémente la version dans `manifest.json` et ajoute son entrée au [CHANGELOG.md](CHANGELOG.md) ; pour le `config_flow`, mettez à jour `strings.json` et `translations/*.json`.
