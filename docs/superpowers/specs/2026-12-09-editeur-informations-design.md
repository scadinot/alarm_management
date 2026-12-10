# Éditeur du message d'informations — conception

Date : 2026-12-09. Branche : `claude/editeur-informations`. Précise la conception du lot 2 ([2026-12-08-lot2-alertes-design.md](2026-12-08-lot2-alertes-design.md)) pour le choix 5 du menu entrant.

## Intention

Le **message d'informations** est le texte lu à la personne qui appelle la maison et tape **5** au menu entrant (ha-sip-ng). Aujourd'hui, c'est un **modèle Jinja** saisi dans un champ de texte brut de la page « Alertes et téléphone » des réglages. Le message réel de l'utilisateur dit trois choses (charge des batteries, état des onduleurs, température du séjour) ; il fait une quinzaine de lignes de Jinja difficiles à relire et à modifier.

L'utilisateur veut **régler ce message sans écrire de Jinja**, dans le **panneau « Alarme »** de l'intégration, avec un **aperçu en direct** du texte qui sera lu, et **garder un mode expert** en Jinja pour ce qui sort du cadre.

## Buts, non-buts, anti-buts

**Buts**
- Composer le message par **lignes** : une entité (et, au besoin, un de ses attributs), une phrase avec `{valeur}`, des cas « si la valeur contient… », une phrase si la valeur est inconnue.
- Voir en direct, en éditant, le texte exact que le téléphone lira, calculé par le même code.
- Garder le **mode expert** (Jinja), avec le même aperçu.
- Le message actuel de l'utilisateur continue de fonctionner sans rien toucher après la mise à jour.

**Non-buts**
- Convertir un Jinja existant en lignes (impossible de façon sûre en général).
- Calculs, combinaisons de plusieurs entités dans une phrase, conditions numériques (« si > 50 ») : c'est le rôle du mode expert.
- Écoute audio de l'aperçu (synthèse vocale) : l'aperçu est le texte.
- Éditeur dans les formulaires de réglages de Home Assistant.

**Anti-buts** (échec même si « ça marche »)
- Un aperçu qui diffère de ce que le téléphone lit.
- Une mise à jour qui rend le message actuel muet ou différent.
- Un utilisateur non administrateur qui voit ou modifie l'éditeur.
- Une erreur dans une ligne qui fait échouer tout le message au téléphone.

## Approches considérées

1. **Lignes enregistrées telles quelles, texte calculé par l'intégration** — *retenue par l'utilisateur*. Une seule fonction Python compose le texte, pour le téléphone et pour l'aperçu ; les lignes se rouvrent et se modifient telles quelles.
2. Les lignes sont transformées en Jinja dans le navigateur et seul le Jinja est enregistré — écartée : on ne retrouve pas les lignes à partir du Jinja, il faudrait stocker les deux et les tenir d'accord.
3. Éditeur dans la page « Alertes et téléphone » des réglages — écartée : les formulaires de réglages de Home Assistant n'offrent ni liste de lignes modifiable ni aperçu en direct.

## Conception

### Données (options de l'entrée)

Deux nouvelles clés, à côté de `informations` (le Jinja, inchangé) :

| Clé | Type | Défaut | Rôle |
|---|---|---|---|
| `informations_mode` | `"lignes"` ou `"expert"` | `"lignes"` | Ce que le téléphone lit. |
| `informations_lignes` | liste de lignes | `[]` | Le message en lignes. |

Une **ligne** :

| Champ | Type | Obligatoire | Rôle |
|---|---|---|---|
| `entite` | identifiant d'entité | oui | Source de la valeur. |
| `attribut` | texte | non | Si renseigné, la valeur est cet attribut plutôt que l'état. |
| `decimales` | entier 0 à 3, ou absent | non | Si la valeur est un nombre : arrondie à ce nombre de décimales. Absent : nombre écrit tel quel. |
| `cas` | liste de `{contient: [textes], phrase}` | non | Le premier cas dont un des textes apparaît dans la valeur donne la phrase. |
| `phrase` | texte | oui | Phrase par défaut ; `{valeur}` y est remplacé par la valeur. |
| `si_inconnu` | texte | non | Phrase quand la valeur est inconnue ; vide : la ligne est omise. |

**Migration 1.2 → 1.3** (`async_migrate_entry`, `MINOR_VERSION = 3`) : `informations_mode` vaut `"expert"` si `informations` n'est pas vide, sinon `"lignes"` ; `informations_lignes` vaut `[]`. Ainsi le message actuel reste lu tel quel.

### Calcul du texte (nouveau module `informations.py`, pur et testé)

`composer(lignes, lire) -> str`, où `lire(entite, attribut)` rend la valeur brute ou `None` (entité ou attribut absents). Pour chaque ligne, dans l'ordre :

1. **Valeur inconnue** si `None`, `unknown`, `unavailable`, chaîne vide, ou si `decimales` est donné et que la valeur n'est pas un nombre → phrase `si_inconnu` (ligne omise si elle est vide).
2. **Mise en forme** : un nombre est arrondi selon `decimales` (0 → entier sans virgule), puis écrit **avec une virgule** (`20,5`) ; un texte reste tel quel.
3. **Cas** : le premier cas dont un texte de `contient` apparaît dans la valeur (sans tenir compte des majuscules) donne la phrase.
4. Sinon, la phrase par défaut.
5. `{valeur}` est remplacé par la valeur mise en forme ; aucune autre accolade n'est interprétée.

