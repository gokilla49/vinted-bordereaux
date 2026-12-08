/* Réglages de la boîte mail + redémarrage de l'appli.
   Modal partagé par les pages « Bordereaux » et « Ventes ».
   Expose window.openSettings() et écoute les boutons [data-settings]. */
(function () {
  'use strict';

  const PRESETS = [
    ['Infomaniak', 'mail.infomaniak.com'],
    ['Gmail', 'imap.gmail.com'],
    ['Outlook / Hotmail', 'outlook.office365.com'],
    ['Yahoo Mail', 'imap.mail.yahoo.com'],
    ['iCloud', 'imap.mail.me.com'],
    ['Free', 'imap.free.fr'],
    ['Orange', 'imap.orange.fr'],
    ['Autre serveur', ''],
  ];

  const $ = (s) => document.querySelector(s);
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));

  let built = false;

  function build() {
    if (built) return;
    built = true;

    const bg = document.createElement('div');
    bg.className = 'modal-bg';
    bg.id = 'set-bg';
    bg.hidden = true;
    bg.innerHTML = `
      <div class="modal" role="dialog" aria-modal="true" aria-labelledby="set-title">
        <div class="mhead">
          <h2 id="set-title">Ma boîte mail</h2>
          <button class="x" id="set-close" title="Fermer" aria-label="Fermer">✕</button>
        </div>
        <p class="meta">Connexion IMAP en lecture seule : tes mails ne sont pas marqués comme lus.
          Les réglages sont enregistrés dans <code>data/settings.json</code> et restent sur cette machine.</p>

        <label for="set-preset">Fournisseur</label>
        <select id="set-preset">
          ${PRESETS.map((p, i) => `<option value="${i}">${esc(p[0])}</option>`).join('')}
        </select>

        <div class="row2">
          <label for="set-host">Serveur IMAP<input id="set-host" type="text" spellcheck="false" placeholder="mail.infomaniak.com"></label>
          <label for="set-port">Port<input id="set-port" type="number" min="1" max="65535" value="993"></label>
        </div>

        <label for="set-user">Adresse e-mail<input id="set-user" type="email" spellcheck="false" autocomplete="username" placeholder="prenom@exemple.fr"></label>

        <label for="set-pass">Mot de passe (ou mot de passe d'application)<input id="set-pass" type="password" autocomplete="current-password"></label>
        <p class="meta" id="set-passhint" hidden>Un mot de passe est déjà enregistré : laisse ce champ vide pour le garder.</p>

        <div class="row2">
          <label for="set-folder">Dossier à lire<input id="set-folder" type="text" list="set-folders" value="INBOX" spellcheck="false"><datalist id="set-folders"></datalist></label>
          <label for="set-days">Historique<select id="set-days">
            <option value="30">30 jours</option>
            <option value="90">90 jours</option>
            <option value="365">1 an</option>
            <option value="3650">Tout</option>
          </select></label>
        </div>

        <details class="tips">
          <summary>Où trouver ce mot de passe ?</summary>
          <p class="meta">Infomaniak : Manager → Mail → ton adresse → mot de passe d'application.
            Gmail : compte Google → Sécurité → validation en deux étapes → mots de passe des applications.
            Outlook : Microsoft bloque souvent les mots de passe simples ; utilise un mot de passe d'application
            si ton compte le permet, sinon la connexion échouera.</p>
        </details>

        <div id="set-msg" class="meta"></div>

        <div class="mfoot">
          <button id="set-test">Tester la connexion</button>
          <span class="sp"></span>
          <button id="set-forget" title="Effacer la configuration enregistrée">Oublier</button>
          <button id="set-save" class="primary">Enregistrer</button>
        </div>

        <div class="restart">
          <h3>Maintenance</h3>
          <p class="meta">Après une mise à jour de l'appli, ou si elle ne répond plus, relance le serveur
            sans passer par le terminal. La page se rechargera toute seule.</p>
          <button id="set-restart">Redémarrer l'application</button>
        </div>
      </div>`;
    document.body.appendChild(bg);

    bg.addEventListener('click', (e) => { if (e.target === bg) close(); });
    document.addEventListener('keydown', (e) => {
      if (e.key === 'Escape' && !bg.hidden) close();
    });
    $('#set-close').addEventListener('click', close);
    $('#set-preset').addEventListener('change', () => {
      const p = PRESETS[Number($('#set-preset').value)];
      if (p && p[1]) $('#set-host').value = p[1];
    });
    $('#set-test').addEventListener('click', test);
    $('#set-save').addEventListener('click', save);
    $('#set-forget').addEventListener('click', forget);
    $('#set-restart').addEventListener('click', restart);
  }

  function setMsg(text, cls) {
    const m = $('#set-msg');
    m.textContent = text || '';
    m.className = 'meta' + (cls ? ' ' + cls : '');
  }

  function formValues() {
    const v = {
      host: $('#set-host').value.trim(),
      port: $('#set-port').value.trim(),
      user: $('#set-user').value.trim(),
      folder: $('#set-folder').value.trim() || 'INBOX',
      days: $('#set-days').value,
    };
    const pw = $('#set-pass').value;
    if (pw) v.password = pw; // vide = on garde le mot de passe déjà enregistré
    return v;
  }

  function fill(cfg) {
    $('#set-host').value = cfg.host || '';
    $('#set-port').value = cfg.port || 993;
    $('#set-user').value = cfg.user || '';
    $('#set-folder').value = cfg.folder || 'INBOX';
    $('#set-days').value = String(cfg.days || 90);
    $('#set-passhint').hidden = !cfg.has_password;
    $('#set-pass').value = '';
    $('#set-pass').placeholder = cfg.has_password ? '•••••••• (enregistré)' : 'mot de passe';
    $('#set-forget').disabled = !cfg.has_password;
    const idx = PRESETS.findIndex((p) => p[1] && p[1] === cfg.host);
    $('#set-preset').value = String(idx >= 0 ? idx : PRESETS.length - 1);
  }

  async function open() {
    build();
    const bg = $('#set-bg');
    bg.hidden = false;
    setMsg('');
    $('#set-restart').disabled = true;
    try {
      const cfg = await fetch('/api/settings').then((r) => r.json());
      fill(cfg);
      const h = await fetch('/api/health').then((r) => r.json()).catch(() => null);
      $('#set-restart').disabled = !(h && h.can_restart);
    } catch (e) {
      setMsg('Impossible de lire les réglages.', 'err');
    }
    ($('#set-user').value ? $('#set-pass') : $('#set-user')).focus();
  }

  function close() {
    const bg = $('#set-bg');
    if (bg) bg.hidden = true;
  }

  async function test() {
    const b = $('#set-test');
    b.disabled = true;
    setMsg('Connexion au serveur mail…');
    try {
      const r = await fetch('/api/settings/test', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formValues()),
      });
      const d = await r.json();
      if (!d.ok) { setMsg(d.error || 'Connexion impossible.', 'err'); return; }
      $('#set-folders').innerHTML = (d.folders || []).map((f) => `<option value="${esc(f)}"></option>`).join('');
      setMsg(`Connexion réussie — ${d.folders.length} dossier(s) trouvé(s). Vérifie le dossier puis enregistre.`, 'ok');
      if (!d.folder_exists && d.folders.length) $('#set-folder').value = d.folders[0];
    } catch (e) {
      setMsg('Erreur réseau pendant le test.', 'err');
    } finally {
      b.disabled = false;
    }
  }

  async function save() {
    const b = $('#set-save');
    b.disabled = true;
    setMsg('Enregistrement…');
    try {
      const r = await fetch('/api/settings', {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formValues()),
      });
      const d = await r.json();
      if (!r.ok) { setMsg(d.error || 'Enregistrement impossible.', 'err'); return; }
      fill(d);
      setMsg(d.configured
        ? 'Réglages enregistrés. La connexion est active tout de suite, sans redémarrer.'
        : 'Réglages enregistrés, mais il manque un mot de passe.', d.configured ? 'ok' : 'err');
      window.dispatchEvent(new CustomEvent('settings-saved', { detail: d }));
      if (d.configured) setTimeout(close, 1100);
    } catch (e) {
      setMsg("Erreur réseau pendant l'enregistrement.", 'err');
    } finally {
      b.disabled = false;
    }
  }

  async function forget() {
    if (!confirm('Effacer la configuration enregistrée (adresse et mot de passe) ?')) return;
    await fetch('/api/settings', { method: 'DELETE' });
    await open();
    setMsg('Configuration effacée.', 'ok');
    window.dispatchEvent(new CustomEvent('settings-saved', { detail: null }));
  }

  async function waitBack(ms) {
    const end = Date.now() + ms;
    await new Promise((r) => setTimeout(r, 900));
    while (Date.now() < end) {
      try {
        const r = await fetch('/api/health', { cache: 'no-store' });
        if (r.ok) return true;
      } catch (e) { /* serveur encore arrêté */ }
      await new Promise((r) => setTimeout(r, 700));
    }
    return false;
  }

  async function restart() {
    if (!confirm("Redémarrer l'application maintenant ? La page va se recharger.")) return;
    const b = $('#set-restart');
    b.disabled = true;
    setMsg('Redémarrage en cours…');
    try {
      const r = await fetch('/api/restart', { method: 'POST' });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) {
        setMsg(d.error || 'Redémarrage impossible.', 'err');
        b.disabled = false;
        return;
      }
    } catch (e) { /* le serveur a pu couper avant de répondre : on attend quand même */ }
    if (await waitBack(30000)) location.reload();
    else {
      setMsg("Le serveur n'est pas revenu. Relance « python app.py » dans le dossier de l'appli.", 'err');
      b.disabled = false;
    }
  }

  document.addEventListener('DOMContentLoaded', () => {
    document.querySelectorAll('[data-settings]').forEach((el) => {
      el.addEventListener('click', open);
    });
  });

  window.openSettings = open;
})();
