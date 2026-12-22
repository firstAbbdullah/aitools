(() => {
  const TOOL = 'images_pdf';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const EXT = /\.(jpe?g|png|webp)$/i;
  const MAX = typeof IP_MAX_IMAGES === 'number' ? IP_MAX_IMAGES : 50;
  const MAX_MB_IMG = typeof MAX_IMAGE_MB === 'number' ? MAX_IMAGE_MB : 10;
  const state = {items: [], opts: {size: 'a4', orient: 'auto', margin: 'small', quality: 'original'}, token: null,
                 blobUrl: null, dirty: true, drag: null, seq: 0};

  const imagesWord = n => n === 1 ? 'صورة واحدة' : n === 2 ? 'صورتان' : n >= 3 && n <= 10 ? `${n} صور` : `${n} صورة`;
  const sizeText = b => b < 1024 * 1024 ? `${Math.max(1, Math.round(b / 1024))} ك.ب` : `${(b / 1048576).toFixed(1)} م.ب`;
  function showError(msg, box = 'ip-error') { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }
  function failMessage(res, body, step) {
    if (body && typeof body.detail === 'string' && body.detail) return body.detail;
    if (res.status === 413) return 'حجم الصور أكبر من المسموح؛ اختر صورًا أقل أو أصغر.';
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
  function changed() {
    state.dirty = true;
    $('ip-result').classList.add('hidden');
  }

  // ---------- picking ----------
  const drop = $('ip-drop'), input = $('ip-file');
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => add([...ev.dataTransfer.files]));
  input.addEventListener('change', () => { add([...input.files]); input.value = ''; });
  $('ip-add').onclick = () => input.click();

  function add(files) {
    showError('');
    showError('', 'ip-make-error');
    const skipped = [];
    for (const f of files) {
      if (!EXT.test(f.name)) { skipped.push(`«${f.name}» ليست صورة JPG أو PNG أو WEBP`); continue; }
      if (f.size > MAX_MB_IMG * 1048576) { skipped.push(`«${f.name}» أكبر من ${MAX_MB_IMG} ميجابايت`); continue; }
      if (!f.size) { skipped.push(`«${f.name}» فارغة`); continue; }
      if (state.items.length >= MAX) { skipped.push(`الحد الأقصى ${MAX} صورة؛ لم تُضف البقية`); break; }
      state.items.push({id: ++state.seq, file: f, url: URL.createObjectURL(f), rot: 0});
    }
    if (skipped.length) showError(skipped.join('، ') + '.', state.items.length ? 'ip-make-error' : 'ip-error');
    if (!state.items.length) return;
    if (!$('ip-title').value.trim() && state.items[0]) $('ip-title').placeholder = state.items[0].file.name.replace(EXT, '').slice(0, 80) || 'صور';
    changed();
    renderGrid();
    $('ip-upload').classList.add('hidden');
    $('ip-work').classList.remove('hidden');
  }

  function renderGrid() {
    const n = state.items.length;
    $('ip-count').textContent = `${imagesWord(n)} — كل صورة في صفحة`;
    $('ip-grid').innerHTML = state.items.map((it, i) => `<li class="ip-item" draggable="true" data-id="${it.id}">
      <span class="ps-tick ip-n">${i + 1}</span>
      <span class="ip-thumb"><img src="${it.url}" alt="" style="transform:rotate(${it.rot * 90}deg)"></span>
      <span class="ip-name" title="${esc(it.file.name)}"><bdi>${esc(it.file.name)}</bdi></span>
      <span class="ip-btns">
        <button type="button" class="btn secondary sm" data-act="prev" aria-label="تقديم الصورة ${i + 1}" ${i ? '' : 'disabled'}>→</button>
        <button type="button" class="btn secondary sm" data-act="rot" aria-label="تدوير الصورة ${i + 1}">⟳</button>
        <button type="button" class="btn secondary sm" data-act="next" aria-label="تأخير الصورة ${i + 1}" ${i < n - 1 ? '' : 'disabled'}>←</button>
        <button type="button" class="btn secondary sm" data-act="del" aria-label="حذف الصورة ${i + 1}">✕</button>
      </span></li>`).join('');
  }
  const indexOf = id => state.items.findIndex(it => it.id === id);
  function move(from, to) {
    if (to < 0 || to >= state.items.length || from === to) return;
    const [it] = state.items.splice(from, 1);
    state.items.splice(to, 0, it);
    changed(); renderGrid();
  }
  $('ip-grid').addEventListener('click', e => {
    const b = e.target.closest('[data-act]');
    if (!b) return;
    const li = b.closest('.ip-item'), i = indexOf(+li.dataset.id);
    const act = b.dataset.act;
    if (act === 'prev') move(i, i - 1);
    else if (act === 'next') move(i, i + 1);
    else if (act === 'rot') { state.items[i].rot = (state.items[i].rot + 1) % 4; changed(); renderGrid(); }
    else if (act === 'del') {
      URL.revokeObjectURL(state.items[i].url);
      state.items.splice(i, 1);
      changed();
      if (!state.items.length) return reset();
      renderGrid();
    }
    const again = $('ip-grid').querySelector(`[data-id="${li.dataset.id}"] [data-act="${act}"]`);
    if (again && !again.disabled) again.focus();
  });
  $('ip-grid').addEventListener('dragstart', e => { const li = e.target.closest('.ip-item'); if (li) { state.drag = +li.dataset.id; li.classList.add('dragging'); } });
  $('ip-grid').addEventListener('dragend', e => { e.target.closest('.ip-item')?.classList.remove('dragging'); state.drag = null; });
  $('ip-grid').addEventListener('dragover', e => { if (state.drag !== null) e.preventDefault(); });
  $('ip-grid').addEventListener('drop', e => {
    e.preventDefault();
    const li = e.target.closest('.ip-item');
    if (state.drag === null || !li) return;
    move(indexOf(state.drag), indexOf(+li.dataset.id));
  });

  // ---------- options ----------
  document.querySelectorAll('[data-ip]').forEach(btn => btn.addEventListener('click', () => {
    const key = btn.dataset.ip;
    state.opts[key] = btn.dataset.v;
    document.querySelectorAll(`[data-ip="${key}"]`).forEach(b => {
      const on = b === btn;
      b.classList.toggle('active', on);
      b.setAttribute('aria-checked', String(on));
    });
    $('ip-orient-box').classList.toggle('hidden', state.opts.size === 'fit');
    changed();
  }));
  $('ip-title').addEventListener('input', changed);

  // ---------- make, preview, download ----------
  $('ip-make').onclick = async () => {
    showError('', 'ip-make-error');
    if (!state.items.length) return;
    const fd = new FormData();
    state.items.forEach(it => fd.append('files', it.file, it.file.name));
    Object.entries(state.opts).forEach(([k, v]) => fd.append(k, v));
    fd.append('rot', state.items.map(it => it.rot).join(''));
    fd.append('title', $('ip-title').value.trim() || $('ip-title').placeholder);
    busy($('ip-make'), true, 'جارٍ الإنشاء…');
    try {
      const body = await (await post(`/tools/${TOOL}/process`, fd, 'إنشاء الملف')).json();
      state.token = body.token;
      state.dirty = false;
      $('ip-summary').innerHTML = `<bdi>${esc(body.name)}</bdi> — ${imagesWord(body.pages)} في ${body.pages} صفحة — الحجم ${sizeText(body.size)}`;
      const res = await post(`/tools/${TOOL}/preview`, {token: state.token}, 'عرض المعاينة');
      if (state.blobUrl) URL.revokeObjectURL(state.blobUrl);
      state.blobUrl = URL.createObjectURL(await res.blob());
      $('ip-frame').src = state.blobUrl;
      $('ip-result').classList.remove('hidden');
      $('ip-result').scrollIntoView({behavior: 'smooth', block: 'start'});
    } catch (err) { showError(err.message, 'ip-make-error'); }
    finally { busy($('ip-make'), false); }
  };
  function fileName(res, fallback) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
    if (star) { try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ } }
    return cd.match(/filename="([^"]+)"/)?.[1] || fallback;
  }
  $('ip-download').onclick = async () => {
    if (state.dirty || !state.token) return showError('تغيّرت الصور أو الإعدادات بعد آخر معاينة؛ اضغط «إنشاء PDF» أولًا.', 'ip-make-error');
    const btn = $('ip-download');
    busy(btn, true, 'جارٍ التنزيل…');
    try {
      const res = await post(`/tools/${TOOL}/export/pdf`, {token: state.token}, 'تنزيل الملف');
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: fileName(res, 'images.pdf')});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { showError(err.message, 'ip-make-error'); }
    finally { busy(btn, false); }
  };
  function reset() {
    state.items.forEach(it => URL.revokeObjectURL(it.url));
    Object.assign(state, {items: [], token: null, dirty: true});
    $('ip-frame').removeAttribute('src');
    $('ip-result').classList.add('hidden');
    $('ip-work').classList.add('hidden');
    $('ip-upload').classList.remove('hidden');
    $('ip-title').value = '';
  }
  $('ip-clear').onclick = reset;
})();
