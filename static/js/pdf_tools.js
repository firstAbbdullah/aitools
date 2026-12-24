// The PDF toolbox pages (merge, compress, page numbers and watermark, pages to pictures, Office to PDF, tables
// to Excel): one script for all of them. Each tool's page has its own element ids, prefixed with the tool id.
(() => {
  if (window.__pdfToolsReady) return;  // the page includes this script once per tool
  window.__pdfToolsReady = true;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const pagesWord = n => n === 1 ? 'صفحة واحدة' : n === 2 ? 'صفحتان' : n >= 3 && n <= 10 ? `${n} صفحات` : `${n} صفحة`;
  const filesWord = n => n === 1 ? 'ملف واحد' : n === 2 ? 'ملفان' : n >= 3 && n <= 10 ? `${n} ملفات` : `${n} ملفًا`;
  const sizeText = b => b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  const FMT = {pdf: 'PDF', zip: 'ZIP', png: 'PNG', jpg: 'JPG', xlsx: 'Excel'};

  function failMessage(res, body, step) {
    if (body && typeof body.detail === 'string' && body.detail) return body.detail;
    if (res.status === 413) return 'حجم الملفات أكبر من المسموح.';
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
  function fileName(res, fallback) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (star) { try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ } }
    return cd.match(/filename="([^"]+)"/)?.[1] || fallback;
  }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }

  function setup(root) {
    const TOOL = root.dataset.tool, OP = root.dataset.op;
    const $ = name => document.getElementById(`${TOOL}-${name}`);
    const drop = $('drop'), input = $('file');
    const maxMb = Number(drop.dataset.maxMb) || 100, maxFiles = Number(drop.dataset.maxFiles) || 1;
    const exts = drop.dataset.accept.split(',').map(e => e.trim().toLowerCase());
    const state = {files: [], token: null, result: null, current: 0, views: {}};
    const showError = (msg, box = 'error') => { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; };

    // ---------- choosing files ----------
    drop.addEventListener('click', () => input.click());
    drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
    ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
    ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
    drop.addEventListener('drop', ev => add([...ev.dataTransfer.files]));
    input.addEventListener('change', () => { add([...input.files]); input.value = ''; });
    if ($('add')) $('add').onclick = () => input.click();
    $('clear').onclick = () => { state.files = []; renderFiles(); showError(''); showError('', 'go-error'); };

    function add(files) {
      showError('');
      if (!files.length) return;
      const bad = files.find(f => !exts.some(e => f.name.toLowerCase().endsWith(e)));
      if (bad) return showError(`صيغة «${bad.name}» غير مدعومة هنا.`);
      const big = files.find(f => f.size > maxMb * 1048576);
      if (big) return showError(`حجم «${big.name}» يتجاوز ${maxMb} ميجابايت.`);
      if (files.some(f => !f.size)) return showError('أحد الملفات فارغ.');
      state.files = maxFiles === 1 ? [files[0]] : [...state.files, ...files];
      if (state.files.length > maxFiles) {
        state.files = state.files.slice(0, maxFiles);
        showError(`الحد ${filesWord(maxFiles)}؛ أُضيف أول ${maxFiles} فقط.`);
      }
      renderFiles();
    }
    function renderFiles() {
      const n = state.files.length;
      $('setup').classList.toggle('hidden', !n);
      drop.classList.toggle('hidden', n > 0 && maxFiles === 1);
      $('files-title').textContent = n > 1 ? filesWord(n) : 'الملف';
      $('files').innerHTML = state.files.map((f, i) => `<li class="pt-file">
        <span class="pt-file-n">${i + 1}</span><span class="pt-file-name"><bdi>${esc(f.name)}</bdi><small class="muted">${sizeText(f.size)}</small></span>
        ${OP === 'merge' ? `<button type="button" class="icon-btn" data-move="${i}" data-d="-1" aria-label="تقديم" ${i ? '' : 'disabled'}>▲</button>
        <button type="button" class="icon-btn" data-move="${i}" data-d="1" aria-label="تأخير" ${i < n - 1 ? '' : 'disabled'}>▼</button>` : ''}
        <button type="button" class="icon-btn" data-remove="${i}" aria-label="إزالة">✕</button></li>`).join('');
    }
    $('files').addEventListener('click', e => {
      const mv = e.target.closest('[data-move]'), rm = e.target.closest('[data-remove]');
      if (mv) {
        const i = +mv.dataset.move, j = i + +mv.dataset.d;
        [state.files[i], state.files[j]] = [state.files[j], state.files[i]];
        renderFiles();
      }
      if (rm) { state.files.splice(+rm.dataset.remove, 1); renderFiles(); }
    });

    // ---------- options ----------
    root.querySelectorAll('[data-pt]').forEach(btn => btn.onclick = () => {
      root.querySelectorAll(`[data-pt="${btn.dataset.pt}"]`).forEach(b => {
        b.classList.toggle('active', b === btn); b.setAttribute('aria-checked', b === btn ? 'true' : 'false');
      });
    });
    function syncShown() {
      root.querySelectorAll('[data-show-when]').forEach(box => {
        const key = box.dataset.showWhen;
        const check = root.querySelector(`[data-pt-check="${key}"]`), text = root.querySelector(`[data-pt-input="${key}"]`);
        box.classList.toggle('hidden', check ? !check.checked : !(text && text.value.trim()));
      });
    }
    root.querySelectorAll('[data-pt-check],[data-pt-input]').forEach(el => el.addEventListener('input', syncShown));
    syncShown();
    function options() {
      const o = {};
      root.querySelectorAll('[data-pt].active').forEach(b => { o[b.dataset.pt] = b.dataset.v; });
      root.querySelectorAll('[data-pt-check]').forEach(c => { o[c.dataset.ptCheck] = c.checked ? '1' : '0'; });
      root.querySelectorAll('[data-pt-input]').forEach(i => { if (i.value.trim()) o[i.dataset.ptInput] = i.value.trim(); });
      return o;
    }

    // ---------- running ----------
    const WAIT = {merge: 'جارٍ الدمج…', compress: 'جارٍ الضغط…', stamp: 'جارٍ التطبيق على الصفحات…', images: 'جارٍ تحويل الصفحات إلى صور…',
                  office: 'جارٍ التحويل إلى PDF…', tables: 'جارٍ البحث عن الجداول… قد يستغرق الملف الطويل دقيقة'};
    $('go').onclick = async () => {
      showError('', 'go-error');
      if (OP === 'merge' && state.files.length < 2) return showError('اختر ملفين على الأقل لدمجهما.', 'go-error');
      if (!state.files.length) return showError('اختر ملفًا أولًا.', 'go-error');
      const fd = new FormData();
      state.files.forEach(f => fd.append('files', f));
      Object.entries(options()).forEach(([k, v]) => fd.append(k, v));
      busy($('go'), true, WAIT[OP] || 'جارٍ التنفيذ…');
      try {
        const body = await (await post(`/tools/${TOOL}/process`, fd, 'معالجة الملف')).json();
        state.token = body.token; state.result = body; state.views = {};
        render(body);
      } catch (err) { showError(err.message, 'go-error'); }
      finally { busy($('go'), false); }
    };

    // ---------- result ----------
    function render(body) {
      const outs = body.outputs;
      const first = outs[0];
      $('title').innerHTML = outs.length > 1 ? `${filesWord(outs.length)} بصيغة PDF` : `<bdi>${esc(first.name)}</bdi>`;
      $('info').textContent = OP === 'images' && first.fmt === 'zip' ? `${body.pictures.length} صورة في ملف ZIP — ${sizeText(first.size)}`
        : OP === 'tables' ? `ملف Excel — ${sizeText(first.size)}`
        : `${pagesWord(outs.reduce((s, o) => s + o.pages, 0))} — ${sizeText(outs.reduce((s, o) => s + o.size, 0))}`;
      $('facts').innerHTML = (body.facts || []).map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
      $('notes').innerHTML = (body.warnings || []).map(n => `<div class="alert" role="status">${esc(n)}</div>`).join('');
      $('zip').classList.toggle('hidden', outs.length < 2);
      $('outputs').innerHTML = outs.length > 1 ? outs.map(o => `<div class="ps-out" role="listitem" data-index="${o.index}">
        <button type="button" class="ps-out-main" data-preview="${o.index}"><b><bdi>${esc(o.name)}</bdi></b>
        <span class="muted">${o.source ? `من <bdi>${esc(o.source)}</bdi> — ` : ''}${pagesWord(o.pages)} — ${sizeText(o.size)}</span></button>
        <button type="button" class="btn secondary sm" data-get="${o.index}">تنزيل ${FMT[o.fmt] || ''}</button></div>`).join('') : '';
      root.classList.add('hidden');
      $('result').classList.remove('hidden');
      $('frame').classList.add('hidden'); $('pics').classList.add('hidden'); $('tables').classList.add('hidden');
      if (OP === 'images') showPictures(body);
      else if (OP === 'tables') showTables(body);
      else preview(first.index);
      $('result').scrollIntoView({behavior: 'smooth', block: 'start'});
    }
    function setDownload(o) {
      $('download').textContent = state.result.outputs.length > 1 ? `تنزيل هذا الملف (${FMT[o.fmt]})` : `تنزيل ${FMT[o.fmt] || ''}`;
    }
    async function preview(index) {
      const o = state.result.outputs[index];
      state.current = index;
      setDownload(o);
      showError('', 'result-error');
      $('outputs').querySelectorAll('.ps-out').forEach(el => el.classList.toggle('active', +el.dataset.index === index));
      $('viewer-title').innerHTML = `<bdi>${esc(o.name)}</bdi>`;
      $('viewer-meta').textContent = `${pagesWord(o.pages)} — ${sizeText(o.size)}`;
      $('frame').classList.remove('hidden');
      if (state.views[index]) { $('frame').src = state.views[index]; return; }
      $('wait').classList.remove('hidden');
      try {
        const res = await post(`/tools/${TOOL}/preview`, {token: state.token, index}, 'عرض المعاينة');
        const url = URL.createObjectURL(await res.blob());
        state.views[index] = url;
        if (state.current === index) $('frame').src = url;
      } catch (err) { showError(err.message, 'result-error'); }
      finally { $('wait').classList.add('hidden'); }
    }
    async function showPictures(body) {
      setDownload(body.outputs[0]);
      state.current = 0;
      const pics = body.pictures.slice(0, 12);
      $('viewer-title').textContent = body.pictures.length > pics.length ? `أول ${pics.length} صورة من ${body.pictures.length}` : 'الصور';
      $('viewer-meta').textContent = '';
      $('pics').innerHTML = pics.map(p => `<figure class="pt-pic"><img alt="صورة الصفحة ${p.page}" data-page="${p.page}" loading="lazy">
        <figcaption><bdi>${esc(p.name)}</bdi> <span class="muted">${p.w}×${p.h}</span></figcaption></figure>`).join('');
      $('pics').classList.remove('hidden');
      for (const img of $('pics').querySelectorAll('img')) {
        try {
          const res = await post(`/tools/${TOOL}/preview`, {token: state.token, page: +img.dataset.page}, 'عرض الصورة');
          const url = URL.createObjectURL(await res.blob());
          state.views['p' + img.dataset.page] = url;
          img.src = url;
        } catch (err) { showError(err.message, 'result-error'); break; }
      }
    }
    function showTables(body) {
      setDownload(body.outputs[0]);
      state.current = 0;
      const tables = body.tables || [];
      $('viewer-title').textContent = 'معاينة أول الجداول';
      $('viewer-meta').textContent = '';
      $('tables').innerHTML = tables.map((t, k) => `<div class="pt-table"><p class="muted">جدول ${k + 1} — من صفحة ${t.page}</p>
        <div class="table-wrap"><table class="list"><tbody>${t.rows.map((r, i) => `<tr>${r.map(c => i ? `<td>${esc(c)}</td>` : `<th>${esc(c)}</th>`).join('')}</tr>`).join('')}</tbody></table></div>
        ${t.more ? `<p class="hint">و${t.more} صفًا آخر في الملف.</p>` : ''}</div>`).join('');
      $('tables').classList.remove('hidden');
    }
    $('outputs').addEventListener('click', e => {
      const p = e.target.closest('[data-preview]'), g = e.target.closest('[data-get]');
      if (p) preview(+p.dataset.preview);
      if (g) { const o = state.result.outputs[+g.dataset.get]; download(o.fmt, o.index, g); }
    });

    // ---------- download ----------
    async function download(fmt, index, btn) {
      showError('', 'result-error');
      busy(btn, true, 'جارٍ التنزيل…');
      try {
        const res = await post(`/tools/${TOOL}/export/${fmt}`, {token: state.token, index}, 'تنزيل الملف');
        const blob = await res.blob();
        const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: fileName(res, `file.${fmt}`)});
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (err) { showError(err.message, 'result-error'); }
      finally { busy(btn, false); }
    }
    $('download').onclick = () => { const o = state.result.outputs[state.current]; if (o) download(o.fmt, o.index, $('download')); };
    $('zip').onclick = () => download('zip', 0, $('zip'));
    function closeResult() {
      Object.values(state.views).forEach(u => URL.revokeObjectURL(u));
      Object.assign(state, {token: null, result: null, views: {}});
      $('frame').removeAttribute('src');
      $('result').classList.add('hidden');
      root.classList.remove('hidden');
      showError('', 'result-error');
    }
    $('again').onclick = closeResult;  // same files, other settings
    $('new').onclick = () => { closeResult(); state.files = []; renderFiles(); showError(''); };
  }

  document.querySelectorAll('.pt-root').forEach(setup);
})();
