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

/* ------------------------------------------------------------- formats */

const esc = (s) => String(s).replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
const texteErreur = (e) => (e && (e.message || e.code)) || String(e);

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
  }

  disconnectedCallback() {
    this._connecte = false;
    clearInterval(this._minuterie);
    this._lacher();
    this._oublierCode();
    this._oublierCodeAlerte();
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
      return;
    }
    this._etat = etat;
    this._recu = Date.now();
    this._indispo = null;
    this._rendre();
    this._chargerJournal();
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

  /* --------------------------------------------------------- événements */

  _surClic(ev) {
    const cible = ev.target && ev.target.closest ? ev.target.closest('[data-action]') : null;
    if (!cible || cible.disabled) return;
    const { action, valeur } = cible.dataset;
    if (action === 'chiffre') this._taper(valeur);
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
  _surSaisie(ev) {
    if (!(ev.target && ev.target.classList && ev.target.classList.contains('code-alerte'))) return;
    clearTimeout(this._oubliAlerte);
    this._oubliAlerte = ev.target.value
      ? setTimeout(() => this._oublierCodeAlerte(), OUBLI_CODE_MS) : null;
  }

  _surChangement(ev) {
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

  _rendre() {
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
    this.shadowRoot.innerHTML = `
      <style>${STYLE}</style>
      <div class="barre"><ha-menu-button></ha-menu-button><span>Alarme</span></div>
      <main aria-busy="${this._occupe}">${contenu}</main>`;
    const menu = this.shadowRoot.querySelector('ha-menu-button');
    if (menu) { menu.hass = this._hass; menu.narrow = this._narrow; }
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