Les phrases obtenues sont jointes par une espace. Texte vide → « Aucune information configurée. » (`INFORMATIONS_ABSENTES`, existant).

Le texte ne passe jamais par le moteur de modèles : une phrase contenant `{{ }}` est lue telle quelle.

`Alerteur.texte_informations` choisit selon `informations_mode` : `lignes` → `composer` ; `expert` → le rendu Jinja actuel, inchangé (y compris « Informations indisponibles. » en cas d'erreur).

### Commandes du panneau (`websocket.py`, administrateur seulement)

- `alarm_management/informations` : rend `{mode, lignes, modele}` enregistrés.
- `alarm_management/apercu_informations` avec un brouillon `{mode, lignes, modele}` : rend `{texte, lignes: [{valeur, phrase}]}` — le texte complet, et pour chaque ligne sa valeur brute actuelle et la phrase retenue (l'éditeur les affiche sous chaque ligne). En mode expert, une erreur de modèle rend `{erreur}` avec le message de Home Assistant.
- `alarm_management/enregistrer_informations` avec `{mode, lignes, modele}` : valide (schéma ci-dessous ; en mode expert, modèle valide), écrit ces trois clés dans les options de l'entrée — les autres options sont recopiées sans changement — ce qui recharge l'intégration comme après les réglages.

Les commandes et réponses ne contiennent aucun code ni secret. Le schéma des lignes vérifie : 1 à 12 lignes ; `entite` au format `domaine.objet` ; `phrase` non vide ; textes limités à 300 caractères ; au plus 6 cas par ligne et 6 textes par cas. Une entité absente n'est **pas** refusée (elle peut revenir) ; l'aperçu la montre « inconnue ».

### Carte du panneau

Une carte **« Informations (touche 5) »**, visible seulement pour un administrateur (`_estAdmin()`), placée après le Journal : hors de la zone que le panneau redessine à chaque changement d'état, pour ne pas perdre la saisie.

- **Repliée** : le texte qui serait lu maintenant, et un bouton **Modifier**.
- **Ouverte** : un choix **Lignes / Expert**, l'éditeur du mode choisi, l'**aperçu** en dessous, et les boutons **Enregistrer** et **Annuler**.
  - **Lignes** : une fiche par ligne (entité avec liste de choix des entités, attribut avec liste des attributs de l'entité, décimales, phrase, « Si inconnu », cas avec **+ Ajouter un cas**), boutons monter, descendre, supprimer ; **+ Ajouter une ligne**. Sous chaque fiche : « Valeur actuelle : … → phrase lue ».
  - **Expert** : une grande zone de texte en police à chasse fixe avec le Jinja.
  - L'aperçu se recalcule à chaque modification, après une courte pause (environ 0,4 s).
- Passer d'un mode à l'autre ne perd pas le contenu de l'autre : les deux sont enregistrés, seul le mode choisi est lu.

### Réglages

Le champ Jinja de la page « Alertes et téléphone » reste, renommé **« Message d'informations (mode expert) »**, avec une aide qui dit qu'il n'est lu qu'en mode expert et renvoie à la carte du panneau. Le mode et les lignes ne sont réglables que dans le panneau.

### Documentation

README (section du menu entrant et page « Alertes et téléphone »), CHANGELOG, et l'exemple de l'ancien menu refait en trois lignes — avec des entités d'exemple génériques.

## Décisions prises en rédigeant (à vérifier)

- **Mode explicite** : un choix Lignes / Expert enregistré (`informations_mode`), plutôt que « le Jinja est lu s'il est rempli ». Sinon, des lignes neuves resteraient muettes tant que l'ancien Jinja n'est pas effacé.
- **Réglages ouverts pendant un enregistrement du panneau** : l'étape « Valider et enregistrer » des réglages relit `informations_mode` et `informations_lignes` dans l'entrée au moment d'écrire ; ouvrir les réglages, enregistrer dans le panneau, puis valider les réglages ne remet pas les anciennes lignes (testé). Les deux clés entrent dans `OPTIONS_PAR_DEFAUT`.
- **Migration** : l'étape 1.3 vient après l'étape 1.2 (une entrée en 1.1 reçoit d'abord les défauts 1.2) ; le mode est déduit du `informations` de l'entrée elle-même. `MINOR_VERSION = 3`.
- **Cas limites de `composer`** : une valeur liste, dictionnaire ou booléen devient son texte ; un nombre sans `decimales` est quand même écrit avec une virgule ; les cas « contient » cherchent dans la valeur mise en forme (celle que montre l'aperçu) ; si toutes les lignes sont omises, le texte est « Informations indisponibles. » (et non « Aucune information configurée. », réservé à l'absence de lignes).
- **Aperçu tolérant** : `apercu_informations` accepte un brouillon en cours de frappe (phrase vide, entité incomplète) et signale le problème sur la ligne concernée (`erreur` par ligne) ; seule `enregistrer_informations` applique le schéma strict. Une ligne omise a `phrase: null` dans l'aperçu.
- **Liste des entités** : triée par identifiant, filtrée par la saisie du navigateur (`<datalist>`).
- **Version** : sortie en **0.2.2** ; les SMS OVH passent en 0.2.3.

## Laissé au constructeur

- Le détail visuel de la carte, dans le style des cartes existantes du panneau (JavaScript sans bibliothèque, comme le reste du panneau).
- La liste de choix des entités : `<datalist>` à partir des états connus du panneau (identifiant et nom) ; pas de dépendance aux composants internes de Home Assistant.
- Le découpage des tests.
