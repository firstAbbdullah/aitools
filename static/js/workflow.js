// Repeated work, made shorter: drafts that save themselves, reopening a saved file in its tool, a quick preview
// before downloading, "next step" buttons that hand a finished file to another tool, and keyboard shortcuts.
// Tools take part by pushing {id, collect, apply, title, formats, draft} onto window.WORK_TOOLS:
//   collect() -> the tool's export request (or null while there is nothing to save yet)
//   apply(data) -> put a saved request back into the tool's page
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  let NAV = {tools: [], signed_in: false};
  try { NAV = Object.assign(NAV, JSON.parse($('nav-data').textContent)); } catch (_) { /* defaults */ }
  const signed = !!NAV.signed_in;
  const onHome = !!$('workspace');
  const toolName = id => NAV.tools.find(t => t.id === id)?.name || '';
  const enabled = id => NAV.tools.some(t => t.id === id);
  const toast = (html, kind) => window.platformToast?.(html, kind);
  const FMT = {pdf: 'PDF', xlsx: 'Excel', pptx: 'PowerPoint', csv: 'CSV', zip: 'ZIP', docx: 'Word'};
  const MIME = {pdf: 'application/pdf', xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet', csv: 'text/csv'};
  const isMac = /Mac|iPhone|iPad/.test(navigator.platform || '');
  const typing = el => !!el && (el.isContentEditable || /^(INPUT|TEXTAREA|SELECT)$/.test(el.tagName));
  const clock = iso => { try { return new Date(iso).toLocaleTimeString('ar', {hour: 'numeric', minute: '2-digit'}); } catch (_) { return ''; } };
  function ago(iso) {
    const s = Math.max(0, (Date.now() - new Date(iso).getTime()) / 1000);
    if (s < 60) return 'قبل لحظات';
    if (s < 3600) { const m = Math.round(s / 60); return m === 1 ? 'قبل دقيقة' : m === 2 ? 'قبل دقيقتين' : `قبل ${m} ${m <= 10 ? 'دقائق' : 'دقيقة'}`; }
    if (s < 86400) { const h = Math.round(s / 3600); return h === 1 ? 'قبل ساعة' : h === 2 ? 'قبل ساعتين' : `قبل ${h} ${h <= 10 ? 'ساعات' : 'ساعة'}`; }
    try { return new Date(iso).toLocaleDateString('ar', {day: 'numeric', month: 'long'}); } catch (_) { return ''; }
  }
  async function api(url, opts = {}) {
    const res = await fetch(url, opts);
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || 'تعذر إتمام الطلب، حاول مرة أخرى.');
    return data;
  }
  const jsonOpts = (method, body) => ({method, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});

  // where each tool takes a file, and which tools sensibly come next for a finished file
  const INPUT = {pdf_splitter: 'ps-file', pdf_ocr: 'po-file', data_cleaner: 'dc-file', lesson_builder: 'lb-file',
    curriculum_planner: 'cp-file', class_activities: 'ca-file', trainer_schedule: 'ts-files'};
  const NEXT = {
    pdf: [['pdf_splitter', 'تقسيم أو ترتيب الصفحات'], ['pdf_ocr', 'تحويله إلى نص قابل للبحث']],
    xlsx: [['data_cleaner', 'تنظيف البيانات وتنسيقها']],
    csv: [['data_cleaner', 'تنظيف البيانات وتنسيقها']],
  };
  const nextSteps = (ext, from) => (NEXT[ext] || []).filter(([id]) => id !== from && enabled(id) && (!onHome || $(INPUT[id])));

  // ======================================================================== tools taking part
  const tools = {};
  const panelOf = id => $('panel-' + id);
  const activeTool = () => Object.values(tools).find(a => !panelOf(a.id)?.classList.contains('hidden'));

  function register(a) {
    if (!a || !a.id || tools[a.id] || !panelOf(a.id)) return;
    a = Object.assign({draft: true, formats: ['pdf'], title: () => ''}, a);
    a.state = {last: null, server: null, loaded: false, decided: false, banner: false, timer: null, dirty: false};
    tools[a.id] = a;
    addPreviewButton(a);
    if (a.draft && a.apply) addWorkBar(a);
    watchOpen(a);
  }

  const exportButtons = panel => [...panel.querySelectorAll('button')].filter(b => Object.keys(b.dataset).some(k => /^([a-z]{2})?[eE]xport$/.test(k)));
  const fmtOf = b => Object.entries(b.dataset).find(([k]) => /^([a-z]{2})?[eE]xport$/.test(k))?.[1];

  function snapshot(a) {
    let d = null;
    try { d = a.collect(); } catch (_) { d = null; }
    if (!d) return null;
    const copy = {...d};
    delete copy.logo;  // the logo is not part of the work: the profile logo is applied whenever the file is made
    return JSON.stringify(copy);
  }

  // ---------------------------------------------------------------- quick preview inside the tool
  const EYE = '<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true"><path d="M2.5 12s3.5-6.5 9.5-6.5S21.5 12 21.5 12 18 18.5 12 18.5 2.5 12 2.5 12z"/><circle cx="12" cy="12" r="2.8"/></svg>';
  function addPreviewButton(a) {
    const first = exportButtons(panelOf(a.id))[0];
    if (!first) return;
    const b = document.createElement('button');
    b.type = 'button';
    b.className = 'btn secondary pv-open';
    b.dataset.pvTool = a.id;
    b.title = 'اعرض الملف كما سيُنزَّل للتحقق من النصوص والأرقام والجداول (Shift+P)';
    b.setAttribute('aria-keyshortcuts', 'Shift+P');
    b.innerHTML = `${EYE}<span>معاينة قبل التنزيل</span>`;
    b.onclick = () => previewTool(a);
    first.parentElement.insertBefore(b, first);
  }

  function previewTool(a, fmt) {
    const body = (() => { try { return a.collect(); } catch (_) { return null; } })();
    if (!body) { toast('لا يوجد ما تمكن معاينته بعد؛ جهّز المحتوى أولًا ثم اختر المعاينة.', 'warn'); return; }
    const formats = a.formats.filter(f => exportButtons(panelOf(a.id)).some(b => fmtOf(b) === f));
    preview({
      title: a.title() || toolName(a.id),
      formats, fmt: fmt || formats[0] || 'pdf',
      load: f => api(`/tools/${a.id}/export-preview/${f}`, jsonOpts('POST', a.collect() || body)),
      more: (f, d, q) => api(`/tools/previews/${d.token}?${q}`),
      approve: f => ({label: `اعتماد وتنزيل ${FMT[f] || f}`, run: () => exportButtons(panelOf(a.id)).find(b => fmtOf(b) === f)?.click()}),
    });
  }

  // ---------------------------------------------------------------- the preview dialog (tools and "ملفاتي")
  let pv = null;
  function pvDialog() {
    if (pv) return pv;
    pv = document.createElement('dialog');
    pv.id = 'pv-dialog';
    pv.className = 'pv-dialog';
    pv.setAttribute('aria-labelledby', 'pv-title');
    // ends the session on close; a late close event (Esc, then reopened at once) must not end the new one
    pv.addEventListener('close', () => { if (!pv.open) { pvSession++; pageWatch?.disconnect(); } });
    pv.innerHTML = `
      <div class="pv-head">
        <div class="pv-titles"><h3 id="pv-title" dir="auto"></h3><p class="pv-meta" id="pv-meta"></p></div>
        <div class="pv-fmts seg small" id="pv-fmts" role="tablist" aria-label="صيغة الملف"></div>
        <button type="button" class="x" data-pv-close aria-label="إغلاق المعاينة">✕</button>
      </div>
      <div class="pv-body" id="pv-body" tabindex="0" aria-label="محتوى المعاينة"></div>
      <div class="pv-foot">
        <span class="pv-pos" id="pv-pos" aria-live="polite"></span>
        <span class="pv-keys"><kbd>←</kbd><kbd>→</kbd> الصفحات · <kbd>Esc</kbd> إغلاق</span>
        <button type="button" class="btn secondary" data-pv-close>رجوع للتعديل</button>
        <button type="button" class="btn" id="pv-approve"></button>
      </div>`;
    document.body.appendChild(pv);
    pv.addEventListener('click', e => { if (e.target === pv || e.target.closest('[data-pv-close]')) pv.close(); });
    pv.addEventListener('keydown', e => {
      if (!['ArrowLeft', 'ArrowRight', 'PageDown', 'PageUp', 'Home', 'End'].includes(e.key) || typing(e.target)) return;
      const pages = [...pv.querySelectorAll('.pv-page')];
      if (!pages.length) return;
      e.preventDefault();
      const cur = pageInView();
      const to = e.key === 'Home' ? 0 : e.key === 'End' ? pages.length - 1
        : cur + ((e.key === 'ArrowLeft' || e.key === 'PageDown') ? 1 : -1);  // right-to-left: left moves forward
      pages[Math.max(0, Math.min(pages.length - 1, to))].scrollIntoView({block: 'start'});
    });
    $('pv-body').addEventListener('scroll', () => updatePos(), {passive: true});
    return pv;
  }
  function pageInView() {
    const body = $('pv-body'), pages = [...body.querySelectorAll('.pv-page')];
    const top = body.getBoundingClientRect().top;
    let best = 0;
    pages.forEach((p, i) => { if (p.getBoundingClientRect().top - top < body.clientHeight / 3) best = i; });
    return best;
  }
  function updatePos() {
    const pages = pv?.querySelectorAll('.pv-page');
    if (pages?.length) $('pv-pos').textContent = `صفحة ${pageInView() + 1} من ${pv.dataset.total || pages.length}`;
  }

  const pageHtml = p => `<figure class="pv-page" data-n="${p.n}"><img src="${p.src}" width="${p.width}" height="${p.height}"
    alt="صفحة ${p.n}" decoding="async"><figcaption>صفحة ${p.n}</figcaption></figure>`;
  const waitHtml = (n, ratio) => `<figure class="pv-page pending" data-n="${n}"><div class="pv-ph" style="aspect-ratio:1000/${Math.round(1000 * (ratio || 1.414))}">
    <span class="pv-ph-in"><span class="spinner"></span> صفحة ${n}</span></div><figcaption>صفحة ${n}</figcaption></figure>`;
  const rowsHtml = (rows, head) => rows.map((r, j) => `<tr>${r.map(c => {
    const t = head && !j ? 'th' : 'td';
    return `<${t} dir="auto">${esc(c)}</${t}>`;
  }).join('')}</tr>`).join('');
  const rowsWord = n => n === 1 ? 'صف واحد' : n === 2 ? 'صفّان' : n <= 10 ? `${n} صفوف` : `${n} صفًا`;

  // ctx: {more(params) -> Promise<piece>, alive() -> still the same preview?}
  function renderPreview(d, ctx) {
    const body = $('pv-body');
    const facts = (d.summary?.facts || []).map(([k, v]) => `${esc(k)}: <bdi>${esc(v)}</bdi>`);
    $('pv-meta').innerHTML = [`<bdi>${esc(d.format || '')}</bdi>`, ...facts].filter(Boolean).join(' · ');
    const warns = (d.summary?.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
    pv.dataset.total = d.total || '';
    if (d.kind === 'pages') {
      // pages that arrived are shown; the others keep their place (same shape) and load as they come into view
      const have = new Map(d.pages.map(p => [p.n, p]));
      const parts = [];
      for (let n = 1; n <= d.total; n++) parts.push(have.has(n) ? pageHtml(have.get(n)) : waitHtml(n, d.ratio));
      body.innerHTML = warns + parts.join('');
      lazyPages(d, ctx);
      updatePos();
    } else if (d.kind === 'tables') {
      const sheets = d.sheets || [];
      body.innerHTML = warns + (sheets.length > 1 ? `<div class="pv-sheets" role="tablist" aria-label="أوراق العمل">${sheets.map((s, i) =>
        `<button type="button" role="tab" class="seg-btn ${i ? '' : 'active'}" aria-selected="${!i}" data-sheet="${i}">${esc(s.name)}</button>`).join('')}</div>` : '')
        + sheets.map((s, i) => `<div class="pv-sheet" data-sheet-body="${i}" ${i ? 'hidden' : ''}>
          <div class="pv-table-wrap" tabindex="0" role="region" aria-label="${esc(s.name)}"><table class="pv-table"><tbody>${rowsHtml(s.rows, true)}</tbody></table></div>
          <div class="pv-more-row"><p class="pv-note" data-note></p>
          <button type="button" class="btn secondary sm" data-more-rows ${s.more ? '' : 'hidden'}>عرض 200 صف إضافي</button></div></div>`).join('');
      body.querySelectorAll('[data-sheet]').forEach(b => b.onclick = () => {
        body.querySelectorAll('[data-sheet]').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-selected', on); });
        body.querySelectorAll('[data-sheet-body]').forEach(x => { x.hidden = x.dataset.sheetBody !== b.dataset.sheet; });
      });
      sheets.forEach((s, i) => {
        const box = body.querySelector(`[data-sheet-body="${i}"]`);
        let shown = s.rows.length;
        const note = () => {
          box.querySelector('[data-note]').textContent = `يُعرض ${rowsWord(shown)} من ${s.total}${s.wide ? ' · تظهر أول 30 عمودًا فقط' : ''}`;
        };
        note();
        const btn = box.querySelector('[data-more-rows]');
        btn.onclick = async () => {
          btn.disabled = true;
          btn.innerHTML = '<span class="spinner"></span> جارٍ التحميل…';
          try {
            const piece = await ctx.more({sheet: s.index ?? i, offset: shown});
            if (!ctx.alive()) return;
            const rows = piece.sheets?.[0]?.rows || [];
            box.querySelector('tbody').insertAdjacentHTML('beforeend', rowsHtml(rows, false));
            shown += rows.length;
            btn.hidden = !piece.sheets?.[0]?.more;
            note();
          } catch (err) { toast(esc(err.message), 'warn'); }
          finally { btn.disabled = false; btn.textContent = 'عرض 200 صف إضافي'; }
        };
      });
      $('pv-pos').textContent = sheets.length > 1 ? `${sheets.length} أوراق عمل` : '';
    } else {
      body.innerHTML = warns + `<p class="pv-empty">${esc(d.message || 'لا تتوفر معاينة لهذا الملف.')}</p>`;
      $('pv-pos').textContent = '';
    }
  }

  let pageWatch = null;
  function lazyPages(d, ctx) {
    pageWatch?.disconnect();
    if (!('IntersectionObserver' in window) || !ctx?.more) return;
    const inflight = new Set();
    async function fetchFrom(n) {
      if (inflight.has(n)) return;
      const ids = [];
      for (let k = n; k < n + 6 && k <= d.total; k++) {
        const el = $('pv-body').querySelector(`.pv-page.pending[data-n="${k}"]`);
        if (el && !inflight.has(k)) { ids.push(k); inflight.add(k); }
      }
      if (!ids.length) return;
      try {
        const piece = await ctx.more({start: ids[0], count: ids.length});
        if (!ctx.alive()) return;
        (piece.pages || []).forEach(p => {
          const el = $('pv-body').querySelector(`.pv-page.pending[data-n="${p.n}"]`);
          if (el) { pageWatch?.unobserve(el); el.outerHTML = pageHtml(p); }
        });
      } catch (err) {
        ids.forEach(k => {
          const el = $('pv-body').querySelector(`.pv-page.pending[data-n="${k}"] .pv-ph-in`);
          if (el) el.innerHTML = `تعذّر تحميل الصفحة ${k} <button type="button" class="btn secondary sm" data-retry="${k}">إعادة المحاولة</button>`;
        });
      } finally { ids.forEach(k => inflight.delete(k)); }
    }
    pageWatch = new IntersectionObserver(entries => entries.forEach(en => {
      if (en.isIntersecting) fetchFrom(+en.target.dataset.n);
    }), {root: $('pv-body'), rootMargin: '900px 0px'});
    $('pv-body').querySelectorAll('.pv-page.pending').forEach(el => pageWatch.observe(el));
    // the pages after the first ones are fetched quietly in the background (up to 30), so scrolling feels instant;
    // pages further on wait until the reader gets near them
    const idle = window.requestIdleCallback || (fn => setTimeout(fn, 150));
    const prefetch = () => {
      if (!ctx.alive()) return;
      const next = [...$('pv-body').querySelectorAll('.pv-page.pending')].map(el => +el.dataset.n).find(n => n <= 30 && !inflight.has(n));
      if (next) idle(() => fetchFrom(next).then(prefetch));
    };
    prefetch();
    $('pv-body').onclick = e => {
      const b = e.target.closest('[data-retry]');
      if (b) { b.closest('.pv-ph-in').innerHTML = `<span class="spinner"></span> صفحة ${b.dataset.retry}`; fetchFrom(+b.dataset.retry); }
    };
  }

  let pvSession = 0;
  async function preview({title, load, more, formats = [], fmt, approve}) {
    const d = pvDialog();
    // other windows close, except one that asks to stay underneath (the pipeline run window previewing its output)
    document.querySelectorAll('dialog[open]').forEach(x => x !== d && !x.hasAttribute('data-stack') && x.close());
    $('pv-title').textContent = title || 'معاينة الملف';
    const fmts = $('pv-fmts');
    const cache = {};  // a format already prepared opens again at once
    let current = fmt;
    const session = ++pvSession;
    async function show(f) {
      current = f;
      fmts.innerHTML = formats.length > 1 ? formats.map(x => `<button type="button" role="tab" class="seg-btn ${x === f ? 'active' : ''}"
        aria-selected="${x === f}" data-pv-fmt="${x}">${FMT[x] || x}</button>`).join('') : '';
      fmts.querySelectorAll('[data-pv-fmt]').forEach(b => b.onclick = () => show(b.dataset.pvFmt));
      const ap = approve ? approve(f) : null;
      $('pv-approve').hidden = !ap;
      if (ap) { $('pv-approve').textContent = ap.label; $('pv-approve').onclick = () => { d.close(); ap.run(); }; }
      $('pv-meta').textContent = '';
      $('pv-pos').textContent = '';
      pageWatch?.disconnect();
      $('pv-body').innerHTML = `<p class="pv-loading"><span class="spinner"></span> ${f === 'pdf' ? 'جارٍ تجهيز الصفحات الأولى…' : 'جارٍ تجهيز المعاينة…'}</p>`;
      $('pv-body').setAttribute('aria-busy', 'true');
      const started = performance.now();
      try {
        const data = cache[f] || (cache[f] = await load(f));
        if (current !== f || session !== pvSession) return;  // switched format or closed meanwhile
        renderPreview(data, {more: more ? params => more(f, data, new URLSearchParams(params).toString()) : null,
          alive: () => current === f && session === pvSession && d.open});
        d.dataset.ms = Math.round(performance.now() - started);
      } catch (err) {
        delete cache[f];
        $('pv-body').innerHTML = `<div class="alert error">${esc(err.message)}</div>`;
      } finally { $('pv-body').removeAttribute('aria-busy'); }
    }
    if (!d.open) d.showModal();
    $('pv-body').focus();
    await show(fmt);
  }

  // ---------------------------------------------------------------- drafts (signed-in users)
  function addWorkBar(a) {
    const panel = panelOf(a.id);
    const bar = document.createElement('div');
    bar.className = 'work-bar no-print';
    bar.dataset.workBar = a.id;
    bar.innerHTML = signed
      ? `<span class="wb-state" data-state="idle"><span class="wb-dot" aria-hidden="true"></span><span class="wb-text" aria-live="polite">تُحفظ مسودتك تلقائيًا أثناء العمل</span></span>
         <span class="wb-actions"><button type="button" class="btn secondary sm" data-wb="save" aria-keyshortcuts="Control+S">حفظ المسودة</button>
         <button type="button" class="btn ghost sm" data-wb="clear" hidden>حذف المسودة</button></span>
         <div class="wb-restore" hidden role="group" aria-label="مسودة محفوظة"></div>`
      : `<span class="wb-state" data-state="guest"><span class="wb-dot" aria-hidden="true"></span><span class="wb-text">سجّل الدخول لتُحفظ مسودتك تلقائيًا وتعود إليها من أي جهاز.</span></span>
         <span class="wb-actions"><button type="button" class="btn secondary sm" data-wb="login">تسجيل الدخول</button></span>`;
    panel.prepend(bar);
    bar.addEventListener('click', e => {
      const b = e.target.closest('[data-wb]');
      if (!b) return;
      if (b.dataset.wb === 'save') saveDraft(a, true);
      else if (b.dataset.wb === 'clear') clearDraft(a);
      else if (b.dataset.wb === 'login') document.querySelector('[data-open-login="user"]')?.click();
      else if (b.dataset.wb === 'resume') resumeDraft(a);
      else if (b.dataset.wb === 'dismiss') dismissDraft(a);
    });
    if (!signed) return;
    const changed = () => setTimeout(() => schedule(a), 0);  // after the tool's own handlers have updated its state
    ['input', 'change'].forEach(ev => panel.addEventListener(ev, changed));
    panel.addEventListener('click', e => { if (!e.target.closest('[data-work-bar], .pv-open')) changed(); });
    document.addEventListener('work:changed', e => { if (!e.detail || e.detail === a.id) changed(); });
  }
  function status(a, state, text) {
    const s = document.querySelector(`[data-work-bar="${a.id}"] .wb-state`);
    if (!s) return;
    s.dataset.state = state;
    s.querySelector('.wb-text').textContent = text;
  }
  function schedule(a) {
    const st = a.state;
    if (!signed || !st.loaded || st.banner) return;
    const snap = snapshot(a);
    if (!snap || snap === st.last) { st.dirty = false; return; }
    st.dirty = true;
    status(a, 'dirty', 'تغييرات لم تُحفظ بعد…');
    clearTimeout(st.timer);
    st.timer = setTimeout(() => { st.timer = null; saveDraft(a); }, 1500);
  }
  async function saveDraft(a, manual = false) {
    const st = a.state;
    clearTimeout(st.timer);
    st.timer = null;
    if (!signed) { document.querySelector('[data-open-login="user"]')?.click(); return; }
    if (st.banner && manual) dismissDraft(a);
    const snap = snapshot(a);
    if (!snap) { if (manual) toast('لا يوجد عمل لحفظه بعد؛ ابدأ بإدخال البيانات أو تجهيز المحتوى.', 'warn'); return; }
    if (snap === st.last && !manual) return;
    status(a, 'saving', 'جارٍ حفظ المسودة…');
    try {
      const r = await api(`/profile/drafts/${a.id}`, jsonOpts('PUT', {title: a.title() || '', data: JSON.parse(snap)}));
      st.last = snap;
      st.dirty = false;
      st.server = {updated_at: r.updated_at, title: a.title() || ''};
      status(a, 'saved', `✓ المسودة محفوظة في حسابك · ${clock(r.updated_at)}`);
      document.querySelector(`[data-work-bar="${a.id}"] [data-wb="clear"]`).hidden = false;
      if (manual) toast('حُفظت المسودة، وتجدها هنا أو في «ملفاتي» متى عدت.');
      drafts = drafts.filter(x => x.tool_id !== a.id).concat({tool_id: a.id, title: a.title() || '', updated_at: r.updated_at});
    } catch (err) {
      status(a, 'error', `تعذّر حفظ المسودة: ${err.message}`);
    }
  }
  async function clearDraft(a) {
    if (window.platformConfirm && !await window.platformConfirm('ستُحذف المسودة المحفوظة لهذه الأداة من حسابك، ويبقى ما في الصفحة الآن كما هو.',
      {title: 'حذف المسودة؟', ok: 'حذف المسودة', danger: true})) return;
    try {
      await api(`/profile/drafts/${a.id}`, {method: 'DELETE'});
      a.state.last = snapshot(a);  // what is on screen is not re-saved until it changes again
      a.state.server = null;
      hideBanner(a);
      status(a, 'idle', 'حُذفت المسودة؛ سيُحفظ أي تعديل جديد تلقائيًا.');
      document.querySelector(`[data-work-bar="${a.id}"] [data-wb="clear"]`).hidden = true;
      drafts = drafts.filter(x => x.tool_id !== a.id);
    } catch (err) { status(a, 'error', err.message); }
  }
  function hideBanner(a) {
    a.state.banner = false;
    const r = document.querySelector(`[data-work-bar="${a.id}"] .wb-restore`);
    if (r) { r.hidden = true; r.innerHTML = ''; }
  }
  function showBanner(a, draft) {
    a.state.banner = true;
    const r = document.querySelector(`[data-work-bar="${a.id}"] .wb-restore`);
    r.innerHTML = `<span class="wb-restore-text">لديك مسودة محفوظة${draft.title ? ` «<bdi>${esc(draft.title)}</bdi>»` : ''} · آخر تعديل ${esc(ago(draft.updated_at))}</span>
      <button type="button" class="btn sm" data-wb="resume">متابعة المسودة</button>
      <button type="button" class="btn ghost sm" data-wb="dismiss">ابدأ من جديد</button>`;
    r.hidden = false;
    status(a, 'idle', 'اختر متابعة مسودتك أو البدء من جديد.');
  }
  function resumeDraft(a) {
    const d = a.state.server;
    if (!d?.data) return hideBanner(a);
    try { a.apply(d.data); } catch (err) { toast('تعذّر فتح المسودة: ' + esc(err.message), 'warn'); return; }
    a.state.last = snapshot(a);
    hideBanner(a);
    status(a, 'saved', `✓ عدت إلى مسودتك (${ago(d.updated_at)})`);
    toast('فُتحت المسودة، وتُحفظ تعديلاتك عليها تلقائيًا.');
  }
  function dismissDraft(a) {
    hideBanner(a);
    a.state.last = null;
    status(a, 'idle', 'ستحل تعديلاتك الجديدة محل المسودة السابقة عند حفظها.');
  }
  async function loadDraft(a) {
    const st = a.state;
    if (st.loaded || !signed || !a.draft || !a.apply) return;
    st.loaded = true;
    let d = null;
    try { d = await api(`/profile/drafts/${a.id}`); } catch (_) { d = null; }
    if (st.decided) return;  // reopened from "ملفاتي" meanwhile
    if (!d?.data) { status(a, 'idle', 'تُحفظ مسودتك تلقائيًا أثناء العمل'); return; }
    st.server = d;
    document.querySelector(`[data-work-bar="${a.id}"] [data-wb="clear"]`).hidden = false;
    const cur = snapshot(a);
    if (cur && cur === JSON.stringify((({logo, ...rest}) => rest)(d.data))) {
      st.last = cur;
      status(a, 'saved', `✓ المسودة محفوظة في حسابك · ${ago(d.updated_at)}`);
    } else showBanner(a, d);
  }
  function watchOpen(a) {
    const panel = panelOf(a.id);
    const check = () => { if (!panel.classList.contains('hidden')) loadDraft(a); };
    new MutationObserver(check).observe(panel, {attributes: true, attributeFilter: ['class']});
    check();
  }
  // some changes arrive later (a server reply fills the tool after a click): look again now and then while a tool is open
  if (signed) setInterval(() => {
    if (document.hidden) return;
    const a = activeTool();
    if (a && a.draft && a.apply && !a.state.timer) schedule(a);
  }, 4000);
  // leaving the page with unsaved changes: one last small save
  window.addEventListener('pagehide', () => {
    Object.values(tools).forEach(a => {
      if (!a.state.dirty || !signed) return;
      const snap = snapshot(a);
      if (!snap || snap.length > 60000) return;
      try { fetch(`/profile/drafts/${a.id}`, {...jsonOpts('PUT', {title: a.title() || '', data: JSON.parse(snap)}), keepalive: true}); } catch (_) { /* best effort */ }
    });
  });

  // ---------------------------------------------------------------- handing files and saved work between pages and tools
  // one file or several (tools whose input takes several); opts.quiet: the caller says what happened
  function sendFile(toolId, file, opts = {}) {
    if (!onHome) {  // other pages: a saved file travels by id and opens on the home page
      return false;
    }
    const input = $(INPUT[toolId]);
    if (!input || !window.openTool?.(toolId)) return false;
    const list = Array.isArray(file) ? file : [file];
    try {
      const dt = new DataTransfer();
      list.forEach(f => dt.items.add(f));
      input.files = dt.files;
      input.dispatchEvent(new Event('change', {bubbles: true}));
      if (!opts.quiet) toast(list.length > 1 ? `أُرسلت ${list.length} ملفات إلى «${esc(toolName(toolId))}». أكمل الخطوة التالية من هنا.`
        : `أُرسل «<bdi>${esc(list[0].name)}</bdi>» إلى «${esc(toolName(toolId))}». أكمل الخطوة التالية من هنا.`);
      return true;
    } catch (_) {
      toast('تعذّر إرسال الملف تلقائيًا في هذا المتصفح؛ نزّله ثم ارفعه في الأداة.', 'warn');
      return false;
    }
  }
  function handoff(data, toolId) {
    sessionStorage.setItem('work-handoff', JSON.stringify(data));
    location.href = '/#' + toolId;
  }
  async function openRecipe(fileId) {
    const r = await api(`/profile/files/${fileId}/recipe`);
    const a = tools[r.tool_id];
    if (!a || !a.apply) throw new Error('لا يمكن فتح هذا الملف للتعديل في أداته.');
    a.state.decided = true;
    window.openTool?.(r.tool_id);
    a.apply(r.recipe);
    hideBanner(a);
    a.state.loaded = true;
    a.state.last = null;
    saveDraft(a);  // what is being edited now is the tool's draft
    toast(`فُتح «<bdi>${esc(r.file.name)}</bdi>» للتعديل. عدّل ما تريد ثم نزّل الملف من جديد.`);
  }
  async function openDraft(toolId) {
    const a = tools[toolId];
    if (!a) return;
    a.state.decided = true;
    window.openTool?.(toolId);
    const d = await api(`/profile/drafts/${toolId}`);
    a.state.loaded = true;
    if (!d?.data) { toast('لم تعد هذه المسودة موجودة.', 'warn'); return; }
    a.state.server = d;
    resumeDraft(a);
    document.querySelector(`[data-work-bar="${a.id}"] [data-wb="clear"]`).hidden = false;
  }
  async function runHandoff() {
    let h = null;
    try { h = JSON.parse(sessionStorage.getItem('work-handoff') || 'null'); } catch (_) { h = null; }
    sessionStorage.removeItem('work-handoff');
    if (!h || !onHome) return;
    try {
      if (h.type === 'recipe') await openRecipe(h.file);
      else if (h.type === 'rerun') await rerunFile(h.file);
      else if (h.type === 'draft') await openDraft(h.tool);
      else if (h.type === 'file') {
        const res = await fetch(`/profile/files/${h.file}`);
        if (!res.ok) throw new Error('تعذّر فتح الملف المحفوظ.');
        const blob = await res.blob();
        sendFile(h.tool, new File([blob], `${h.name}.${h.fmt}`, {type: MIME[h.fmt] || blob.type}));
      }
    } catch (err) { toast(esc(err.message), 'warn'); }
  }

  // "next step" buttons on the summary bar shown after every download
  document.addEventListener('platform:exported', e => {
    const {blob, name, ext, tool, saved} = e.detail || {};
    const bar = $('export-bar');
    if (!bar || !blob) return;
    const steps = nextSteps(ext, tool).filter(() => onHome || /^\d+$/.test(saved));
    if (!steps.length) return;
    const box = document.createElement('div');
    box.className = 'es-next';
    box.innerHTML = '<span class="es-next-l">الخطوة التالية:</span>' + steps.map(([id, what]) =>
      `<button type="button" class="btn ghost sm" data-next="${id}" title="${esc(what)}">${esc(toolName(id))}</button>`).join('');
    (bar.querySelector('.es-main') || bar).appendChild(box);
    box.addEventListener('click', ev => {
      const b = ev.target.closest('[data-next]');
      if (!b) return;
      bar.classList.remove('show');
      if (onHome) sendFile(b.dataset.next, new File([blob], name, {type: blob.type || MIME[ext] || ''}));
      else handoff({type: 'file', file: +saved, tool: b.dataset.next, name: name.replace(/\.[a-z0-9]+$/i, ''), fmt: ext}, b.dataset.next);
    });
  });

  // ---------------------------------------------------------------- "make the last file again"
  async function downloadResponse(res, fallback) {
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/);
    const name = star ? decodeURIComponent(star[1]) : (cd.match(/filename="([^"]+)"/)?.[1] || fallback);
    const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: name});
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    return name;
  }
  async function repeatFile(id, fmt) {
    const res = await fetch(`/profile/files/${id}/repeat`, jsonOpts('POST', fmt ? {fmt} : {}));
    return downloadResponse(res, 'file');
  }
  async function repeatLast() {
    try {
      const files = (await api('/profile/files')).files || [];
      const f = files.slice().sort((x, y) => (y.created_at > x.created_at ? 1 : -1)).find(x => x.repeat?.length);
      if (!f) { toast('لا يوجد ملف يمكن تكراره بعد؛ صدّر ملفًا من إحدى الأدوات أولًا.', 'warn'); return null; }
      await repeatFile(f.id);
      document.dispatchEvent(new CustomEvent('work:files-changed'));
      return f;
    } catch (err) { toast(esc(err.message), 'warn'); return null; }
  }

  // ======================================================================== settings: reuse the last ones in one click
  // A tool's settings are its option fields (selects, checkboxes, choices, numbers, short texts), read from the
  // page itself; a tool with options kept outside the page gives settings()/useSettings(s) instead. They are kept
  // on this device after each finished file, and with the file itself in "ملفاتي" (for signed-in users).
  const SKIP_TYPES = /^(file|password|hidden|submit|button|image|reset)$/;
  function fieldKey(el) {
    if (el.type === 'radio') return el.name ? 'r:' + el.name : null;
    return el.id ? '#' + el.id : null;
  }
  function domFields(panel) {
    return [...panel.querySelectorAll('input, select')].filter(el => !SKIP_TYPES.test(el.type) && fieldKey(el)
      && !el.closest('.work-bar, dialog, [data-no-reuse]'));
  }
  function settingsOf(toolId) {
    const panel = panelOf(toolId);
    if (!panel) return null;
    const a = tools[toolId];
    if (a?.settings) { try { return a.settings() || null; } catch (_) { return null; } }
    const out = {};
    for (const el of domFields(panel)) {
      const k = fieldKey(el);
      if (el.type === 'radio') { if (el.checked) out[k] = el.value; }
      else if (el.type === 'checkbox') out[k] = el.checked;
      else if (String(el.value).length <= 300) out[k] = el.value;
      if (Object.keys(out).length >= 150) break;
    }
    return Object.keys(out).length ? out : null;
  }
  // set the fields that exist now; the rest (fields that appear once a file is loaded) are set when they appear
  const pendingSettings = {};
  function setField(panel, k, v) {
    let el = null;
    if (k.startsWith('r:')) el = [...panel.querySelectorAll('input[type=radio]')].find(r => r.name === k.slice(2) && r.value === String(v));
    else if (k.startsWith('#')) el = panel.querySelector('#' + CSS.escape(k.slice(1)));
    if (!el || el.closest('.work-bar, dialog, [data-no-reuse]')) return false;
    if (el.type === 'checkbox' || el.type === 'radio') {
      const want = el.type === 'radio' ? true : !!v;
      if (el.checked === want) return true;
      el.checked = want;
    } else if (el.tagName === 'SELECT') {
      if (![...el.options].some(o => o.value === String(v))) return false;
      if (el.value === String(v)) return true;
      el.value = String(v);
    } else {
      if (el.value === String(v ?? '')) return true;
      el.value = String(v ?? '');
    }
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
    return true;
  }
  function applySettings(toolId, values) {
    const panel = panelOf(toolId), a = tools[toolId];
    if (!panel || !values) return {applied: 0, waiting: 0};
    if (a?.useSettings) {
      const r = a.useSettings(values) || {};
      return {applied: r.applied ?? Object.keys(values).length, waiting: r.waiting || 0};
    }
    let applied = 0;
    const left = {};
    Object.entries(values).forEach(([k, v]) => { if (setField(panel, k, v)) applied++; else left[k] = v; });
    const waiting = Object.keys(left).length;
    pendingSettings[toolId]?.obs.disconnect();
    delete pendingSettings[toolId];
    if (waiting) {
      const obs = new MutationObserver(() => {
        const p = pendingSettings[toolId];
        if (!p) return;
        Object.entries(p.left).forEach(([k, v]) => { if (setField(panel, k, v)) delete p.left[k]; });
        if (!Object.keys(p.left).length || Date.now() - p.at > 15 * 60000) { obs.disconnect(); delete pendingSettings[toolId]; }
      });
      obs.observe(panel, {childList: true, subtree: true});
      pendingSettings[toolId] = {left, obs, at: Date.now()};
    }
    return {applied, waiting};
  }
  const lastKey = id => 'work-settings:' + id;
  function lastSettings(toolId) {
    try { return JSON.parse(localStorage.getItem(lastKey(toolId)) || 'null'); } catch (_) { return null; }
  }
  function rememberSettings(toolId) {
    const values = settingsOf(toolId);
    if (!values) return;
    try { localStorage.setItem(lastKey(toolId), JSON.stringify({at: new Date().toISOString(), values})); } catch (_) { /* storage full or off */ }
    syncReuse(toolId);
  }
  function useLast(toolId) {
    const last = lastSettings(toolId);
    if (!last) return;
    const r = applySettings(toolId, last.values);
    toast(r.waiting
      ? `طُبّقت آخر الإعدادات (${ago(last.at)}). ستُطبَّق بقية الخيارات تلقائيًا بعد رفع الملف.`
      : `طُبّقت آخر الإعدادات التي استخدمتها ${ago(last.at)}.`);
  }
  // a "last settings" button in every tool: inside the drafts bar where there is one, else in a slim bar of its own
  function addReuse(toolId) {
    const panel = panelOf(toolId);
    if (!panel || panel.querySelector('[data-reuse]')) return;
    const btn = `<button type="button" class="btn secondary sm" data-reuse="${toolId}" title="يعيد ضبط خيارات الأداة كما كانت عند آخر ملف جهّزته">↻ آخر الإعدادات</button>`;
    const bar = panel.querySelector(`[data-work-bar="${toolId}"] .wb-actions`);
    if (bar) bar.insertAdjacentHTML('afterbegin', btn);
    else {
      panel.insertAdjacentHTML('afterbegin', `<div class="work-bar reuse-bar no-print" data-reuse-bar="${toolId}" hidden>
        <span class="wb-state" data-state="idle"><span class="wb-dot" aria-hidden="true"></span><span class="wb-text" data-reuse-text></span></span>
        <span class="wb-actions">${btn}</span></div>`);
    }
    panel.querySelector('[data-reuse]').onclick = () => useLast(toolId);
    syncReuse(toolId);
  }
  function syncReuse(toolId) {
    const panel = panelOf(toolId), last = lastSettings(toolId);
    const btn = panel?.querySelector('[data-reuse]');
    if (!btn) return;
    btn.hidden = !last;
    if (last) btn.title = `يعيد ضبط خيارات الأداة كما كانت عند آخر ملف جهّزته (${ago(last.at)})`;
    const slim = panel.querySelector(`[data-reuse-bar="${toolId}"]`);
    if (slim) {
      slim.hidden = !last;
      if (last) slim.querySelector('[data-reuse-text]').textContent = `آخر إعدادات استخدمتها هنا محفوظة (${ago(last.at)})، طبّقها بنقرة واحدة.`;
    }
  }
  document.addEventListener('platform:exported', e => { const t = e.detail?.tool; if (t && !e.detail.repeat && panelOf(t)) rememberSettings(t); });

  // reopen a saved file's tool set as it was when the file was made (its work too, where the tool can take it back)
  async function rerunFile(fileId) {
    const r = await api(`/profile/files/${fileId}/recipe`);
    const a = tools[r.tool_id];
    if (!window.openTool?.(r.tool_id)) throw new Error('الأداة التي أنشأت هذا الملف غير متاحة حاليًا.');
    if (r.recipe && a?.apply) {
      a.state.decided = true;
      a.apply(r.recipe);
      hideBanner(a);
      a.state.loaded = true;
      a.state.last = null;
      if (a.draft) saveDraft(a);
    }
    const st = r.settings ? applySettings(r.tool_id, r.settings) : {applied: 0, waiting: 0};
    const name = `«<bdi>${esc(r.file.name)}</bdi>»`;
    if (r.recipe && a?.apply) toast(`فُتح ${name} بإعداداته وبياناته. عدّل ما تريد ثم نزّله من جديد.`);
    else toast(st.waiting ? `فُتحت «${esc(toolName(r.tool_id))}» بإعدادات ${name}. ارفع الملف (أو عدة ملفات) لتُطبَّق عليه الخيارات نفسها.`
      : `فُتحت «${esc(toolName(r.tool_id))}» بإعدادات ${name} نفسها.`);
    return r;
  }

  // ======================================================================== batches: one tool over several files
  // each(file, ctx) does one file: ctx.status(text), ctx.progress(share), ctx.exportFile(fmt, body) keeps the
  // result in the batch (and in "ملفاتي" for signed-in users), ctx.stopped() tells it to finish early.
  let bt = null;
  function batchDialog() {
    if (bt) return bt;
    bt = document.createElement('dialog');
    bt.id = 'batch-dialog';
    bt.className = 'batch-dialog';
    bt.setAttribute('aria-labelledby', 'bt-title');
    bt.innerHTML = `<div class="dialog-head"><h3 id="bt-title"></h3><button type="button" class="x" data-bt-close aria-label="إغلاق">✕</button></div>
      <div class="bt-body">
        <div class="bt-meter" role="progressbar" aria-labelledby="bt-count" aria-valuemin="0"><span></span></div>
        <p class="bt-count" id="bt-count" aria-live="polite"></p>
        <ol class="bt-list" id="bt-list"></ol>
      </div>
      <div class="pv-foot bt-foot">
        <span class="pv-pos" id="bt-note"></span>
        <button type="button" class="btn secondary" id="bt-stop">إيقاف بعد الملف الحالي</button>
        ${signed ? '<a class="btn secondary" id="bt-files" href="/my-files" hidden>فتح ملفاتي</a>' : ''}
        <a class="btn" id="bt-zip" hidden>تنزيل الحزمة (ZIP)</a>
        <button type="button" class="btn secondary" data-bt-close id="bt-close" hidden>إغلاق</button>
      </div>`;
    document.body.appendChild(bt);
    return bt;
  }
  const sizeText = b => b < 1048576 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  const filesWord = n => n === 1 ? 'ملف واحد' : n === 2 ? 'ملفان' : n <= 10 ? `${n} ملفات` : `${n} ملفًا`;
  async function runBatch({tool, title, files, suffix = '', each}) {
    files = [...files];
    if (!files.length) return null;
    const d = batchDialog();
    document.querySelectorAll('dialog[open]').forEach(x => x !== d && x.close());
    $('bt-title').textContent = title || `معالجة ${filesWord(files.length)}`;
    const list = $('bt-list');
    list.innerHTML = files.map((f, i) => `<li data-i="${i}" data-state="wait"><span class="bt-name"><bdi>${esc(f.name)}</bdi></span>
      <span class="bt-size">${sizeText(f.size)}</span><span class="bt-state">في الانتظار</span>
      <span class="bt-detail" dir="auto"></span><span class="bt-bar"><span></span></span></li>`).join('');
    const meter = d.querySelector('.bt-meter');
    meter.setAttribute('aria-valuemax', files.length);
    let ok = 0, bad = 0, stop = false, running = true;
    const setCount = (n) => {
      meter.setAttribute('aria-valuenow', n);
      meter.querySelector('span').style.width = `${100 * n / files.length}%`;
      $('bt-count').textContent = `تمت معالجة ${n} من ${files.length}${bad ? ` · تعذّر ${bad}` : ''}`;
    };
    $('bt-zip').hidden = true; $('bt-close').hidden = true;
    if ($('bt-files')) $('bt-files').hidden = true;
    $('bt-stop').hidden = false; $('bt-stop').disabled = false;
    $('bt-note').textContent = 'تُعالَج الملفات واحدًا تلو الآخر، ويُحفظ كل ناتج فور تجهيزه.';
    $('bt-stop').onclick = () => { stop = true; $('bt-stop').disabled = true; $('bt-note').textContent = 'سيتوقف بعد الملف الحالي…'; };
    d.oncancel = e => { if (running) { e.preventDefault(); $('bt-stop').click(); } };
    d.onclick = e => { if (!running && e.target.closest('[data-bt-close]')) d.close(); };
    setCount(0);
    if (!d.open) d.showModal();
    let token;
    try { token = (await api('/tools/batch', jsonOpts('POST', {tool_id: tool, title}))).token; }
    catch (err) { running = false; $('bt-note').textContent = err.message; $('bt-stop').hidden = true; $('bt-close').hidden = false; return null; }
    rememberSettings(tool);
    for (let i = 0; i < files.length; i++) {
      const li = list.querySelector(`[data-i="${i}"]`), file = files[i];
      if (stop) { li.dataset.state = 'skip'; li.querySelector('.bt-state').textContent = 'لم يُعالج'; continue; }
      li.dataset.state = 'run';
      li.querySelector('.bt-state').textContent = 'جارٍ المعالجة…';
      li.scrollIntoView({block: 'nearest'});
      const ctx = {
        status: t => { li.querySelector('.bt-detail').textContent = t; },
        progress: share => { li.querySelector('.bt-bar span').style.width = `${Math.round(100 * Math.max(0, Math.min(1, share)))}%`; },
        stopped: () => stop,
        exportFile: async (fmt, body) => {
          const res = await fetch(`/tools/${tool}/export/${fmt}`, {method: 'POST', body: JSON.stringify(body), headers: {'Content-Type': 'application/json',
            'X-Batch-Token': token, 'X-Batch-Source': encodeURIComponent(file.name), 'X-Batch-Suffix': encodeURIComponent(suffix)}});
          const data = await res.json().catch(() => ({}));
          if (!res.ok) throw new Error(data.detail || 'تعذّر تجهيز الملف');
          return data;
        },
      };
      try {
        const r = await each(file, ctx);
        ok++;
        li.dataset.state = 'ok';
        li.querySelector('.bt-state').textContent = 'تم ✓';
        ctx.progress(1);
        const facts = (r?.item?.facts || []).map(([k, v]) => `${k}: ${v}`).slice(0, 3).join(' · ');
        ctx.status([r?.item ? sizeText(r.item.size) : '', facts, r?.note || ''].filter(Boolean).join(' · '));
      } catch (err) {
        bad++;
        li.dataset.state = 'bad';
        li.querySelector('.bt-state').textContent = 'تعذّرت المعالجة';
        ctx.status(err.message);
        fetch(`/tools/batch/${token}/note`, jsonOpts('POST', {source: file.name, message: err.message})).catch(() => {});
      }
      setCount(ok + bad);
    }
    running = false;
    $('bt-stop').hidden = true;
    $('bt-close').hidden = false;
    if (ok) {
      const zip = $('bt-zip');
      zip.hidden = false;
      zip.href = `/tools/batch/${token}/zip`;  // the browser saves it straight to disk, however large
      zip.setAttribute('download', '');
      if ($('bt-files')) $('bt-files').hidden = false;
    }
    $('bt-note').textContent = ok
      ? `جاهز: ${filesWord(ok)} في حزمة واحدة مرتبة مع قائمة بما تم${signed ? '، وكل ملف محفوظ أيضًا في «ملفاتي»' : ''}.`
      : 'لم يُجهَّز أي ملف؛ راجع الأسباب الظاهرة بجانب كل ملف.';
    d.addEventListener('close', () => { fetch(`/tools/batch/${token}`, {method: 'DELETE'}).catch(() => {}); }, {once: true});
    if (signed && ok) document.dispatchEvent(new CustomEvent('work:files-changed'));
    return {token, ok, bad};
  }

  // ======================================================================== keyboard
  let help = null;
  function showHelp() {
    if (!help) {
      const mod = isMac ? '⌘' : 'Ctrl';
      const rows = [
        [[mod, 'K'], 'البحث عن أداة أو صفحة والانتقال إليها'], [['/'], 'فتح البحث السريع (خارج حقول الكتابة)'],
        [[mod, 'S'], 'حفظ المسودة الآن داخل الأداة المفتوحة'], [['Shift', 'P'], 'معاينة الملف قبل التنزيل'],
        [['Esc'], 'إغلاق النافذة أو المعاينة أو شريط الملخص'], [['←', '→'], 'التنقل بين الأدوات المفتوحة وصفحات المعاينة'],
        [['Tab'], 'الانتقال بين الحقول والأزرار'], [['?'], 'عرض هذه القائمة'],
      ];
      help = document.createElement('dialog');
      help.id = 'keys-dialog';
      help.className = 'keys-dialog';
      help.setAttribute('aria-labelledby', 'keys-title');
      help.innerHTML = `<div class="dialog-head"><h3 id="keys-title">اختصارات لوحة المفاتيح</h3><button type="button" class="x" data-keys-close aria-label="إغلاق">✕</button></div>
        <div class="dialog-body"><dl class="keys-list">${rows.map(([k, t]) => `<div><dt>${k.map(x => `<kbd>${esc(x)}</kbd>`).join('<span>+</span>')}</dt><dd>${esc(t)}</dd></div>`).join('')}</dl>
        <p class="muted keys-note">لا تعمل الاختصارات المفردة مثل <kbd>/</kbd> و<kbd>?</kbd> أثناء الكتابة داخل الحقول، فلا تتعارض مع ما تكتبه.</p></div>`;
      document.body.appendChild(help);
      help.addEventListener('click', e => { if (e.target === help || e.target.closest('[data-keys-close]')) help.close(); });
    }
    document.querySelectorAll('dialog[open]').forEach(x => x !== help && x.close());
    if (!help.open) help.showModal();
  }
  const openPalette = () => { const b = document.querySelector('[data-open-palette]'); if (b) b.click(); else document.dispatchEvent(new KeyboardEvent('keydown', {key: 'k', code: 'KeyK', ctrlKey: true, bubbles: true})); };
  document.addEventListener('keydown', e => {
    const mod = e.ctrlKey || e.metaKey;
    const inField = typing(e.target);
    const dialogOpen = !!document.querySelector('dialog[open]');
    if (mod && !e.altKey && !e.shiftKey && (e.code === 'KeyS' || e.key === 's' || e.key === 'S')) {
      const a = activeTool();
      if (a && a.draft && a.apply && !dialogOpen) { e.preventDefault(); saveDraft(a, true); }
      return;
    }
    if (mod || e.altKey) return;
    if (e.key === 'Escape') {
      const menu = document.querySelector('details.mf-more[open]');
      if (menu) { menu.open = false; menu.querySelector('summary')?.focus(); return; }
      const bar = $('export-bar');
      if (!dialogOpen && bar?.classList.contains('show')) bar.classList.remove('show');
      return;
    }
    if (inField || dialogOpen) return;
    if ((e.key === '/' || e.code === 'Slash') && !e.shiftKey) {
      e.preventDefault();
      const search = $('mf-search');
      if (search && search.offsetParent) { search.focus(); search.select(); } else openPalette();
    }
    else if (e.key === '?' || e.key === '؟' || (e.code === 'Slash' && e.shiftKey)) { e.preventDefault(); showHelp(); }
    else if (e.shiftKey && (e.code === 'KeyP' || e.key === 'P')) {
      const a = activeTool();
      if (a) { e.preventDefault(); previewTool(a); }
    }
  });

  // ======================================================================== quick-jump palette: extra commands
  let drafts = [];
  if (signed) api('/profile/drafts').then(d => { drafts = d.drafts || []; }).catch(() => {});
  window.PALETTE_EXTRA = () => {
    const out = [];
    const a = onHome ? activeTool() : null;
    if (a) {
      out.push({group: 'الأداة المفتوحة', kind: 'action', title: 'معاينة الملف قبل التنزيل', hint: toolName(a.id), run: () => previewTool(a)});
      if (signed && a.draft && a.apply) out.push({group: 'الأداة المفتوحة', kind: 'action', title: 'حفظ المسودة الآن', hint: toolName(a.id), run: () => saveDraft(a, true)});
    }
    const open = onHome ? document.querySelector('.tool-panel:not(.hidden)')?.id?.replace('panel-', '') : null;
    if (open && lastSettings(open)) out.push({group: 'الأداة المفتوحة', kind: 'action', title: 'تطبيق آخر الإعدادات',
      hint: `${toolName(open)} · ${ago(lastSettings(open).at)}`, run: () => useLast(open)});
    drafts.forEach(d => out.push({group: 'مسوداتي', kind: 'page', title: `متابعة مسودة: ${toolName(d.tool_id)}`, hint: [d.title, ago(d.updated_at)].filter(Boolean).join(' · '),
      run: () => (onHome ? openDraft(d.tool_id).catch(err => toast(esc(err.message), 'warn')) : handoff({type: 'draft', tool: d.tool_id}, d.tool_id))}));
    if (signed) out.push({group: 'إجراءات', kind: 'action', title: 'تكرار آخر ملف', hint: 'إنشاؤه من جديد بالبيانات نفسها وهويتك الحالية', run: repeatLast});
    out.push({group: 'إجراءات', kind: 'action', title: 'اختصارات لوحة المفاتيح', hint: 'قائمة الاختصارات المتاحة', run: () => setTimeout(showHelp, 0)});
    return out;
  };

  // ======================================================================== start
  const queued = Array.isArray(window.WORK_TOOLS) ? window.WORK_TOOLS : [];
  window.WORK_TOOLS = {push: register};
  queued.forEach(register);
  document.querySelectorAll('.tool-panel').forEach(p => addReuse(p.id.replace('panel-', '')));
  const inputOf = toolId => $(INPUT[toolId]);
  window.PlatformWork = {preview, previewTool, sendFile, inputOf, handoff, openRecipe, openDraft, repeatFile, repeatLast, showHelp, nextSteps,
    tools, downloadResponse, settingsOf, applySettings, rememberSettings, lastSettings, useLast, rerunFile, runBatch};
  runHandoff();
})();
