// Profile: expiring share links (create, copy once, follow, disable) and the account's activity log.
(() => {
  const $ = id => document.getElementById(id);
  if (!$('sh-list') || !$('act-list')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (html, kind) => window.platformToast?.(html, kind || 'ok');
  const ask = (text, opts) => window.platformConfirm ? window.platformConfirm(text, opts) : Promise.resolve(confirm(text));
  const LABEL = {pdf: 'PDF', xlsx: 'Excel', csv: 'CSV', pptx: 'PowerPoint', zip: 'ZIP', docx: 'Word'};
  const when = v => v ? new Date(v).toLocaleString('ar', {dateStyle: 'medium', timeStyle: 'short'}) : '';
  const msg = (id, text, bad) => { $(id).innerHTML = text ? `<div class="alert${bad ? ' error' : ' ok'}" role="${bad ? 'alert' : 'status'}">${esc(text)}</div>` : ''; };
  async function call(url, opts = {}) {
    const res = await fetch(url, {credentials: 'same-origin', ...opts,
      headers: {...(opts.body ? {'Content-Type': 'application/json'} : {}), ...(opts.headers || {})}});
    let data = {};
    try { data = await res.json(); } catch (_) { /* empty reply */ }
    if (!res.ok) throw new Error(data.detail || 'تعذّر إكمال الطلب.');
    return data;
  }
  function left(iso) {
    const s = (new Date(iso) - Date.now()) / 1000;
    if (s <= 0) return 'انتهى';
    if (s < 3600) return `${Math.max(1, Math.round(s / 60))} دقيقة`;
    if (s < 48 * 3600) return `${Math.round(s / 3600)} ساعة`;
    return `${Math.round(s / 86400)} يوم`;
  }
  const STATE = {active: ['نشط', 'ok'], expired: ['منتهي الصلاحية', 'muted'], revoked: ['معطّل', 'off']};

  // ------------------------------------------------------------ links list
  let show = 'active', links = [];
  function linkItem(l, compact) {
    const [label, tone] = STATE[l.state] || [l.state, ''];
    const facts = [
      l.state === 'active' ? `يبقى ${left(l.expires_at)} (حتى ${when(l.expires_at)})` : l.state === 'expired' ? `انتهى ${when(l.expires_at)}` : `عُطّل ${when(l.revoked_at)}`,
      l.downloads ? `نُزّل ${l.downloads} مرة، آخرها ${when(l.last_access)}` : 'لم يُنزَّل بعد',
    ];
    return `<li class="sh-item st-${l.state}" data-share="${l.id}">
      <div class="sh-main">${compact ? '' : `<strong><bdi>${esc(l.file_name)}</bdi> <span class="muted">${LABEL[l.file_fmt] || esc(l.file_fmt)}</span></strong>`}
        <span class="sh-tags"><span class="sh-state ${tone}">${label}</span>${l.protected ? '<span class="sh-lock" title="يُطلب رمز مرور قبل التنزيل">محمي برمز</span>' : ''}<span class="sh-hint" title="آخر أحرف الرابط، لتمييزه">…<bdi dir="ltr">${esc(l.hint)}</bdi></span></span>
        <span class="muted sh-facts">${facts.map(esc).join(' · ')}</span></div>
      ${l.state === 'active' ? `<button type="button" class="btn secondary sm danger-text" data-revoke="${l.id}">تعطيل</button>` : ''}</li>`;
  }
  function render() {
    const shown = show === 'active' ? links.filter(l => l.state === 'active') : links;
    const active = links.filter(l => l.state === 'active').length;
    $('sh-count').textContent = active;
    $('sh-list').innerHTML = shown.map(l => linkItem(l)).join('');
    $('sh-empty').hidden = !!shown.length;
    $('sh-empty').textContent = show === 'active' ? 'لا توجد روابط نشطة الآن. أنشئ رابطًا من زر «المزيد» بجانب أي ملف في «ملفاتي».' : 'لم تُنشئ روابط خلال آخر 30 يومًا.';
  }
  async function refresh() {
    try { links = (await call('/profile/shares')).links; render(); }
    catch (err) { msg('sh-msg', err.message, true); }
  }
  document.querySelectorAll('[data-sh-show]').forEach(b => b.onclick = () => {
    show = b.dataset.shShow;
    document.querySelectorAll('[data-sh-show]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-pressed', String(x === b)); });
    render();
  });
  async function revoke(id, btn) {
    const l = links.find(x => x.id === id) || {};
    if (!await ask('لن يفتح هذا الرابط الملف بعد الآن، ولا يمكن إعادة تفعيله (يمكنك إنشاء رابط جديد).',
      {title: 'تعطيل الرابط؟', ok: 'تعطيل', danger: true, detail: `<bdi>${esc(l.file_name || '')}</bdi> · …<bdi dir="ltr">${esc(l.hint || '')}</bdi>`})) return;
    btn.disabled = true;
    try {
      await call(`/profile/shares/${id}`, {method: 'DELETE'});
      toast('عُطّل الرابط؛ من يفتحه الآن يرى أنه معطّل.');
      await refresh();
      if (dlg.open && current) await fileLinks(current.id);
      loadActivity(true);
    } catch (err) { btn.disabled = false; msg('sh-msg', err.message, true); }
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-revoke]');
    if (b && (b.closest('#sh-list') || b.closest('#sh-file-list'))) revoke(+b.dataset.revoke, b);
  });

  // ------------------------------------------------------------ the share dialog of one file
  const dlg = $('sh-dialog');
  let current = null, back = null;
  async function fileLinks(fid) {
    try {
      const mine = (await call(`/profile/shares?file=${fid}`)).links;
      $('sh-file-links').hidden = !mine.length;
      $('sh-file-list').innerHTML = mine.map(l => linkItem(l, true)).join('');
    } catch (_) { $('sh-file-links').hidden = true; }
  }
  function reset() {
    $('sh-form').hidden = false; $('sh-result').hidden = true;
    $('sh-protect').checked = false; $('sh-pass-wrap').hidden = true; $('sh-pass').value = '';
    msg('sh-form-msg', '');
  }
  function open(file, from) {
    current = file; back = from || document.activeElement;
    $('sh-file').innerHTML = `<bdi>${esc(file.name)}</bdi> <span class="muted">· ${LABEL[file.fmt] || esc(file.fmt)}</span>`;
    reset();
    $('sh-file-links').hidden = true;
    dlg.showModal();
    dlg.querySelector('input[name=sh-hours]:checked').focus();
    fileLinks(file.id);
  }
  const close = () => dlg.close();
  dlg.addEventListener('close', () => { $('sh-url').value = ''; back?.focus?.(); });
  dlg.addEventListener('click', e => { if (e.target === dlg || e.target.closest('[data-sh-close]')) close(); });
  $('sh-protect').onchange = () => { $('sh-pass-wrap').hidden = !$('sh-protect').checked; if ($('sh-protect').checked) $('sh-pass').focus(); };
  $('sh-again').onclick = () => { reset(); dlg.querySelector('input[name=sh-hours]:checked').focus(); };
  $('sh-form').onsubmit = async e => {
    e.preventDefault();
    const hours = +dlg.querySelector('input[name=sh-hours]:checked').value;
    const password = $('sh-protect').checked ? $('sh-pass').value : '';
    if ($('sh-protect').checked && password.length < 4) { msg('sh-form-msg', 'رمز المرور 4 أحرف على الأقل.', true); return $('sh-pass').focus(); }
    $('sh-create').disabled = true;
    try {
      const r = await call(`/profile/files/${current.id}/shares`, {method: 'POST', body: JSON.stringify({hours, password})});
      $('sh-pass').value = '';
      $('sh-url').value = location.origin + r.path;
      $('sh-made').textContent = `أُنشئ الرابط، وهو صالح حتى ${when(r.link.expires_at)}${password ? '، ومحمي برمز مرور' : ''}.`;
      $('sh-pass-note').hidden = !password;
      $('sh-form').hidden = true; $('sh-result').hidden = false;
      $('sh-url').focus(); $('sh-url').select();
      refresh(); fileLinks(current.id); loadActivity(true);
    } catch (err) { msg('sh-form-msg', err.message, true); }
    finally { $('sh-create').disabled = false; }
  };
  $('sh-copy').onclick = async () => {
    const v = $('sh-url').value;
    try { await navigator.clipboard.writeText(v); }
    catch (_) { $('sh-url').select(); document.execCommand?.('copy'); }
    $('sh-copy').textContent = 'نُسخ ✓';
    setTimeout(() => { $('sh-copy').textContent = 'نسخ'; }, 1800);
  };

  // ------------------------------------------------------------ activity log
  let group = '', oldest = null;
  const ICON = {warn: '!', good: '✓', '': '•'};
  function actItem(a) {
    const where = [a.device, a.ip].filter(Boolean).join(' · ');
    return `<li class="act-item tone-${a.tone || 'plain'}" data-event="${esc(a.event)}">
      <span class="act-dot" aria-hidden="true">${ICON[a.tone || '']}</span>
      <div class="act-body"><strong>${esc(a.label)}</strong>${a.detail ? `<span class="act-detail"><bdi>${esc(a.detail)}</bdi></span>` : ''}
        <span class="muted act-meta"><time datetime="${esc(a.at)}">${when(a.at)}</time>${where ? ` · <bdi>${esc(where)}</bdi>` : ''}</span></div></li>`;
  }
  async function loadActivity(fresh) {
    if (fresh) oldest = null;
    const q = new URLSearchParams({limit: '25'});
    if (group) q.set('group', group);
    if (oldest) q.set('before', oldest);
    try {
      const r = await call('/profile/activity?' + q);
      const html = r.items.map(actItem).join('');
      if (fresh) $('act-list').innerHTML = html; else $('act-list').insertAdjacentHTML('beforeend', html);
      if (r.items.length) oldest = r.items[r.items.length - 1].id;
      $('act-more').hidden = !r.more;
      $('act-empty').hidden = !!$('act-list').children.length;
      msg('act-msg', '');
    } catch (err) { msg('act-msg', err.message, true); }
  }
  document.querySelectorAll('[data-act-group]').forEach(b => b.onclick = () => {
    group = b.dataset.actGroup;
    document.querySelectorAll('[data-act-group]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-pressed', String(x === b)); });
    loadActivity(true);
  });
  $('act-more').onclick = () => loadActivity(false);
  $('act-reload').onclick = () => { loadActivity(true); refresh(); };

  window.PlatformShare = {open, refresh};
  refresh();
  loadActivity(true);
})();
