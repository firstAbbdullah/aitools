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

  function focusUser() { setTimeout(() => dlg.querySelector('#user-form input')?.focus(), 30); }
  function setMode(m) {
    mode = m;
    dlg.querySelectorAll('[data-mode]').forEach(b => b.classList.toggle('active', b.dataset.mode === m));
    dlg.querySelectorAll('.register-only').forEach(el => el.classList.toggle('hidden', m !== 'register'));
    dlg.querySelectorAll('.login-only').forEach(el => el.classList.toggle('hidden', m === 'register'));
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
  // three panes in the window: sign in / forgotten password / the new recovery code
  const pane = name => {
    ['pane-user', 'pane-forgot', 'pane-code'].forEach(id => $(id).classList.toggle('hidden', id !== name));
    $('login-note').hidden = name !== 'pane-user';
  };
  function open(name) {
    if (name === 'admin') return openAdmin();  // old links: the admin has its own window now
    pane('pane-user');
    if (!dlg.open) dlg.showModal();
    show('user-msg', '');
    focusUser();
  }
  // admin sign-in: a separate small window from the link at the top of the screen (the /admin page without script)
  const adlg = $('admin-dialog');
  function openAdmin() {
    if (location.pathname === '/admin') {  // the page already shows its own sign-in form
      document.querySelector('.login-box input[name=passcode]')?.focus();
      return;
    }
    if (!adlg) { location.href = '/admin'; return; }
    document.querySelectorAll('dialog[open]').forEach(x => x !== adlg && x.close());
    if (!adlg.open) adlg.showModal();
    show('admin-msg', '');
    setTimeout(() => adlg.querySelector('input[name=passcode]').focus(), 30);
  }
  document.querySelectorAll('[data-open-admin]').forEach(a => a.addEventListener('click', e => {
    if (e.ctrlKey || e.metaKey || e.shiftKey || e.button) return;
    e.preventDefault();
    openAdmin();
  }));
  if (adlg) {
    $('admin-close').onclick = () => adlg.close();
    adlg.addEventListener('click', e => { if (e.target === adlg) adlg.close(); });
    adlg.addEventListener('close', () => { $('admin-form').reset(); show('admin-msg', ''); });
  }

  document.querySelectorAll('[data-open-login]').forEach(b => b.addEventListener('click', () => open(b.dataset.openLogin)));
  $('login-close').onclick = () => dlg.close();
  dlg.addEventListener('click', e => { if (e.target === dlg) dlg.close(); });
  dlg.querySelectorAll('[data-mode]').forEach(b => b.onclick = () => setMode(b.dataset.mode));

  // where to go after signing in: our own account pages only (the server checks the same rule)
  const safeNext = v => v === 'profile' ? '/profile'
    : (/^\/(profile(\/[A-Za-z0-9_\-\/]*)?|my-files|pipelines|classes|school(\/join\/[A-Za-z0-9_\-]{8,64})?)(#[a-z\-]{1,30})?$/.test(v || '') && !String(v).includes('//') ? v : null);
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
    show('user-msg', 'سجّل الدخول للوصول إلى ' + ({'/my-files': 'ملفاتك.', '/pipelines': 'مسارات عملك.'}[a.dataset.loginNext] || 'ملفك الشخصي.'), true);
  }));

  // a recovery code is shown once; the page moves on after «حفظت الرمز»
  let afterCode = null;
  function showCode(code, then) {
    afterCode = then;
    $('recovery-code').textContent = code;
    $('recovery-saved').checked = false; $('recovery-done').disabled = true;
    pane('pane-code');
    $('login-title').textContent = 'رمز الاسترداد';
  }
  $('recovery-saved').onchange = e => { $('recovery-done').disabled = !e.target.checked; };
  $('recovery-copy').onclick = async () => {
    try { await navigator.clipboard.writeText($('recovery-code').textContent); $('recovery-copy').textContent = 'نُسخ ✓'; } catch (_) { /* select it by hand */ }
  };
  $('recovery-done').onclick = () => { const f = afterCode; afterCode = null; if (f) f(); };
  window.showRecoveryCode = showCode;  // the profile page shows a new code the same way
  const finish = () => { if (next) location.href = next; else location.reload(); };

  $('forgot-open').onclick = () => {
    pane('pane-forgot'); $('login-title').textContent = 'نسيت كلمة المرور';
    const u = $('user-form').username.value.trim();
    $('recover-form').username.value = u; $('ask-form').username.value = u;
    setTimeout(() => (u ? $('recover-form').code : $('recover-form').username).focus(), 30);
  };
  $('forgot-back').onclick = () => { pane('pane-user'); $('login-title').textContent = 'تسجيل الدخول'; focusUser(); };
  dlg.querySelectorAll('[data-fmode]').forEach(b => b.onclick = () => {
    dlg.querySelectorAll('[data-fmode]').forEach(x => x.classList.toggle('active', x === b));
    $('recover-form').classList.toggle('hidden', b.dataset.fmode !== 'code');
    $('ask-form').classList.toggle('hidden', b.dataset.fmode !== 'ask');
  });
  const recRules = window.PasswordPolicy?.attach($('recover-password'), $('recover-pw-rules'), () => $('recover-form').username.value);
  $('recover-form').onsubmit = async e => {
    e.preventDefault();
    const f = e.target, btn = f.querySelector('[type=submit]');
    const weak = window.PasswordPolicy?.problem(f.password.value, f.username.value.trim());
    if (weak) { f.password.focus(); return show('recover-msg', weak); }
    if (f.password.value !== f.confirm.value) return show('recover-msg', 'تأكيد كلمة المرور غير مطابق.');
    btn.disabled = true;
    try {
      const r = await post('/auth/recover', {username: f.username.value.trim(), code: f.code.value, password: f.password.value, confirm: f.confirm.value});
      showCode(r.recovery_code, finish);
    } catch (err) { show('recover-msg', err.message); btn.disabled = false; }
  };
  $('ask-form').onsubmit = async e => {
    e.preventDefault();
    const f = e.target, btn = f.querySelector('[type=submit]');
    btn.disabled = true;
    try {
      await post('/auth/reset-request', {username: f.username.value.trim(), note: f.note.value.trim()});
      show('ask-msg', 'وصل طلبك. إذا كان الاسم صحيحًا ستعيّن لك الإدارة كلمة مرور جديدة وتتواصل معك.', true);
    } catch (err) { show('ask-msg', err.message); btn.disabled = false; }
  };
  dlg.addEventListener('close', () => { $('login-title').textContent = 'تسجيل الدخول'; if (afterCode) { const f = afterCode; afterCode = null; f(); } });

  $('reg-accept')?.addEventListener('change', e => { if (e.target.checked) show('user-msg', ''); });
  $('user-form').onsubmit = async e => {
    e.preventDefault();
    const f = e.target, btn = $('user-submit');
    const body = {username: f.username.value.trim(), password: f.password.value};
    if (mode === 'register') {
      const weak = window.PasswordPolicy?.problem(f.password.value, body.username);
      if (weak) { f.password.focus(); return show('user-msg', weak); }
      if (f.password.value !== f.confirm.value) return show('user-msg', 'تأكيد كلمة المرور غير مطابق.');
      if (!f.accept.checked) { f.accept.focus(); return show('user-msg', 'وافق على شروط الاستخدام وسياسة الخصوصية لإنشاء الحساب.'); }
      body.accept = true;
      try { const ref = localStorage.getItem('mj-ref'); if (ref) body.ref = ref; } catch (_) {}
      body.full_name = f.full_name.value.trim();
      const aud = f.querySelector('input[name="audience"]:checked')?.value;
      if (aud) body.audience = aud;
    }
    btn.disabled = true;
    try {
      const r = await post(mode === 'register' ? '/auth/register' : '/auth/login', body);
      if (r.weak_password) sessionStorage.setItem('pw-weak', '1');  // shown once the page has reloaded
      if (mode === 'register') { try { localStorage.removeItem('mj-ref'); } catch (_) {} }
      if (mode === 'register' && r.recovery_code) return showCode(r.recovery_code, finish);
      show('user-msg', 'تم تسجيل الدخول.', true);
      finish();
    } catch (err) { show('user-msg', err.message); btn.disabled = false; }
  };
  if ($('admin-form')) $('admin-form').onsubmit = async e => {
    e.preventDefault();
    const btn = e.target.querySelector('button[type=submit]');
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
      if (window.MjOffline) await window.MjOffline.clear().catch(() => {});
      await post('/auth/logout').catch(() => {});
      if (location.pathname === '/profile') location.href = '/'; else location.reload();
    };
    menu.querySelectorAll('[data-org-switch]').forEach(b => b.onclick = async () => {
      b.disabled = true;
      try { await post('/profile/org/switch', {school: +b.dataset.orgSwitch}); location.reload(); } catch (_) { b.disabled = false; }
    });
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

  // ----- progress while a file is prepared and downloaded -----
  // A small bar appears when a download takes more than a moment: "preparing" until the server answers, then
  // the share received (from Content-Length) while the file arrives. Quick requests never show it.
  const fmtMB = b => b < 1048576 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  let netBox = null, netJobs = 0;
  function netProgress(label) {
    if (!netBox) {
      netBox = document.createElement('div');
      netBox.id = 'net-progress';
      netBox.className = 'net-progress no-print';
      netBox.setAttribute('role', 'status');
      netBox.setAttribute('aria-live', 'polite');
      netBox.innerHTML = '<span class="np-text"></span><span class="np-bar"><span></span></span>';
      document.body.appendChild(netBox);
    }
    netJobs++;
    let shown = false, finished = false, idle = null;
    const show = () => { if (!finished) { shown = true; netBox.classList.add('show'); } };
    const timer = setTimeout(show, 350);
    const set = (text, share) => {
      netBox.querySelector('.np-text').textContent = text;
      netBox.classList.toggle('indeterminate', share == null);
      netBox.querySelector('.np-bar span').style.width = share == null ? '' : `${Math.round(share * 100)}%`;
    };
    const done = () => {
      if (finished) return;
      finished = true;
      clearTimeout(timer); clearTimeout(idle);
      if (--netJobs <= 0) { netJobs = 0; netBox.classList.remove('show'); }
    };
    const watchdog = () => { clearTimeout(idle); idle = setTimeout(done, 120000); };  // never left on screen
    set(label, null);
    watchdog();
    return {
      bytes(loaded, total) {
        watchdog();
        if (!shown && loaded < total / 2) show();
        set(total ? `جارٍ التنزيل… ${Math.round(100 * loaded / total)}% (${fmtMB(loaded)} من ${fmtMB(total)})` : `جارٍ التنزيل… ${fmtMB(loaded)}`,
          total ? loaded / total : null);
      },
      done,
    };
  }
  window.platformProgress = netProgress;
  // the response body passes through unchanged; counting it drives the bar
  function tracked(res, job) {
    if (!res.ok || !res.body || typeof ReadableStream === 'undefined') { job.done(); return res; }
    const total = +res.headers.get('Content-Length') || 0, reader = res.body.getReader();
    let loaded = 0;
    const stream = new ReadableStream({
      async pull(ctrl) {
        try {
          const {done, value} = await reader.read();
          if (done) { job.done(); ctrl.close(); return; }
          loaded += value.byteLength;
          job.bytes(loaded, total);
          ctrl.enqueue(value);
        } catch (err) { job.done(); ctrl.error(err); }
      },
      cancel(reason) { job.done(); return reader.cancel(reason); },
    });
    return new Response(stream, {status: res.status, statusText: res.statusText, headers: res.headers});
  }
  const DOWNLOADS = [/\/tools\/[^/]+\/export\//, /\/profile\/files\/\d+\/repeat$/, /\/profile\/files\/\d+$/, /\/profile\/files\/(zip|merge)$/,
    /\/tools\/batch\/[0-9a-f]+\/zip$/];
  const headerOf = (init, name) => {
    const h = init?.headers;
    if (!h) return null;
    if (h instanceof Headers) return h.get(name);
    const k = Object.keys(h).find(x => x.toLowerCase() === name.toLowerCase());
    return k ? h[k] : null;
  };

  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    const init = args[1] || {};
    const method = String(init.method || 'GET').toUpperCase();
    // the profile logo is already on the server: send the word "profile" instead of the image itself
    const saved = window.PROFILE_LOGO_DATA;
    if (saved && /\/tools\/[^/]+\/export(-preview)?\//.test(url) && typeof init.body === 'string') {
      const quoted = JSON.stringify(saved);
      if (init.body.includes(quoted)) args[1] = {...args[1], body: args[1].body.split(quoted).join('"profile"')};
    }
    // the tool's options go with the file, so "ملفاتي" can reopen the tool set the same way
    const tool = url.match(/\/tools\/([^/]+)\/export\//)?.[1];
    if (tool && typeof args[1]?.body === 'string' && args[1].body.length < 4e6) {
      const opts = window.PlatformWork?.settingsOf?.(tool);
      if (opts && Object.keys(opts).length) {
        try {
          const body = JSON.parse(args[1].body);
          if (body && typeof body === 'object' && !Array.isArray(body) && !body._settings) {
            body._settings = opts;
            args[1] = {...args[1], body: JSON.stringify(body)};
          }
        } catch (_) { /* not JSON: sent as it is */ }
      }
    }
    const inBatch = !!headerOf(init, 'X-Batch-Token');
    const download = !inBatch && (method !== 'GET' || /\/profile\/files\/\d+$|\/zip$/.test(url)) && DOWNLOADS.some(r => r.test(url));
    const job = download ? netProgress(method === 'GET' ? 'جارٍ بدء التنزيل…' : 'جارٍ تجهيز الملف…') : null;
    let res;
    try { res = await nativeFetch(...args); }
    catch (err) { job?.done(); throw err; }
    if (job) res = tracked(res, job);
    // every finished file (a tool export, or a file made again from "ملفاتي"): summary bar + next steps
    if (res.ok && !inBatch && (/\/tools\/[^/]+\/export\//.test(url) || /\/profile\/files\/\d+\/repeat$/.test(url))) {
      res.clone().blob().then(b => {
        exportSummary(res, b.size);
        const name = fileNameOf(res);
        const toolId = res.headers.get('X-Export-Tool') || '';
        document.dispatchEvent(new CustomEvent('platform:exported', {detail: {blob: b, name,
          ext: (name.match(/\.([a-z0-9]+)$/i)?.[1] || '').toLowerCase(), tool: toolId,
          saved: res.headers.get('X-Saved-File') || '', repeat: /\/repeat$/.test(url)}}));
      }).catch(() => exportSummary(res, +res.headers.get('Content-Length') || 0));
    }
    return res;
  };
})();
