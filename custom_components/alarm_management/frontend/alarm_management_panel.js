// Panneau Alarme : état de la centrale, marche et arrêt, capteurs, journal.
// Web Component sans dépendance. Il n'affiche que ce que renvoient les
// commandes WebSocket `alarm_management/*` ; le code tapé n'est jamais écrit
// dans la page et il est effacé dès l'envoi de la commande.
(() => {
'use strict';

if (customElements.get('alarm-management-panel')) return;

const ETATS = {
  disarmed: { nom: 'Arrêtée', teinte: 'var(--success-color, #43a047)' },
  arming: { nom: 'Mise en marche', teinte: 'var(--warning-color, #ffa600)' },
  armed_away: { nom: 'En marche', teinte: 'var(--primary-color, #03a9f4)' },
  armed_night: { nom: 'En marche', teinte: 'var(--primary-color, #03a9f4)' },
  armed_vacation: { nom: 'En marche', teinte: 'var(--primary-color, #03a9f4)' },
  pending: { nom: "Délai d'entrée", teinte: 'var(--warning-color, #ffa600)' },
  triggered: { nom: 'Déclenchée', teinte: 'var(--error-color, #db4437)' },
};
const MODES = { armed_away: 'Absent', armed_night: 'Nuit', armed_vacation: 'Vacances' };
const TYPES = {
  mode: 'Marche et arrêt', alerte: 'Alertes', notification: 'Notifications', appel: 'Appels', capteur: 'Capteurs', code: 'Codes',
  sirene: 'Sirène', maintenance: 'Maintenance', systeme: 'Système',
};
const CHAINE = { true: 'opérationnelle', false: 'en défaut', null: 'non vérifiable' };
const ISSUES = {
  acquitte: 'acquitté', sans_touche: 'terminé sans touche 1', sans_reponse: 'pas de réponse', echec: 'échec',
};
const LIMITE_JOURNAL = 100;
const CODE_MAX = 12;
// Un code tapé puis laissé là est effacé au bout de 30 s.
const OUBLI_CODE_MS = 30 * 1000;
// Centrale absente (entrée déchargée) : nouvel essai d'abonnement.
const RELANCE_MS = 10 * 1000;
// Centrale absente un instant (rechargement de l'intégration, par exemple après
// « Enregistrer ») : le contenu garde sa hauteur, la page ne remonte pas en haut.
const GARDE_HAUTEUR_MS = 15 * 1000;
// Carte d'informations fermée : le texte lu maintenant est recalculé chaque minute.
const RAFRAICHIR_INFOS_MS = 60 * 1000;
// Message d'informations (touche 5) : limites du schéma de l'intégration.
const MAX_LIGNES = 12;
const MAX_CAS = 6;
const MAX_TEXTE = 300;
const ERREURS_LIGNE = {
  entite_invalide: 'Entité à choisir (forme domaine.objet).',
  phrase_vide: 'Phrase à écrire.',
  ligne_invalide: 'Ligne invalide.',
};

/* ------------------------------------------------------------- formats */

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const texteErreur = (e) => (e && (e.message || e.code)) || String(e);
const ligneVide = () => ({ entite: '', attribut: '', decimales: '', phrase: '', si_inconnu: '', cas: [] });

/* ---------------------------------------------------------------- style */

const STYLE = `
  :host { display: block; min-height: 100%; box-sizing: border-box;
    color: var(--primary-text-color); background: var(--primary-background-color);
    font-family: var(--paper-font-body1_-_font-family, inherit); font-size: 14px; }
  * { box-sizing: border-box; }
  .barre { display: flex; align-items: center; gap: 8px; height: 56px; padding: 0 12px;
    background: var(--app-header-background-color, var(--card-background-color));
    color: var(--app-header-text-color, var(--primary-text-color));
    border-bottom: 1px solid var(--divider-color); font-size: 20px; }
  main { max-width: 1100px; margin: 0 auto; padding: 24px; display: flex; flex-direction: column; gap: 20px; }
  .colonnes { display: flex; flex-wrap: wrap; gap: 20px; align-items: flex-start; }
  .colonnes > .carte, .colonnes > .colonne { flex: 1 1 380px; }
  .colonne { display: flex; flex-direction: column; gap: 20px; min-width: 0; }
  .carte { background: var(--card-background-color); border: 1px solid var(--divider-color);
    border-radius: var(--ha-card-border-radius, 12px); padding: 20px; min-width: 0; }
  h2 { margin: 0 0 12px; font-size: 16px; font-weight: 500; }
  .entete-carte { display: flex; justify-content: space-between; align-items: baseline; gap: 12px; flex-wrap: wrap; }
  .discret { font-size: 13px; color: var(--secondary-text-color); }
  .etat { border-left: 8px solid var(--teinte); }
  .etat-nom { margin: 0; font-size: 34px; font-weight: 400; line-height: 1.2; }
  .etat-nom strong { font-weight: 700; color: var(--teinte); }
  .delai { margin: 8px 0 0; font-size: 22px; font-variant-numeric: tabular-nums; }
  .ligne-etat { margin: 6px 0 0; color: var(--secondary-text-color); }
  .rodage { display: inline-block; margin-top: 10px; padding: 4px 10px; border-radius: 12px;
    background: rgba(255,166,0,0.16); color: var(--primary-text-color); font-size: 13px; }
  .boutons { display: flex; flex-wrap: wrap; gap: 8px; }
  button.action { min-height: 44px; padding: 0 18px; border-radius: 22px; cursor: pointer; font: inherit; font-weight: 500;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  button.principal { background: var(--primary-color); border-color: var(--primary-color);
    color: var(--text-primary-color, #fff); }
  button.danger { background: var(--error-color, #db4437); border-color: var(--error-color, #db4437);
    color: var(--text-primary-color, #fff); }
  button:disabled { opacity: 0.5; cursor: default; }
  .pave { display: flex; flex-direction: column; gap: 10px; max-width: 300px; }
  .code { min-height: 48px; padding: 10px 14px; border: 1px solid var(--divider-color); border-radius: 8px;
    font-size: 24px; letter-spacing: 6px; text-align: center; background: var(--primary-background-color); }
  .code:focus { outline: 2px solid var(--primary-color); outline-offset: 1px; }
  .code .vide { font-size: 14px; letter-spacing: normal; color: var(--secondary-text-color); }
  .touches { display: grid; grid-template-columns: repeat(3, 1fr); gap: 8px; }
  .touches button { min-height: 52px; border-radius: 8px; border: 1px solid var(--divider-color); cursor: pointer;
    font: inherit; font-size: 20px; background: var(--card-background-color); color: var(--primary-text-color); }
  .alerte { border-left: 8px solid var(--error-color, #db4437); }
  .alerte p { margin: 6px 0 0; }
  .alerte ul { margin: 6px 0 0; padding-left: 20px; }
  .alerte input[type=password] { min-height: 40px; padding: 0 10px; border-radius: 8px; font: inherit;
    border: 1px solid var(--divider-color); background: var(--primary-background-color); color: var(--primary-text-color); }
  .alerte .boutons { margin-top: 10px; align-items: center; }
  .avis { margin: 0; padding: 10px 14px; border-radius: 8px; line-height: 1.4; }
  .avis.erreur { background: rgba(219,68,55,0.12); border-left: 4px solid var(--error-color, #db4437); }
  .avis.ok { background: rgba(67,160,71,0.12); border-left: 4px solid var(--success-color, #43a047); }
  .avis .boutons { margin-top: 8px; }
  ul.capteurs { list-style: none; margin: 0; padding: 0; }
  ul.capteurs li { display: flex; align-items: center; gap: 8px; flex-wrap: wrap; padding: 8px 0;
    border-bottom: 1px solid var(--divider-color); }
  ul.capteurs li:last-child { border-bottom: 0; }
  .nom { flex: 1 1 140px; font-weight: 500; }
  .marque { padding: 2px 8px; border-radius: 10px; font-size: 12px; white-space: nowrap; }
  .m-ouvert { background: rgba(255,166,0,0.2); }
  .m-exclu { background: rgba(127,127,127,0.2); }
  .m-injoignable { background: rgba(219,68,55,0.18); }
  .m-pile { background: rgba(255,166,0,0.2); }
  .m-ferme { color: var(--secondary-text-color); }
  button.petit { min-height: 32px; padding: 0 12px; border-radius: 16px; cursor: pointer; font: inherit; font-size: 13px;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  select { min-height: 36px; padding: 0 8px; border-radius: 8px; font: inherit;
    border: 1px solid var(--divider-color); background: var(--card-background-color); color: var(--primary-text-color); }
  table { width: 100%; border-collapse: collapse; }
  th, td { text-align: left; padding: 8px 6px; border-bottom: 1px solid var(--divider-color); vertical-align: top; }
  th { font-weight: 500; color: var(--secondary-text-color); font-size: 13px; }
  td.quand { white-space: nowrap; font-variant-numeric: tabular-nums; color: var(--secondary-text-color); }
  .muet { color: var(--secondary-text-color); }
  .contenu { display: flex; flex-direction: column; gap: 20px; }
  .zone-informations:empty { display: none; }
  .informations h3 { margin: 16px 0 8px; font-size: 14px; font-weight: 500; }
  .informations input[type=text], .informations textarea { width: 100%; min-height: 36px; padding: 6px 10px;
    border-radius: 8px; font: inherit; border: 1px solid var(--divider-color);
    background: var(--primary-background-color); color: var(--primary-text-color); }
  .informations label { display: flex; flex-direction: column; gap: 4px; font-size: 13px; }
  .informations label.choix { flex-direction: row; align-items: center; gap: 6px; font-size: 14px; }
  .informations .modes { display: flex; gap: 16px; border: 0; margin: 0 0 12px; padding: 0; }
  .informations textarea.modele { min-height: 220px; font-family: var(--code-font-family, monospace); font-size: 13px; }
  .fiche { margin: 0 0 12px; padding: 12px; border: 1px solid var(--divider-color); border-radius: 8px; }
  .fiche legend { padding: 0 6px; font-weight: 500; }
  .champs { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; }
  .champs .large { grid-column: 1 / -1; }
  .un-cas { display: grid; grid-template-columns: repeat(auto-fit, minmax(180px, 1fr)); gap: 10px; align-items: end;
    margin-top: 10px; padding-top: 10px; border-top: 1px dashed var(--divider-color); }
  .fiche .boutons { margin-top: 10px; }
  .valeur-ligne { margin: 10px 0 0; }
  .apercu { margin: 0; padding: 10px 14px; border-radius: 8px; background: var(--primary-background-color);
    line-height: 1.5; white-space: pre-wrap; }
  .apercu.erreur { color: var(--error-color, #db4437); }
  .informations .avis { margin-top: 12px; }
  .editeur-infos { margin: 0; padding: 0; border: 0; min-width: 0; }
  .editeur-infos > .boutons { margin-top: 16px; }
  @media (max-width: 600px) {
    main { padding: 12px; }
    .etat-nom { font-size: 28px; }
    td.par { display: none; }
  }
`;

/* -------------------------------------------------------------- panneau */

class AlarmManagementPanel extends HTMLElement {
  constructor() {
    super();
    this.attachShadow({ mode: 'open' });
    this._hass = null;
    this._connecte = false;
    this._etat = null; // dernier état reçu (etat_public + modes_actifs)
    this._recu = 0; // instant de réception, pour le compte à rebours local
    this._indispo = null; // abonnement refusé (centrale absente)
    this._journal = null;
    this._erreurJournal = null;
    this._filtre = '';
    this._code = ''; // jamais dans la page : seul le nombre de chiffres est affiché
    this._oubli = null;
    this._avis = null; // { type: 'ok' | 'erreur', texte }
    this._avisAlerte = null; // erreur d'acquittement, affichée dans la carte d'alerte
    this._oubliAlerte = null; // le code d'acquittement est vidé après OUBLI_CODE_MS
    this._forcer = null; // mode refusé pour capteurs ouverts, proposé en marche forcée
    this._occupe = false;
    this._jetonAbo = 0;
    this._jetonJournal = 0;
    this._desabonner = null;
    this._relance = null;
    this._gardeHauteur = null; // fin du maintien de la hauteur du contenu
    // Message d'informations (administrateur) : copie enregistrée, brouillon de la
    // carte ouverte (champs tels que saisis), aperçu et avis propres à la carte.
    this._infosDemandees = false;
    this._infosEnregistrees = null;
    this._infos = null; // brouillon, seulement quand la carte est ouverte
    this._chargementInfos = false;
    this._infosEnErreur = null; // lecture du message enregistré impossible
    this._enregistrement = false;
    this._avisInfos = null;
    this._apercu = null; // { texte } ou { erreur }
    this._resultatsLignes = new WeakMap(); // ligne du brouillon -> { valeur, phrase, erreur }
    this._attenteApercu = null;
    this._minuterieInfos = null; // recalcul du texte lu maintenant, carte fermée
    this._jetonInfos = 0;
    this._jetonApercu = 0;
    // Reconnexion à HA : l'ancien abonnement est mort avec l'ancienne connexion. Son
    // désabonnement n'est pas envoyé (l'identifiant peut appartenir à un autre
    // abonnement de la nouvelle connexion) ; il est oublié, puis refait.
    this._surPret = () => { this._desabonner = null; this._lacher(); this._abonner(); };
    this.shadowRoot.addEventListener('click', (ev) => this._surClic(ev));
    this.shadowRoot.addEventListener('change', (ev) => this._surChangement(ev));
    this.shadowRoot.addEventListener('input', (ev) => this._surSaisie(ev));
    this.shadowRoot.addEventListener('keydown', (ev) => this._surTouche(ev));
  }

  set hass(hass) {
    const premier = !this._hass;
    this._hass = hass;
    const menu = this.shadowRoot.querySelector && this.shadowRoot.querySelector('ha-menu-button');
    if (menu) menu.hass = hass;
    if (premier) {
      this._rendre();
      this._abonner();
    }
    // Carte d'informations : texte lu maintenant, demandé une fois (pas à chaque état).
    if (!this._infosDemandees && this._estAdmin()) {
      this._infosDemandees = true;
      this._lireInformations(false);
    }
  }
  get hass() { return this._hass; }
  _estAdmin() { return !!(this._hass && this._hass.user && this._hass.user.is_admin); }
  set narrow(v) {
    this._narrow = !!v;
    this.toggleAttribute('narrow', !!v);
    const menu = this.shadowRoot.querySelector && this.shadowRoot.querySelector('ha-menu-button');
    if (menu) menu.narrow = !!v;
  }
  set panel(v) { this._panel = v; }
  set route(v) { this._route = v; }

  connectedCallback() {
    this._connecte = true;
    this._minuterie = setInterval(() => this._decompter(), 1000);
    this._abonner();
    // Retour sur le panneau : carte ouverte, l'aperçu annulé au départ est refait ;
    // carte fermée, le message enregistré est relu (il a pu changer entre-temps).
    if (this._infosDemandees && this._estAdmin()) {
      if (this._infos) this._demanderApercu();
      else if (!this._chargementInfos) this._lireInformations(false);
    }
    clearInterval(this._minuterieInfos);
    this._minuterieInfos = setInterval(() => this._rafraichirInformations(), RAFRAICHIR_INFOS_MS);
  }

  disconnectedCallback() {
    this._connecte = false;
    clearInterval(this._minuterie);
    this._lacher();
    this._oublierCode();
    this._oublierCodeAlerte();
    clearTimeout(this._attenteApercu);
    this._attenteApercu = null;
    clearInterval(this._minuterieInfos);
    this._minuterieInfos = null;
    this._relacherHauteur();
  }

  /* --------------------------------------------------------- données */

  // Abonnement à l'état ; HA le renvoie tout de suite puis à chaque changement.
  // Le rechargement de l'entrée est suivi par le serveur ; une reconnexion à HA
  // refait l'abonnement ici (événement `ready`), d'où `resubscribe: false`.
  async _abonner() {
    if (!this._hass || !this._connecte || this._desabonner || this._enCours) return;
    const connexion = this._hass.connection;
    if (connexion !== this._connexion) {
      if (this._connexion) this._connexion.removeEventListener('ready', this._surPret);
      this._connexion = connexion;
      connexion.addEventListener('ready', this._surPret);
    }
    const jeton = ++this._jetonAbo;
    this._enCours = true;
    try {
      const desabonner = await connexion.subscribeMessage(
        (etat) => this._surEtat(etat), { type: 'alarm_management/abonner' }, { resubscribe: false });
      if (jeton !== this._jetonAbo) { this._fermer(desabonner); return; }
      this._desabonner = desabonner;
      this._indispo = null;
    } catch (e) {
      if (jeton !== this._jetonAbo) return;
      this._indispo = texteErreur(e);
      this._rendre();
      clearTimeout(this._relance);
      this._relance = setTimeout(() => this._abonner(), RELANCE_MS);
    } finally {
      if (jeton === this._jetonAbo) this._enCours = false;
    }
  }

  _lacher() {
    this._jetonAbo += 1;
    this._enCours = false;
    clearTimeout(this._relance);
    if (this._desabonner) this._fermer(this._desabonner);
    this._desabonner = null;
    if (!this._connecte && this._connexion) {
      this._connexion.removeEventListener('ready', this._surPret);
      this._connexion = null;
    }
  }

  _fermer(desabonner) {
    try {
      const r = desabonner();
      if (r && r.catch) r.catch(() => {});
    } catch (e) { /* connexion déjà fermée */ }
  }

  _surEtat(etat) {
    if (etat && etat.disponible === false) {
      // Entrée déchargée ou en erreur : plus rien ne surveille. L'ancien état et
      // les commandes disparaissent jusqu'au prochain état complet.
      this._etat = null;
      this._indispo = "l'intégration est arrêtée ou en erreur";
      this._avis = null;
      this._forcer = null;
      this._oublierCode();
      this._rendre();
      this._rendreBlocage();
      return;
    }
    this._etat = etat;
    this._recu = Date.now();
    this._indispo = null;
    this._rendre();
    this._rendreBlocage();
    this._chargerJournal();
    // Message d'informations illisible au chargement (centrale absente) : relu
    // quand la centrale revient.
    if (this._infosEnErreur && !this._infos && !this._chargementInfos) this._lireInformations(false);
  }

  async _chargerJournal() {
    if (!this._hass) return;
    const jeton = ++this._jetonJournal;
    const msg = { type: 'alarm_management/journal', limite: LIMITE_JOURNAL };
    if (this._filtre) msg.types = [this._filtre];
    try {
      const lignes = await this._hass.callWS(msg);
      if (jeton !== this._jetonJournal) return;
      this._journal = lignes;
      this._erreurJournal = null;
    } catch (e) {
      if (jeton !== this._jetonJournal) return;
      this._erreurJournal = texteErreur(e);
    }
    this._rendreJournal();
  }

  /* --------------------------------------------------------- commandes */

  async _commande(msg, succes) {
    if (this._occupe) return;
    this._occupe = true;
    this._avis = null;
    this._rendre();
    try {
      await this._hass.callWS(msg);
      this._avis = { type: 'ok', texte: succes };
      this._forcer = null;
    } catch (e) {
      this._avis = { type: 'erreur', texte: texteErreur(e) };
      this._forcer = e && e.code === 'capteurs_ouverts' && msg.type === 'alarm_management/armer' && !msg.forcer
        ? msg.mode : null;
    }
    this._occupe = false;
    this._rendre();
    this._chargerJournal();
  }

  _armer(mode, forcer) {
    if (this._occupe) return; // le code tapé reste pour la commande suivante
    // Le code (facultatif pour la marche) désigne son auteur ; il est effacé avant l'envoi.
    const code = this._prendreCode();
    const msg = { type: 'alarm_management/armer', mode, forcer: !!forcer };
    if (code) msg.code = code;
    this._commande(msg, `Mise en marche ${MODES[mode] || mode} demandée.`);
  }

  _desarmer() {
    if (this._occupe) return;
    if (!this._code) {
      this._avis = { type: 'erreur', texte: "Tapez le code pour l'arrêt." };
      this._rendre();
      return;
    }
    const code = this._prendreCode();
    this._commande({ type: 'alarm_management/desarmer', code }, 'Alarme arrêtée.');
  }

  // Acquittement : le code du champ est lu, le champ est vidé aussitôt ; rien n'est gardé.
  // Une erreur s'affiche dans la carte d'alerte ; le succès (la carte disparaît
  // quand plus rien n'est ouvert) avec les autres avis.
  async _acquitter() {
    if (this._occupe) return;
    const champ = this.shadowRoot.querySelector('.code-alerte');
    const code = champ ? champ.value : '';
    this._oublierCodeAlerte();
    if (!code) {
      this._avisAlerte = { type: 'erreur', texte: "Tapez le code pour l'acquittement." };
      this._rendre();
      return;
    }
    this._occupe = true;
    this._avis = null;
    this._avisAlerte = null;
    this._rendre();
    try {
      const r = await this._hass.callWS({ type: 'alarm_management/acquitter', code });
      if (r && r.ok) this._avis = { type: 'ok', texte: 'Alerte acquittée.' };
      else this._avisAlerte = { type: 'erreur', texte: 'Aucune alerte à acquitter.' };
    } catch (e) {
      this._avisAlerte = { type: 'erreur', texte: texteErreur(e) };
    }
    this._occupe = false;
    this._rendre();
    this._chargerJournal();
  }

  // Champ du code d'acquittement vidé (et son minuteur d'oubli annulé).
  _oublierCodeAlerte() {
    clearTimeout(this._oubliAlerte);
    this._oubliAlerte = null;
    const champ = this.shadowRoot.querySelector('.code-alerte');
    if (champ) champ.value = '';
  }

  // Essai de la chaîne : refusé (essai en cours, personne joignable) quand ok est faux.
  async _essaiChaine() {
    if (this._occupe) return;
    this._occupe = true;
    this._avis = null;
    this._rendre();
    try {
      const r = await this._hass.callWS({ type: 'alarm_management/essai_chaine' });
      this._avis = r && r.ok
        ? { type: 'ok', texte: "Essai de la chaîne d'alerte demandé." }
        : { type: 'erreur', texte: 'Essai refusé : un essai est déjà en cours, ou personne n’est joignable au premier rang.' };
    } catch (e) {
      this._avis = { type: 'erreur', texte: texteErreur(e) };
    }
    this._occupe = false;
    this._rendre();
    this._chargerJournal();
  }

  _prendreCode() {
    const code = this._code;
    this._oublierCode();
    return code;
  }

  _oublierCode() {
    this._code = '';
    clearTimeout(this._oubli);
    this._oubli = null;
  }

  _taper(chiffre) {
    if (this._code.length >= CODE_MAX) return;
    this._code += chiffre;
    clearTimeout(this._oubli);
    this._oubli = setTimeout(() => { this._oublierCode(); this._rendreCode(); }, OUBLI_CODE_MS);
    this._rendreCode();
  }

  _effacer() {
    this._code = this._code.slice(0, -1);
    if (!this._code) this._oublierCode();
    this._rendreCode();
  }

  /* ------------------------------------------- message d'informations */

  // Brouillon : les champs tels que saisis (décimales et « contient » en texte).
  _versBrouillon(infos) {
    const texte = (v) => (typeof v === 'string' ? v : '');
    const objet = (v) => (v && typeof v === 'object' ? v : {});
    const i = objet(infos);
    return {
      mode: i.mode === 'expert' ? 'expert' : 'lignes',
      modele: texte(i.modele),
      lignes: (Array.isArray(i.lignes) ? i.lignes : []).map((x) => {
        const l = objet(x);
        return {
          entite: texte(l.entite),
          attribut: texte(l.attribut),
          decimales: Number.isInteger(l.decimales) ? String(l.decimales) : '',
          phrase: texte(l.phrase),
          si_inconnu: texte(l.si_inconnu),
          cas: (Array.isArray(l.cas) ? l.cas : []).map((y) => {
            const c = objet(y);
            return { contient: (Array.isArray(c.contient) ? c.contient : []).map(texte).join(', '), phrase: texte(c.phrase) };
          }),
        };
      }),
    };
  }

  // Brouillon vers la commande (aperçu et enregistrement) : champs facultatifs
  // envoyés seulement s'ils sont remplis ; toutes les lignes, dans l'ordre, pour
  // que la réponse de l'aperçu corresponde ligne à ligne.
  _versCommande(brouillon) {
    return {
      mode: brouillon.mode,
      modele: brouillon.modele,
      lignes: brouillon.lignes.map((l) => {
        const ligne = { entite: l.entite.trim(), phrase: l.phrase };
        if (l.attribut.trim()) ligne.attribut = l.attribut.trim();
        if (/^[0-3]$/.test(l.decimales)) ligne.decimales = Number(l.decimales);
        // Un cas laissé entièrement vide n'est pas envoyé.
        const cas = l.cas
          .map((c) => ({ contient: c.contient.split(',').map((t) => t.trim()).filter(Boolean), phrase: c.phrase }))
          .filter((c) => c.contient.length || c.phrase.trim());
        if (cas.length) ligne.cas = cas;
        if (l.si_inconnu.trim()) ligne.si_inconnu = l.si_inconnu;
        return ligne;
      }),
    };
  }

  // Lecture du message enregistré ; `ouvrir` : la carte s'ouvre ensuite sur un
  // brouillon. Le texte lu maintenant est recalculé dans les deux cas.
  async _lireInformations(ouvrir) {
    if (!this._hass || !this._estAdmin()) return;
    const jeton = ++this._jetonInfos;
    this._chargementInfos = true;
    this._rendreInformations();
    let lu = null;
    try {
      lu = await this._hass.callWS({ type: 'alarm_management/informations' });
    } catch (e) {
      if (jeton !== this._jetonInfos) return;
      this._infosEnErreur = texteErreur(e);
    }
    if (jeton !== this._jetonInfos) return;
    this._chargementInfos = false;
    if (lu) {
      this._infosEnErreur = null;
      this._infosEnregistrees = this._versBrouillon(lu);
      if (ouvrir) this._infos = this._versBrouillon(lu);
    }
    this._rendreInformations(this._infos ? '[data-champ="mode"]:checked' : null);
    this._calculerApercu();
  }

  _ouvrirInformations() {
    if (this._infos || this._chargementInfos) return;
    this._avisInfos = null;
    this._lireInformations(true);
  }

  // Annuler : le brouillon est abandonné, le texte enregistré revient.
  _fermerInformations() {
    if (this._enregistrement) return;
    this._infos = null;
    this._avisInfos = null;
    this._apercu = null; // l'aperçu du brouillon n'est pas montré comme texte enregistré
    this._rendreInformations('[data-action="infos-modifier"]');
    this._calculerApercu();
  }

  // Minuterie du panneau affiché : carte fermée, le texte lu maintenant suit les
  // valeurs des entités sans geste de l'utilisateur.
  _rafraichirInformations() {
    if (!this._infos && !this._chargementInfos && this._infosEnregistrees) this._calculerApercu();
  }

  // « Enregistrer » recharge l'intégration (sirène coupée, appel raccroché) :
  // impossible tant qu'une alerte est ouverte, que l'alarme est déclenchée ou
  // qu'un délai d'entrée court.
  _enregistrementBloque() {
    const e = this._etat;
    return !!(e && ((e.alertes || []).length || e.etat === 'triggered' || e.etat === 'pending'));
  }

  // Aperçu après une courte pause : une frappe rapide ne fait qu'une demande.
  _demanderApercu() {
    clearTimeout(this._attenteApercu);
    this._attenteApercu = setTimeout(() => {
      this._attenteApercu = null;
      this._calculerApercu();
    }, 400);
  }

  async _calculerApercu() {
    clearTimeout(this._attenteApercu);
    this._attenteApercu = null;
    const brouillon = this._infos || this._infosEnregistrees;
    if (!this._hass || !this._estAdmin() || !brouillon) return;
    const jeton = ++this._jetonApercu;
    const lignes = brouillon.lignes.slice(); // résultats rattachés aux lignes, pas aux positions
    let apercu;
    const resultats = new WeakMap();
    try {
      const r = await this._hass.callWS({ type: 'alarm_management/apercu_informations', ...this._versCommande(brouillon) });
      if (r && r.erreur != null) apercu = { erreur: `Erreur du modèle : ${r.erreur}` };
      else apercu = { texte: r && r.texte != null ? String(r.texte) : '' };
      ((r && Array.isArray(r.lignes)) ? r.lignes : []).forEach((res, k) => {
        if (lignes[k] && res && typeof res === 'object') resultats.set(lignes[k], res);
      });
    } catch (e) {
      apercu = { erreur: `Aperçu indisponible : ${texteErreur(e)}` };
    }
    if (jeton !== this._jetonApercu) return;
    this._apercu = apercu;
    this._resultatsLignes = resultats;
    this._rendreApercu();
  }

  async _enregistrerInformations() {
    if (!this._infos || this._enregistrement || !this._estAdmin() || this._enregistrementBloque()) return;
    clearTimeout(this._attenteApercu);
    this._attenteApercu = null;
    const commande = this._versCommande(this._infos);
    this._enregistrement = true;
    this._avisInfos = null;
    this._rendreInformations();
    let copie = null;
    try {
      const enregistre = await this._hass.callWS({ type: 'alarm_management/enregistrer_informations', ...commande });
      // Copie locale : le triplet que le serveur a réellement enregistré (le
      // contenu invalide de l'autre mode n'est pas écrit, l'ancien reste).
      copie = this._versBrouillon(enregistre);
    } catch (e) {
      // Message du serveur, en français, qui nomme la ligne (et le cas) en cause.
      this._avisInfos = { type: 'erreur', texte: `Enregistrement refusé : ${texteErreur(e)}` };
    }
    this._enregistrement = false;
    if (copie) {
      // L'intégration se recharge : le texte lu maintenant est recalculé à partir
      // de ce qui vient d'être enregistré, sans relire l'entrée en plein rechargement.
      this._infosEnregistrees = copie;
      this._infos = null;
      this._avisInfos = { type: 'ok', texte: "Message d'informations enregistré." };
      this._rendreInformations('[data-action="infos-modifier"]');
    } else {
      this._rendreInformations('[data-action="infos-enregistrer"]');
    }
    this._calculerApercu();
  }

  // Gestes de structure : le brouillon change de forme, la carte est redessinée.
  _actionInformations(action, donnees) {
    if (action === 'infos-modifier') { this._ouvrirInformations(); return; }
    if (action === 'infos-annuler') { this._fermerInformations(); return; }
    if (action === 'infos-enregistrer') { this._enregistrerInformations(); return; }
    const b = this._infos;
    if (!b || this._enregistrement) return;
    const i = Number(donnees.index);
    const ligne = b.lignes[i];
    let focus;
    if (action === 'infos-ajouter-ligne') {
      if (b.lignes.length >= MAX_LIGNES) return;
      b.lignes.push(ligneVide());
      focus = `[data-champ="entite"][data-index="${b.lignes.length - 1}"]`;
    } else if (!ligne) {
      return;
    } else if (action === 'infos-supprimer-ligne') {
      b.lignes.splice(i, 1);
      focus = '[data-action="infos-ajouter-ligne"]';
    } else if (action === 'infos-monter' || action === 'infos-descendre') {
      const j = action === 'infos-monter' ? i - 1 : i + 1;
      if (j < 0 || j >= b.lignes.length) return;
      [b.lignes[i], b.lignes[j]] = [b.lignes[j], b.lignes[i]];
      // Le focus suit la ligne déplacée ; arrivée au bord, l'autre bouton.
      const bord = action === 'infos-monter' ? j === 0 : j === b.lignes.length - 1;
      const bouton = bord ? (action === 'infos-monter' ? 'infos-descendre' : 'infos-monter') : action;
      focus = `[data-action="${bouton}"][data-index="${j}"]`;
    } else if (action === 'infos-ajouter-cas') {
      if (ligne.cas.length >= MAX_CAS) return;
      ligne.cas.push({ contient: '', phrase: '' });
      focus = `[data-champ="contient"][data-index="${i}"][data-cas="${ligne.cas.length - 1}"]`;
    } else if (action === 'infos-supprimer-cas') {
      const k = Number(donnees.cas);
      if (!ligne.cas[k]) return;
      ligne.cas.splice(k, 1);
      focus = `[data-action="infos-ajouter-cas"][data-index="${i}"]`;
    } else {
      return;
    }
    this._rendreInformations(focus);
    this._demanderApercu();
  }

  // Frappe dans un champ : le brouillon suit, la carte n'est pas redessinée.
  _saisirInformation(champ) {
    const b = this._infos;
    if (!b || this._enregistrement) return;
    const nom = champ.dataset.champ;
    if (nom === 'modele') {
      b.modele = champ.value;
    } else {
      const index = Number(champ.dataset.index);
      const ligne = b.lignes[index];
      if (!ligne) return;
      if (nom === 'contient' || nom === 'phrase-cas') {
        const cas = ligne.cas[Number(champ.dataset.cas)];
        if (!cas) return;
        if (nom === 'contient') cas.contient = champ.value;
        else cas.phrase = champ.value;
      } else if (['entite', 'attribut', 'decimales', 'phrase', 'si_inconnu'].includes(nom)) {
        ligne[nom] = champ.value;
        if (nom === 'entite') this._rendreAttributs(index);
      } else {
        return; // le mode est un geste de structure, traité au `change`
      }
    }
    this._demanderApercu();
  }

  /* --------------------------------------------------------- événements */

  _surClic(ev) {
    const cible = ev.target && ev.target.closest ? ev.target.closest('[data-action]') : null;
    if (!cible || cible.disabled) return;
    const { action, valeur } = cible.dataset;
    if (action.startsWith('infos-')) this._actionInformations(action, cible.dataset);
    else if (action === 'chiffre') this._taper(valeur);
    else if (action === 'effacer') this._effacer();
    else if (action === 'armer') this._armer(valeur, false);
    else if (action === 'forcer') this._armer(valeur, true);
    else if (action === 'desarmer') this._desarmer();
    else if (action === 'exclure' || action === 'reintegrer') {
      this._commande(
        { type: 'alarm_management/exclure', capteur: valeur, exclure: action === 'exclure' },
        action === 'exclure' ? 'Capteur exclu jusqu\'à l\'arrêt.' : 'Capteur réintégré.');
    } else if (action === 'acquitter') {
      this._acquitter();
    } else if (action === 'essai-chaine') {
      this._essaiChaine();
    } else if (action === 'essai') {
      this._commande({ type: 'alarm_management/essai_sirene' }, 'Essai de sirène lancé (2 s).');
    }
  }

  // Code d'acquittement en cours de frappe : oublié après OUBLI_CODE_MS, comme le pavé.
  // Champ de la carte d'informations : le brouillon suit la frappe, sans redessiner.
  _surSaisie(ev) {
    if (ev.target && ev.target.dataset && ev.target.dataset.champ) {
      this._saisirInformation(ev.target);
      return;
    }
    if (!(ev.target && ev.target.classList && ev.target.classList.contains('code-alerte'))) return;
    clearTimeout(this._oubliAlerte);
    this._oubliAlerte = ev.target.value
      ? setTimeout(() => this._oublierCodeAlerte(), OUBLI_CODE_MS) : null;
  }

  _surChangement(ev) {
    // Choix Lignes / Expert : geste de structure, la carte est redessinée.
    if (ev.target && ev.target.dataset && ev.target.dataset.champ === 'mode') {
      if (this._infos && (ev.target.value === 'lignes' || ev.target.value === 'expert')) {
        this._infos.mode = ev.target.value;
        this._rendreInformations('[data-champ="mode"]:checked');
        this._demanderApercu();
      }
      return;
    }
    if (ev.target && ev.target.dataset && ev.target.dataset.action === 'filtre') {
      this._filtre = ev.target.value;
      this._journal = null;
      this._rendreJournal();
      this._chargerJournal();
    }
  }

  // Clavier : chiffres, effacement et Entrée quand le pavé a le focus.
  _surTouche(ev) {
    if (ev.key === 'Enter' && ev.target && ev.target.classList && ev.target.classList.contains('code-alerte')) {
      this._acquitter();
      ev.preventDefault();
      return;
    }
    const pave = ev.target && ev.target.closest ? ev.target.closest('.pave') : null;
    if (!pave || ev.ctrlKey || ev.altKey || ev.metaKey) return;
    if (/^[0-9]$/.test(ev.key)) { this._taper(ev.key); ev.preventDefault(); }
    else if (ev.key === 'Backspace') { this._effacer(); ev.preventDefault(); }
    else if (ev.key === 'Escape') { this._oublierCode(); this._rendreCode(); ev.preventDefault(); }
    else if (ev.key === 'Enter' && ev.target.classList.contains('code')) {
      if (this._etat && this._etat.etat !== 'disarmed') this._desarmer();
      ev.preventDefault();
    }
  }

  /* --------------------------------------------------------- rendu */

  _restant() {
    const e = this._etat;
    if (!e || e.delai_restant == null) return null;
    return Math.max(0, e.delai_restant - Math.floor((Date.now() - this._recu) / 1000));
  }

  _texteDelai() {
    const restant = this._restant();
    if (restant == null) return '';
    if (this._etat.etat === 'arming') return `Délai de sortie : ${restant} s`;
    return `Délai d'entrée : ${restant} s pour arrêter`;
  }

  _decompter() {
    const noeud = this.shadowRoot.querySelector('.delai');
    if (noeud) noeud.textContent = this._texteDelai();
  }

  // Squelette construit une seule fois : barre, puis `<main>` avec `.contenu`
  // (redessiné à chaque état par `_rendre`) et `.zone-informations` (écrite
  // seulement par `_rendreInformations`, pour ne jamais perdre la saisie).
  _squelette() {
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div class="barre"><ha-menu-button></ha-menu-button><span>Alarme</span></div>
      <main>
        <div class="contenu"></div>
        <div class="zone-informations"></div>
      </main>`;
    const menu = this.shadowRoot.querySelector('ha-menu-button');
    if (menu) { menu.hass = this._hass; menu.narrow = this._narrow; }
    this._rendreInformations();
  }

  // Sans état, `.contenu` se réduit à une ligne : la page raccourcit et le
  // navigateur remonte en haut. Sa hauteur est gardée jusqu'au retour de l'état,
  // ou GARDE_HAUTEUR_MS au plus si la centrale reste absente.
  _garderHauteur(zone) {
    if (this._gardeHauteur || !zone.offsetHeight) return;
    zone.style.minHeight = `${zone.offsetHeight}px`;
    this._gardeHauteur = setTimeout(() => this._relacherHauteur(), GARDE_HAUTEUR_MS);
  }

  _relacherHauteur() {
    clearTimeout(this._gardeHauteur);
    this._gardeHauteur = null;
    const zone = this.shadowRoot.querySelector('.contenu');
    if (zone) zone.style.minHeight = '';
  }

  _rendre() {
    if (!this.shadowRoot.querySelector('.contenu')) this._squelette();
    const actif = this.shadowRoot.activeElement;
    const focusCode = !!(actif && actif.classList && actif.classList.contains('code'));
    // Code d'acquittement en cours de frappe : gardé dans le champ seulement, le temps du rendu.
    const champAlerte = this.shadowRoot.querySelector('.code-alerte');
    const codeAlerte = champAlerte ? champAlerte.value : '';
    const focusAlerte = !!(actif && actif.classList && actif.classList.contains('code-alerte'));
    let contenu;
    if (!this._etat) {
      contenu = this._indispo
        ? `<p class="avis erreur">Centrale indisponible : ${esc(this._indispo)}</p>`
        : '<p class="muet">Chargement…</p>';
    } else {
      contenu = `
        ${this._indispo ? `<p class="avis erreur">Centrale indisponible : ${esc(this._indispo)}</p>` : ''}
        ${this._rendreEtat(this._etat)}
        ${this._rendreAlerte(this._etat)}
        <div class="colonnes">
          ${this._rendreCommandes(this._etat)}
          <div class="colonne">
            ${this._rendreCapteurs(this._etat)}
            ${this._rendreTelecommandes(this._etat)}
          </div>
        </div>
        <section class="carte" aria-labelledby="titre-journal">
          <div class="entete-carte">
            <h2 id="titre-journal">Journal</h2>
            <label class="discret">Type
              <select data-action="filtre">
                <option value="">Tous</option>
                ${Object.entries(TYPES).map(([cle, nom]) => `<option value="${cle}"${cle === this._filtre ? ' selected' : ''}>${esc(nom)}</option>`).join('')}
              </select>
            </label>
          </div>
          <div class="journal"></div>
        </section>`;
    }
    const zone = this.shadowRoot.querySelector('.contenu');
    if (this._etat) this._relacherHauteur();
    else this._garderHauteur(zone);
    zone.setAttribute('aria-busy', String(this._occupe));
    zone.innerHTML = contenu;
    this._rendreJournal();
    const champ = this.shadowRoot.querySelector('.code-alerte');
    if (champ && codeAlerte) champ.value = codeAlerte;
    if (champ && focusAlerte) champ.focus();
    if (focusCode) {
      const code = this.shadowRoot.querySelector('.code');
      if (code) code.focus();
    }
  }

  _rendreEtat(e) {
    const info = ETATS[e.etat] || { nom: e.etat, teinte: 'var(--divider-color)' };
    const mode = e.mode && MODES[e.mode] ? ` · ${esc(MODES[e.mode])}` : '';
    const par = e.par ? `Par ${esc(e.par)}` : '';
    const dernier = e.dernier_evenement
      ? `Dernier événement : ${esc(e.dernier_evenement.message)} (${esc(this._date(e.dernier_evenement.horodatage))})` : '';
    return `
      <section class="carte etat" style="--teinte: ${info.teinte}" aria-live="polite">
        <p class="etat-nom"><strong>${esc(info.nom)}</strong>${mode}</p>
        <p class="delai">${esc(this._texteDelai())}</p>
        ${par ? `<p class="ligne-etat">${par}</p>` : ''}
        ${dernier ? `<p class="ligne-etat">${dernier}</p>` : ''}
        ${e.rodage ? '<span class="rodage">Rodage : sirène bridée</span>' : ''}
      </section>`;
  }

  _heure(secondes) {
    const d = new Date(secondes * 1000);
    if (Number.isNaN(d.getTime())) return '';
    const tz = this._hass && this._hass.config && this._hass.config.time_zone;
    try {
      return d.toLocaleTimeString('fr-FR', { timeZone: tz || undefined, timeStyle: 'short' });
    } catch (e) {
      return d.toLocaleTimeString('fr-FR');
    }
  }

  _rendreAlerte(e) {
    const alertes = e.alertes || [];
    if (!alertes.length) {
      this._avisAlerte = null; // plus d'alerte : une ancienne erreur ne resurgit pas
      return '';
    }
    const occupe = this._occupe ? ' disabled' : '';
    const cartes = alertes.map((a) => {
      const prevenus = (a.prevenus || []).map((p) => {
        const issue = p.issue ? ` · ${esc(ISSUES[p.issue] || p.issue)}` : '';
        return `<li>${esc(p.nom)} (${esc(p.canal)}) à ${esc(this._heure(p.a))}${issue}</li>`;
      }).join('');
      return `
        <div class="alerte-ouverte">
          <p><strong>${esc(a.libelle || a.categorie)}</strong> : ${esc(a.message)}</p>
          <p class="discret">Ouverte à ${esc(this._heure(a.ouverte_a))} · tour ${esc(a.tour)}, rang ${esc(a.rang)}</p>
          ${prevenus ? `<ul>${prevenus}</ul>` : '<p class="discret">Personne n’est encore prévenu.</p>'}
        </div>`;
    }).join('');
    const avis = this._avisAlerte
      ? `<div class="avis ${this._avisAlerte.type}" role="alert">${esc(this._avisAlerte.texte)}</div>` : '';
    return `
      <section class="carte alerte" aria-labelledby="titre-alerte" aria-live="assertive">
        <h2 id="titre-alerte">Alerte en cours</h2>
        ${cartes}
        ${avis}
        <div class="boutons">
          <input type="password" class="code-alerte" inputmode="numeric" autocomplete="off" aria-label="Code d'acquittement" placeholder="Code"${occupe}>
          <button type="button" class="action danger" data-action="acquitter"${occupe}>Acquitter</button>
        </div>
      </section>`;
  }

  _rendreCommandes(e) {
    const occupe = this._occupe ? ' disabled' : '';
    const arretee = e.etat === 'disarmed';
    const modes = (e.modes_actifs || []).filter((m) => MODES[m]);
    let boutons;
    if (arretee) {
      boutons = modes.length
        ? modes.map((m) => `<button type="button" class="action principal" data-action="armer" data-valeur="${esc(m)}"${occupe}>${esc(MODES[m])}</button>`).join('')
        : '<p class="muet">Aucun mode de marche activé.</p>';
    } else {
      boutons = `<button type="button" class="action danger" data-action="desarmer"${occupe}>Arrêter</button>`;
    }
    const forcer = this._forcer && arretee && this._avis && this._avis.type === 'erreur'
      ? `<div class="boutons"><button type="button" class="action" data-action="forcer" data-valeur="${esc(this._forcer)}"${occupe}>Mettre en marche ${esc(MODES[this._forcer] || this._forcer)} en excluant ces capteurs</button></div>`
      : '';
    const avis = this._avis
      ? `<div class="avis ${this._avis.type}" role="${this._avis.type === 'erreur' ? 'alert' : 'status'}">${esc(this._avis.texte)}${forcer}</div>` : '';
    const essai = this._estAdmin()
      ? `<div class="boutons"><button type="button" class="action" data-action="essai"${occupe}>Essai de sirène</button></div>` : '';
    const chaine = e.chaine ? `<p class="discret">Chaîne d'alerte : ${esc(CHAINE[e.chaine.operationnelle] || CHAINE.null)}</p>` : '';
    const essaiChaine = this._estAdmin()
      ? `<div class="boutons"><button type="button" class="action" data-action="essai-chaine"${occupe}>Essai de la chaîne</button></div>` : '';
    const touches = ['1', '2', '3', '4', '5', '6', '7', '8', '9'].map((c) => `<button type="button" data-action="chiffre" data-valeur="${c}" aria-label="${c}">${c}</button>`).join('');
    return `
      <section class="carte" aria-labelledby="titre-commandes">
        <h2 id="titre-commandes">${arretee ? 'Mise en marche' : 'Arrêt'}</h2>
        <div class="pave">
          <div class="code" tabindex="0" role="group" aria-label="Code">${this._contenuCode()}</div>
          <div class="touches">
            ${touches}
            <span></span>
            <button type="button" data-action="chiffre" data-valeur="0" aria-label="0">0</button>
            <button type="button" data-action="effacer" aria-label="Effacer un chiffre">⌫</button>
          </div>
          <p class="discret">${arretee ? 'Code facultatif : il indique qui met en marche.' : "Code nécessaire pour l'arrêt."}</p>
          <div class="boutons">${boutons}</div>
          ${avis}
          ${essai}
          ${chaine}
          ${essaiChaine}
        </div>
      </section>`;
  }

  _contenuCode() {
    const n = this._code.length;
    return n ? '•'.repeat(n) : '<span class="vide">Tapez le code</span>';
  }

  _rendreCode() {
    const noeud = this.shadowRoot.querySelector('.code');
    if (noeud) noeud.innerHTML = this._contenuCode();
  }

  _rendreCapteurs(e) {
    const ouverts = new Set(e.capteurs_ouverts || []);
    const exclus = new Set(e.capteurs_exclus || []);
    const injoignables = new Set(e.capteurs_injoignables || []);
    const admin = this._estAdmin();
    const occupe = this._occupe ? ' disabled' : '';
    const lignes = Object.entries(e.capteurs || {}).map(([ident, nom]) => {
      const marques = [];
      if (ouverts.has(ident)) marques.push('<span class="marque m-ouvert">Ouvert</span>');
      if (exclus.has(ident)) marques.push('<span class="marque m-exclu">Exclu</span>');
      if (injoignables.has(ident)) marques.push('<span class="marque m-injoignable">Injoignable</span>');
      if (!marques.length) marques.push('<span class="marque m-ferme">Fermé</span>');
      const bouton = admin
        ? (exclus.has(ident)
          ? `<button type="button" class="petit" data-action="reintegrer" data-valeur="${esc(ident)}"${occupe}>Réintégrer</button>`
          : `<button type="button" class="petit" data-action="exclure" data-valeur="${esc(ident)}"${occupe}>Exclure</button>`)
        : '';
      return `<li><span class="nom">${esc(nom)}</span>${this._pile(ident, e)}${marques.join('')}${bouton}</li>`;
    });
    return `
      <section class="carte" aria-labelledby="titre-capteurs">
        <h2 id="titre-capteurs">Capteurs</h2>
        ${lignes.length ? `<ul class="capteurs">${lignes.join('')}</ul>` : '<p class="muet">Aucun capteur configuré.</p>'}
      </section>`;
  }

  _pile(ident, e) {
    const pile = (e.piles || {})[ident];
    if (!pile) return '<span class="marque m-ferme" title="Pile : non suivie" aria-label="Pile : non suivie">—</span>';
    const niveau = typeof pile.niveau === 'number' && Number.isFinite(pile.niveau) ? Math.round(pile.niveau) : null;
    // « faible » écrit en toutes lettres : l'orange seul ne suffit pas (lecteurs d'écran, daltonisme).
    const texte = niveau !== null ? `🔋 ${niveau} %${pile.faible ? ' · faible' : ''}` : (pile.faible ? 'Faible' : 'OK');
    const libelle = niveau !== null
      ? `Pile${pile.faible ? ' faible' : ''} : ${niveau} %`
      : `Pile : ${pile.faible ? 'faible' : 'OK'}`;
    return `<span class="marque${pile.faible ? ' m-pile' : ''}" title="${esc(libelle)}" aria-label="${esc(libelle)}">${esc(texte)}</span>`;
  }

  _rendreTelecommandes(e) {
    const appareils = Object.entries(e.telecommandes || {});
    if (!appareils.length) return '';
    const lignes = appareils.map(([ident, nom]) => `<li><span class="nom">${esc(nom)}</span>${this._pile(ident, e)}</li>`);
    return `
      <section class="carte" aria-labelledby="titre-telecommandes">
        <h2 id="titre-telecommandes">Télécommandes et claviers</h2>
        <ul class="capteurs">${lignes.join('')}</ul>
      </section>`;
  }

  _rendreJournal() {
    const zone = this.shadowRoot.querySelector('.journal');
    if (!zone) return;
    if (this._erreurJournal) {
      zone.innerHTML = `<p class="avis erreur">Journal indisponible : ${esc(this._erreurJournal)}</p>`;
    } else if (!this._journal) {
      zone.innerHTML = '<p class="muet">Chargement…</p>';
    } else if (!this._journal.length) {
      zone.innerHTML = '<p class="muet">Aucune entrée.</p>';
    } else {
      const lignes = this._journal.map((l) => `
        <tr><td class="quand">${esc(this._date(l.horodatage))}</td>
        <td>${esc(l.message)}</td>
        <td class="par">${l.par ? esc(l.par) : ''}</td></tr>`).join('');
      zone.innerHTML = `<table><thead><tr><th scope="col">Quand</th><th scope="col">Événement</th>`
        + `<th scope="col" class="par">Par</th></tr></thead><tbody>${lignes}</tbody></table>`;
    }
  }

  // Carte « Informations (touche 5) », administrateur seulement. Seule à écrire
  // `.zone-informations` ; appelée aux gestes de structure, jamais à chaque état.
  // `focus` : sélecteur du champ ou bouton qui reprend le focus après le rendu.
  _rendreInformations(focus) {
    const zone = this.shadowRoot.querySelector('.zone-informations');
    if (!zone) return;
    if (!this._estAdmin()) {
      zone.innerHTML = '';
      return;
    }
    const ouvert = !!this._infos;
    const avis = this._avisInfos
      ? `<div class="avis ${this._avisInfos.type}" role="${this._avisInfos.type === 'erreur' ? 'alert' : 'status'}">${esc(this._avisInfos.texte)}</div>`
      : '';
    let corps;
    if (ouvert) {
      corps = this._rendreEditeur(avis);
    } else {
      const lecture = this._infosEnErreur
        ? `<p class="avis erreur" role="alert">Message d'informations illisible : ${esc(this._infosEnErreur)}</p>` : '';
      const texte = this._infosEnErreur && !this._infosEnregistrees ? '' : `
        <p class="discret">Texte lu maintenant à la touche 5 :</p>
        <p class="apercu" aria-live="polite"></p>`;
      corps = `${texte}${lecture}${avis}`;
    }
    const modifier = ouvert ? ''
      : `<button type="button" class="action" data-action="infos-modifier"${this._chargementInfos ? ' disabled' : ''}>Modifier</button>`;
    zone.innerHTML = `
      <section class="carte informations" aria-labelledby="titre-informations">
        <div class="entete-carte">
          <h2 id="titre-informations">Informations (touche 5)</h2>
          ${modifier}
        </div>
        ${corps}
      </section>`;
    this._rendreApercu();
    this._rendreBlocage();
    const cible = focus ? this.shadowRoot.querySelector(focus) : null;
    if (cible && !cible.disabled) cible.focus();
  }

  // Blocage de l'enregistrement, suivi à chaque état reçu sans redessiner la
  // carte (la saisie en cours est gardée).
  _rendreBlocage() {
    const bloque = this._enregistrementBloque();
    const bouton = this.shadowRoot.querySelector('[data-action="infos-enregistrer"]');
    if (bouton) bouton.disabled = bloque;
    const avis = this.shadowRoot.querySelector('.blocage-infos');
    if (avis) avis.hidden = !bloque;
  }

  _rendreEditeur(avis) {
    const b = this._infos;
    const occupe = this._enregistrement ? ' disabled' : '';
    const choix = (valeur, nom) => `<label class="choix"><input type="radio" name="infos-mode" value="${valeur}" data-champ="mode"${b.mode === valeur ? ' checked' : ''}>${nom}</label>`;
    let editeur;
    if (b.mode === 'expert') {
      editeur = `
          <label>Modèle Jinja, lu seulement en mode Expert
            <textarea class="modele" data-champ="modele" spellcheck="false" autocomplete="off">${esc(b.modele)}</textarea>
          </label>`;
    } else {
      const plein = b.lignes.length >= MAX_LIGNES;
      const fiches = b.lignes.map((l, i) => this._rendreFiche(l, i, b.lignes.length)).join('');
      editeur = `
          ${fiches || '<p class="muet">Aucune ligne pour l’instant.</p>'}
          <datalist id="infos-entites">${this._optionsEntites()}</datalist>
          <div class="boutons">
            <button type="button" class="action" data-action="infos-ajouter-ligne"${plein ? ' disabled' : ''}>+ Ajouter une ligne</button>
          </div>
          ${plein ? `<p class="discret">${MAX_LIGNES} lignes au plus.</p>` : ''}`;
    }
    return `
        <fieldset class="editeur-infos"${occupe}>
          <fieldset class="modes">
            <legend class="discret">Mode du message</legend>
            ${choix('lignes', 'Lignes')}
            ${choix('expert', 'Expert')}
          </fieldset>
          ${editeur}
          <h3>Aperçu</h3>
          <p class="apercu"></p>
          ${avis}
          <p class="avis erreur blocage-infos" role="status" hidden>Enregistrement impossible pendant une alerte ou un déclenchement.</p>
          <div class="boutons">
            <button type="button" class="action principal" data-action="infos-enregistrer">Enregistrer</button>
            <button type="button" class="action" data-action="infos-annuler">Annuler</button>
          </div>
        </fieldset>`;
  }

  _rendreFiche(l, i, nombre) {
    const num = i + 1;
    const decimales = ['', '0', '1', '2', '3'].map((v) => `<option value="${v}"${l.decimales === v ? ' selected' : ''}>${v === '' ? 'Telles quelles' : v}</option>`).join('');
    const cas = l.cas.map((c, k) => `
            <div class="un-cas">
              <label>Si la valeur contient (textes séparés par des virgules)
                <input type="text" data-champ="contient" data-index="${i}" data-cas="${k}" value="${esc(c.contient)}" autocomplete="off">
              </label>
              <label>Phrase de ce cas
                <input type="text" data-champ="phrase-cas" data-index="${i}" data-cas="${k}" value="${esc(c.phrase)}" maxlength="${MAX_TEXTE}" autocomplete="off">
              </label>
              <div><button type="button" class="petit" data-action="infos-supprimer-cas" data-index="${i}" data-cas="${k}" aria-label="Supprimer le cas ${k + 1} de la ligne ${num}">Supprimer le cas</button></div>
            </div>`).join('');
    return `
          <fieldset class="fiche">
            <legend>Ligne ${num}</legend>
            <div class="champs">
              <label>Entité
                <input type="text" list="infos-entites" data-champ="entite" data-index="${i}" value="${esc(l.entite)}" autocomplete="off" spellcheck="false" placeholder="sensor.temperature_sejour">
              </label>
              <label>Attribut (facultatif)
                <input type="text" list="infos-attributs-${i}" data-champ="attribut" data-index="${i}" value="${esc(l.attribut)}" maxlength="${MAX_TEXTE}" autocomplete="off" spellcheck="false">
              </label>
              <datalist id="infos-attributs-${i}">${this._optionsAttributs(l.entite)}</datalist>
              <label>Décimales
                <select data-champ="decimales" data-index="${i}">${decimales}</select>
              </label>
              <label class="large">Phrase ({valeur} est remplacé par la valeur)
                <input type="text" data-champ="phrase" data-index="${i}" value="${esc(l.phrase)}" maxlength="${MAX_TEXTE}" autocomplete="off" placeholder="La température du séjour est de {valeur} degrés.">
              </label>
              <label class="large">Si inconnu (vide : la ligne est omise)
                <input type="text" data-champ="si_inconnu" data-index="${i}" value="${esc(l.si_inconnu)}" maxlength="${MAX_TEXTE}" autocomplete="off">
              </label>
            </div>
            ${cas}
            <div class="boutons">
              <button type="button" class="petit" data-action="infos-ajouter-cas" data-index="${i}"${l.cas.length >= MAX_CAS ? ' disabled' : ''} aria-label="Ajouter un cas à la ligne ${num}">+ Ajouter un cas</button>
              <button type="button" class="petit" data-action="infos-monter" data-index="${i}"${i === 0 ? ' disabled' : ''} aria-label="Monter la ligne ${num}">Monter</button>
              <button type="button" class="petit" data-action="infos-descendre" data-index="${i}"${i === nombre - 1 ? ' disabled' : ''} aria-label="Descendre la ligne ${num}">Descendre</button>
              <button type="button" class="petit" data-action="infos-supprimer-ligne" data-index="${i}" aria-label="Supprimer la ligne ${num}">Supprimer</button>
            </div>
            <p class="valeur-ligne discret" data-index="${i}"></p>
          </fieldset>`;
  }

  // Liste de choix des entités : identifiants triés, nom en étiquette.
  _optionsEntites() {
    const etats = (this._hass && this._hass.states) || {};
    return Object.keys(etats).sort().map((id) => {
      const attributs = etats[id] && etats[id].attributes;
      const nom = attributs && attributs.friendly_name;
      return `<option value="${esc(id)}"${nom ? ` label="${esc(nom)}"` : ''}></option>`;
    }).join('');
  }

  _optionsAttributs(entite) {
    const etats = (this._hass && this._hass.states) || {};
    const id = String(entite).trim();
    const etat = Object.prototype.hasOwnProperty.call(etats, id) ? etats[id] : null;
    const attributs = etat && etat.attributes ? Object.keys(etat.attributes).sort() : [];
    return attributs.map((a) => `<option value="${esc(a)}"></option>`).join('');
  }

  // Entité changée pendant la frappe : seule la liste des attributs de la ligne suit.
  _rendreAttributs(index) {
    const liste = this.shadowRoot.getElementById(`infos-attributs-${index}`);
    const ligne = this._infos && this._infos.lignes[index];
    if (liste && ligne) liste.innerHTML = this._optionsAttributs(ligne.entite);
  }

  // Aperçu : seuls `.apercu` et, par ligne, `.valeur-ligne` sont mis à jour
  // (en texte : rien n'est interprété comme du HTML).
  _rendreApercu() {
    const apercu = this.shadowRoot.querySelector('.apercu');
    if (apercu) {
      const a = this._apercu;
      apercu.classList.toggle('erreur', !!(a && a.erreur));
      apercu.textContent = !a ? 'Chargement…' : (a.erreur || a.texte || '—');
    }
    if (!this._infos) return;
    this.shadowRoot.querySelectorAll('.valeur-ligne').forEach((noeud) => {
      const ligne = this._infos.lignes[Number(noeud.dataset.index)];
      noeud.textContent = this._texteValeur(ligne ? this._resultatsLignes.get(ligne) : null);
    });
  }

  _texteValeur(res) {
    if (!res) return 'Valeur actuelle : …';
    if (res.erreur) return ERREURS_LIGNE[res.erreur] || `Ligne en défaut : ${res.erreur}`;
    let valeur = 'inconnue';
    if (res.valeur != null) valeur = typeof res.valeur === 'object' ? JSON.stringify(res.valeur) : String(res.valeur);
    const phrase = res.phrase == null ? 'ligne omise' : `« ${res.phrase} »`;
    return `Valeur actuelle : ${valeur} → ${phrase}`;
  }

  _date(horodatage) {
    const d = new Date(horodatage);
    if (Number.isNaN(d.getTime())) return String(horodatage);
    const tz = this._hass && this._hass.config && this._hass.config.time_zone;
    try {
      return d.toLocaleString('fr-FR', { timeZone: tz || undefined, dateStyle: 'short', timeStyle: 'medium' });
    } catch (e) {
      return d.toLocaleString('fr-FR');
    }
  }
}

customElements.define("alarm-management-panel", AlarmManagementPanel);
})();
