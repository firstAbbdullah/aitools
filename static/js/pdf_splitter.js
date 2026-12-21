(() => {
  const TOOL = 'pdf_splitter';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const state = {token: null, name: '', total: 0, batch: 24, selected: new Set(), order: [], mode: 'merge', thumbs: {},
                 asked: new Set(), outputs: [], current: 0, blobUrl: null, anchor: null, dirty: true};

  // ---------- helpers ----------
  const pagesWord = n => n === 1 ? 'صفحة واحدة' : n === 2 ? 'صفحتان' : n >= 3 && n <= 10 ? `${n} صفحات` : `${n} صفحة`;
  const filesWord = n => n === 1 ? 'ملف واحد' : n === 2 ? 'ملفان' : n >= 3 && n <= 10 ? `${n} ملفات` : `${n} ملفًا`;
  const sizeText = b => b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  function showError(msg, box = 'ps-error') { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }
  function failMessage(res, body, step) {
    if (body && typeof body.detail === 'string' && body.detail) return body.detail;
    if (res.status === 413) return 'حجم الملف أكبر من المسموح.';
    if (res.status === 429) return 'طلبات كثيرة خلال وقت قصير؛ انتظر قليلًا ثم أعد المحاولة.';
    if (res.status >= 500) return `تعذّر ${step} بسبب خلل في الخادم أو انتهاء المهلة؛ أعد المحاولة.`;
    return `تعذّر ${step} (رمز ${res.status})؛ أعد المحاولة.`;
  }
  async function post(url, body, step) {
    const init = body instanceof FormData ? {method: 'POST', body}
      : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.'); });
    if (!res.ok) throw new Error(failMessage(res, await res.json().catch(() => null), step));
    return res;
  }

  // "1-3, 5, 8-10" <-> pages (the same rules as the server: Arabic digits and comma accepted, order kept)
  function parseRanges(text, total) {
    const t = String(text || '').replace(/[٠-٩]/g, d => d.charCodeAt(0) - 0x660).replace(/[۰-۹]/g, d => d.charCodeAt(0) - 0x6F0).replace(/،/g, ',');
    const pages = [], seen = new Set();
    for (const raw of t.split(',')) {
      const part = raw.trim();
      if (!part) continue;
      const m = part.match(/^(\d+)\s*(?:[-–—]\s*(\d+))?$/);
      if (!m) throw new Error(`صيغة غير مفهومة في «${part.slice(0, 20)}»؛ اكتب الصفحات مثل: 1-3, 5, 8-10`);
      const a = +m[1], b = +(m[2] || m[1]);
      if (a < 1 || b < 1) throw new Error('أرقام الصفحات تبدأ من 1.');
      if (a > total || b > total) throw new Error(`الملف يحتوي ${pagesWord(total)} فقط؛ راجع «${part}».`);
      const step = b >= a ? 1 : -1;
      for (let n = a; n !== b + step; n += step) if (!seen.has(n)) { seen.add(n); pages.push(n); }
    }
    return pages;
  }
  function runs(sorted) {
    const out = [];
    for (const n of sorted) {
      const last = out[out.length - 1];
      if (last && n === last[last.length - 1] + 1) last.push(n); else out.push([n]);
    }
    return out;
  }
  const rangeText = pages => runs([...pages].sort((a, b) => a - b)).map(r => r.length === 1 ? `${r[0]}` : `${r[0]}-${r[r.length - 1]}`).join(', ');

  // ---------- upload ----------
  const drop = $('ps-drop'), input = $('ps-file');
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => upload(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { upload(input.files[0]); input.value = ''; });

  async function upload(f) {
    showError('');
    if (!f) return;
    if (!/\.pdf$/i.test(f.name) || (f.type && f.type !== 'application/pdf' && f.type !== 'application/x-pdf'))
      return showError('يرجى اختيار ملف بصيغة PDF فقط.');
    const maxMb = Number(drop.dataset.maxMb) || MAX_MB;
    if (f.size > maxMb * 1048576) return showError(`حجم الملف يتجاوز ${maxMb} ميجابايت.`);
    if (!f.size) return showError('الملف فارغ.');
    const fd = new FormData();
    fd.append('files', f);
    drop.classList.add('loading');
    drop.querySelector('b').textContent = 'جارٍ قراءة الملف…';
    try {
      const body = await (await post(`/tools/${TOOL}/process`, fd, 'قراءة الملف')).json();
      Object.assign(state, {token: body.token, name: body.name, total: body.pages, batch: body.batch || 24, thumbs: {},
                            asked: new Set(), outputs: [], selected: new Set(), order: [], anchor: null});
      $('ps-name').innerHTML = `<bdi>${esc(body.name)}</bdi>`;
      $('ps-info').textContent = `${pagesWord(body.pages)} — ${sizeText(body.size)}`;
      $('ps-range').value = '';
      $('ps-range-msg').textContent = '';
      buildGrid();
      selectionChanged(false);
      $('ps-upload').classList.add('hidden');
      $('ps-work').classList.remove('hidden');
      resetResult();
    } catch (err) { showError(err.message); }
    finally { drop.classList.remove('loading'); drop.querySelector('b').textContent = 'اسحب ملف PDF هنا'; }
  }

  $('ps-new').onclick = () => {
    resetResult();
    state.token = null;
    $('ps-grid').innerHTML = '';
    $('ps-work').classList.add('hidden');
    $('ps-upload').classList.remove('hidden');
  };

  // ---------- thumbnails (loaded in batches as they scroll into view) ----------
  let observer = null;
  function buildGrid() {
    const grid = $('ps-grid');
    grid.innerHTML = Array.from({length: state.total}, (_, i) => `<button type="button" class="ps-page" data-n="${i + 1}" aria-pressed="false"
      aria-label="صفحة ${i + 1}"><span class="ps-thumb"><span class="ps-ph"></span></span><span class="ps-num">${i + 1}</span><span class="ps-tick" aria-hidden="true"></span></button>`).join('');
    if (observer) observer.disconnect();
    observer = new IntersectionObserver(entries => entries.forEach(e => { if (e.isIntersecting) loadBatch(+e.target.dataset.n); }), {rootMargin: '300px'});
    grid.querySelectorAll('.ps-page').forEach(el => observer.observe(el));
  }
  async function loadBatch(n) {
    const start = Math.floor((n - 1) / state.batch) * state.batch + 1;
    if (state.asked.has(start) || !state.token) return;
    state.asked.add(start);
    const token = state.token;
    try {
      const body = await (await post(`/tools/${TOOL}/action/thumbs`, {token, start}, 'عرض الصفحات')).json();
      if (token !== state.token) return;
      for (const t of body.thumbs) {
        state.thumbs[t.n] = t.src;
        const tile = $('ps-grid').querySelector(`.ps-page[data-n="${t.n}"] .ps-thumb`);
        if (tile) tile.innerHTML = t.src ? `<img src="${t.src}" alt="" width="${t.w}" height="${t.h}">` : `<span class="ps-ph bad">${esc(t.error || '')}</span>`;
        if (observer && tile) observer.unobserve(tile.parentElement);
      }
      refreshThumbsIn('#ps-order', '#ps-strip');
    } catch (err) {
      state.asked.delete(start);
      $('ps-range-msg').textContent = err.message;
    }
  }
  const thumbImg = n => state.thumbs[n] ? `<img src="${state.thumbs[n]}" alt="">` : '<span class="ps-ph"></span>';
  function refreshThumbsIn(...sels) {
    sels.forEach(sel => document.querySelectorAll(`${sel} [data-thumb]`).forEach(el => {
      if (!el.querySelector('img') && state.thumbs[el.dataset.thumb]) el.innerHTML = thumbImg(+el.dataset.thumb);
    }));
  }
  async function ensureThumbs(pages) {
    const starts = new Set(pages.map(n => Math.floor((n - 1) / state.batch) * state.batch + 1));
    await Promise.all([...starts].map(s => loadBatch(s)));
  }

  // ---------- selection: click, shift-click, quick buttons, typed ranges ----------
  $('ps-grid').addEventListener('click', e => {
    const tile = e.target.closest('.ps-page');
    if (!tile) return;
    const n = +tile.dataset.n;
    if (e.shiftKey && state.anchor) {
      const on = state.selected.has(state.anchor);
      const [a, b] = [Math.min(state.anchor, n), Math.max(state.anchor, n)];
      for (let k = a; k <= b; k++) on ? state.selected.add(k) : state.selected.delete(k);
    } else {
      state.selected.has(n) ? state.selected.delete(n) : state.selected.add(n);
      state.anchor = n;
    }
    selectionChanged(true);
  });
  document.querySelectorAll('[data-ps-quick]').forEach(btn => btn.onclick = () => {
    const kind = btn.dataset.psQuick;
    state.selected = new Set(kind === 'none' ? [] : Array.from({length: state.total}, (_, i) => i + 1)
      .filter(n => kind === 'all' || (kind === 'odd' ? n % 2 === 1 : n % 2 === 0)));
    selectionChanged(true);
  });

  let typing = null;
  $('ps-range').addEventListener('input', () => {
    clearTimeout(typing);
    typing = setTimeout(() => {
      const text = $('ps-range').value;
      try {
        const pages = parseRanges(text, state.total);
        state.selected = new Set(pages);
        state.order = pages;  // a typed list also sets the merge order ("5, 1-3" puts page 5 first)
        $('ps-range-msg').textContent = '';
        $('ps-range').removeAttribute('aria-invalid');
        selectionChanged(false);
      } catch (err) {
        $('ps-range-msg').textContent = err.message;
        $('ps-range').setAttribute('aria-invalid', 'true');
      }
    }, 250);
  });
  const sortedOrder = () => state.order.every((n, i) => i === 0 || n > state.order[i - 1]);

  function selectionChanged(fromClicks) {
    // keep the user's merge order for pages still picked, then add new picks in page order
    const kept = state.order.filter(n => state.selected.has(n));
    const added = [...state.selected].filter(n => !kept.includes(n)).sort((a, b) => a - b);
    state.order = kept.concat(added);
    if (fromClicks) {
      $('ps-range').value = rangeText(state.selected);
      $('ps-range-msg').textContent = '';
      $('ps-range').removeAttribute('aria-invalid');
    }
    const pos = new Map(state.order.map((n, i) => [n, i + 1]));
    $('ps-grid').querySelectorAll('.ps-page').forEach(el => {
      const n = +el.dataset.n, on = state.selected.has(n);
      el.classList.toggle('on', on);
      el.setAttribute('aria-pressed', on);
      el.querySelector('.ps-tick').textContent = on ? (state.mode === 'merge' ? pos.get(n) : '✓') : '';
    });
    $('ps-count').textContent = state.selected.size ? `المحدد: ${pagesWord(state.selected.size)} من ${state.total}` : `لم تُحدَّد صفحات بعد (من ${state.total})`;
    $('ps-prepare').disabled = !state.selected.size;
    renderOrder();
    renderSplitCount();
    markDirty();
  }

  // ---------- output mode ----------
  document.querySelectorAll('[data-ps-mode]').forEach(btn => btn.onclick = () => {
    state.mode = btn.dataset.psMode;
    document.querySelectorAll('[data-ps-mode]').forEach(b => { b.classList.toggle('active', b === btn); b.setAttribute('aria-checked', b === btn); });
    $('ps-merge-opts').classList.toggle('hidden', state.mode !== 'merge');
    $('ps-split-opts').classList.toggle('hidden', state.mode !== 'split');
    selectionChanged(false);
  });
  document.querySelectorAll('input[name="ps-split"]').forEach(r => r.onchange = () => { renderSplitCount(); markDirty(); });
  const splitHow = () => document.querySelector('input[name="ps-split"]:checked').value;
  function splitGroups() {
    const sorted = [...state.selected].sort((a, b) => a - b);
    return splitHow() === 'page' ? sorted.map(n => [n]) : runs(sorted);
  }
  function renderSplitCount() {
    if (state.mode !== 'split') return;
    const n = state.selected.size ? splitGroups().length : 0;
    $('ps-split-count').textContent = n ? `سيُنتج التقسيم ${filesWord(n)}${n > SPLIT_MAX_OUTPUTS ? ` — الحد الأقصى ${SPLIT_MAX_OUTPUTS} ملفًا` : ''}.` : '';
  }

  // merge order: drag, arrows, remove
  function renderOrder() {
    const list = $('ps-order');
    if (state.mode !== 'merge') return;
    list.innerHTML = state.order.length ? state.order.map((n, i) => `<li draggable="true" data-i="${i}">
      <span class="ps-grip" aria-hidden="true">⋮⋮</span><span class="ps-mini" data-thumb="${n}">${thumbImg(n)}</span>
      <span class="ps-order-label">${i + 1}. صفحة ${n}</span>
      <span class="ps-order-btns">
        <button type="button" class="btn secondary sm" data-move="-1" aria-label="تقديم صفحة ${n}" ${i === 0 ? 'disabled' : ''}>▲</button>
        <button type="button" class="btn secondary sm" data-move="1" aria-label="تأخير صفحة ${n}" ${i === state.order.length - 1 ? 'disabled' : ''}>▼</button>
        <button type="button" class="btn secondary sm" data-remove aria-label="إزالة صفحة ${n}">✕</button>
      </span></li>`).join('') : '<li class="muted ps-empty">اختر صفحات ليظهر ترتيبها هنا.</li>';
  }
  function reorder(from, to) {
    if (to < 0 || to >= state.order.length || from === to) return;
    const [n] = state.order.splice(from, 1);
    state.order.splice(to, 0, n);
    afterReorder();
  }
  function afterReorder() {
    if (!sortedOrder()) $('ps-range').value = state.order.join(', ');
    else $('ps-range').value = rangeText(state.selected);
    selectionChanged(false);
  }
  $('ps-order').addEventListener('click', e => {
    const li = e.target.closest('li[data-i]');
    if (!li) return;
    const i = +li.dataset.i;
    if (e.target.closest('[data-move]')) reorder(i, i + +e.target.closest('[data-move]').dataset.move);
    else if (e.target.closest('[data-remove]')) { state.selected.delete(state.order[i]); state.order.splice(i, 1); afterReorder(); }
  });
  let dragFrom = null;
  $('ps-order').addEventListener('dragstart', e => { const li = e.target.closest('li[data-i]'); if (li) { dragFrom = +li.dataset.i; e.dataTransfer.effectAllowed = 'move'; li.classList.add('dragging'); } });
  $('ps-order').addEventListener('dragover', e => { if (dragFrom !== null) e.preventDefault(); });
  $('ps-order').addEventListener('drop', e => {
    e.preventDefault();
    const li = e.target.closest('li[data-i]');
    if (li && dragFrom !== null) reorder(dragFrom, +li.dataset.i);
    dragFrom = null;
  });
  $('ps-order').addEventListener('dragend', () => { dragFrom = null; document.querySelectorAll('#ps-order .dragging').forEach(x => x.classList.remove('dragging')); });
  $('ps-sort').onclick = () => { state.order.sort((a, b) => a - b); afterReorder(); };
  $('ps-reverse').onclick = () => { state.order.reverse(); afterReorder(); };

  // ---------- prepare + preview ----------
  function markDirty() {
    state.dirty = true;
    if (state.outputs.length) $('ps-status').textContent = 'تغيّر الاختيار بعد آخر معاينة؛ اضغط «تجهيز للمعاينة» لتحديثها.';
  }
  function resetResult() {
    state.outputs = [];
    if (state.blobUrl) URL.revokeObjectURL(state.blobUrl);
    state.blobUrl = null;
    $('ps-frame').removeAttribute('src');
    $('ps-result').classList.add('hidden');
    $('ps-status').textContent = '';
    showError('', 'ps-prepare-error');
  }

  $('ps-prepare').onclick = async () => {
    showError('', 'ps-prepare-error');
    if (!state.selected.size) return showError('اختر صفحة واحدة على الأقل.', 'ps-prepare-error');
    const payload = {token: state.token, mode: state.mode};
    if (state.mode === 'merge') payload.pages = state.order;
    else {
      payload.groups = splitGroups();
      if (payload.groups.length > SPLIT_MAX_OUTPUTS)
        return showError(`الحد الأقصى ${SPLIT_MAX_OUTPUTS} ملفًا في التقسيم الواحد؛ اختر «كل نطاق متصل في ملف» أو صفحات أقل.`, 'ps-prepare-error');
    }
    busy($('ps-prepare'), true, 'جارٍ التجهيز…');
    $('ps-status').textContent = '';
    try {
      const body = await (await post(`/tools/${TOOL}/action/prepare`, payload, 'تجهيز الملفات')).json();
      state.outputs = body.outputs;
      state.dirty = false;
      const pages = body.outputs.reduce((s, o) => s + o.count, 0);
      $('ps-summary').textContent = `${filesWord(body.outputs.length)} — ${pagesWord(pages)} — الحجم ${sizeText(body.total_size)}`;
      $('ps-zip').classList.toggle('hidden', body.outputs.length < 2);
      $('ps-outputs').innerHTML = body.outputs.length > 1 ? body.outputs.map(o => `<div class="ps-out" role="listitem" data-index="${o.index}">
        <button type="button" class="ps-out-main" data-preview="${o.index}"><b><bdi>${esc(o.name)}</bdi></b>
        <span class="muted">${pagesWord(o.count)} (${esc(o.label)}) — ${sizeText(o.size)}</span></button>
        <button type="button" class="btn secondary sm" data-get="${o.index}">تنزيل PDF</button></div>`).join('') : '';
      $('ps-result').classList.remove('hidden');
      await preview(0);
      $('ps-result').scrollIntoView({behavior: 'smooth', block: 'start'});
    } catch (err) { showError(err.message, 'ps-prepare-error'); }
    finally { busy($('ps-prepare'), false); }
  };

  async function preview(index) {
    const o = state.outputs[index];
    if (!o) return;
    state.current = index;
    document.querySelectorAll('.ps-out').forEach(el => el.classList.toggle('active', +el.dataset.index === index));
    $('ps-viewer-title').innerHTML = `<bdi>${esc(o.name)}</bdi>`;
    $('ps-viewer-meta').textContent = `عدد الصفحات النهائي: ${o.count} — الحجم: ${sizeText(o.size)}`;
    $('ps-download').textContent = state.outputs.length > 1 ? 'تنزيل هذا الملف (PDF)' : 'تنزيل PDF';
    // the pages in their final order, then the real file in the browser's PDF viewer
    $('ps-strip').innerHTML = o.pages.map((n, i) => `<figure class="ps-strip-page"><span data-thumb="${n}">${thumbImg(n)}</span>
      <figcaption>${i + 1} <span class="muted">(ص ${n})</span></figcaption></figure>`).join('');
    ensureThumbs(o.pages);
    try {
      const res = await post(`/tools/${TOOL}/preview`, {token: state.token, index}, 'عرض المعاينة');
      const blob = await res.blob();
      if (state.blobUrl) URL.revokeObjectURL(state.blobUrl);
      state.blobUrl = URL.createObjectURL(blob);
      $('ps-frame').src = state.blobUrl;
    } catch (err) { showError(err.message, 'ps-prepare-error'); }
  }
  $('ps-outputs').addEventListener('click', e => {
    const p = e.target.closest('[data-preview]'), g = e.target.closest('[data-get]');
    if (p) preview(+p.dataset.preview);
    if (g) download('pdf', +g.dataset.get, g);
  });

  // ---------- download ----------
  function fileName(res, fallback) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (star) { try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ } }
    return cd.match(/filename="([^"]+)"/)?.[1] || fallback;
  }
  async function download(fmt, index, btn) {
    if (state.dirty) return showError('تغيّر الاختيار بعد آخر معاينة؛ اضغط «تجهيز للمعاينة» أولًا ليُنزَّل ما تراه.', 'ps-prepare-error');
    showError('', 'ps-prepare-error');
    busy(btn, true, 'جارٍ التنزيل…');
    try {
      const o = state.outputs[index] || {};
      const res = await post(`/tools/${TOOL}/export/${fmt}`, {token: state.token, index, title: (o.name || '').replace(/\.pdf$/i, '')}, 'تنزيل الملف');
      const blob = await res.blob();
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: fileName(res, fmt === 'zip' ? 'pages.zip' : 'pages.pdf')});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { showError(err.message, 'ps-prepare-error'); }
    finally { busy(btn, false); }
  }
  $('ps-download').onclick = () => download('pdf', state.current, $('ps-download'));
  $('ps-zip').onclick = () => download('zip', 0, $('ps-zip'));
})();
