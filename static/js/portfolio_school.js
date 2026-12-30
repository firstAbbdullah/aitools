/* ملف الإنجاز للمدارس: the teacher's documents, then the eleven elements of the performance evaluation, each with
   its evidence and a note, then the files. The state is kept in sessionStorage; the files go to the same storage as
   the other portfolio (/portfolio/api/files) and the build is the same (/portfolio/api/build, edition «school»). */
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const CFG = JSON.parse($('ps-data').textContent);
  const KEY = 'ps-state';
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const confirmBox = (m, o) => (window.platformConfirm ? window.platformConfirm(m, o) : Promise.resolve(window.confirm(m)));
  const stem = n => String(n || '').replace(/\.[A-Za-z0-9]{2,5}$/, '');
  const kb = n => (n >= 1048576 ? (n / 1048576).toFixed(1) + ' MB' : Math.max(1, Math.round(n / 1024)) + ' KB');
  const STD = CFG.standards, ORDER = ['personal', ...STD.map(s => s.key), 'export'];
  const CATS = CFG.categories;
  const blank = () => ({edition: 'school', at: 'personal', personal: [], standards: Object.fromEntries(STD.map(s => [s.key, {note: '', files: []}])),
    cover: {}, logo: null, bundles: ['pdf']});
  let S = blank(), lastBuild = null;

  function msg(text, kind) {
    $('ps-msg').innerHTML = text ? `<div class="alert ${kind || ''}" role="${kind === 'error' ? 'alert' : 'status'}">${esc(text)}</div>` : '';
    if (text && kind === 'error') $('ps-msg').scrollIntoView({block: 'nearest', behavior: 'smooth'});
  }
  async function api(url, opts = {}) {
    const init = {method: opts.method || 'GET', headers: {}};
    if (opts.json !== undefined) { init.headers['Content-Type'] = 'application/json'; init.body = JSON.stringify(opts.json); }
    if (opts.form) init.body = opts.form;
    const res = await fetch(url, init);
    if (opts.blob && res.ok) return res;
    let data = null;
    try { data = await res.json(); } catch (e) { data = null; }
    if (!res.ok) throw new Error(data && typeof data.detail === 'string' ? data.detail : (res.status === 413 ? 'حجم الملف أكبر من المسموح.' : 'تعذّر إتمام الطلب، حاول مرة أخرى.'));
    return data;
  }
  const busy = (btn, on, label) => {
    if (!btn) return;
    if (on) { btn.dataset.label = btn.textContent; btn.textContent = label || 'جارٍ العمل…'; btn.disabled = true; }
    else { btn.textContent = btn.dataset.label || btn.textContent; btn.disabled = false; }
  };
  // a signed-in teacher's portfolio is kept in the account (portfolio_share.py): saved a moment after each change,
  // and taken again from the server when another device (the phone page «أضف شاهدًا») added to it
  let base = null, timer = null, saving = null;
  const clean = () => { const c = JSON.parse(JSON.stringify(S)); [c.personal, ...Object.values(c.standards).map(p => p.files)].forEach(l => l.forEach(d => { delete d.missing; })); return c; };
  async function push() {
    timer = null;
    if (saving) await saving;  // one save at a time: each carries the time the one before it got back
    saving = (async () => {
      const r = await fetch('/portfolio/api/state', {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({state: clean(), base})});
      const d = await r.json().catch(() => ({}));
      if (r.ok) { base = d.updated_at; return; }
      if (r.status === 409 && d.state) { adopt(d); msg('أُضيفت شواهد من جهاز آخر، فحُدّثت الصفحة بها.', 'ok'); }
    })().catch(() => {}).finally(() => { saving = null; });
    return saving;
  }
  const save = () => {
    try { sessionStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { /* full */ }
    if (CFG.signed) { clearTimeout(timer); timer = setTimeout(push, 700); }
  };
  function adopt(got) {
    const at = S.at;
    S = {...blank(), ...got.state, at};
    STD.forEach(s => { S.standards[s.key] = {note: '', files: [], ...(got.state.standards || {})[s.key]}; });
    base = got.updated_at;
    try { sessionStorage.setItem(KEY, JSON.stringify(S)); } catch (e) { /* full */ }
    load();
  }
  async function pull() {
    if (!CFG.signed || timer || saving) return;
    try {
      const got = await api('/portfolio/api/state');
      if (got.state && got.updated_at !== base) adopt(got);
    } catch (e) { /* offline */ }
  }
  const listOf = key => key === 'personal' ? S.personal : S.standards[key].files;
  const done = key => (key === 'personal' ? S.personal.length : (S.standards[key].files.length || S.standards[key].note.trim()));

  // ---------------------------------------------------------------- navigation
  function nav() {
    const n = STD.filter(s => done(s.key)).length;
    $('ps-progress-bar').style.width = (100 * n / STD.length) + '%';
    $('ps-progress').setAttribute('aria-valuenow', n);
    $('ps-progress-label').textContent = `عناصر فيها شواهد: ${n} من ${STD.length}`;
    if ($('ps-ring-arc')) {
      $('ps-ring-arc').setAttribute('stroke-dasharray', `${(264 * n / STD.length).toFixed(1)} 264`);
      $('ps-ring-arc').style.opacity = n ? '1' : '0';
      $('ps-ring-n').textContent = `${n}/${STD.length}`;
      $('ps-ring-t').textContent = `${n} من ${STD.length} ${STD.length > 10 ? 'عنصرًا' : 'عناصر'}`;
    }
    document.querySelectorAll('[data-n]').forEach(el => {
      const k = el.dataset.n, c = listOf(k).length;
      el.textContent = c ? `${c}` : '';
      el.closest('.ps-step').classList.toggle('done', !!done(k));
    });
  }
  function go(key, focus) {
    S.at = ORDER.includes(key) ? key : 'personal'; save();
    document.querySelectorAll('.ps-panel').forEach(p => { p.hidden = p.dataset.panel !== S.at; });
    document.querySelectorAll('.ps-step').forEach(b => b.classList.toggle('on', b.dataset.go === S.at));
    const tab = document.querySelector('.ps-step.on'), strip = tab && tab.closest('.ps-steps');
    if (strip && strip.scrollWidth > strip.clientWidth) strip.scrollLeft += tab.getBoundingClientRect().left - strip.getBoundingClientRect().left - 12;  // the phone's strip of tabs
    const i = ORDER.indexOf(S.at);
    $('ps-prev').disabled = i === 0;
    $('ps-next').hidden = i === ORDER.length - 1;
    const std = STD.findIndex(s => s.key === S.at);
    $('ps-where').textContent = std >= 0 ? `العنصر ${std + 1} من ${STD.length}` : (S.at === 'personal' ? 'البداية' : 'آخر خطوة');
    if (S.at === 'export') { renderExport(); share(); }
    if (focus) { const h = document.querySelector(`[data-panel="${S.at}"] h2`); h.setAttribute('tabindex', '-1'); h.focus(); window.scrollTo({top: 0, behavior: 'smooth'}); }
  }
  document.querySelectorAll('.ps-step').forEach(b => { b.onclick = () => go(b.dataset.go, true); });
  // the board's buttons: export, the principal's review, the share link
  document.querySelectorAll('[data-board-go]').forEach(b => { b.onclick = () => {
    const to = b.dataset.boardGo;
    if (to === 'mgr') { const m = $('ps-mgr'); if (m && !m.hidden) { m.scrollIntoView({behavior: 'smooth', block: 'center'}); m.querySelector('button')?.focus({preventScroll: true}); } return; }
    go('export', to === 'export');
    if (to === 'share') setTimeout(() => $('ps-share')?.scrollIntoView({behavior: 'smooth', block: 'start'}), 60);
  }; });
  $('ps-prev').onclick = () => go(ORDER[ORDER.indexOf(S.at) - 1], true);
  $('ps-next').onclick = () => go(ORDER[ORDER.indexOf(S.at) + 1], true);

  // ---------------------------------------------------------------- files of a part
  function render(key) {
    const list = document.querySelector(`[data-list="${key}"]`), docs = listOf(key);
    list.innerHTML = docs.length ? '' : `<li class="muted">${key === 'personal' ? 'لم تُرفع ملفات بعد. هذه الخطوة اختيارية.' : 'لا شواهد بعد لهذا العنصر.'}</li>`;
    docs.forEach((d, i) => {
      const li = document.createElement('li');
      li.className = 'pf-doc' + (d.missing ? ' missing' : '');
      const pic = /^(png|jpe?g|webp)$/i.test(d.ext || '');
      li.innerHTML = `<span class="pf-doc-th${pic ? ' pic' : ''}" aria-hidden="true"><svg viewBox="0 0 60 44" width="60" height="44">${pic
          ? '<rect x="4" y="4" width="52" height="36" rx="4" fill="#fff" stroke="#1C2B45" stroke-width="2"/><circle cx="18" cy="16" r="5" fill="#F2B33D"/><path d="M8 36l14-11 10 7 10-9 12 10" stroke="#3E9C7A" stroke-width="3" fill="none"/>'
          : '<rect x="16" y="2" width="28" height="40" rx="3" fill="#fff" stroke="#A33A2B" stroke-width="2"/><path d="M21 12h18M21 19h14M21 26h16" stroke="#E8C8C0" stroke-width="3" stroke-linecap="round"/><text x="30" y="38" font-size="8" font-weight="700" fill="#A33A2B" text-anchor="middle">PDF</text>'}</svg></span><span class="pf-doc-file"><span class="pf-chip-name">«${esc(stem(d.name))}»</span> <span class="badge">${esc((d.ext || '').toUpperCase())}</span> <span class="muted">${kb(d.size || 0)}</span>${d.missing ? '<span class="pf-doc-gone" role="alert">لم يعد هذا الملف على الخادم؛ احذفه وارفعه مرة أخرى.</span>' : ''}</span>
        ${key === 'personal' ? `<label class="field">النوع<select data-k="category">${Object.entries(CATS).map(([k, l]) => `<option value="${k}"${d.category === k ? ' selected' : ''}>${esc(l)}</option>`).join('')}</select></label>` : ''}
        <label class="field pf-doc-title">العنوان في ملف الإنجاز<input type="text" maxlength="160" data-k="title" value="${esc(d.title || '')}"></label>
        <span class="row pf-doc-tools"><button type="button" class="btn ghost sm" data-up aria-label="للأعلى"${i ? '' : ' disabled'}>▲</button><button type="button" class="btn ghost sm" data-down aria-label="للأسفل"${i < docs.length - 1 ? '' : ' disabled'}>▼</button><button type="button" class="btn ghost sm" data-del>حذف</button></span>`;
      li.querySelectorAll('[data-k]').forEach(el => el.addEventListener(el.tagName === 'SELECT' ? 'change' : 'input', () => { d[el.dataset.k] = el.value; save(); }));
      const move = to => { docs.splice(to, 0, docs.splice(i, 1)[0]); save(); render(key); };
      li.querySelector('[data-up]').onclick = () => move(i - 1);
      li.querySelector('[data-down]').onclick = () => move(i + 1);
      li.querySelector('[data-del]').onclick = async () => {
        if (!await confirmBox(`حذف «${d.title || d.name}» من ملف الإنجاز؟`, {ok: 'حذف', danger: true})) return;
        docs.splice(i, 1); save(); render(key); nav();
        if (!ORDER.some(k => k !== 'export' && listOf(k).some(x => x.id === d.id))) api('/portfolio/api/files/' + d.id, {method: 'DELETE'}).catch(() => {});
      };
      list.appendChild(li);
    });
    nav();
  }
  async function upload(file, role) {
    const form = new FormData(); form.append('file', file); form.append('role', role);
    return (await api('/portfolio/api/files', {method: 'POST', form})).file;
  }
  async function addFiles(key, files) {
    const docs = listOf(key), max = key === 'personal' ? CFG.limits.personal : CFG.limits.per;
    const drop = document.querySelector(`[data-drop="${key}"]`);
    let n = 0;
    drop.classList.add('busy');
    try {
      for (const f of files) {
        if (docs.length >= max) { msg(`الحد ${max} ملفًا في هذا القسم.`, 'error'); break; }
        try {
          const meta = await upload(f, key === 'personal' ? 'personal' : 'evidence');
          docs.push({...meta, title: stem(meta.name), ...(key === 'personal' ? {category: meta.category || 'certificate'} : {})});
          n++; save(); render(key);
        } catch (err) { msg(`«${f.name}»: ${err.message}`, 'error'); }
      }
    } finally { drop.classList.remove('busy'); }
    if (n) msg(n === 1 ? 'أُضيف ملف واحد.' : `أُضيفت ${n} ملفات.`, 'ok');
  }
  document.querySelectorAll('[data-file]').forEach(inp => {
    const key = inp.dataset.file;
    inp.onchange = async () => { const files = [...inp.files]; inp.value = ''; key === 'logo' ? setLogo(files[0]) : addFiles(key, files); };
    const drop = inp.closest('[data-drop]');
    drop.addEventListener('dragover', e => { e.preventDefault(); drop.classList.add('over'); });
    drop.addEventListener('dragleave', () => drop.classList.remove('over'));
    drop.addEventListener('drop', e => { e.preventDefault(); drop.classList.remove('over'); const files = [...e.dataTransfer.files]; key === 'logo' ? setLogo(files[0]) : addFiles(key, files); });
  });
  document.querySelectorAll('[data-note]').forEach(t => { t.oninput = () => { S.standards[t.dataset.note].note = t.value; save(); nav(); }; });

  // ---------------------------------------------------------------- evidence made from «صفوفي»: the page asks the class tools for the file
  const KINDS = {attendance: 'تقرير الحضور والغياب', marks: 'سجل الدرجات', monthly: 'التقرير الشهري'};
  const SUGGEST = {s9: 'attendance', s1: 'attendance', s10: 'monthly', s5: 'monthly', s3: 'monthly', s11: 'marks'};
  let months = null;
  function autoPanel(box) {
    const key = box.dataset.auto, body = box.querySelector('.ps-auto-body');
    const kind = SUGGEST[key] || 'monthly';
    body.innerHTML = `<p class="muted">ملف من بيانات صفك في المنصة، يُضاف شاهدًا لهذا العنصر.</p>
      <div class="ps-auto-grid">
        <label class="field">الصف<select data-a="grade">${CFG.grades.map(g => `<option value="${g.id}">${esc(g.name)}${g.archived ? ' (مؤرشف)' : ''}</option>`).join('')}</select></label>
        <label class="field">الملف<select data-a="kind">${Object.entries(KINDS).map(([k, v]) => `<option value="${k}"${k === kind ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
        <label class="field" data-show="monthly attendance">الشهر<select data-a="month"></select></label>
        <label class="field" data-show="marks">السجل<select data-a="book"></select></label>
      </div>
      <button type="button" class="btn secondary sm" data-a="go">إضافة الشاهد</button>`;
    const pick = n => body.querySelector(`[data-a="${n}"]`);
    const sync = async () => {
      const k = pick('kind').value;
      body.querySelectorAll('[data-show]').forEach(el => { el.hidden = !el.dataset.show.split(' ').includes(k); });
      if (k !== 'marks' && !months) {
        try { months = (await api(`/profile/classes/${pick('grade').value}/monthly`)).months; } catch (e) { months = []; }
      }
      if (k !== 'marks') pick('month').innerHTML = (months || []).map((m, i) => `<option value="${i}">${esc(m.label)}</option>`).join('');
      if (k === 'marks') {
        try {
          const b = (await api(`/profile/classes/${pick('grade').value}/marks`)).books || [];
          pick('book').innerHTML = b.length ? b.map(x => `<option value="${esc(x.id)}">${esc(x.name)}</option>`).join('') : '<option value="">لا يوجد سجل درجات لهذا الصف</option>';
        } catch (e) { pick('book').innerHTML = ''; }
      }
    };
    pick('kind').onchange = sync; pick('grade').onchange = sync;
    sync();
    pick('go').onclick = async e => {
      const btn = e.currentTarget, gid = pick('grade').value, k = pick('kind').value;
      const grade = (CFG.grades.find(g => String(g.id) === gid) || {}).name || '';
      const m = (months || [])[+pick('month').value];
      let url, body2, name;
      if (k === 'marks') {
        if (!pick('book').value) { msg('لا يوجد سجل درجات لهذا الصف بعد.', 'error'); return; }
        url = `/profile/classes/${gid}/marks/export/pdf`; body2 = {book: pick('book').value};
        name = `سجل الدرجات - ${grade} - ${pick('book').selectedOptions[0].textContent}.pdf`;
      } else {
        if (!m) { msg('اختر الشهر.', 'error'); return; }
        url = k === 'attendance' ? `/profile/classes/${gid}/attendance/export/pdf` : `/profile/classes/${gid}/monthly/file`;
        body2 = {start: m.start, end: m.end, label: m.label, calendar: m.calendar};
        name = `${KINDS[k]} - ${grade} - ${m.label}.pdf`;
      }
      busy(btn, true, 'جارٍ تجهيز الملف…');
      try {
        if (listOf(key).length >= CFG.limits.per) throw new Error(`الحد ${CFG.limits.per} ملفًا في هذا العنصر.`);
        const res = await api(url, {method: 'POST', json: body2, blob: true});
        const meta = await upload(new File([await res.blob()], name, {type: 'application/pdf'}), 'evidence');
        listOf(key).push({...meta, title: stem(name)}); save(); render(key);
        msg(`أُضيف «${stem(name)}».`, 'ok');
      } catch (err) { msg(err.message, 'error'); }
      busy(btn, false);
    };
  }
  document.querySelectorAll('[data-auto]').forEach(box => box.addEventListener('toggle', () => { if (box.open && !box.dataset.ready) { box.dataset.ready = '1'; autoPanel(box); } }));

  // ---------------------------------------------------------------- export
  async function setLogo(file) {
    file = await MJLogo.choose(file);
    if (!file) return;
    try { const meta = await upload(file, 'logo'); S.logo = {id: meta.id, name: meta.name}; save(); renderExport(); msg('أُضيف الشعار.', 'ok'); }
    catch (err) { msg(err.message, 'error'); }
  }
  $('ps-logo-remove').onclick = () => { S.logo = null; save(); renderExport(); };
  function renderExport() {
    const rows = [['personal', 'الملفات الشخصية'], ...STD.map((s, i) => [s.key, `${i + 1}. ${s.title}`])].map(([k, t]) => {
      const n = listOf(k).length, note = k !== 'personal' && S.standards[k].note.trim();
      return `<li class="${n || note ? 'ok' : 'empty'}"><button type="button" class="link" data-jump="${k}">${esc(t)}</button> <span class="muted">${n ? `${n} ${n === 1 ? 'ملف' : 'ملفات'}` : (note ? 'وصف فقط' : 'فارغ')}</span></li>`;
    }).join('');
    const empty = STD.filter(s => !done(s.key)).length;
    $('ps-review').innerHTML = `<ul class="ps-review">${rows}</ul>${empty ? `<p class="alert" role="status">${empty} من العناصر بلا شواهد؛ لا تظهر في الملف. تقدر ترجع لها وتكمّلها.</p>` : ''}`;
    $('ps-review').querySelectorAll('[data-jump]').forEach(b => { b.onclick = () => go(b.dataset.jump, true); });
    document.querySelectorAll('input[name=ps-bundle]').forEach(c => { c.checked = S.bundles.includes(c.value); c.onchange = () => { S.bundles = [...document.querySelectorAll('input[name=ps-bundle]:checked')].map(x => x.value); save(); }; });
    document.querySelectorAll('input[name=ps-design]').forEach(c => { c.checked = c.value === (S.design || 'waves'); c.onchange = () => { S.design = c.value; save(); }; });
    document.querySelectorAll('[data-cover]').forEach(i => { i.value = S.cover[i.dataset.cover] || ''; i.oninput = () => { S.cover[i.dataset.cover] = i.value; save(); }; });
    $('ps-logo-remove').hidden = !S.logo;
    $('ps-logo-note').textContent = S.logo ? `الشعار: «${stem(S.logo.name)}». تأخذ الملفات ألوانه.` : 'تأخذ الملفات ألوان الشعار.' + (CFG.signed ? ' بدونه تُستخدم ألوان ملفك الشخصي.' : '');
  }
  $('ps-build').onclick = async e => {
    const btn = e.currentTarget;
    if (!S.bundles.length) { msg('اختر ملفًا واحدًا على الأقل.', 'error'); return; }
    busy(btn, true, 'جارٍ توليد ملف الإنجاز…'); $('ps-out').innerHTML = '';
    try {
      const out = await api('/portfolio/api/build', {method: 'POST', json: {state: S, outputs: [], bundles: S.bundles}});
      lastBuild = out;
      const FMT = {pdf: 'PDF', zip: 'ZIP', docx: 'Word'};
      $('ps-out').innerHTML = (out.warnings || []).map(w => `<div class="alert" role="status">${esc(w)}</div>`).join('') +
        `<ul class="pf-built">${out.outputs.map(o => `<li><b>${esc(o.title)}</b> <span class="badge">${FMT[o.fmt]}</span> <span class="muted">${o.pages ? `${o.pages} صفحة · ` : ''}${esc(o.size_text)}</span>
          <a class="btn sm" href="/portfolio/api/build/${encodeURIComponent(out.token)}/${encodeURIComponent(o.key)}" data-dl>تنزيل</a>
          ${o.fmt === 'pdf' ? `<button type="button" class="btn ghost sm" data-pv="${esc(o.key)}">معاينة</button>` : ''}</li>`).join('')}</ul>` +
        (out.guest ? '<p class="muted">بصفتك زائرًا يُحذف الملف من الخادم بعد تنزيله.</p>' : '<p class="muted">حُفظت نسخة PDF في «ملفاتي».</p>');
      $('ps-out').querySelectorAll('[data-pv]').forEach(b => { b.onclick = () => preview(b.dataset.pv); });
    } catch (err) { msg(err.message, 'error'); }
    busy(btn, false);
  };
  async function preview(key) {
    let d = $('ps-preview');
    if (!d) {
      d = document.createElement('dialog'); d.id = 'ps-preview'; d.className = 'pf-preview';
      d.innerHTML = '<div class="row between"><h2 style="margin:0">معاينة</h2><button type="button" class="btn ghost sm" data-close>إغلاق</button></div><div class="pf-preview-pages" id="ps-preview-pages"></div>';
      document.body.appendChild(d); d.querySelector('[data-close]').onclick = () => d.close();
    }
    const pages = $('ps-preview-pages'); pages.innerHTML = '<p class="muted">جارٍ تجهيز المعاينة…</p>'; d.showModal();
    try {
      const out = await api(`/portfolio/api/build/${encodeURIComponent(lastBuild.token)}/${encodeURIComponent(key)}/preview?count=8`);
      pages.innerHTML = out.kind === 'pages' ? out.pages.map(p => `<img src="${p.src}" alt="الصفحة ${p.n}" width="${p.width}" height="${p.height}">`).join('') : `<p class="muted">${esc(out.message || 'لا تتوفر معاينة.')}</p>`;
    } catch (err) { pages.innerHTML = `<div class="alert error">${esc(err.message)}</div>`; }
  }

  $('ps-reset').onclick = async () => {
    if (!await confirmBox('البدء من جديد؟ تُمسح الشواهد والبيانات من هذه الصفحة.', {ok: 'البدء من جديد', danger: true})) return;
    S = blank(); save(); load();
  };

  // ---------------------------------------------------------------- start
  async function load() {
    ORDER.filter(k => k !== 'export').forEach(render);
    document.querySelectorAll('[data-note]').forEach(t => { t.value = S.standards[t.dataset.note].note || ''; });
    go(S.at);
    const ids = ORDER.filter(k => k !== 'export').flatMap(k => listOf(k).map(d => d.id));
    if (!ids.length) return;
    try {
      const gone = new Set((await api('/portfolio/api/files/check', {method: 'POST', json: {ids}})).missing);
      ORDER.filter(k => k !== 'export').forEach(k => { listOf(k).forEach(d => { d.missing = gone.has(d.id); }); render(k); });
    } catch (e) { /* offline: checked at build */ }
  }
  try {
    const saved = JSON.parse(sessionStorage.getItem(KEY) || 'null');
    if (saved && saved.edition === 'school') {
      S = {...blank(), ...saved};
      STD.forEach(s => { S.standards[s.key] = {note: '', files: [], ...(saved.standards || {})[s.key]}; });
    }
  } catch (e) { /* start blank */ }
  if (CFG.signed) {  // the account's copy wins; a first visit after this change moves the tab's work into the account
    api('/portfolio/api/state').then(got => {
      if (got.state) adopt(got);
      else if (ORDER.some(k => k !== 'export' && listOf(k).length) || STD.some(x => S.standards[x.key].note)) push();
      else load();
    }).catch(() => load());
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') pull(); });
  } else load();

  // ---------------------------------------------------------------- the link (signed in)
  async function share(action) {
    const box = $('ps-share-body'); if (!box) return;
    const call = (url, method, json) => api(url, {method, json});
    try {
      let d;
      if (action === 'make') {
        if (timer) { clearTimeout(timer); await push(); } if (saving) await saving;
        d = await call('/portfolio/api/share', 'POST', {password: ($('ps-share-pass') || {}).value || ''});
      } else if (action === 'pdf') {
        if (timer) { clearTimeout(timer); await push(); } if (saving) await saving;
        d = await call('/portfolio/api/share/pdf', 'POST', {});
      } else if (action === 'pass') d = await call('/portfolio/api/share/password', 'POST', {password: $('ps-share-newpass').value});
      else if (action === 'stop') { await api('/portfolio/api/share', {method: 'DELETE'}); d = {share: null}; }
      else d = await api('/portfolio/api/share');
      drawShare(d.share, action);
    } catch (err) { msg(err.message, 'error'); drawShare(undefined); }
  }
  const when = v => v ? new Date(v).toLocaleString('ar-SA-u-ca-gregory', {dateStyle: 'medium', timeStyle: 'short'}) : '';
  let lastShare = null;
  function drawShare(sh, action) {
    const box = $('ps-share-body');
    if (sh === undefined) sh = lastShare;
    lastShare = sh;
    if (!sh) {
      box.innerHTML = `<div class="ps-share-new"><label class="field">رمز مرور (اختياري)<input type="text" id="ps-share-pass" maxlength="64" autocomplete="off" placeholder="بدون رمز: يفتحه كل من لديه الرابط"></label>
        <button type="button" class="btn" data-sh="make">إنشاء الرابط</button></div>`;
    } else {
      box.innerHTML = `<div class="ps-share-on">
        <div class="ps-qr">${sh.qr}<a class="btn ghost sm" href="/portfolio/api/share/qr.png" download>تنزيل الرمز</a></div>
        <div class="ps-share-info">
          <div class="row inv-link"><input type="text" readonly value="${esc(sh.url)}" aria-label="الرابط" id="ps-share-url"><button type="button" class="btn secondary sm" data-sh="copy">نسخ</button><a class="btn ghost sm" href="${esc(sh.url)}" target="_blank" rel="noopener">فتح</a></div>
          <p class="muted">${sh.protected ? '🔒 محمي برمز مرور.' : 'بدون رمز مرور.'} فُتح ${sh.views} ${sh.views === 1 ? 'مرة' : 'مرات'}${sh.last_view ? '، آخرها ' + when(sh.last_view) : ''}.</p>
          <p class="muted">${sh.pdf_at ? `ملف PDF في الرابط من ${when(sh.pdf_at)}${sh.pdf_pages ? ` (${sh.pdf_pages} صفحة)` : ''}. الصفحة نفسها تعرض شواهدك أولًا بأول؛ حدّث الـPDF بعد إضافات كثيرة.` : 'لا يوجد ملف PDF بعد.'}</p>
          <div class="row"><button type="button" class="btn secondary sm" data-sh="pdf">تحديث ملف PDF</button><button type="button" class="btn ghost sm red-text" data-sh="stop">إيقاف الرابط</button></div>
          <details class="ps-share-pass"><summary>${sh.protected ? 'تغيير رمز المرور أو إزالته' : 'إضافة رمز مرور'}</summary>
            <div class="row"><input type="text" id="ps-share-newpass" maxlength="64" autocomplete="off" placeholder="فارغ: بدون رمز"><button type="button" class="btn ghost sm" data-sh="pass">حفظ</button></div></details>
        </div></div>`;
      if (action === 'make') msg('أُنشئ الرابط. شاركه أو اعرض الرمز للمقيّم.', 'ok');
      if (action === 'pdf') msg('حُدّث ملف PDF في الرابط.', 'ok');
    }
    box.querySelectorAll('[data-sh]').forEach(b => {
      b.onclick = async () => {
        const a = b.dataset.sh;
        if (a === 'copy') { const i = $('ps-share-url'); i.select(); try { await navigator.clipboard.writeText(i.value); } catch (e) { document.execCommand('copy'); } msg('نُسخ الرابط.', 'ok'); return; }
        if (a === 'stop' && !await confirmBox('إيقاف الرابط؟ لن يفتح لأحد بعدها، ورابط جديد يكون مختلفًا.', {ok: 'إيقاف الرابط', danger: true})) return;
        busy(b, true, a === 'make' || a === 'pdf' ? 'جارٍ تجهيز الملف…' : '…');
        await share(a);
      };
    });
  }
  // ---------------------------------------------------------------- the principal's review (a member of a school)
  async function review(action) {
    const box = $('ps-mgr'); if (!box) return;
    let r;
    try {
      if (action === 'send') {
        if (timer) { clearTimeout(timer); await push(); } if (saving) await saving;
        r = (await api('/portfolio/api/review', {method: 'POST', json: {}})).review;
        msg('أُرسل ملف إنجازك لإدارة المدرسة.', 'ok');
      } else if (action === 'withdraw') { await api('/portfolio/api/review', {method: 'DELETE'}); r = null; }
      else r = (await api('/portfolio/api/review')).review;
    } catch (err) { msg(err.message, 'error'); return; }
    const title = k => k === 'general' ? 'ملاحظة عامة' : (STD.find(x => x.key === k) || {}).title || k;
    const notes = r && r.notes ? Object.entries(r.notes) : [];
    const when = v => v ? v.slice(0, 10) : '';
    box.hidden = false;
    box.innerHTML = !r
      ? `<p><b>مراجعة المدير:</b> أرسل ملف إنجازك لمدير المدرسة أو الوكيل متى ما جهز، فيراجعه ويكتب ملاحظاته. لا يراه أحد قبل أن ترسله.</p>
         <div class="row"><button type="button" class="btn sm" data-rv="send">أرسل للمدير</button></div>`
      : `<p><b>مراجعة المدير:</b> <span class="pr-st pr-${esc(r.status)}">${esc(r.status_name)}</span>
           <span class="muted">· أُرسل ${when(r.sent_at)}${r.reviewed_at ? ` · رُوجع ${when(r.reviewed_at)}${r.reviewer ? ' (' + esc(r.reviewer) + ')' : ''}` : ''}</span></p>
         ${notes.length ? `<ul>${notes.map(([k, v]) => `<li><b>${esc(title(k))}:</b> ${esc(v)}</li>`).join('')}</ul>` : ''}
         <div class="row">${r.status === 'sent' ? '' : `<button type="button" class="btn sm${r.status === 'needs' ? '' : ' secondary'}" data-rv="send">${r.status === 'needs' ? 'استكملت، أرسل مجددًا' : 'أرسل التحديثات للمراجعة'}</button>`}
           <button type="button" class="btn ghost sm" data-rv="withdraw">سحب الإرسال</button></div>`;
    box.querySelectorAll('[data-rv]').forEach(b => {
      b.onclick = async () => {
        if (b.dataset.rv === 'withdraw' && !await confirmBox('سحب ملف إنجازك من المراجعة؟ تُحذف الحالة والملاحظات.', {ok: 'سحب', danger: true})) return;
        busy(b, true, '…'); await review(b.dataset.rv);
      };
    });
  }
  if (CFG.signed) review();
})();
