(() => {
  const TOOL = 'pdf_ocr';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const STATUS = {
    pending: ['في الانتظار', ''], running: ['جارٍ القراءة…', 'run'], ok: ['تمت القراءة', 'ok'], text: ['نصية أصلًا', 'text'],
    empty: ['لا نص مقروء', 'warn'], timeout: ['تجاوزت المهلة', 'warn'], failed: ['تعذرت القراءة', 'warn'], error: ['خطأ', 'warn'],
  };
  const PROBLEM = new Set(['timeout', 'failed', 'error']);
  const state = {file: null, files: [], token: null, meta: null, results: {}, running: false, stop: false, opts: null};
  const BATCH_MAX = 20;

  // ---------- file choice ----------
  const drop = $('po-drop'), input = $('po-file');
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  drop.tabIndex = 0;
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => setFiles(ev.dataTransfer.files));
  input.addEventListener('change', () => { setFiles(input.files); input.value = ''; });

  // one PDF: page by page on screen; several: the same options over each file, one after the other (a batch)
  function setFiles(list) {
    showError('');
    const picked = [...(list || [])];
    if (!picked.length) return;
    const skipped = [];
    const ok = picked.filter(f => {
      if (!/\.pdf$/i.test(f.name)) { skipped.push(`«${f.name}» ليس PDF`); return false; }
      if (f.size > MAX_MB * 1048576) { skipped.push(`«${f.name}» أكبر من ${MAX_MB} ميجابايت`); return false; }
      return true;
    });
    const merged = [...state.files, ...ok].filter((f, i, all) => all.findIndex(x => x.name === f.name && x.size === f.size) === i);
    if (merged.length > BATCH_MAX) skipped.push(`الحد الأقصى ${BATCH_MAX} ملفًا في الدفعة الواحدة`);
    state.files = merged.slice(0, BATCH_MAX);
    if (skipped.length) showError('لم يُضف: ' + skipped.join('، ') + '.');
    renderFiles();
  }
  function renderFiles() {
    const n = state.files.length;
    state.file = state.files[0] || null;
    $('po-file-list').innerHTML = state.files.map((f, i) => `<li><bdi>${esc(f.name)}</bdi> <span class="muted">${(f.size / 1048576).toFixed(1)} م.ب</span>
      <button type="button" data-rm="${i}" title="إزالة" aria-label="إزالة ${esc(f.name)}">✕</button></li>`).join('');
    $('po-file-list').querySelectorAll('[data-rm]').forEach(b => b.onclick = () => { state.files.splice(+b.dataset.rm, 1); renderFiles(); });
    $('po-run').disabled = !n;
    $('po-run').textContent = n > 1 ? `تحويل ${n} ملفات دفعة واحدة` : 'بدء التحويل';
    $('po-hint').textContent = n > 1
      ? 'تُطبَّق الخيارات نفسها على كل ملف بالترتيب، ثم تُنزَّل النواتج حزمة واحدة مرتبة (ZIP).'
      : 'تُعالج كل صفحة على حدة بمهلة محددة، فلا تتعطل بقية الصفحات إن تعثرت إحداها.';
  }

  function showError(msg, box = 'po-error') { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }
  const options = () => ({lang: $('po-lang').value, dpi: +$('po-dpi').value, timeout: +$('po-timeout').value,
    tables: $('po-tables').checked, symbols: $('po-symbols').checked, contrast: $('po-contrast').checked, force: $('po-force').checked});
  const stem = () => (state.meta?.name || 'document').replace(/\.pdf$/i, '');
  const pagesWord = n => n === 1 ? 'صفحة واحدة' : n === 2 ? 'صفحتان' : n <= 10 ? `${n} صفحات` : `${n} صفحة`;

  async function post(url, body) {
    const res = await fetch(url, body instanceof FormData ? {method: 'POST', body} :
      {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    if (!res.ok) {
      const err = new Error((await res.json().catch(() => ({}))).detail || 'تعذر إتمام الطلب، حاول مرة أخرى.');
      err.status = res.status;
      throw err;
    }
    return res;
  }

  // ---------- start ----------
  $('po-run').onclick = async () => {
    showError('');
    const s = +$('po-start').value || 0, e = +$('po-end').value || 0;
    if ((s && s < 1) || (e && e < 1)) return showError('أرقام الصفحات تبدأ من 1.');
    if (s && e && e < s) return showError('صفحة النهاية يجب أن تكون بعد صفحة البداية.');
    if (s && e && e - s + 1 > OCR_MAX_PAGES) return showError(`الحد الأقصى ${OCR_MAX_PAGES} صفحة في التحويل الواحد؛ قسّم الملف إلى دفعات.`);
    if (state.files.length > 1 && window.PlatformWork?.runBatch) return runBatch(s, e);
    const fd = new FormData();
    fd.append('files', state.file);
    fd.append('start', s ? String(s) : '');
    fd.append('end', e ? String(e) : '');
    busy($('po-run'), true, 'جارٍ رفع الملف…');
    try {
      const meta = await (await post(`/tools/${TOOL}/process`, fd)).json();
      state.token = meta.token; state.meta = meta; state.results = {}; state.opts = options();
      renderShell();
      await runPages(meta.pages.map(p => p.n), state.opts);
    } catch (err) {
      showError(err.message);
    } finally { busy($('po-run'), false); }
  };

  async function runBatch(s, e) {
    const opts = options(), files = [...state.files];
    const r = await window.PlatformWork.runBatch({
      tool: TOOL, title: 'ملفات PDF قابلة للبحث', files, suffix: ' - قابل للبحث',
      each: async (file, ctx) => {
        ctx.status('جارٍ رفع الملف…');
        const fd = new FormData();
        fd.append('files', file);
        fd.append('start', s ? String(s) : '');
        fd.append('end', e ? String(e) : '');
        const meta = await (await post(`/tools/${TOOL}/process`, fd)).json();
        const pages = meta.pages.map(p => p.n);
        let done = 0, bad = 0;
        for (const n of pages) {
          ctx.status(`قراءة الصفحة ${done + 1} من ${pages.length}`);
          try {
            const r = await (await post(`/tools/${TOOL}/action/page`, {token: meta.token, page: n, ...opts})).json();
            if (PROBLEM.has(r.status)) bad++;
          } catch (err) {
            if (/انتهت صلاحية/.test(err.message)) throw err;
            bad++;
          }
          done++;
          ctx.progress(0.9 * done / pages.length);
        }
        ctx.status('جارٍ إنشاء الملف…');
        const out = await ctx.exportFile('pdf', {token: meta.token, title: file.name.replace(/\.pdf$/i, '')});
        out.note = [bad ? `${bad} صفحة متعثرة بقيت كما هي` : pagesWord(pages.length), ...(meta.warnings || [])].join(' · ');
        return out;
      },
    });
    if (r && r.ok) { state.files = []; renderFiles(); }
  }

  function renderShell() {
    const m = state.meta;
    $('po-upload').classList.add('hidden');
    $('po-result').classList.remove('hidden');
    $('po-name').innerHTML = `<bdi>${esc(m.name)}</bdi>`;
    $('po-range').textContent = `الصفحات ${m.start}–${m.end} من ${m.total} · ${m.scans ? `${pagesWord(m.scans)} بحاجة إلى تعرف ضوئي` : 'كل الصفحات نصية أصلًا'}`;
    $('po-warnings').innerHTML = (m.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
    // each page: the original (as it looks in the file) next to the text read from it
    const cmp = p => window.PlatformCompare ? window.PlatformCompare.html({
      label: `عرض الصفحة ${p.n}`, aName: 'الأصل', bName: 'النص المقروء', cls: 'po-cmp',
      a: {title: 'الصفحة كما في الملف', label: `صورة الصفحة ${p.n}`, body: '<div class="po-orig" data-orig><p class="muted">تظهر صورة الصفحة هنا…</p></div>'},
      b: {title: 'النص المقروء منها', label: `نص الصفحة ${p.n}`, body: '<div class="po-msg" data-msg></div><div class="po-text" data-text></div>'},
    }) : '<div class="po-msg" data-msg></div><div class="po-text" data-text></div>';
    $('po-pages').innerHTML = m.pages.map(p => `<details class="po-page" id="po-p${p.n}" data-n="${p.n}">
      <summary><span class="po-pno">صفحة ${p.n}</span><span class="po-badge" data-badge></span><span class="po-meta muted" data-meta></span></summary>
      ${cmp(p)}</details>`).join('');
    window.PlatformCompare?.init($('po-pages'));
    m.pages.forEach(p => setPage(p.n, {status: 'pending'}));
    $('po-meter').setAttribute('aria-valuemax', m.pages.length);
    updateCounts();
  }

  // the picture of a page is fetched the first time the page is opened (one small image, kept in the page)
  $('po-pages').addEventListener('toggle', async e => {
    const el = e.target;
    if (!el.matches?.('.po-page') || !el.open) return;
    const box = el.querySelector('[data-orig]');
    if (!box || box.dataset.loaded || !state.token) return;
    box.dataset.loaded = 'wait';
    try {
      const v = await (await post(`/tools/${TOOL}/action/view`, {token: state.token, page: +el.dataset.n})).json();
      box.innerHTML = `<img src="${v.src}" width="${v.width}" height="${v.height}" alt="صورة الصفحة ${v.page} كما في الملف الأصلي" loading="lazy">`;
      box.dataset.loaded = '1';
    } catch (err) {
      box.innerHTML = `<p class="muted">${esc(err.message)}</p>`;
      delete box.dataset.loaded;
    }
  }, true);

  function setPage(n, r) {
    const el = $(`po-p${n}`);
    if (!el) return;
    const [label, cls] = STATUS[r.status] || STATUS.error;
    el.className = `po-page st-${cls || 'wait'}`;
    el.querySelector('[data-badge]').textContent = label;
    const meta = [];
    if (r.ms != null && r.status !== 'pending' && r.status !== 'running') meta.push(`${(r.ms / 1000).toFixed(1)} ث`);
    if (r.words) meta.push(`${r.words} كلمة`);
    if (r.conf) meta.push(`ثقة القراءة ${r.conf}%`);
    if (r.fixed) meta.push(r.status === 'text' ? `إصلاح ${r.fixed} موضع في النص الأصلي` : `تدقيق ${r.fixed} رقم/رمز`);
    el.querySelector('[data-meta]').textContent = meta.join(' · ');
    el.querySelector('[data-msg]').innerHTML = r.message ? `<div class="alert${PROBLEM.has(r.status) || r.status === 'empty' ? '' : ' ok'}">${esc(r.message)}</div>` : '';
    el.querySelector('[data-text]').innerHTML = r.text ? r.text.split('\n').map(line => line.trim()
      ? `<div class="po-line" dir="auto">${line.split('\t').map(c => `<span class="po-cell" dir="auto">${esc(c)}</span>`).join('')}</div>`
      : '<div class="po-gap"></div>').join('') : (r.status === 'running' ? '<p class="muted">جارٍ قراءة الصفحة…</p>' : '');
  }

  function updateCounts() {
    const pages = state.meta?.pages || [];
    const res = pages.map(p => state.results[p.n]).filter(Boolean);
    const done = res.length, ocr = res.filter(r => r.status === 'ok').length, text = res.filter(r => r.status === 'text').length;
    const bad = res.filter(r => PROBLEM.has(r.status)).length, empty = res.filter(r => r.status === 'empty').length;
    $('po-count').textContent = `تمت معالجة ${done} من ${pages.length}`;
    $('po-bar').style.width = `${pages.length ? 100 * done / pages.length : 0}%`;
    $('po-meter').setAttribute('aria-valuenow', done);
    $('po-chips').innerHTML = [
      ocr && `<span class="chip">مقروءة ضوئيًا<b>${ocr}</b></span>`, text && `<span class="chip">نصية أصلًا<b>${text}</b></span>`,
      empty && `<span class="chip warn">بلا نص<b>${empty}</b></span>`, bad && `<span class="chip warn">متعثرة<b>${bad}</b></span>`,
    ].filter(Boolean).join('');
    const ready = done > 0 && !state.running;
    ['po-pdf', 'po-txt', 'po-copy'].forEach(id => { $(id).disabled = !ready; });
    $('po-txt').disabled = $('po-copy').disabled = !ready || !res.some(r => (r.text || '').trim());
    $('po-retry').classList.toggle('hidden', state.running || !bad);
    $('po-stop').classList.toggle('hidden', !state.running);
  }

  async function runPages(list, opts) {
    state.running = true; state.stop = false;
    updateCounts();
    try {
      for (const n of list) {
        if (state.stop) break;
        setPage(n, {status: 'running'});
        const el = $(`po-p${n}`);
        try {
          const r = await (await post(`/tools/${TOOL}/action/page`, {token: state.token, page: n, ...opts})).json();
          state.results[n] = r;
          setPage(n, r);
          if (r.status === 'ok' && !document.querySelector('.po-page[open]')) el.open = true;
        } catch (err) {
          if (/انتهت صلاحية/.test(err.message)) { showError(err.message, 'po-warnings'); state.stop = true; break; }
          state.results[n] = {status: 'error', message: err.message, text: ''};
          setPage(n, state.results[n]);
        }
        updateCounts();
      }
    } finally {
      state.running = false;
      list.forEach(n => { if (!state.results[n]) setPage(n, {status: 'pending', message: state.stop ? 'أُوقف التحويل قبل هذه الصفحة؛ تبقى في الملف الناتج كما هي.' : ''}); });
      updateCounts();
    }
  }

  $('po-stop').onclick = () => { state.stop = true; $('po-stop').disabled = true; setTimeout(() => { $('po-stop').disabled = false; }, 800); };
  $('po-retry').onclick = () => {
    const list = Object.entries(state.results).filter(([, r]) => PROBLEM.has(r.status)).map(([n]) => +n);
    list.forEach(n => delete state.results[n]);
    runPages(list, {...state.opts, timeout: Math.max(...[...$('po-timeout').options].map(o => +o.value)), dpi: 150});
  };
  $('po-new').onclick = () => {
    state.stop = true; state.token = null; state.meta = null; state.results = {};
    $('po-result').classList.add('hidden');
    $('po-upload').classList.remove('hidden');
    $('po-pages').innerHTML = ''; $('po-warnings').innerHTML = '';
  };

  // ---------- downloads ----------
  function save(blob, name) {
    const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  function allText() {
    return (state.meta?.pages || []).filter(p => (state.results[p.n]?.text || '').trim())
      .map(p => `— صفحة ${p.n} —\n${state.results[p.n].text}`).join('\n\n');
  }
  $('po-pdf').onclick = async () => {
    const btn = $('po-pdf');
    showError('', 'po-warnings');
    busy(btn, true, 'جارٍ إنشاء الملف…');
    try {
      const res = await post(`/tools/${TOOL}/export/pdf`, {token: state.token, title: stem()});
      save(await res.blob(), `${stem()} - قابل للبحث.pdf`);
    } catch (err) {
      showError(err.message, 'po-warnings');
    } finally { busy(btn, false); updateCounts(); }
  };
  $('po-txt').onclick = () => save(new Blob(['﻿' + allText()], {type: 'text/plain;charset=utf-8'}), `${stem()} - النص.txt`);
  $('po-copy').onclick = async () => {
    const text = allText();
    try { await navigator.clipboard.writeText(text); }
    catch {
      const t = Object.assign(document.createElement('textarea'), {value: text});
      document.body.appendChild(t); t.select(); document.execCommand('copy'); t.remove();
    }
    const btn = $('po-copy'), old = btn.textContent;
    btn.textContent = 'نُسخ النص ✓';
    setTimeout(() => { btn.textContent = old; }, 1800);
  };
})();
