# Feuille de route — Alarm Management

Ce document recense les lots à venir. Le contenu détaillé de chacun est dans la conception, [docs/superpowers/specs/2026-12-08-alarm-management-design.md](docs/superpowers/specs/2026-12-08-alarm-management-design.md) ; chaque lot a son plan dans `docs/superpowers/plans`, sa pull request et sa version taguée.

## Vue d'ensemble

| Version | Lot | Contenu | État |
|---|---|---|---|
| 0.1.0 | 1 — Centrale | modes, délais, capteurs, codes, clavier et télécommandes, sirène, journal, panneau, rodage | **livré** |
| 0.1.1 | 1 — Centrale | piles des télécommandes et des claviers suivies, niveaux de pile dans le panneau | **livré** |
| 0.2.0 | 2 — Alertes | catégories, cascade, appels, SMS, acquittement, notifications, surveillance de la chaîne, secours | à venir |
| 0.3.0 | 3 — Téléphone entrant | menu vocal complet, marche, arrêt et acquittement par téléphone, commandes par SMS | à venir |
| 0.4.0 | 4 — Compléments | caméras, éclairage, volets, annonces, carillon, `shutters_management`, essai mensuel | à venir |

## Statut actuel

La version courante est **0.1.1**. Voir le [README](README.md) pour ce qu'elle fait et le [CHANGELOG](CHANGELOG.md) pour l'historique.

## Avant la sortie du rodage (0.1.x)

Points relevés à la relecture de la 0.1.0, à faire avant de couper le mode rodage :

- **Bips de délai** de sortie et d'entrée, par la sirène ou le clavier quand ils le permettent (spec § 5.6).
- **Ton et volume de la sirène** sur déclenchement, quand l'entité les offre (spec § 5.6).
- **Surveillance de l'état des sirènes** : sirène indisponible, pile faible (aujourd'hui seul un appel en échec est journalisé).
- **Anti-rebond de la « marche à la fermeture » avec plusieurs portes** : la fermeture d'une porte termine la marche même si une autre porte « marche à la fermeture » est encore ouverte, ou si le capteur fermé est exclu ou non surveillé dans le mode.
- **Vérifications matérielles du clavier KEPZB-110** : les touches panique, urgence et incendie arrivent-elles en `zha_event`, et le buzzer réagit-il à l'état « In alarm » renvoyé ?

## Avant le lot 2

- **Contrainte saisie avec « supprimer la contrainte » coché** : la nouvelle contrainte est jetée sans rien dire ; lever une erreur à la place.
- **Numéros `+33 (0)6…`** : la normalisation garde le `0` et produit un numéro faux ; le retirer ou refuser la saisie.
- **`dernier_refus`** : la raison d'un refus est lue dans un attribut partagé de la centrale ; la renvoyer par la commande elle-même (les commandes du lot 2 et 3 seront concurrentes).

## Lot 2 — Alertes (0.2.0)

- **Catégories d'alerte** : intrusion, panique, contrainte, incendie, fuite d'eau, sabotage, défaut, maintenance, chaîne, mise en marche impossible ; chacune avec sa sirène et son urgence.
- **Cascade** : liste ordonnée de personnes ; pour chacune, notification iPhone critique avec boutons et SMS, puis appel après un délai, puis personne suivante ; un tour, puis un second, puis arrêt noté. Délais réglables.
- **Alerte de contrainte** : silencieuse, sans sirène, envoyée aux autres personnes ; l'entrée masquée du journal n'est révélée qu'une fois close par une autre personne.
- **Appels vocaux** par l'app ha-sip-ng (menu « Appuyez sur 1 pour acquitter », raccrochage de sécurité, file d'appels) et **SMS OVH**, avec secours par un service `notify` en cas d'échec d'envoi.
- **Acquittement** par la touche 1 pendant l'appel, par SMS `OK <code>` ou par le bouton de la notification ; l'arrêt de l'alarme acquitte aussi et envoie « fin d'alerte ».
- **Webhook ha-sip-ng** repris par l'intégration, avec le menu entrant actuel en lecture seule (batteries, alarme, température).
- **Surveillance de la chaîne** : ligne SIP et app ha-sip-ng, crédit SMS, réponses SMS ; « supervision indisponible » plutôt que « opérationnelle » en cas de doute.
- **Alerte « essais de code »** quand une source est bloquée ; panneau enrichi (alerte en cours, qui a été prévenu).
- Entités : crédit SMS restant, alerte en cours, chaîne d'alerte opérationnelle ; actions `acknowledge` et `test_alert_chain`.

## Lot 3 — Téléphone entrant (0.3.0)

- **Menu vocal complet** sur appel entrant d'un numéro connu : état, mise en marche, arrêt, acquittement, informations maison (textes en modèles Jinja), raccrochage de sécurité.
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
