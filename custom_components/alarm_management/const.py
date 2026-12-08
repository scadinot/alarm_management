"""Constantes d'Alarm Management : domaine, clés de configuration, valeurs par défaut."""
from __future__ import annotations

from typing import Any

from .machine import Mode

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

# Clés des données de la sous-entrée « personne » (le nom est le titre).
CONF_CODE = "code"
CONF_CONTRAINTE = "contrainte"
CONF_ARRET_PERMIS = "arret_permis"
CONF_ENTITE_PERSONNE = "entite_personne"
CONF_NOTIFY = "notify"
CONF_TELEPHONE = "telephone"

# Clés des données de la sous-entrée « capteur » (le nom affiché est le titre).
CONF_ENTITE = "entite"
CONF_TYPE = "type"
CONF_MODES_CAPTEUR = "modes"
CONF_UTILISE_DELAI_SORTIE = "delai_sortie"
CONF_UTILISE_DELAI_ENTREE = "delai_entree"
CONF_DELAI_ENTREE_PROPRE = "delai_entree_propre"
CONF_TOUJOURS_ACTIF = "toujours_actif"
CONF_OUVERT_PERMIS = "ouvert_permis"
CONF_MARCHE_FERMETURE = "marche_fermeture"
CONF_EXCLUSION_AUTO = "exclusion_auto"
CONF_SI_INJOIGNABLE = "si_injoignable"
CONF_GROUPE = "groupe"
CONF_ENTITE_PILE = "entite_pile"
CONF_INCENDIE = "incendie"

# Classes d'entité qui font d'un capteur un détecteur d'incendie.
CLASSES_INCENDIE = frozenset({"smoke", "gas", "carbon_monoxide", "heat"})

# Clés des données de la sous-entrée « telecommande ».
CONF_SOURCE = "source"
CONF_ENTITE_EVENT = "entite_event"
CONF_IEEE = "ieee"
CONF_ACTIONS = "actions"
CONF_ARRET_AUTORISE = "arret_autorise"
CONF_ANCIENNE_CENTRALE = "ancienne_centrale"
SOURCE_EVENT = "event"
SOURCE_ZHA = "zha"
# Actions d'une télécommande, chacune associée à un bouton (vide = aucune).
ACTION_ARMED_AWAY = "armed_away"
ACTION_ARMED_NIGHT = "armed_night"
ACTION_DISARM = "disarm"
ACTION_PANIC = "panic"
ACTIONS_TELECOMMANDE = (ACTION_ARMED_AWAY, ACTION_ARMED_NIGHT, ACTION_DISARM, ACTION_PANIC)

# Clés des données de la sous-entrée « clavier » (CONF_IEEE en plus).
CONF_ENTITE_ZHA = "entite_zha"
# Code maître de ZHA : celui du clavier, pas celui d'une personne.
CONF_CODE_MAITRE_ZHA = "code_maitre_zha"

# Valeurs possibles de CONF_ACTION_NUIT.
ACTION_NUIT_PROPOSER = "proposer"
ACTION_NUIT_ARMER = "armer"

OPTIONS_PAR_DEFAUT: dict[str, Any] = {
    CONF_RODAGE: True,
    CONF_MODES: {
        Mode.ABSENT.value: {
            CONF_ACTIF: True,
            CONF_DELAI_SORTIE: 60,
            CONF_DELAI_ENTREE: 30,
            CONF_DUREE_SIRENE: 180,
        },
        Mode.NUIT.value: {
            CONF_ACTIF: True,
            CONF_DELAI_SORTIE: 0,
            CONF_DELAI_ENTREE: 30,
            CONF_DUREE_SIRENE: 180,
        },
        Mode.VACANCES.value: {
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
