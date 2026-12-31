(() => {
  const TOOL = 'data_cleaner';
  const DC_MAX_MB = Number(document.getElementById('dc-drop')?.dataset.maxMb) || MAX_MB;
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const num = n => Number(n || 0).toLocaleString('en-US');
  const KIND = {phone: 'جوال', date: 'تاريخ', number: 'أرقام', text: 'نص', empty: 'فارغ'};
  const state = {token: null, sheet: 0, name: '', columns: [], cols: [], pick: {phone_cols: new Set(), date_cols: new Set()}, logo: null};
  let seq = 0, timer = null;

  // ----- upload -----
  const drop = $('dc-drop'), input = $('dc-file');
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(ev => drop.addEventListener(ev, e => { e.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', e => { const f = e.dataTransfer.files[0]; if (f) upload(f); });
  input.addEventListener('change', () => { if (input.files[0]) upload(input.files[0]); input.value = ''; });
  $('dc-replace').onclick = () => input.click();

  function showError(msg) { $('dc-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }

  async function upload(file) {
    showError('');
    if (!/\.(xlsx|xls|csv)$/i.test(file.name)) return showError('صيغة الملف غير مدعومة؛ ارفع ملف Excel (xlsx أو xls) أو CSV.');
    if (file.size > DC_MAX_MB * 1048576) return showError(`حجم الملف يتجاوز ${DC_MAX_MB} ميجابايت.`);
    const fd = new FormData();
    fd.append('files', file);
    drop.classList.add('loading');
    drop.querySelector('b').textContent = 'جارٍ قراءة الملف...';
    try {
      const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذر قراءة الملف');
      state.token = body.token;
      state.sheet = body.sheet || 0;
      state.name = body.name;
      state.cols = [];
      state.pick.phone_cols.clear();
      state.pick.date_cols.clear();
      $('dc-header-row').value = '0';
      if (!$('dc-title').value.trim() || $('dc-title').dataset.auto) {
        $('dc-title').value = body.name.replace(/\.(xlsx|xls|csv)$/i, '');
        $('dc-title').dataset.auto = '1';
      }
      render(body);
      if (pendingSettings) { const p = pendingSettings; pendingSettings = null; applyOptions(p.options); }
      $('dc-work').classList.remove('hidden');
      drop.classList.add('hidden');
      $('dc-source').classList.remove('hidden');
    } catch (err) { showError(err.message); }
    finally { drop.classList.remove('loading'); drop.querySelector('b').textContent = 'اسحب ملف Excel أو CSV هنا'; }
  }
  $('dc-title').addEventListener('input', () => { delete $('dc-title').dataset.auto; });

  // ----- options -----
  function options() {
    const o = {header_row: +$('dc-header-row').value || 0};
    document.querySelectorAll('#dc-options [data-dc]').forEach(el => {
      if (el.type === 'checkbox') o[el.dataset.dc] = el.checked;
      else if (el.type === 'radio') { if (el.checked) o[el.dataset.dc] = el.value; }
      else o[el.dataset.dc] = el.value;
    });
    o.phone_cols = [...state.pick.phone_cols];
    o.date_cols = [...state.pick.date_cols];
    o.columns = state.cols.map(c => ({name: c.name, keep: c.keep, rename: c.rename}));
    return o;
  }
  function syncDedupe() {
    const mode = document.querySelector('[name=dc-dedupe]:checked').value;
    $('dc-dedupe-col-row').classList.toggle('hidden', mode !== 'column');
  }
  document.querySelector('#dc-options').addEventListener('change', e => {
    if (e.target.closest('[data-dc]')) { syncDedupe(); schedule(); }
  });
  function forgetColumns() {  // options that name a column belong to the previous sheet / header row
    state.cols = [];
    state.pick.phone_cols.clear();
    state.pick.date_cols.clear();
    $('dc-dedupe-col').value = '';
    $('dc-sort-col').value = '';
  }
  $('dc-header-row').addEventListener('change', () => { forgetColumns(); schedule(0); });
  $('dc-sheet').addEventListener('change', () => {
    state.sheet = +$('dc-sheet').value;
    forgetColumns();
    $('dc-header-row').value = '0';
    schedule(0);
  });
  $('dc-quick').onclick = () => {
    ['drop_empty_rows', 'drop_empty_cols', 'trim', 'collapse'].forEach(k => { document.querySelector(`[data-dc=${k}]`).checked = true; });
    document.querySelector('[name=dc-dedupe][value=row]').checked = true;
    syncDedupe();
    schedule(0);
  };
  $('dc-reset').onclick = () => {
    document.querySelectorAll('#dc-options input[type=checkbox][data-dc]').forEach(el => { el.checked = false; });
    document.querySelector('[name=dc-dedupe][value=none]').checked = true;
    document.querySelectorAll('#dc-options select[data-dc]').forEach(el => { el.selectedIndex = 0; });
    state.pick.phone_cols.clear();
    state.pick.date_cols.clear();
    state.cols.forEach(c => { c.keep = true; c.rename = ''; });
    state.cols.sort((a, b) => state.columns.findIndex(x => x.name === a.name) - state.columns.findIndex(x => x.name === b.name));
    syncDedupe();
    renderColumns();
    schedule(0);
  };

  function schedule(delay = 300) {
    if (!state.token) return;
    clearTimeout(timer);
    timer = setTimeout(refresh, delay);
  }
  async function refresh() {
    const my = ++seq;
    $('dc-busy').classList.remove('hidden');
    try {
      const res = await fetch(`/tools/${TOOL}/action/preview`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({token: state.token, sheet: state.sheet, options: options()})});
      const body = await res.json().catch(() => ({}));
      if (my !== seq) return;
      if (!res.ok) throw new Error(body.detail || 'تعذر تطبيق الخيارات');
      showError('');
      render(body);
    } catch (err) {
      if (my !== seq) return;
      showError(err.message);
      if (/انتهت صلاحية/.test(err.message)) resetUpload();
    } finally { if (my === seq) $('dc-busy').classList.add('hidden'); }
  }
  function resetUpload() {
    state.token = null;
    $('dc-work').classList.add('hidden');
    $('dc-source').classList.add('hidden');
    drop.classList.remove('hidden');
  }

  // ----- rendering -----
  function render(v) {
    $('dc-name').textContent = v.name;
    const kind = v.kind === 'csv' ? 'CSV' : 'Excel';
    $('dc-meta').textContent = [kind, v.encoding && `الترميز: ${v.encoding}`, v.delimiter && `الفاصل: ${v.delimiter}`,
      v.sheets.length > 1 ? `${v.sheets.length} أوراق عمل` : ''].filter(Boolean).join(' · ');
    $('dc-sheet-field').classList.toggle('hidden', v.sheets.length < 2);
    $('dc-sheet').innerHTML = v.sheets.map((s, i) => `<option value="${i}" ${i === v.sheet ? 'selected' : ''}>${esc(s)}</option>`).join('');
    const hr = $('dc-header-row'), chosen = hr.value || '0';
    hr.innerHTML = `<option value="0">تلقائي (الصف ${v.header_row})</option>` +
      Array.from({length: 15}, (_, i) => `<option value="${i + 1}">الصف ${i + 1}</option>`).join('');
    hr.value = chosen;

    const names = v.columns.map(c => c.name);
    const changed = names.join('\u0001') !== state.columns.map(c => c.name).join('\u0001');
    state.columns = v.columns;
    if (changed || !state.cols.length) {
      const old = new Map(state.cols.map(c => [c.name, c]));
      const ordered = state.cols.filter(c => names.includes(c.name)).map(c => c.name);
      names.forEach(n => { if (!ordered.includes(n)) ordered.push(n); });
      state.cols = ordered.map(n => old.get(n) || {name: n, keep: true, rename: ''});
      ['phone_cols', 'date_cols'].forEach(k => state.pick[k].forEach(n => { if (!names.includes(n)) state.pick[k].delete(n); }));
      fillSelect($('dc-dedupe-col'), names, 'اختر العمود');
      fillSelect($('dc-sort-col'), names, 'بدون فرز');
      renderPickers();
      renderColumns();
    } else {
      renderColumns(true);
    }

    const s = v.stats;
    $('dc-s-rows').textContent = num(s.rows);
    $('dc-s-cols').textContent = num(s.cols);
    $('dc-s-dups').textContent = num(s.duplicates);
    $('dc-s-empty').textContent = num(s.empty_rows);
    $('dc-s-ecols').textContent = num(s.empty_cols);
    $('dc-s-after').textContent = num(v.after_stats.rows);
    $('dc-s-after-cols').textContent = `${num(v.after_stats.cols)} عمود${v.after_stats.cols < s.cols ? ` · انحذف ${num(s.cols - v.after_stats.cols)}` : ''}`;
    document.querySelectorAll('.dc-stat.warn').forEach(el => el.classList.toggle('zero', el.querySelector('.v').textContent === '0'));
    $('dc-before-dim').textContent = `${num(s.rows)} صف × ${num(s.cols)} عمود`;
    $('dc-after-dim').textContent = `${num(v.after_stats.rows)} صف × ${num(v.after_stats.cols)} عمود`;
    $('dc-before').innerHTML = tableHtml(v.before);
    $('dc-after').innerHTML = tableHtml(v.after);
    renderReport(v.report || {});
  }
  function fillSelect(sel, names, empty) {
    const cur = sel.value;
    sel.innerHTML = `<option value="">${empty}</option>` + names.map(n => `<option value="${esc(n)}">${esc(n)}</option>`).join('');
    sel.value = names.includes(cur) ? cur : '';
  }
  function renderPickers() {
    [['dc-phone-cols', 'phone_cols', 'phone'], ['dc-date-cols', 'date_cols', 'date']].forEach(([id, key, kind]) => {
      const box = $(id);
      const cols = state.columns.filter(c => c.kind !== 'empty');
      box.innerHTML = cols.length ? cols.map(c => `<button type="button" class="pick ${c.kind === kind ? 'suggested' : ''}" aria-pressed="${state.pick[key].has(c.name)}"
        data-name="${esc(c.name)}" title="${c.kind === kind ? 'مقترح: يبدو أن هذا العمود ' + KIND[kind] : ''}">${esc(c.name)}</button>`).join('')
        : '<span class="muted">لا توجد أعمدة</span>';
      box.onclick = e => {
        const b = e.target.closest('.pick');
        if (!b) return;
        const on = b.getAttribute('aria-pressed') !== 'true';
        b.setAttribute('aria-pressed', on);
        state.pick[key][on ? 'add' : 'delete'](b.dataset.name);
        schedule();
      };
    });
  }
  function renderColumns(onlyNote) {
    const kept = state.cols.filter(c => c.keep).length;
    $('dc-cols-note').textContent = `— ${kept} من ${state.cols.length} عمودًا في الملف الناتج`;
    if (onlyNote) return;
    const info = new Map(state.columns.map(c => [c.name, c]));
    $('dc-cols').innerHTML = state.cols.map((c, i) => {
      const meta = info.get(c.name) || {};
      return `<tr class="${c.keep ? '' : 'off'}" data-i="${i}">
        <td><input type="checkbox" data-col="keep" ${c.keep ? 'checked' : ''} aria-label="إبقاء العمود ${esc(c.name)}"></td>
        <td><strong>${esc(c.name)}</strong> <span class="kind kind-${meta.kind}">${KIND[meta.kind] || ''}</span></td>
        <td><input type="text" data-col="rename" maxlength="80" value="${esc(c.rename)}" placeholder="${esc(c.name)}" aria-label="اسم جديد للعمود ${esc(c.name)}"></td>
        <td class="sample"><bdi>${esc(meta.sample || '—')}</bdi></td>
        <td class="move"><button type="button" class="btn secondary sm" data-col="up" ${i ? '' : 'disabled'} aria-label="تقديم العمود">↑</button><button type="button" class="btn secondary sm" data-col="down" ${i < state.cols.length - 1 ? '' : 'disabled'} aria-label="تأخير العمود">↓</button></td>
      </tr>`;
    }).join('');
  }
  $('dc-cols').addEventListener('click', e => {
    const b = e.target.closest('button[data-col]');
    if (!b) return;
    const i = +b.closest('tr').dataset.i, j = b.dataset.col === 'up' ? i - 1 : i + 1;
    [state.cols[i], state.cols[j]] = [state.cols[j], state.cols[i]];
    renderColumns();
    $('dc-cols').querySelector(`tr[data-i="${j}"] [data-col="${b.dataset.col}"]`)?.focus();
    schedule();
  });
  $('dc-cols').addEventListener('change', e => {
    const el = e.target.closest('[data-col]');
    if (!el) return;
    const c = state.cols[+el.closest('tr').dataset.i];
    if (el.dataset.col === 'keep') {
      if (!el.checked && state.cols.filter(x => x.keep).length === 1) { el.checked = true; return showError('يجب إبقاء عمود واحد على الأقل.'); }
      c.keep = el.checked;
      el.closest('tr').classList.toggle('off', !c.keep);
      renderColumns(true);
    } else c.rename = el.value.trim();
    schedule();
  });
  $('dc-cols').addEventListener('input', e => { if (e.target.dataset.col === 'rename') { state.cols[+e.target.closest('tr').dataset.i].rename = e.target.value.trim(); schedule(500); } });

  function tableHtml(t) {
    if (!t || !t.columns.length) return '<p class="muted dc-empty">لا توجد بيانات.</p>';
    const head = t.columns.map(c => `<th scope="col">${esc(c)}</th>`).join('');
    const body = t.rows.map((r, i) => `<tr><th scope="row" class="rn">${i + 1}</th>${r.map(v => v.trim() ? `<td dir="auto">${esc(v)}</td>` : '<td class="nil">—</td>').join('')}</tr>`).join('');
    return `<table class="dc-table"><thead><tr><th class="rn">#</th>${head}</tr></thead><tbody>${body || `<tr><td colspan="${t.columns.length + 1}" class="nil">لا توجد صفوف</td></tr>`}</tbody></table>`;
  }
  function renderReport(r) {
    const items = [
      [r.empty_rows, n => `حُذف ${num(n)} صف فارغ`], [r.empty_cols, n => `حُذف ${num(n)} عمود فارغ`],
      [r.duplicates, n => `حُذف ${num(n)} صف مكرر`], [r.trimmed, n => `رُتّبت المسافات في ${num(n)} خلية`],
      [r.digits, n => `وُحّدت الأرقام في ${num(n)} خلية`], [r.phones, n => `وُحّد ${num(n)} رقم جوال`],
      [r.dates, n => `وُحّد ${num(n)} تاريخ`], [r.excluded, n => `استُبعد ${num(n)} عمود`], [r.renamed, n => `أُعيدت تسمية ${num(n)} عمود`],
    ].filter(([n]) => n > 0).map(([n, f]) => `<span class="chip">${f(n)}</span>`);
    if (r.sorted) items.push('<span class="chip">رُتّبت الصفوف</span>');
    if (r.dedupe_missing) items.push('<span class="chip warn">اختر «العمود المرجعي» لحذف التكرارات حسب عمود</span>');
    if (r.phones_bad) items.push(`<span class="chip warn">${num(r.phones_bad)} رقم جوال لم يُتعرّف عليه فبقي كما هو</span>`);
    if (r.dates_bad) items.push(`<span class="chip warn">${num(r.dates_bad)} تاريخ لم يُتعرّف عليه فبقي كما هو</span>`);
    $('dc-report').innerHTML = items.length ? items.join('') : '<span class="muted">لم تُطبّق أي تغييرات بعد — اختر خيارًا أو اضغط «تنظيف سريع».</span>';
    // the same changes, short, on the arrow between the two files
    $('dc-flow-chips').innerHTML = items.length ? items.slice(0, 4).map(x => /حُذف|استُبعد|class="chip warn/.test(x) ? x : x.replace('class="chip"', 'class="chip ok"')).join('') + (items.length > 4 ? `<span class="chip">و${num(items.length - 4)} غيرها</span>` : '') : '<span class="chip">ما تغيّر شي بعد</span>';
  }
  document.querySelectorAll('[data-dc-view]').forEach(b => b.onclick = () => {
    document.querySelectorAll('[data-dc-view]').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-pressed', String(x === b)); });
    $('dc-previews').dataset.view = b.dataset.dcView;
  });
  // phones: one table at a time (the cleaned one first), switched with the buttons above
  const narrow = window.matchMedia('(max-width: 760px)');
  const fitView = () => { if (narrow.matches && $('dc-previews').dataset.view !== 'before') document.querySelector('[data-dc-view=after]').click(); };
  fitView();
  narrow.addEventListener?.('change', fitView);
  // before and after scroll together (rows down, columns across) while both are shown
  let leading = null;
  ['dc-before', 'dc-after'].forEach((id, k, ids) => $(id).addEventListener('scroll', () => {
    const view = $('dc-previews').dataset.view || 'both';
    if (view !== 'both' || leading === id) return;
    const from = $(id), to = $(ids[1 - k]);
    leading = ids[1 - k];
    to.scrollTop = from.scrollTop / Math.max(1, from.scrollHeight - from.clientHeight) * Math.max(0, to.scrollHeight - to.clientHeight);
    to.scrollLeft = from.scrollLeft;
    requestAnimationFrame(() => { leading = null; });
  }));

  // ----- header, logo and export -----
  $('dc-show-header').onchange = () => $('dc-header-fields').classList.toggle('dim', !$('dc-show-header').checked);
  $('dc-logo-btn').onclick = () => $('dc-logo').click();
  $('dc-logo').onchange = () => {
    const f = $('dc-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => setLogo(r.result);
    r.readAsDataURL(f);
  };
  $('dc-logo-clear').onclick = () => { $('dc-logo').value = ''; setLogo(null); };
  function setLogo(v) {
    state.logo = v;
    if (v) $('dc-logo-preview').src = v;
    $('dc-logo-preview').classList.toggle('hidden', !v);
    $('dc-logo-clear').classList.toggle('hidden', !v);
  }
  document.addEventListener('profile:logo', e => { if (!state.logo) setLogo(e.detail); });

  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  function exportPayload(fmt) {
    const title = $('dc-title').value.trim();
    return {token: state.token, sheet: state.sheet, options: options(),
      title: title || state.name.replace(/\.(xlsx|xls|csv)$/i, ''),
      header: {show: $('dc-show-header').checked, title, organization: $('dc-organization').value, author: $('dc-author').value},
      logo: fmt === 'xlsx' && $('dc-show-header').checked ? state.logo : null};
  }
  document.querySelectorAll('[data-dc-export]').forEach(btn => btn.onclick = async () => {
    if (!state.token) return;
    const fmt = btn.dataset.dcExport;
    const payload = exportPayload(fmt);
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `cleaned-data.${fmt}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) {
      showError(err.message);
      if (/انتهت صلاحية/.test(err.message)) resetUpload();
    } finally { busy(btn, false); }
  });

  // ----- reuse: the same cleaning options again (last settings, a file reopened from "ملفاتي", or a batch) -----
  let pendingSettings = null;
  function applyOptions(o) {
    if (!o || typeof o !== 'object') return;
    document.querySelectorAll('#dc-options [data-dc]').forEach(el => {
      const k = el.dataset.dc;
      if (!(k in o)) return;
      if (el.type === 'checkbox') el.checked = !!o[k];
      else if (el.type === 'radio') el.checked = el.value === o[k];
      else if (el.tagName !== 'SELECT' || [...el.options].some(x => x.value === String(o[k]))) el.value = o[k];
    });
    if (o.header_row != null && [...$('dc-header-row').options].some(x => x.value === String(o.header_row))) $('dc-header-row').value = String(o.header_row);
    const names = state.columns.map(c => c.name);
    ['phone_cols', 'date_cols'].forEach(k => {
      state.pick[k].clear();
      (o[k] || []).forEach(n => { if (names.includes(n)) state.pick[k].add(n); });
    });
    if (Array.isArray(o.columns) && o.columns.length) {
      const saved = o.columns.filter(c => names.includes(c.name));
      const rest = names.filter(n => !saved.some(c => c.name === n)).map(n => ({name: n, keep: true, rename: ''}));
      state.cols = [...saved.map(c => ({name: c.name, keep: c.keep !== false, rename: c.rename || ''})), ...rest];
    }
    syncDedupe();
    if (state.token) { renderPickers(); renderColumns(); schedule(0); }
  }
  function settings() {
    const o = options();
    return {options: o, header: {show: $('dc-show-header').checked, organization: $('dc-organization').value, author: $('dc-author').value}};
  }
  function useSettings(st) {
    if (!st || typeof st !== 'object') return {applied: 0};
    if (st.header) {
      $('dc-show-header').checked = st.header.show !== false;
      if (st.header.organization) $('dc-organization').value = st.header.organization;
      if (st.header.author) $('dc-author').value = st.header.author;
    }
    applyOptions(st.options);
    if (!state.token) pendingSettings = st;  // column choices wait for the file
    return {applied: 1, waiting: state.token ? 0 : 1};
  }
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({id: TOOL, draft: false, settings, useSettings, formats: ['xlsx', 'csv'],
    collect: () => (state.token ? exportPayload('xlsx') : null), title: () => $('dc-title').value.trim() || state.name});

  // ----- several files with the same options -----
  $('dc-batch-btn').onclick = () => $('dc-batch-files').click();
  $('dc-batch-files').addEventListener('change', async () => {
    const files = [...$('dc-batch-files').files].filter(f => /\.(xlsx|xls|csv)$/i.test(f.name) && f.size <= DC_MAX_MB * 1048576).slice(0, 30);
    $('dc-batch-files').value = '';
    if (!files.length) return showError('اختر ملفات Excel أو CSV (حتى 30 ملفًا، كل ملف بحد أقصى ' + MAX_MB + ' ميجابايت).');
    if (!window.PlatformWork?.runBatch) return;
    const fmt = $('dc-batch-fmt').value, o = options();
    await window.PlatformWork.runBatch({
      tool: TOOL, title: 'جداول منظّفة', files, suffix: ' - منظّف',
      each: async (file, ctx) => {
        ctx.status('جارٍ قراءة الملف…');
        const fd = new FormData();
        fd.append('files', file);
        const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(body.detail || 'تعذر قراءة الملف');
        ctx.progress(0.5);
        ctx.status(`${num(body.stats?.rows)} صف · جارٍ التنظيف…`);
        const stem = file.name.replace(/\.(xlsx|xls|csv)$/i, '');
        const payload = exportPayload(fmt);
        Object.assign(payload, {token: body.token, sheet: body.sheet || 0, options: o, title: stem});
        payload.header = {...payload.header, title: stem};
        return ctx.exportFile(fmt, payload);
      },
    });
  });

  syncDedupe();
})();
