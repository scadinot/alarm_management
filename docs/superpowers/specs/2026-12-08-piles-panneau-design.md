# Piles dans le panneau — conception courte (0.1.1)

Date : 08/12/2026. Complète la conception du lot 1
(`2026-12-08-alarm-management-design.md`, § 5.3 « Piles »).

## Intention

Voir d'un coup d'œil, dans le panneau de l'alarme, le niveau de pile de
**chaque appareil** : capteurs, télécommandes et claviers. Aujourd'hui le
panneau n'affiche qu'une mention « Pile faible », pour les capteurs seuls ;
les télécommandes (SC, BC, ancien clavier Meiantech) et le futur clavier
KEPZB-110 ne sont pas suivis du tout. Le besoin est apparu au rodage :
Volumétrique Séjour est tombé à 10 % sans qu'on voie où en sont les autres.

## Objectifs

- Afficher le niveau (en %) à côté de chaque appareil dans le panneau.
- Suivre la pile des télécommandes et des claviers comme celle des
  capteurs : alerte « Pile faible » sous le seuil, ligne au journal,
  événement `battery_low`.
- Pouvoir désigner (ou corriger) l'entité de pile de chaque télécommande et
  de chaque clavier, y compris ceux déjà créés.

## Hors champ

- Historique ou courbe des niveaux (HA le fait déjà sur l'entité).
- Prévision de durée de vie, rappel de remplacement.
- Pile de la sirène (pas de sirène configurée au lot 1).

## À éviter

- Rien ne doit changer pour un appareil sans entité de pile : pas d'alerte,
  un simple tiret dans le panneau.
- Aucun code ne doit apparaître dans un formulaire réaffiché (règle du
  lot 1, Ruling 23) : la reconfiguration du clavier ne montre jamais le
  code maître ZHA.

## Approches envisagées

| | Approche | Coût | Choix |
|---|---|---|---|
| A | Détection automatique de l'entité de pile sur l'appareil (RFXtrx : même appareil que l'entité `event` ; ZHA : appareil de l'IEEE) | faible, rien à reconfigurer ; pas de correction possible si elle se trompe | écartée |
| B | Champ « Pile » dans la sous-entrée télécommande et clavier, comme pour les capteurs, avec un écran de reconfiguration | ~2× A ; reconfiguration à écrire, délicate pour le code maître | **retenue par l'utilisateur** |

## Conception

### Configuration

- Sous-entrées `telecommande` et `clavier` : nouveau champ facultatif
  `entite_pile` (sélecteur `sensor` de classe `battery`, comme les capteurs).
- **Proposition automatique à la création** (mon choix) : si le champ est
  laissé vide, il est rempli avec l'entité de pile trouvée sur l'appareil
  (télécommande « événement » : appareil de l'entité `event` ;
  télécommande ZHA et clavier : appareil ZHA de l'IEEE, ou celui de
  l'entité `alarm_control_panel` du clavier). En reconfiguration, un champ
  vidé reste vide (choix explicite de ne pas suivre la pile).
- **Reconfiguration** des sous-entrées `telecommande` et `clavier` (elles
  n'en ont pas aujourd'hui) : même formulaire, prérempli. Pour le clavier,
  le code maître ZHA n'est jamais prérempli ; laissé vide, il garde sa
  valeur actuelle (mon choix : pas de moyen de l'effacer en 0.1.1). Le
  contrôle « code déjà utilisé par une personne » s'applique à un code
  maître saisi.
- Sous-entrées existantes sans `entite_pile` : lues comme « pas de pile »
  (aucune migration).

### Suivi

- `SuiviPiles` couvre tous les appareils qui ont une entité de pile :
  capteurs, télécommandes, claviers, identifiés par leur `subentry_id`.
- Il garde le **dernier niveau lu** de chaque appareil, pas seulement
  l'ensemble des piles faibles, et prévient la centrale à **chaque
  changement de niveau** pour que le panneau se mette à jour.
- Alerte, journal et événement `battery_low` inchangés dans leur forme ;
  le nom vient de la sous-entrée quel que soit son type.
  `battery_low` garde la clé `capteur` (compatibilité) et ajoute `appareil`
  (même identifiant). Une pile `binary_sensor` (ZHA) reste « faible / OK »,
  sans pourcentage.

### État public et panneau

- `etat_public` ajoute :
  - `telecommandes` : `{ident: nom}` des télécommandes et claviers ;
  - `piles` : `{ident: {"niveau": nombre | null, "faible": booléen}}` pour
    chaque appareil dont la pile a été lue ; absent = pas de pile ou pas
    encore lue.
  - `piles_faibles` couvre désormais tous les appareils.
- Carte « Capteurs » : niveau à droite du nom (« 🔋 10 % »), orange sous le
  seuil ; « Faible » / « OK » pour une pile binaire ; « — » sans pile.
- Nouvelle carte « Télécommandes et claviers », sous « Capteurs », même
  présentation, sans boutons Exclure / Réintégrer.

### Livraison

Version 0.1.1 ; branche `claude/piles-panneau`, PR, relecture Copilot en
français ; CHANGELOG et README mis à jour. Après fusion : reconfigurer les
trois télécommandes existantes pour leur attribuer leur pile.

## Laissé au développeur

Libellés exacts des formulaires (FR/EN), mise en page CSS de la nouvelle
carte, découpage interne de `SuiviPiles`.
