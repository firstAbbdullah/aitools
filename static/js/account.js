(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const dlg = $('login-dialog');
  let mode = 'login';

  async function post(url, body) {
    const res = await fetch(url, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body || {})});
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || 'تعذر إتمام الطلب، حاول مرة أخرى.');
    return data;
  }
  const show = (el, text, ok) => { $(el).innerHTML = text ? `<div class="alert ${ok ? 'ok' : 'error'}" role="status">${esc(text)}</div>` : ''; };

  function pane(name) {
    dlg.querySelectorAll('[data-pane]').forEach(b => b.classList.toggle('active', b.dataset.pane === name));
    $('pane-user').classList.toggle('hidden', name !== 'user');
    $('pane-admin').classList.toggle('hidden', name !== 'admin');
    show('user-msg', ''); show('admin-msg', '');
    setTimeout(() => dlg.querySelector(`#pane-${name} input`).focus(), 30);
  }
  function setMode(m) {
    mode = m;
    dlg.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('active', b.dataset.mode === m));
    dlg.querySelectorAll('.register-only').forEach(el => el.classList.toggle('hidden', m !== 'register'));
    const f = $('user-form');
    f.confirm.required = m === 'register';
    f.password.autocomplete = m === 'register' ? 'new-password' : 'current-password';
    $('user-submit').textContent = m === 'register' ? 'إنشاء الحساب' : 'دخول';
    show('user-msg', '');
    if (m === 'register') regRules?.update();
  }
  // live password rules while creating an account (signing in accepts any existing password)
  const regRules = window.PasswordPolicy?.attach($('user-password'), $('reg-pw-rules'), () => $('user-form').username.value);
  $('user-form').username.addEventListener('input', () => { if (mode === 'register') regRules?.update(); });
  function open(name) {
    if (!dlg.open) dlg.showModal();
    pane(name || 'user');
  }

  document.querySelectorAll('[data-open-login]').forEach(b => b.addEventListener('click', () => open(b.dataset.openLogin)));
  $('login-close').onclick = () => dlg.close();
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  dlg.querySelectorAll('[data-pane]').forEach(b => b.onclick = () => pane(b.dataset.pane));
  dlg.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));

  // where to go after signing in: our own account pages only (the server checks the same rule)
  const safeNext = v => v === 'profile' ? '/profile'
    : (/^\/(profile(\/[A-Za-z0-9_\-\/]*)?|my-files)$/.test(v || '') && !String(v).includes('//') ? v : null);
  const signedIn = document.body.dataset.signedIn === '1';
  let next = null;
  // /?login=1&next=... (the sign-in page, e.g. after opening /profile or /my-files signed out) opens the dialog
  const qs = new URLSearchParams(location.search);
  if (qs.get('login') === '1') {
    next = safeNext(qs.get('next'));
    history.replaceState(null, '', location.pathname + location.hash);
    if (signedIn) { if (next) location.href = next; }
    else open('user');
  }
  // "الملف الشخصي" / "ملفاتي" stay visible to visitors: a click opens sign-in here, then goes where they meant
  document.querySelectorAll('[data-login-next]').forEach(a => a.addEventListener('click', e => {
    if (signedIn || e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;  // new-tab clicks use the server redirect
    e.preventDefault();
    next = safeNext(a.dataset.loginNext);
    open('user');
    show('user-msg', 'سجّل الدخول للوصول إلى ' + (a.dataset.loginNext === '/my-files' ? 'ملفاتك.' : 'ملفك الشخصي.'), true);
  }));

  $('user-form').onsubmit = async e => {
    e.preventDefault();
    const f = e.target, btn = $('user-submit');
    const body = {username: f.username.value.trim(), password: f.password.value};
    if (mode === 'register') {
      const weak = window.PasswordPolicy?.problem(f.password.value, body.username);
      if (weak) { f.password.focus(); return show('user-msg', weak); }
      if (f.password.value !== f.confirm.value) return show('user-msg', 'تأكيد كلمة المرور غير مطابق.');
      body.full_name = f.full_name.value.trim();
    }
    btn.disabled = true;
    try {
      const r = await post(mode === 'register' ? '/auth/register' : '/auth/login', body);
      if (r.weak_password) sessionStorage.setItem('pw-weak', '1');  // shown once the page has reloaded
      show('user-msg', mode === 'register' ? 'تم إنشاء الحساب بنجاح.' : 'تم تسجيل الدخول.', true);
      if (next) location.href = next; else location.reload();
    } catch (err) { show('user-msg', err.message); btn.disabled = false; }
  };
  $('admin-form').onsubmit = async e => {
    e.preventDefault();
    const btn = e.target.querySelector('button');
    btn.disabled = true;
    try {
      await post('/admin/login', {passcode: e.target.passcode.value});
      location.href = '/admin';
    } catch (err) { show('admin-msg', err.message); btn.disabled = false; e.target.passcode.select(); }
  };

  // account dropdown
  const toggle = $('account-toggle'), menu = $('account-dropdown');
  if (toggle) {
    toggle.onclick = e => {
      e.stopPropagation();
      const on = menu.classList.toggle('hidden') === false;
      toggle.setAttribute('aria-expanded', on);
    };
    document.addEventListener('click', e => { if (!menu.contains(e.target)) { menu.classList.add('hidden'); toggle.setAttribute('aria-expanded', 'false'); } });
    document.addEventListener('keydown', e => { if (e.key === 'Escape') menu.classList.add('hidden'); });
    $('account-logout').onclick = async () => {
      await post('/auth/logout').catch(() => {});
      if (location.pathname === '/profile') location.href = '/'; else location.reload();
    };
    menu.querySelectorAll('[data-open-login]').forEach(b => b.addEventListener('click', () => menu.classList.add('hidden')));
  }

  // ----- export notices: saved copy for signed-in users, a gentle hint for visitors -----
  function toast(html, kind) {
    let box = document.getElementById('toast-box');
    if (!box) { box = document.createElement('div'); box.id = 'toast-box'; box.className = 'toast-box no-print'; box.setAttribute('aria-live', 'polite'); document.body.appendChild(box); }
    const t = document.createElement('div');
    t.className = 'toast ' + (kind || '');
    t.innerHTML = html + '<button type="button" class="toast-x" aria-label="إغلاق">✕</button>';
    t.querySelector('.toast-x').onclick = () => t.remove();
    box.appendChild(t);
    setTimeout(() => t.remove(), 7000);
  }
  window.platformToast = toast;
  // signed in with a password older than the policy: suggest a stronger one (once per sign-in)
  if (sessionStorage.getItem('pw-weak') && document.body.dataset.signedIn === '1') {
    sessionStorage.removeItem('pw-weak');
    toast('كلمة مرورك الحالية لا تستوفي شروط الأمان الجديدة. <a href="/profile#security">غيّرها الآن</a> إلى كلمة مرور قوية.', 'warn');
  }

  // ----- confirmation dialog (instead of the browser's plain confirm) -----
  // platformConfirm('message', {title, ok, cancel, danger, detail}) -> Promise<boolean>
  function platformConfirm(message, opts = {}) {
    let d = document.getElementById('confirm-dialog');
    if (!d) {
      d = document.createElement('dialog');
      d.id = 'confirm-dialog';
      d.setAttribute('aria-labelledby', 'confirm-title');
      d.setAttribute('aria-describedby', 'confirm-text');
      d.innerHTML = `<div class="dialog-head"><h3 id="confirm-title"></h3></div>
        <div class="dialog-body"><p id="confirm-text"></p><div id="confirm-detail" class="confirm-detail"></div>
        <div class="row confirm-actions"><button type="button" class="btn" data-confirm="ok"></button>
        <button type="button" class="btn secondary" data-confirm="cancel"></button></div></div>`;
      document.body.appendChild(d);
    }
    d.querySelector('#confirm-title').textContent = opts.title || 'تأكيد';
    d.querySelector('#confirm-text').textContent = message;
    const detail = d.querySelector('#confirm-detail');
    detail.innerHTML = opts.detail || '';
    detail.hidden = !opts.detail;
    const ok = d.querySelector('[data-confirm=ok]'), cancel = d.querySelector('[data-confirm=cancel]');
    ok.textContent = opts.ok || 'تأكيد';
    cancel.textContent = opts.cancel || 'إلغاء';
    ok.className = 'btn' + (opts.danger ? ' danger' : '');
    return new Promise(resolve => {
      const done = v => { d.close(); resolve(v); };
      ok.onclick = () => done(true);
      cancel.onclick = () => done(false);
      d.oncancel = e => { e.preventDefault(); done(false); };   // Esc = cancel
      d.onclick = e => { if (e.target === d) done(false); };    // click outside = cancel
      d.showModal();
      (opts.danger ? cancel : ok).focus();                       // a destructive action is never the default
    });
  }
  window.platformConfirm = platformConfirm;

  // ----- summary bar after every export: name, type, size, and whether a copy went to "ملفاتي" -----
  const KIND = {pdf: 'PDF', xlsx: 'Excel', xls: 'Excel', csv: 'CSV', pptx: 'PowerPoint', zip: 'ZIP', txt: 'نص TXT', docx: 'Word'};
  const sizeText = b => !b ? '' : b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  function fileNameOf(res) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (star) { try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ } }
    return cd.match(/filename="([^"]+)"/)?.[1] || 'الملف';
  }
  let barTimer = null;
  function exportSummary(res, size) {
    const name = fileNameOf(res), ext = (name.match(/\.([a-z0-9]+)$/i)?.[1] || '').toLowerCase();
    const saved = res.headers.get('X-Saved-File') || '';
    const signed = document.body.dataset.signedIn === '1';
    let state, status;
    if (/^\d+$/.test(saved)) {
      state = 'ok';
      status = '<span class="es-pill ok">✓ حُفظ تلقائيًا في «ملفاتي»</span><a class="btn secondary sm" href="/my-files">فتح ملفاتي</a>';
    } else if (saved === 'guest' || !signed) {
      state = 'guest';
      status = '<span class="es-pill">تم التنزيل المباشر على جهازك</span><button type="button" class="btn secondary sm" data-open-login="user">سجّل الدخول للحفظ التلقائي</button>';
    } else if (saved === 'full') {
      state = 'warn';
      status = `<span class="es-pill warn">${esc(decodeURIComponent(res.headers.get('X-Saved-File-Message') || 'لم تُحفظ نسخة من الملف.'))}</span><a class="btn secondary sm" href="/my-files">إدارة ملفاتي</a>`;
    } else if (saved === 'error') {
      state = 'warn';
      status = '<span class="es-pill warn">تم التنزيل، وتعذّر حفظ نسخة في «ملفاتي»</span>';
    } else {
      state = 'info';
      status = '<span class="es-pill">تم التنزيل المباشر؛ هذه الصيغة لا تُحفظ في «ملفاتي»</span>';
    }
    let bar = document.getElementById('export-bar');
    if (!bar) {
      bar = document.createElement('div');
      bar.id = 'export-bar';
      bar.className = 'export-bar no-print';
      bar.setAttribute('role', 'status');
      bar.setAttribute('aria-live', 'polite');
      document.body.appendChild(bar);
      bar.addEventListener('mouseenter', () => clearTimeout(barTimer));
      bar.addEventListener('focusin', () => clearTimeout(barTimer));
      bar.addEventListener('mouseleave', () => armBar());
    }
    let extra = {facts: [], warnings: []};
    try { extra = JSON.parse(decodeURIComponent(res.headers.get('X-Export-Summary') || '')) || extra; } catch (_) { /* no summary */ }
    const facts = (extra.facts || []).map(([k, v]) => ` · <span class="es-fact">${esc(k)}: <bdi>${esc(v)}</bdi></span>`).join('');
    const warns = (extra.warnings || []).map(w => `<li>${esc(w)}</li>`).join('');
    if (warns && state === 'ok') state = 'ok-warn';
    bar.dataset.state = state;
    bar.innerHTML = `<span class="es-ico" aria-hidden="true">${esc((KIND[ext] || ext.toUpperCase() || 'ملف').slice(0, 5))}</span>
      <div class="es-main"><b class="es-name" dir="auto" title="${esc(name)}">${esc(name)}</b>
        <span class="es-meta"><span class="es-kind">النوع: <bdi>${esc(KIND[ext] || ext.toUpperCase() || 'ملف')}</bdi></span>${size ? ` · <span class="es-size">الحجم: <bdi dir="rtl">${sizeText(size)}</bdi></span>` : ''}${facts}</span>
        ${warns ? `<ul class="es-warn" aria-label="تنبيهات">${warns}</ul>` : ''}</div>
      <div class="es-status">${status}</div>
      <button type="button" class="es-x" aria-label="إغلاق الملخص">✕</button>`;
    bar.querySelector('.es-x').onclick = () => bar.classList.remove('show');
    bar.querySelectorAll('[data-open-login]').forEach(b => b.onclick = () => { bar.classList.remove('show'); open('user'); });
    requestAnimationFrame(() => bar.classList.add('show'));
    armBar();
  }
  function armBar() {
    clearTimeout(barTimer);
    barTimer = setTimeout(() => document.getElementById('export-bar')?.classList.remove('show'), 15000);
  }
  window.platformExportSummary = exportSummary;

  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    // the profile logo is already on the server: send the word "profile" instead of the image itself
    const saved = window.PROFILE_LOGO_DATA;
    if (saved && /\/tools\/[^/]+\/export(-preview)?\//.test(url) && typeof args[1]?.body === 'string') {
      const quoted = JSON.stringify(saved);
      if (args[1].body.includes(quoted)) args[1] = {...args[1], body: args[1].body.split(quoted).join('"profile"')};
    }
    const res = await nativeFetch(...args);
    // every finished file (a tool export, or a file made again from "ملفاتي"): summary bar + next steps
    if (res.ok && (/\/tools\/[^/]+\/export\//.test(url) || /\/profile\/files\/\d+\/repeat$/.test(url))) {
      res.clone().blob().then(b => {
        exportSummary(res, b.size);
        const name = fileNameOf(res);
        document.dispatchEvent(new CustomEvent('platform:exported', {detail: {blob: b, name,
          ext: (name.match(/\.([a-z0-9]+)$/i)?.[1] || '').toLowerCase(), tool: res.headers.get('X-Export-Tool') || '',
          saved: res.headers.get('X-Saved-File') || ''}}));
      }).catch(() => exportSummary(res, +res.headers.get('Content-Length') || 0));
    }
    return res;
  };
})();
