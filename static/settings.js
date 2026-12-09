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
  let editing = null;   // id du compte en cours de modification (null = ajout)
  let accounts = [];    // liste renvoyée par /api/accounts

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
          <h2 id="set-title">Boîtes mail</h2>
          <button class="x" id="set-close" title="Fermer" aria-label="Fermer">✕</button>
        </div>
        <p class="meta">Connexion IMAP en lecture seule : tes mails ne sont pas marqués comme lus.
          Tu peux ajouter plusieurs boîtes (Vinted A, Vinted B…) : les bordereaux arrivent tous
          dans la même liste, chacun avec sa boîte d'origine.</p>

        <div id="set-accounts"></div>
        <p class="meta" id="set-accounts-empty" hidden>Aucune boîte enregistrée : ajoute la première ci-dessous.</p>

        <h3 id="set-form-title">Ajouter une boîte</h3>

        <label for="set-label">Nom de la boîte (facultatif)<input id="set-label" type="text" spellcheck="false" placeholder="Vinted A"></label>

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
          <button id="set-forget" title="Supprimer toutes les boîtes enregistrées">Tout oublier</button>
          <button id="set-cancel" hidden>Annuler</button>
          <button id="set-save" class="primary">Ajouter cette boîte</button>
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
    $('#set-cancel').addEventListener('click', () => { resetForm(); setMsg(''); });
    $('#set-restart').addEventListener('click', restart);
    $('#set-accounts').addEventListener('click', (e) => {
      const btn = e.target.closest('button[data-act]');
      if (!btn) return;
      const id = btn.getAttribute('data-id');
      if (btn.getAttribute('data-act') === 'edit') editAccount(id);
      else if (btn.getAttribute('data-act') === 'del') deleteAccount(id);
    });
  }

  // ---------- liste des boîtes ----------
  function stateText(a) {
    if (a.last_error) return `erreur : ${a.last_error}`;
    if (a.last_sync) return `synchronisée le ${a.last_sync.replace('T', ' ')}`;
    if (!a.has_password) return 'mot de passe manquant';
    return 'jamais synchronisée';
  }

  function renderAccounts() {
    const box = $('#set-accounts');
    const empty = $('#set-accounts-empty');
    if (!box) return;
    empty.hidden = accounts.length > 0;
    box.innerHTML = accounts.map((a) => `
      <div class="acct" style="display:flex;align-items:center;gap:8px;padding:6px 0;border-bottom:1px solid var(--line,#3333)">
        <span style="flex:1">
          <b>${esc(a.label)}</b>${a.active ? '' : ' <em>(désactivée)</em>'}
          <br><span class="meta">${esc(a.user)} · ${esc(stateText(a))}</span>
        </span>
        <button type="button" data-act="edit" data-id="${esc(a.id)}">Modifier</button>
        <button type="button" data-act="del" data-id="${esc(a.id)}" title="Retirer cette boîte">Supprimer</button>
      </div>`).join('');
  }

  async function loadAccounts() {
    try {
      const d = await fetch('/api/accounts', { cache: 'no-store' }).then((r) => r.json());
      accounts = d.accounts || [];
    } catch (e) {
      accounts = [];
    }
    renderAccounts();
    return accounts;
  }

  function resetForm() {
    editing = null;
    accounts = accounts; // inchangé
    $('#set-form-title').textContent = 'Ajouter une boîte';
    $('#set-label').value = '';
    $('#set-host').value = '';
    $('#set-port').value = '993';
    $('#set-user').value = '';
    $('#set-pass').value = '';
    $('#set-pass').placeholder = 'mot de passe';
    $('#set-folder').value = 'INBOX';
    $('#set-days').value = '90';
    $('#set-preset').value = String(PRESETS.length - 1);
    $('#set-passhint').hidden = true;
    $('#set-save').textContent = 'Ajouter cette boîte';
    $('#set-cancel').hidden = true;
  }

  function editAccount(id) {
    const a = accounts.find((x) => x.id === id);
    if (!a) return;
    editing = id;
    $('#set-form-title').textContent = `Modifier « ${a.label} »`;
    $('#set-label').value = a.label || '';
    $('#set-host').value = a.host || '';
    $('#set-port').value = a.port || 993;
    $('#set-user').value = a.user || '';
    $('#set-folder').value = a.folder || 'INBOX';
    $('#set-days').value = String(a.days || 90);
    $('#set-pass').value = '';
    $('#set-pass').placeholder = a.has_password ? '•••••••• (enregistré)' : 'mot de passe';
    $('#set-passhint').hidden = !a.has_password;
    $('#set-save').textContent = 'Enregistrer';
    $('#set-cancel').hidden = false;
    const idx = PRESETS.findIndex((p) => p[1] && p[1] === a.host);
    $('#set-preset').value = String(idx >= 0 ? idx : PRESETS.length - 1);
    setMsg('');
    $('#set-label').focus();
  }

  async function deleteAccount(id) {
    const a = accounts.find((x) => x.id === id);
    if (!a) return;
    if (!confirm(`Retirer la boîte « ${a.label} » ? Ses bordereaux déjà importés sont conservés.`)) return;
    const r = await fetch(`/api/accounts/${encodeURIComponent(id)}`, { method: 'DELETE' });
    if (!r.ok) { setMsg('Suppression impossible.', 'err'); return; }
    if (editing === id) resetForm();
    await loadAccounts();
    setMsg('Boîte retirée.', 'ok');
    window.dispatchEvent(new CustomEvent('settings-saved', { detail: null }));
  }

  function setMsg(text, cls) {
    const m = $('#set-msg');
    m.textContent = text || '';
    m.className = 'meta' + (cls ? ' ' + cls : '');
  }

  function formValues() {
    const v = {
      label: $('#set-label').value.trim(),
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

  async function open() {
    build();
    const bg = $('#set-bg');
    bg.hidden = false;
    setMsg('');
    $('#set-restart').disabled = true;
    resetForm();
    try {
      await loadAccounts();
      const h = await fetch('/api/health').then((r) => r.json()).catch(() => null);
      $('#set-restart').disabled = !(h && h.can_restart);
    } catch (e) {
      setMsg('Impossible de lire les réglages.', 'err');
    }
    ($('#set-user').value ? $('#set-pass') : $('#set-label')).focus();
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
    setMsg(editing ? 'Enregistrement…' : 'Ajout de la boîte…');
    try {
      const url = editing ? `/api/accounts/${encodeURIComponent(editing)}` : '/api/accounts';
      const r = await fetch(url, {
        method: editing ? 'PATCH' : 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify(formValues()),
      });
      const d = await r.json().catch(() => ({}));
      if (!r.ok) { setMsg(d.error || 'Enregistrement impossible.', 'err'); return; }
      await loadAccounts();
      resetForm();
      setMsg('Boîte enregistrée. Elle sera synchronisée avec les autres.', 'ok');
      window.dispatchEvent(new CustomEvent('settings-saved', { detail: d }));
    } catch (e) {
      setMsg("Erreur réseau pendant l'enregistrement.", 'err');
    } finally {
      b.disabled = false;
    }
  }

  async function forget() {
    if (!accounts.length) { setMsg('Aucune boîte enregistrée.', 'err'); return; }
    if (!confirm('Supprimer toutes les boîtes mail enregistrées (adresses et mots de passe) ?\n'
      + 'Les bordereaux et ventes déjà importés sont conservés.')) return;
    for (const a of accounts.slice()) {
      await fetch(`/api/accounts/${encodeURIComponent(a.id)}`, { method: 'DELETE' });
    }
    await loadAccounts();
    resetForm();
    setMsg('Toutes les boîtes ont été retirées.', 'ok');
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
