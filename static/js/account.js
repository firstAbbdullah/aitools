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
  }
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
      if (f.password.value !== f.confirm.value) return show('user-msg', 'تأكيد كلمة المرور غير مطابق.');
      body.full_name = f.full_name.value.trim();
    }
    btn.disabled = true;
    try {
      await post(mode === 'register' ? '/auth/register' : '/auth/login', body);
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
  let hinted = false;
  const nativeFetch = window.fetch.bind(window);
  window.fetch = async (...args) => {
    const res = await nativeFetch(...args);
    const url = typeof args[0] === 'string' ? args[0] : (args[0] && args[0].url) || '';
    if (res.ok && /\/tools\/[^/]+\/export\//.test(url)) {
      const saved = res.headers.get('X-Saved-File');
      if (saved === 'guest') {
        if (!hinted) {
          hinted = true;
          toast('سجّل الدخول ليُحفظ كل ملف تُنشئه تلقائيًا في صفحة «الملف». <button type="button" class="link-btn" data-open-login="user">تسجيل الدخول</button>');
          document.querySelectorAll('.toast [data-open-login]').forEach(b => b.onclick = () => open('user'));
        }
      } else if (/^\d+$/.test(saved || '')) {
        toast('حُفظت نسخة من الملف في <a href="/profile#my-files">ملفاتي وتنزيلاتي</a>.', 'ok');
      } else if (saved === 'full') {
        toast('' + esc(decodeURIComponent(res.headers.get('X-Saved-File-Message') || 'لم تُحفظ نسخة من الملف.')), 'warn');
      }
    }
    return res;
  };
})();
