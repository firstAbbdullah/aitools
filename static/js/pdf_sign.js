// Signature and stamp on a PDF: upload, place drawn or uploaded pictures on the pages by dragging, then sign.
// Places are kept as fractions of the page (x and y from its top left corner, w and h of its width and height), so
// the server puts them where they were seen, whatever the size of the page on screen.
(() => {
  const $ = id => document.getElementById(`ps2-${id}`);
  if (!$('drop') || window.__pdfSignReady) return;
  window.__pdfSignReady = true;
  const TOOL = 'pdf_sign', SAVED_KEY = 'saved_signature';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const pagesWord = n => n === 1 ? 'صفحة واحدة' : n === 2 ? 'صفحتان' : n >= 3 && n <= 10 ? `${n} صفحات` : `${n} صفحة`;
  const sizeText = b => b < 1048576 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  const KIND = {sign: 'توقيع', stamp: 'ختم'};
  const showError = (box, msg) => { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; };

  async function post(url, body, step) {
    const init = body instanceof FormData ? {method: 'POST', body}
      : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.'); });
    if (!res.ok) {
      const b = await res.json().catch(() => null);
      if (b && typeof b.detail === 'string' && b.detail) throw new Error(b.detail);
      if (res.status === 413) throw new Error('حجم الملف أكبر من المسموح.');
      if (res.status === 429) throw new Error('طلبات كثيرة خلال وقت قصير؛ انتظر قليلًا ثم أعد المحاولة.');
      throw new Error(`تعذّر ${step}؛ أعد المحاولة.`);
    }
    return res;
  }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }

  const state = {token: null, pages: 0, sizes: [], page: 1, images: [], marks: [], seq: 0, views: null, signImage: null, stampImage: null};

  // ---------- step 1: the file ----------
  const drop = $('drop'), input = $('file'), maxMb = Number(drop.dataset.maxMb) || 50;
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => upload(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { upload(input.files[0]); input.value = ''; });

  async function upload(file) {
    showError('upload-error', '');
    if (!file) return;
    if (!file.name.toLowerCase().endsWith('.pdf')) return showError('upload-error', `صيغة «${file.name}» غير مدعومة؛ اختر ملف PDF.`);
    if (file.size > maxMb * 1048576) return showError('upload-error', `حجم الملف يتجاوز ${maxMb} ميجابايت.`);
    if (!file.size) return showError('upload-error', 'الملف فارغ.');
    const fd = new FormData(); fd.append('files', file);
    drop.classList.add('busy');
    drop.querySelector('b').textContent = 'جارٍ رفع الملف…';
    try {
      const body = await (await post(`/tools/${TOOL}/process`, fd, 'رفع الملف')).json();
      Object.assign(state, {token: body.token, pages: body.pages, sizes: body.sizes, page: 1, marks: [], images: [], seq: 0});
      $('name').innerHTML = `<bdi>${esc(body.name)}</bdi>`;
      $('info').textContent = pagesWord(body.pages);
      $('total').textContent = body.pages;
      $('pageno').max = body.pages;
      $('upload').classList.add('hidden');
      $('editor').classList.remove('hidden');
      renderList();
      await showPage(1);
      setTimeout(() => sizePad(), 0);
    } catch (err) { showError('upload-error', err.message); }
    finally { drop.classList.remove('busy'); drop.querySelector('b').textContent = 'اسحب ملف PDF هنا'; }
  }

  // ---------- the page ----------
  const pageBox = $('page'), pageImg = $('page-img');
  const pageCache = {};
  async function showPage(n) {
    n = Math.min(state.pages, Math.max(1, n | 0 || 1));
    state.page = n;
    $('pageno').value = n;
    $('prev').disabled = n <= 1; $('next').disabled = n >= state.pages;
    const [w, h] = state.sizes[n - 1];
    pageBox.style.aspectRatio = `${w} / ${h}`;
    pageImg.alt = `الصفحة ${n}`;
    renderMarks();
    if (pageCache[n]) { pageImg.src = pageCache[n]; return; }
    pageImg.removeAttribute('src');
    $('page-wait').classList.remove('hidden');
    try {
      const body = await (await post(`/tools/${TOOL}/action/page`, {token: state.token, page: n}, 'عرض الصفحة')).json();
      pageCache[n] = body.src;
      if (state.page === n) pageImg.src = body.src;
    } catch (err) { showError('error', err.message); }
    finally { $('page-wait').classList.add('hidden'); }
  }
  $('prev').onclick = () => showPage(state.page - 1);
  $('next').onclick = () => showPage(state.page + 1);
  $('pageno').addEventListener('change', () => showPage(+$('pageno').value));

  // ---------- drawing the signature ----------
  const pad = $('pad'), ctx = pad.getContext('2d');
  let strokes = [], ink = '#1F1D1A', drawing = null;
  function sizePad() {
    const r = pad.getBoundingClientRect(), dpr = window.devicePixelRatio || 1;
    if (!r.width) return;
    pad.width = Math.round(r.width * dpr); pad.height = Math.round(r.height * dpr);
    ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
    redraw();
  }
  function line(c, s, scale = 1) {
    c.strokeStyle = s.ink; c.lineWidth = 2.6 * scale; c.lineCap = 'round'; c.lineJoin = 'round';
    const p = s.points;
    c.beginPath(); c.moveTo(p[0][0] * scale, p[0][1] * scale);
    if (p.length === 1) c.lineTo(p[0][0] * scale + 0.1, p[0][1] * scale);
    for (let i = 1; i < p.length - 1; i++) {
      const mx = (p[i][0] + p[i + 1][0]) / 2, my = (p[i][1] + p[i + 1][1]) / 2;
      c.quadraticCurveTo(p[i][0] * scale, p[i][1] * scale, mx * scale, my * scale);
    }
    if (p.length > 1) c.lineTo(p[p.length - 1][0] * scale, p[p.length - 1][1] * scale);
    c.stroke();
  }
  function redraw() {
    const r = pad.getBoundingClientRect();
    ctx.clearRect(0, 0, r.width, r.height);
    strokes.forEach(s => line(ctx, s));
    $('pad-hint').classList.toggle('hidden', strokes.length > 0);
  }
  const at = e => { const r = pad.getBoundingClientRect(); return [e.clientX - r.left, e.clientY - r.top]; };
  pad.addEventListener('pointerdown', e => {
    e.preventDefault(); pad.setPointerCapture(e.pointerId);
    drawing = {ink, points: [at(e)]}; strokes.push(drawing); redraw();
  });
  pad.addEventListener('pointermove', e => { if (!drawing) return; drawing.points.push(at(e)); redraw(); });
  ['pointerup', 'pointercancel'].forEach(t => pad.addEventListener(t, () => { drawing = null; }));
  $('clear-pad').onclick = () => { strokes = []; redraw(); };
  $('undo').onclick = () => { strokes.pop(); redraw(); };
  document.querySelectorAll('[data-ink]').forEach(b => b.onclick = () => {
    ink = b.dataset.ink;
    document.querySelectorAll('[data-ink]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-checked', x === b); });
    strokes.forEach(s => { s.ink = ink; }); redraw();
  });
  window.addEventListener('resize', () => { if (!$('editor').classList.contains('hidden')) sizePad(); });
  function padImage() {
    // drawn again at 3x on a clean canvas, so the signature prints sharp; transparent around the ink
    const r = pad.getBoundingClientRect(), k = 3;
    const c = Object.assign(document.createElement('canvas'), {width: Math.round(r.width * k), height: Math.round(r.height * k)});
    strokes.forEach(s => line(c.getContext('2d'), s, k));
    return trim(c);
  }
  function trim(c) {
    const d = c.getContext('2d').getImageData(0, 0, c.width, c.height).data;
    let x0 = c.width, y0 = c.height, x1 = -1, y1 = -1;
    for (let y = 0; y < c.height; y++) for (let x = 0; x < c.width; x++) {
      if (d[(y * c.width + x) * 4 + 3] > 8) { if (x < x0) x0 = x; if (x > x1) x1 = x; if (y < y0) y0 = y; if (y > y1) y1 = y; }
    }
    if (x1 < 0) return null;
    const m = 6, w = x1 - x0 + 1 + 2 * m, h = y1 - y0 + 1 + 2 * m;
    const out = Object.assign(document.createElement('canvas'), {width: w, height: h});
    out.getContext('2d').drawImage(c, x0 - m, y0 - m, w, h, 0, 0, w, h);
    return {src: out.toDataURL('image/png'), w, h};
  }

  // ---------- pictures from files: white paper made transparent ----------
  function readImage(file, clean) {
    return new Promise((resolve, reject) => {
      if (!/\.(png|jpe?g)$/i.test(file.name)) return reject(new Error('اختر صورة PNG أو JPG.'));
      if (file.size > 8 * 1048576) return reject(new Error('حجم الصورة يتجاوز 8 ميجابايت.'));
      const url = URL.createObjectURL(file), img = new Image();
      img.onload = () => {
        URL.revokeObjectURL(url);
        const s = Math.min(1, 1600 / Math.max(img.width, img.height));
        const c = Object.assign(document.createElement('canvas'), {width: Math.max(1, Math.round(img.width * s)), height: Math.max(1, Math.round(img.height * s))});
        const g = c.getContext('2d');
        g.drawImage(img, 0, 0, c.width, c.height);
        if (clean) {
          const data = g.getImageData(0, 0, c.width, c.height), d = data.data;
          for (let i = 0; i < d.length; i += 4) {
            const l = 0.299 * d[i] + 0.587 * d[i + 1] + 0.114 * d[i + 2];
            if (l >= 235) d[i + 3] = 0;
            else if (l > 190) d[i + 3] = Math.min(d[i + 3], Math.round(255 * (235 - l) / 45));
          }
          g.putImageData(data, 0, 0);
        }
        const t = trim(c);
        t ? resolve(t) : reject(new Error('الصورة فارغة بعد إزالة الخلفية؛ جرّب دون إزالة الخلفية.'));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('تعذّرت قراءة الصورة.')); };
      img.src = url;
    });
  }
  document.querySelectorAll('[data-sg-tab]').forEach(b => b.onclick = () => {
    document.querySelectorAll('[data-sg-tab]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-selected', x === b); });
    document.querySelectorAll('[data-sg-pane]').forEach(p => p.classList.toggle('hidden', p.dataset.sgPane !== b.dataset.sgTab));
    if (b.dataset.sgTab === 'draw') sizePad();
  });
  $('sign-file').addEventListener('change', async () => {
    const f = $('sign-file').files[0]; $('sign-file').value = '';
    if (!f) return;
    showError('error', '');
    try { state.signImage = await readImage(f, true); $('sign-img').src = state.signImage.src; $('sign-img').classList.remove('hidden'); }
    catch (err) { showError('error', err.message); }
  });
  let stampFile = null;
  async function loadStamp() {
    if (!stampFile) return;
    showError('error', '');
    try {
      state.stampImage = await readImage(stampFile, $('stamp-clean').checked);
      $('stamp-img').src = state.stampImage.src; $('stamp-img').classList.remove('hidden'); $('add-stamp').disabled = false;
    } catch (err) { showError('error', err.message); }
  }
  $('stamp-file').addEventListener('change', () => { stampFile = $('stamp-file').files[0] || stampFile; $('stamp-file').value = ''; loadStamp(); });
  $('stamp-clean').addEventListener('change', loadStamp);

  // ---------- a saved signature (this browser only) ----------
  const saved = () => { try { return JSON.parse(localStorage.getItem(SAVED_KEY) || 'null'); } catch (_) { return null; } };
  const syncSaved = () => $('use-saved').classList.toggle('hidden', !saved());
  syncSaved();
  $('use-saved').onclick = () => { const s = saved(); if (s) place('sign', s); };

  // ---------- placing ----------
  function imageIndex(pic) {
    let i = state.images.findIndex(x => x.src === pic.src);
    if (i < 0) { state.images.push(pic); i = state.images.length - 1; }
    return i;
  }
  function place(kind, pic) {
    showError('error', '');
    if (state.marks.length >= 30) return showError('error', 'الحد 30 توقيعًا وختمًا في الملف الواحد.');
    const [pw, ph] = state.sizes[state.page - 1];
    const w = kind === 'sign' ? 0.24 : 0.2;
    let h = w * (pic.h / pic.w) * (pw / ph);
    const fit = Math.min(1, 0.3 / h);  // a tall picture starts no taller than a third of the page
    const m = {id: ++state.seq, kind, image: imageIndex(pic), page: state.page, all: false, w: w * fit, h: h * fit};
    m.x = kind === 'sign' ? 0.08 : 0.08 + 0.26;
    m.y = Math.min(1 - m.h, 0.78);
    state.marks.push(m);
    renderMarks(); renderList();
    pageBox.querySelector(`[data-mark="${m.id}"]`)?.focus();
  }
  $('add-sign').onclick = () => {
    const tab = document.querySelector('[data-sg-tab].active').dataset.sgTab;
    const pic = tab === 'draw' ? padImage() : state.signImage;
    if (!pic) return showError('error', tab === 'draw' ? 'ارسم توقيعك أولًا في المساحة البيضاء.' : 'اختر صورة التوقيع أولًا.');
    if ($('remember').checked) { try { localStorage.setItem(SAVED_KEY, JSON.stringify(pic)); } catch (_) { /* full or private */ } syncSaved(); }
    place('sign', pic);
  };
  $('add-stamp').onclick = () => { if (state.stampImage) place('stamp', state.stampImage); };

  function renderMarks() {
    pageBox.querySelectorAll('.sg-mark').forEach(el => el.remove());
    state.marks.filter(m => m.all || m.page === state.page).forEach(m => {
      const el = document.createElement('div');
      el.className = `sg-mark sg-${m.kind}`;
      el.dataset.mark = m.id; el.tabIndex = 0;
      el.setAttribute('role', 'group');
      el.setAttribute('aria-label', `${KIND[m.kind]}${m.all ? ' على كل الصفحات' : ''}: اسحبه أو حرّكه بالأسهم`);
      el.innerHTML = `<img src="${state.images[m.image].src}" alt="" draggable="false">
        <button type="button" class="sg-x" data-del="${m.id}" aria-label="حذف ${KIND[m.kind]}">✕</button>
        <span class="sg-resize" data-resize="${m.id}" aria-hidden="true"></span>`;
      pageBox.appendChild(el);
      position(el, m);
    });
  }
  function position(el, m) {
    Object.assign(el.style, {left: `${m.x * 100}%`, top: `${m.y * 100}%`, width: `${m.w * 100}%`, height: `${m.h * 100}%`});
  }
  const clamp = m => { m.x = Math.min(1 - m.w, Math.max(0, m.x)); m.y = Math.min(1 - m.h, Math.max(0, m.y)); };
  function resize(m, f) {
    const r = m.h / m.w, w = Math.min(0.9, Math.max(0.04, m.w * f));
    if (w * r > 0.95) return;
    const cx = m.x + m.w / 2, cy = m.y + m.h / 2;
    m.w = w; m.h = w * r; m.x = cx - m.w / 2; m.y = cy - m.h / 2; clamp(m);
  }
  const byId = id => state.marks.find(m => m.id === +id);
  let drag = null;
  pageBox.addEventListener('pointerdown', e => {
    const del = e.target.closest('[data-del]');
    if (del) return;
    const el = e.target.closest('.sg-mark');
    if (!el) return;
    e.preventDefault();
    const m = byId(el.dataset.mark), box = pageBox.getBoundingClientRect();
    drag = {m, el, box, sx: e.clientX, sy: e.clientY, x: m.x, y: m.y, w: m.w, h: m.h, resize: !!e.target.closest('[data-resize]')};
    el.setPointerCapture(e.pointerId); el.focus();
  });
  pageBox.addEventListener('pointermove', e => {
    if (!drag) return;
    const {m, el, box} = drag, dx = (e.clientX - drag.sx) / box.width, dy = (e.clientY - drag.sy) / box.height;
    if (drag.resize) {
      const r = drag.h / drag.w;
      const w = Math.min(Math.min(1 - drag.x, (1 - drag.y) / r), Math.max(0.04, drag.w + dx));
      m.w = w; m.h = w * r;
    } else { m.x = drag.x + dx; m.y = drag.y + dy; clamp(m); }
    position(el, m);
  });
  ['pointerup', 'pointercancel'].forEach(t => pageBox.addEventListener(t, () => { drag = null; }));
  pageBox.addEventListener('click', e => {
    const del = e.target.closest('[data-del]');
    if (del) { remove(+del.dataset.del); }
  });
  pageBox.addEventListener('keydown', e => {
    const el = e.target.closest('.sg-mark'); if (!el) return;
    const m = byId(el.dataset.mark), step = e.shiftKey ? 0.05 : 0.01;
    const moves = {ArrowLeft: [-step, 0], ArrowRight: [step, 0], ArrowUp: [0, -step], ArrowDown: [0, step]};
    if (moves[e.key]) { m.x += moves[e.key][0]; m.y += moves[e.key][1]; clamp(m); }
    else if (e.key === '+' || e.key === '=') resize(m, 1.1);
    else if (e.key === '-' || e.key === '_') resize(m, 1 / 1.1);
    else if (e.key === 'Delete' || e.key === 'Backspace') { e.preventDefault(); return remove(m.id); }
    else return;
    e.preventDefault(); position(el, m);
  });
  function remove(id) {
    state.marks = state.marks.filter(m => m.id !== id);
    renderMarks(); renderList();
  }
  function renderList() {
    const n = state.marks.length;
    $('count').textContent = n ? `${n === 1 ? 'علامة واحدة' : n === 2 ? 'علامتان' : `${n} علامات`} على الملف` : '';
    $('list').innerHTML = n ? state.marks.map(m => `<li class="sg-item">
        <img src="${state.images[m.image].src}" alt="">
        <span class="sg-item-text"><b>${KIND[m.kind]}</b><button type="button" class="link-btn" data-goto="${m.page}">${m.all ? 'كل الصفحات' : `صفحة ${m.page}`}</button></span>
        <label class="check-row sm"><input type="checkbox" data-all="${m.id}" ${m.all ? 'checked' : ''}> كل الصفحات</label>
        <button type="button" class="icon-btn" data-remove="${m.id}" aria-label="حذف ${KIND[m.kind]}">✕</button></li>`).join('')
      : '<li class="muted">لا شيء بعد؛ ضع توقيعًا أو ختمًا.</li>';
  }
  $('list').addEventListener('click', e => {
    const g = e.target.closest('[data-goto]'), r = e.target.closest('[data-remove]');
    if (g) showPage(+g.dataset.goto);
    if (r) remove(+r.dataset.remove);
  });
  $('list').addEventListener('change', e => {
    const c = e.target.closest('[data-all]'); if (!c) return;
    const m = byId(c.dataset.all); m.all = c.checked; if (!m.all) m.page = state.page;
    renderMarks(); renderList();
  });

  // ---------- step 3: sign, preview, download ----------
  $('apply').onclick = async () => {
    showError('error', '');
    if (!state.marks.length) return showError('error', 'ضع توقيعًا أو ختمًا على الصفحة أولًا.');
    const used = [...new Set(state.marks.map(m => m.image))];
    const body = {token: state.token, images: used.map(i => state.images[i].src),
      marks: state.marks.map(m => ({kind: m.kind, image: used.indexOf(m.image), page: m.page, all: m.all,
        x: +m.x.toFixed(5), y: +m.y.toFixed(5), w: +m.w.toFixed(5), h: +m.h.toFixed(5)}))};
    busy($('apply'), true, 'جارٍ التوقيع…');
    try {
      const out = await (await post(`/tools/${TOOL}/action/apply`, body, 'توقيع الملف')).json();
      $('out-name').innerHTML = `<bdi>${esc(out.name)}</bdi>`;
      $('out-info').textContent = `${pagesWord(out.pages)} — ${sizeText(out.size)}`;
      $('facts').innerHTML = out.facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
      $('editor').classList.add('hidden'); $('result').classList.remove('hidden');
      showError('result-error', '');
      $('wait').classList.remove('hidden');
      if (state.views) URL.revokeObjectURL(state.views);
      const res = await post(`/tools/${TOOL}/preview`, {token: state.token}, 'عرض المعاينة');
      state.views = URL.createObjectURL(await res.blob());
      $('frame').src = state.views;
      $('result').scrollIntoView({behavior: 'smooth', block: 'start'});
    } catch (err) { showError($('result').classList.contains('hidden') ? 'error' : 'result-error', err.message); }
    finally { busy($('apply'), false); $('wait').classList.add('hidden'); }
  };
  $('download').onclick = async () => {
    showError('result-error', '');
    busy($('download'), true, 'جارٍ التنزيل…');
    try {
      const res = await post(`/tools/${TOOL}/export/pdf`, {token: state.token}, 'تنزيل الملف');
      const cd = res.headers.get('Content-Disposition') || '';
      const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
      let name = 'موقّع.pdf';
      try { if (star) name = decodeURIComponent(star[1]); } catch (_) { /* keep */ }
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: name});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { showError('result-error', err.message); }
    finally { busy($('download'), false); }
  };
  $('edit').onclick = () => { $('result').classList.add('hidden'); $('editor').classList.remove('hidden'); sizePad(); };
  function reset() {
    if (state.views) URL.revokeObjectURL(state.views);
    Object.keys(pageCache).forEach(k => delete pageCache[k]);
    Object.assign(state, {token: null, pages: 0, sizes: [], marks: [], images: [], views: null});
    $('frame').removeAttribute('src');
    ['editor', 'result'].forEach(id => $(id).classList.add('hidden'));
    $('upload').classList.remove('hidden');
    showError('error', ''); showError('upload-error', '');
  }
  $('other').onclick = reset;
  $('new').onclick = reset;
})();
