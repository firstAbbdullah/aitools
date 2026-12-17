// Admin: database backups (take, check, keep, download behind the passcode) and the integrity check.
(() => {
  const $ = id => document.getElementById(id);
  if (!$('sec-backup')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const when = v => v ? new Date(v).toLocaleString('ar', {dateStyle: 'medium', timeStyle: 'short'}) : '—';
  const size = n => n >= 1048576 ? `${(n / 1048576).toFixed(1)} م.ب` : `${Math.max(1, Math.round(n / 1024))} ك.ب`;
  const say = (id, text, kind) => { $(id).innerHTML = text ? `<div class="alert ${kind || 'ok'}" role="${kind === 'error' ? 'alert' : 'status'}">${esc(text)}</div>` : ''; };
  const ask = (text, opts) => window.platformConfirm ? window.platformConfirm(text, opts) : Promise.resolve(confirm(text));
  async function call(url, opts = {}) {
    const res = await fetch(url, {...opts, headers: {'Content-Type': 'application/json', ...(opts.headers || {})}});
    if (res.status === 401) { location.reload(); throw new Error('انتهت جلسة الأدمن'); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'فشل الطلب');
    return body;
  }
  const EVERY = h => h ? (h < 24 ? `كل ${h} ساعات` : h === 24 ? 'يوميًا' : h === 168 ? 'أسبوعيًا' : `كل ${h / 24} أيام`) : 'معطّل';
  const KIND = {manual: 'يدوي', auto: 'تلقائي'};
  const TABLES = {users: 'الحسابات', user_files: 'الملفات', user_drafts: 'المسودات', share_links: 'روابط المشاركة', audit_log: 'سجل النشاط', user_pipelines: 'مسارات العمل', user_folders: 'المجلدات'};
  const counts = t => Object.entries(t || {}).filter(([k]) => TABLES[k]).map(([k, v]) => `${TABLES[k]}: ${v}`).join('، ');
  let st = null;

  function render(s) {
    st = s;
    $('bk-problem').innerHTML = s.problem ? `<div class="alert error" role="alert">${esc(s.problem)}</div>` : '';
    const check = s.last_check;
    $('bk-facts').innerHTML = [
      ['آخر نسخة', s.last ? when(s.last) : 'لم تُؤخذ بعد'],
      ['النسخ التلقائي', s.every_hours ? `${EVERY(s.every_hours)} — القادمة نحو ${when(s.next)}` : 'معطّل'],
      ['المحفوظ', `${s.backups.length} نسخة (${size(s.total || 0)}) — يُحتفظ بآخر ${s.keep}`],
      ['آخر فحص سلامة', check ? `${check.ok ? 'سليمة' : 'وُجدت مشكلات'} — ${when(check.at)}` : 'لم تُفحص بعد'],
      ['المجلد على الخادم', `<bdi dir="ltr">${esc(s.folder)}</bdi>`],
    ].map(([k, v]) => `<div><dt>${k}</dt><dd>${k === 'المجلد على الخادم' ? v : esc(v)}</dd></div>`).join('');
    $('bk-count').textContent = s.backups.length;
    $('bk-every').innerHTML = s.every_choices.map(h => `<option value="${h}"${h === s.every_hours ? ' selected' : ''}>${EVERY(h)}</option>`).join('');
    $('bk-keep').innerHTML = s.keep_choices.map(n => `<option value="${n}"${n === s.keep ? ' selected' : ''}>${n} نسخ</option>`).join('');
    $('bk-body').innerHTML = s.backups.map(b => `<tr data-name="${esc(b.name)}">
      <td><bdi dir="ltr" class="bk-name">${esc(b.name)}</bdi>${b.tables ? `<div class="muted bk-tables">${esc(counts(b.tables))}</div>` : ''}</td>
      <td>${when(b.created_at)}</td><td>${KIND[b.kind] || esc(b.kind)}</td><td>${size(b.size)}</td>
      <td><span class="badge ${b.integrity === 'ok' ? 'ok' : b.integrity ? 'no' : ''}">${b.integrity === 'ok' ? 'سليمة' : b.integrity ? 'تالفة' : 'غير مفحوصة'}</span>${b.verified_at ? `<div class="muted bk-tables">فُحصت ${when(b.verified_at)}</div>` : ''}</td>
      <td class="bk-acts"><button class="btn secondary sm" data-bk="verify">فحص</button><button class="btn secondary sm" data-bk="download">تنزيل</button><button class="btn red sm" data-bk="delete">حذف</button></td></tr>`).join('');
    $('bk-empty').hidden = !!s.backups.length;
    $('bk-now').disabled = !!s.problem;
  }
  const load = () => call('/admin/api/backups').then(render).catch(err => say('bk-msg', err.message, 'error'));

  async function busy(btn, text, fn) {
    const old = btn.textContent; btn.disabled = true; btn.textContent = text;
    try { await fn(); } catch (err) { say('bk-msg', err.message, 'error'); }
    finally { btn.disabled = false; btn.textContent = old; }
  }
  $('bk-now').onclick = () => busy($('bk-now'), 'جارٍ النسخ والفحص…', async () => {
    const r = await call('/admin/api/backups', {method: 'POST'});
    render(r.status);
    say('bk-msg', `أُخذت النسخة «${r.backup.name}» (${size(r.backup.size)}) واجتازت فحص السلامة في ${r.backup.seconds} ث.`);
  });
  $('bk-check').onclick = () => busy($('bk-check'), 'جارٍ الفحص…', async () => {
    const r = await call('/admin/api/db/check', {method: 'POST'});
    const box = $('bk-check-out');
    box.hidden = false;
    box.className = `bk-check-out ${r.ok ? 'ok' : 'bad'}`;
    box.innerHTML = `<strong>${r.ok ? 'قاعدة البيانات سليمة' : 'وُجدت مشكلات في قاعدة البيانات'}</strong>
      <span>PRAGMA integrity_check: <bdi dir="ltr">${esc(r.messages.slice(0, 5).join(' | '))}</bdi></span>
      <span class="muted">الحجم ${size(r.size)}${r.wal_size ? ` + سجل كتابة ${size(r.wal_size)}` : ''} · ${r.pages} صفحة (${r.free_pages} فارغة) · وضع السجل ${esc(r.journal_mode)} · ${r.seconds} ث</span>
      <span class="muted">${esc(counts(r.tables))}</span>
      ${r.ok ? '' : '<span>خذ نسخة احتياطية من آخر نسخة سليمة، وراجع سجل الأخطاء قبل أي تعديل.</span>'}`;
    load();
  });
  $('bk-settings').onsubmit = async e => {
    e.preventDefault();
    try {
      const r = await call('/admin/api/backups/settings', {method: 'PUT', body: JSON.stringify({every_hours: +$('bk-every').value, keep: +$('bk-keep').value})});
      render(r.status);
      say('bk-msg', 'حُفظ إعداد النسخ التلقائي.');
    } catch (err) { say('bk-msg', err.message, 'error'); }
  };

  // ------------------------------------------------------------ per-backup actions
  const dlg = $('bk-dialog');
  let pending = null;
  $('bk-body').addEventListener('click', async e => {
    const b = e.target.closest('[data-bk]');
    if (!b) return;
    const name = b.closest('tr').dataset.name;
    if (b.dataset.bk === 'verify') {
      await busy(b, '…', async () => {
        const r = await call(`/admin/api/backups/${encodeURIComponent(name)}/verify`, {method: 'POST'});
        say('bk-msg', r.integrity === 'ok' ? `النسخة «${name}» سليمة وبصمتها مطابقة.` : `النسخة «${name}» تالفة: ${r.hash_ok ? '' : 'بصمتها تغيّرت. '}${r.messages.slice(0, 3).join(' | ')}`, r.integrity === 'ok' ? 'ok' : 'error');
        load();
      });
    } else if (b.dataset.bk === 'delete') {
      if (!await ask('ستُحذف هذه النسخة من الخادم نهائيًا.', {title: 'حذف النسخة الاحتياطية؟', ok: 'حذف', danger: true, detail: `<bdi dir="ltr">${esc(name)}</bdi>`})) return;
      try { render((await call(`/admin/api/backups/${encodeURIComponent(name)}`, {method: 'DELETE'})).status); say('bk-msg', 'حُذفت النسخة.'); }
      catch (err) { say('bk-msg', err.message, 'error'); }
    } else if (b.dataset.bk === 'download') {
      pending = name;
      $('bk-dl-name').innerHTML = `<bdi dir="ltr">${esc(name)}</bdi>`;
      $('bk-dl-pass').value = '';
      say('bk-dl-msg', '');
      dlg.showModal();
      $('bk-dl-pass').focus();
    }
  });
  dlg.addEventListener('click', e => { if (e.target === dlg || e.target.closest('[data-bk-close]')) dlg.close(); });
  dlg.addEventListener('close', () => { $('bk-dl-pass').value = ''; });
  $('bk-dl-form').onsubmit = async e => {
    e.preventDefault();
    const go = $('bk-dl-go');
    go.disabled = true;
    try {
      const res = await fetch(`/admin/api/backups/${encodeURIComponent(pending)}/download`,
        {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({passcode: $('bk-dl-pass').value})});
      $('bk-dl-pass').value = '';
      if (res.status === 401) { location.reload(); return; }
      if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.detail || 'تعذّر التنزيل'); }
      const blob = await res.blob();
      const a = document.createElement('a');
      a.href = URL.createObjectURL(blob); a.download = pending;
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      dlg.close();
      say('bk-msg', `نُزّلت النسخة «${pending}». احفظها في مكان آمن.`);
    } catch (err) { say('bk-dl-msg', err.message, 'error'); $('bk-dl-pass').focus(); }
    finally { go.disabled = false; }
  };
  load();
})();
