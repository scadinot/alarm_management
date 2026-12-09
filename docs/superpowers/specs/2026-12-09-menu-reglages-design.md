# Réglages de l'alarme en menu — conception courte

Validée par l'utilisateur le 09/12/2026.

## Intention

Les options de l'entrée (« Réglages de l'alarme ») tenaient en un seul formulaire de six sections repliables, long à parcourir. L'utilisateur veut le même fonctionnement que le « Menu de configuration » de son intégration Energy Management : un menu de pages.

## Approches

- **Menu, enregistrement final (retenue)** : chaque page revient au menu, les changements restent en attente, « Valider et enregistrer » écrit tout d'un coup. Même usage qu'Energy Management ; un seul rechargement de l'entrée.
- Menu, chaque page enregistre aussitôt : une page = un rechargement de l'entrée, ce qui n'est pas neutre (un rechargement pendant un délai d'entrée déclenche l'alarme). Écartée.

## Conception

- Menu `init` « Réglages de l'alarme » : Modes, Sirène, Surveillance, Automatismes, Alertes et téléphone, Rodage, Valider et enregistrer (étape `enregistrer`).
- Chaque page reprend exactement les champs de son ancienne section, pré-remplis avec les réglages en attente ; validée, elle revient au menu.
- La page Alertes et téléphone contrôle le webhook et le modèle d'informations à sa validation ; refusée, elle reste ouverte avec la saisie et rien n'est mis en attente.
- Un champ facultatif vidé est retiré, comme avant.
- Fermer sans valider ne change rien. Le format des options enregistrées ne change pas : pas de migration.
- Au passage : l'aide du mode rodage ne parle plus de « 0.1.0 ».

## Laissé à l'implémentation

Noms internes, découpage du code (un schéma et une fonction d'application par page).
