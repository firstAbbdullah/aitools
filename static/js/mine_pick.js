// «من ملفاتي»: pick a file already saved in the account from inside a tool, instead of downloading it and uploading it again.
// One button under every tool's upload tray whose input takes a format «ملفاتي» keeps (PDF, Excel, PowerPoint, CSV).
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  let NAV = {signed_in: false};
  try { NAV = Object.assign(NAV, JSON.parse($('nav-data').textContent)); } catch (_) { /* defaults */ }
  if (!NAV.signed_in || !$('workspace')) return;
  const toast = (html, kind) => window.platformToast?.(html, kind);
  const KEPT = ['pdf', 'xlsx', 'pptx', 'csv'];
  const LABEL = {pdf: 'PDF', xlsx: 'Excel', pptx: 'PowerPoint', csv: 'CSV'};
  const MIME = {pdf: 'application/pdf', xlsx: 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet',
    pptx: 'application/vnd.openxmlformats-officedocument.presentationml.presentation', csv: 'text/csv'};
  const size = n => n >= 1048576 ? `${(n / 1048576).toFixed(1)} م.ب` : `${Math.max(1, Math.round(n / 1024))} ك.ب`;
  const day = iso => { try { return new Date(iso).toLocaleDateString('ar', {day: 'numeric', month: 'long'}); } catch (_) { return ''; } };
  // the formats an input takes, among the ones «ملفاتي» keeps
  function formatsOf(input) {
    const acc = (input.accept || '').toLowerCase();
    return KEPT.filter(f => acc.includes('.' + f) || acc.includes(MIME[f]));
  }

  let dlg = null, target = null, files = null;
  function build() {
    dlg = document.createElement('dialog');
    dlg.id = 'mine-dlg';
    dlg.className = 'mine-dlg';
    dlg.setAttribute('aria-labelledby', 'mine-title');
    dlg.innerHTML = `<form method="dialog" class="mine-form">
      <header class="mine-head"><h2 id="mine-title">اختر من «ملفاتي»</h2><p class="muted" id="mine-sub"></p></header>
      <label class="mine-search"><span class="sr-only">ابحث في ملفاتك</span><input type="search" id="mine-q" placeholder="ابحث باسم الملف أو الأداة" autocomplete="off"></label>
      <div class="mine-list" id="mine-list" role="list"></div>
      <footer class="mine-foot"><button type="button" class="btn" id="mine-ok" disabled>أضف إلى الأداة</button>
        <button type="submit" class="btn secondary" value="cancel">إلغاء</button><span class="muted" id="mine-n"></span></footer></form>`;
    document.body.appendChild(dlg);
    $('mine-q').addEventListener('input', draw);
    $('mine-list').addEventListener('change', count);
    $('mine-ok').addEventListener('click', add);
  }
  const picked = () => [...dlg.querySelectorAll('#mine-list input:checked')].map(i => files.find(f => f.id === +i.value)).filter(Boolean);
  function count() {
    const n = picked().length;
    $('mine-ok').disabled = !n;
    $('mine-n').textContent = n > 1 ? `اخترت ${n} ملفات` : '';
  }
  function draw() {
    const {fmts, many} = target;
    const q = $('mine-q').value.trim();
    const mine = files.filter(f => fmts.includes(f.fmt));
    const shown = mine.filter(f => !q || `${f.name} ${f.tool_name}`.includes(q));
    const list = $('mine-list');
    if (!mine.length) {
      list.innerHTML = `<p class="mine-empty">ما عندك ملفات ${fmts.map(f => LABEL[f]).join(' أو ')} في «ملفاتي» بعد. الملفات اللي تنزّلها من الأدوات تنحفظ هناك تلقائيًا.</p>`;
    } else if (!shown.length) {
      list.innerHTML = '<p class="mine-empty">ما فيه ملف يطابق بحثك.</p>';
    } else {
      list.innerHTML = shown.map(f => `<label class="mine-row" role="listitem">
        <input type="${many ? 'checkbox' : 'radio'}" name="mine-f" value="${f.id}">
        <span class="mine-ico" data-fmt="${f.fmt}">${LABEL[f.fmt]}</span>
        <span class="mine-txt"><b><bdi>${esc(f.name)}</bdi></b><small>${esc(f.tool_name || '')}${f.tool_name ? ' · ' : ''}${day(f.created_at)}</small></span>
        <span class="mine-size">${size(f.size)}</span></label>`).join('');
    }
    count();
  }
  async function open(input) {
    if (!dlg) build();
    target = {input, fmts: formatsOf(input), many: input.multiple};
    $('mine-sub').textContent = `الصيغ اللي تقبلها هذه الأداة: ${target.fmts.map(f => LABEL[f]).join('، ')}${target.many ? '. تقدر تختار أكثر من ملف.' : ''}`;
    $('mine-q').value = '';
    $('mine-list').innerHTML = '<p class="mine-empty">جارٍ تحميل ملفاتك…</p>';
    $('mine-ok').disabled = true;
    $('mine-n').textContent = '';
    dlg.showModal();
    try {
      const res = await fetch('/profile/files');
      const data = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(data.detail || 'تعذّر تحميل ملفاتك.');
      files = data.files || [];
      draw();
      $('mine-q').focus();
    } catch (err) {
      $('mine-list').innerHTML = `<p class="mine-empty">${esc(err.message)}</p>`;
    }
  }
  async function add() {
    const list = picked();
    if (!list.length) return;
    const ok = $('mine-ok');
    ok.disabled = true;
    ok.textContent = 'جارٍ الإضافة…';
    try {
      const got = await Promise.all(list.map(async f => {
        const res = await fetch(`/profile/files/${f.id}`);
        if (!res.ok) throw new Error(`تعذّر فتح «${f.name}».`);
        const blob = await res.blob();
        return new File([blob], `${f.name}.${f.fmt}`, {type: MIME[f.fmt] || blob.type});
      }));
      const dt = new DataTransfer();
      got.forEach(f => dt.items.add(f));
      target.input.files = dt.files;
      target.input.dispatchEvent(new Event('change', {bubbles: true}));
      dlg.close();
    } catch (err) {
      toast(esc(err.message || 'تعذّر إضافة الملف؛ نزّله ثم ارفعه في الأداة.'), 'warn');
    } finally {
      ok.textContent = 'أضف إلى الأداة';
      count();
    }
  }

  document.querySelectorAll('.tool-panel .dropzone').forEach(dz => {
    const input = dz.querySelector('input[type=file]');
    if (!input || !formatsOf(input).length || dz.querySelector('.dz-acts')) return;
    const acts = document.createElement('div');
    acts.className = 'dz-acts';
    acts.innerHTML = '<span class="dz-dev" aria-hidden="true">اختر من جهازك</span><button type="button" class="dz-mine">من «ملفاتي»</button>';
    dz.appendChild(acts);
    dz.classList.add('has-acts');
    const btn = acts.querySelector('.dz-mine');
    // the tray opens the device picker on click and on Enter: this button must not
    ['click', 'keydown', 'keyup'].forEach(ev => btn.addEventListener(ev, e => e.stopPropagation()));
    btn.addEventListener('click', e => { e.preventDefault(); open(input); });
  });
})();
