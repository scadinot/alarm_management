"""Constantes d'Alarm Management : domaine, clés de configuration, valeurs par défaut."""
from __future__ import annotations

from typing import Any

DOMAIN = "alarm_management"
TITRE = "Alarme"

# Clés des options de l'entrée principale.
CONF_RODAGE = "rodage"
CONF_MODES = "modes"
CONF_SIRENES = "sirenes"
CONF_DUREE_PANIQUE = "duree_panique"
CONF_SUPERVISION = "supervision_minutes"
CONF_SEUIL_PILE = "seuil_pile"
CONF_FENETRE_GROUPE = "fenetre_groupe"
CONF_PROPOSER_DEPART = "proposer_au_depart"
CONF_MARCHE_AUTO = "marche_auto_minutes"
CONF_HEURE_NUIT = "heure_nuit"
CONF_ACTION_NUIT = "action_nuit"

# Clés internes de chaque mode.
CONF_ACTIF = "actif"
CONF_DELAI_SORTIE = "delai_sortie"
CONF_DELAI_ENTREE = "delai_entree"
CONF_DUREE_SIRENE = "duree_sirene"

# Types de sous-entrée.
SOUS_ENTREE_PERSONNE = "personne"
SOUS_ENTREE_CAPTEUR = "capteur"
SOUS_ENTREE_TELECOMMANDE = "telecommande"
SOUS_ENTREE_CLAVIER = "clavier"

# Valeurs possibles de CONF_ACTION_NUIT.
ACTION_NUIT_PROPOSER = "proposer"
ACTION_NUIT_ARMER = "armer"

OPTIONS_PAR_DEFAUT: dict[str, Any] = {
    CONF_RODAGE: True,
    CONF_MODES: {
        "armed_away": {
            CONF_ACTIF: True,
            CONF_DELAI_SORTIE: 60,
            CONF_DELAI_ENTREE: 30,
            CONF_DUREE_SIRENE: 180,
        },
        "armed_night": {
            CONF_ACTIF: True,
            CONF_DELAI_SORTIE: 0,
            CONF_DELAI_ENTREE: 30,
            CONF_DUREE_SIRENE: 180,
        },
        "armed_vacation": {
            CONF_ACTIF: True,
            CONF_DELAI_SORTIE: 60,
            CONF_DELAI_ENTREE: 30,
            CONF_DUREE_SIRENE: 180,
        },
    },
    CONF_SIRENES: [],
    CONF_DUREE_PANIQUE: 180,
    CONF_SUPERVISION: 15,
    CONF_SEUIL_PILE: 20,
    CONF_FENETRE_GROUPE: 60,
    CONF_PROPOSER_DEPART: True,
    CONF_MARCHE_AUTO: 0,
    CONF_HEURE_NUIT: None,
    CONF_ACTION_NUIT: ACTION_NUIT_PROPOSER,
}
