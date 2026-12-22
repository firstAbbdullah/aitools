(() => {
  const TOOL = 'doc_convert';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const state = {token: null, direction: '', outputs: [], current: 0, blobUrl: null, views: {}};

  const pagesWord = n => n === 1 ? 'صفحة واحدة' : n === 2 ? 'صفحتان' : n >= 3 && n <= 10 ? `${n} صفحات` : `${n} صفحة`;
  const filesWord = n => n === 1 ? 'ملف واحد' : n === 2 ? 'ملفان' : n >= 3 && n <= 10 ? `${n} ملفات` : `${n} ملفًا`;
  const sizeText = b => b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  const fmtLabel = f => f === 'pdf' ? 'PDF' : 'Word';
  function showError(msg, box = 'wp-error') { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }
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

  // ---------- upload ----------
  const drop = $('wp-drop'), input = $('wp-file');
  const kindOf = name => /\.pdf$/i.test(name) ? 'pdf' : /\.docx?$/i.test(name) ? 'word' : '';
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => upload([...ev.dataTransfer.files]));
  input.addEventListener('change', () => { upload([...input.files]); input.value = ''; });

  async function upload(files) {
    showError('');
    if (!files.length) return;
    const maxMb = Number(drop.dataset.maxMb) || 50, maxFiles = Number(drop.dataset.maxFiles) || 10;
    if (files.length > maxFiles) return showError(`يمكن رفع ${maxFiles} ملفات كحد أقصى في المرة الواحدة.`);
    const kinds = new Set(files.map(f => kindOf(f.name)));
    if (kinds.has('')) return showError('يرجى اختيار ملفات Word (docx أو doc) أو PDF فقط.');
    if (kinds.size > 1) return showError('اختر ملفات من نوع واحد: Word لتحويلها إلى PDF، أو PDF لتحويلها إلى Word.');
    const big = files.find(f => f.size > maxMb * 1048576);
    if (big) return showError(`حجم «${big.name}» يتجاوز ${maxMb} ميجابايت.`);
    if (files.some(f => !f.size)) return showError('أحد الملفات فارغ.');
    const fd = new FormData();
    files.forEach(f => fd.append('files', f));
    const toWord = kinds.has('pdf');
    drop.classList.add('loading');
    const label = drop.querySelector('b'), old = label.textContent;
    label.textContent = toWord ? 'جارٍ التحويل إلى Word… قد يستغرق الملف الطويل أو المصوّر دقيقة' : 'جارٍ التحويل إلى PDF…';
    try {
      const body = await (await post(`/tools/${TOOL}/process`, fd, 'تحويل الملفات')).json();
      Object.assign(state, {token: body.token, direction: body.direction, outputs: body.outputs, current: 0, views: {}});
      render(body);
    } catch (err) { showError(err.message); }
    finally { drop.classList.remove('loading'); label.textContent = old; }
  }

  // ---------- result ----------
  function render(body) {
    const ok = state.outputs.filter(o => !o.error), bad = state.outputs.filter(o => o.error);
    const target = state.direction === 'to_pdf' ? 'PDF' : 'Word';
    $('wp-title').textContent = ok.length > 1 ? `${filesWord(ok.length)} بصيغة ${target}` : (ok[0] ? ok[0].name : '');
    $('wp-info').textContent = `${pagesWord(ok.reduce((s, o) => s + o.pages, 0))} — ${sizeText(ok.reduce((s, o) => s + o.size, 0))}`;
    const notes = [...(body.warnings || []), ...bad.map(o => o.error)];
    $('wp-notes').innerHTML = notes.map(n => `<div class="alert" role="status">${esc(n)}</div>`).join('');
    $('wp-zip').classList.toggle('hidden', ok.length < 2);
    $('wp-outputs').innerHTML = ok.length > 1 ? ok.map(o => `<div class="ps-out" role="listitem" data-index="${o.index}">
      <button type="button" class="ps-out-main" data-preview="${o.index}"><b><bdi>${esc(o.name)}</bdi></b>
      <span class="muted">من <bdi>${esc(o.source)}</bdi> — ${pagesWord(o.pages)} — ${sizeText(o.size)}</span></button>
      <button type="button" class="btn secondary sm" data-get="${o.index}">تنزيل ${fmtLabel(o.fmt)}</button></div>`).join('') : '';
    $('wp-word-hint').classList.toggle('hidden', state.direction !== 'to_word');
    $('wp-upload').classList.add('hidden');
    $('wp-result').classList.remove('hidden');
    if (ok.length) preview(ok[0].index);
    $('wp-result').scrollIntoView({behavior: 'smooth', block: 'start'});
  }

  async function preview(index) {
    const o = state.outputs[index];
    if (!o || o.error) return;
    state.current = index;
    showError('', 'wp-result-error');
    document.querySelectorAll('#wp-outputs .ps-out').forEach(el => el.classList.toggle('active', +el.dataset.index === index));
    $('wp-viewer-title').innerHTML = `<bdi>${esc(o.name)}</bdi>`;
    $('wp-viewer-meta').textContent = `${pagesWord(o.pages)} — ${sizeText(o.size)}`;
    $('wp-download').textContent = state.outputs.filter(x => !x.error).length > 1 ? `تنزيل هذا الملف (${fmtLabel(o.fmt)})` : `تنزيل ${fmtLabel(o.fmt)}`;
    if (state.views[index]) { $('wp-frame').src = state.views[index]; return; }
    $('wp-wait').classList.remove('hidden');
    try {
      const res = await post(`/tools/${TOOL}/preview`, {token: state.token, index}, 'عرض المعاينة');
      const url = URL.createObjectURL(await res.blob());
      state.views[index] = url;
      if (state.current === index) $('wp-frame').src = url;
    } catch (err) { showError(err.message, 'wp-result-error'); }
    finally { $('wp-wait').classList.add('hidden'); }
  }
  $('wp-outputs').addEventListener('click', e => {
    const p = e.target.closest('[data-preview]'), g = e.target.closest('[data-get]');
    if (p) preview(+p.dataset.preview);
    if (g) { const o = state.outputs[+g.dataset.get]; download(o.fmt, o.index, g); }
  });

  // ---------- download ----------
  function fileName(res, fallback) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (star) { try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ } }
    return cd.match(/filename="([^"]+)"/)?.[1] || fallback;
  }
  async function download(fmt, index, btn) {
    showError('', 'wp-result-error');
    busy(btn, true, 'جارٍ التنزيل…');
    try {
      const res = await post(`/tools/${TOOL}/export/${fmt}`, {token: state.token, index}, 'تنزيل الملف');
      const blob = await res.blob();
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: fileName(res, `file.${fmt}`)});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { showError(err.message, 'wp-result-error'); }
    finally { busy(btn, false); }
  }
  $('wp-download').onclick = () => { const o = state.outputs[state.current]; if (o) download(o.fmt, o.index, $('wp-download')); };
  $('wp-zip').onclick = () => download('zip', 0, $('wp-zip'));
  $('wp-new').onclick = () => {
    Object.values(state.views).forEach(u => URL.revokeObjectURL(u));
    Object.assign(state, {token: null, outputs: [], views: {}});
    $('wp-frame').removeAttribute('src');
    $('wp-result').classList.add('hidden');
    $('wp-upload').classList.remove('hidden');
    showError('');
  };
})();
