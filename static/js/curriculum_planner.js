(() => {
  const TOOL = 'curriculum_planner';
  const KEY = 'cp-draft-v1';
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس'];
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const FIELDS = ['subject', 'stage', 'teacher', 'organization', 'term', 'title', 'start', 'weeks', 'calendar'];
  const maxWeeks = () => +$('cp-weeks').max || 30;
  const state = {file: null, logo: null, grid: [], cal: null, lessons: [], dragFrom: null};

  function nextSunday() {
    const d = new Date();
    d.setDate(d.getDate() + (7 - d.getDay()) % 7);
    return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  }
  function weekCount() { return Math.max(1, Math.min(maxWeeks(), parseInt($('cp-weeks').value, 10) || 10)); }

  function save() {
    try {
      const fields = Object.fromEntries(FIELDS.map(f => [f, $('cp-' + f).value]));
      localStorage.setItem(KEY, JSON.stringify({fields, grid: state.grid, lessons: state.lessons}));
    } catch (_) { /* storage unavailable */ }
  }
  function restore() {
    try {
      const d = JSON.parse(localStorage.getItem(KEY) || 'null');
      if (!d) return false;
      FIELDS.forEach(f => { if (d.fields?.[f] != null && d.fields[f] !== '') $('cp-' + f).value = d.fields[f]; });
      state.grid = Array.isArray(d.grid) ? d.grid.map(w => DAYS.map((_, i) => String(w?.[i] ?? ''))) : [];
      state.lessons = Array.isArray(d.lessons) ? d.lessons : [];
      return true;
    } catch (_) { return false; }
  }

  function resizeGrid() {
    const n = weekCount();
    while (state.grid.length < n) state.grid.push(['', '', '', '', '']);
    const dropped = state.grid.slice(n).some(w => w.some(Boolean));
    if (dropped && !confirm('تقليل عدد الأسابيع سيحذف الدروس المكتوبة في الأسابيع الأخيرة. هل تريد المتابعة؟')) {
      $('cp-weeks').value = state.grid.length;
      return false;
    }
    state.grid.length = n;
    return true;
  }

  let timer = null, seq = 0;
  function refreshDates() {
    clearTimeout(timer);
    timer = setTimeout(async () => {
      const my = ++seq;
      const body = {start_date: $('cp-start').value, weeks: weekCount(), calendar: $('cp-calendar').value};
      try {
        const res = await fetch(`/tools/${TOOL}/action/weeks`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
        const data = await res.json().catch(() => ({}));
        if (my !== seq) return;
        if (!res.ok) throw new Error(data.detail || 'تعذر حساب تواريخ الأسابيع');
        state.cal = data;
        $('cp-notes').innerHTML = (data.notes || []).map(n => `<div class="alert">${esc(n)}</div>`).join('');
      } catch (err) {
        if (my !== seq) return;
        state.cal = null;
        $('cp-notes').innerHTML = `<div class="alert error">${esc(err.message)}</div>`;
      }
      renderGrid();
    }, 250);
  }

  function renderGrid() {
    const weeks = state.cal?.weeks || [];
    $('cp-grid').innerHTML = state.grid.map((row, w) => {
      const wk = weeks[w];
      const dates = wk ? `<small>من الأحد ${esc(wk.start)} — إلى الخميس ${esc(wk.end)}</small>` : '';
      const days = row.map((txt, d) => `
        <div class="cp-day">
          <div class="cp-day-head">${DAYS[d]}${wk ? `<small>${esc(wk.days[d])}</small>` : ''}</div>
          <div class="cp-cell" data-i="${w * 5 + d}">
            <textarea rows="3" placeholder="—" aria-label="${esc(`${wk?.label || 'الأسبوع ' + (w + 1)} - ${DAYS[d]}`)}">${esc(txt)}</textarea>
            <button type="button" class="cp-handle" draggable="true" title="اسحب لتبديل الخانة">⠿</button>
            <button type="button" class="cp-insert" title="إدراج يوم فارغ هنا وإزاحة ما بعده">⤵</button>
          </div>
        </div>`).join('');
      return `<div class="cp-week"><div class="cp-week-head"><span>${esc(wk?.label || 'الأسبوع ' + (w + 1))}</span>${dates}</div>
        <div class="cp-days">${days}</div></div>`;
    }).join('');
  }

  const flat = () => state.grid.flat();
  function setFlat(cells) {
    state.grid = [];
    for (let i = 0; i < cells.length; i += 5) state.grid.push(cells.slice(i, i + 5));
  }

  const grid = $('cp-grid');
  grid.addEventListener('input', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || e.target.tagName !== 'TEXTAREA') return;
    const i = +cell.dataset.i;
    state.grid[Math.floor(i / 5)][i % 5] = e.target.value.slice(0, 300);
    save();
  });
  grid.addEventListener('click', e => {
    const btn = e.target.closest('.cp-insert');
    if (!btn) return;
    const i = +btn.closest('.cp-cell').dataset.i;
    const cells = flat();
    let j = cells.indexOf('', i);
    if (j === -1) {
      if (state.grid.length >= maxWeeks()) return alert('لا توجد خانة فارغة بعد هذا اليوم لإزاحة الدروس إليها.');
      cells.push('', '', '', '', '');
      j = cells.indexOf('', i);
      $('cp-weeks').value = cells.length / 5;
    }
    cells.splice(j, 1);
    cells.splice(i, 0, '');
    setFlat(cells);
    save();
    if (state.grid.length !== (state.cal?.weeks || []).length) refreshDates(); else renderGrid();
  });
  grid.addEventListener('dragstart', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell) return;
    state.dragFrom = +cell.dataset.i;
    cell.classList.add('dragging');
    e.dataTransfer.effectAllowed = 'move';
    e.dataTransfer.setData('text/plain', String(state.dragFrom));
  });
  grid.addEventListener('dragend', () => {
    state.dragFrom = null;
    grid.querySelectorAll('.dragging,.drag-over').forEach(el => el.classList.remove('dragging', 'drag-over'));
  });
  grid.addEventListener('dragover', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || state.dragFrom == null) return;
    e.preventDefault();
    grid.querySelectorAll('.drag-over').forEach(el => el !== cell && el.classList.remove('drag-over'));
    cell.classList.add('drag-over');
  });
  grid.addEventListener('drop', e => {
    const cell = e.target.closest('.cp-cell');
    if (!cell || state.dragFrom == null) return;
    e.preventDefault();
    const a = state.dragFrom, b = +cell.dataset.i;
    if (a !== b) {
      const cells = flat();
      [cells[a], cells[b]] = [cells[b], cells[a]];
      setFlat(cells);
      save();
      renderGrid();
    }
    state.dragFrom = null;
  });

  FIELDS.filter(f => !['start', 'weeks', 'calendar'].includes(f)).forEach(f => $('cp-' + f).addEventListener('input', save));
  $('cp-start').addEventListener('change', () => { save(); refreshDates(); });
  $('cp-calendar').addEventListener('change', () => { save(); refreshDates(); });
  $('cp-weeks').addEventListener('change', () => { if (resizeGrid()) { save(); } refreshDates(); });
  $('cp-clear').onclick = () => {
    if (!confirm('سيتم تفريغ جميع خانات الجدول. هل تريد المتابعة؟')) return;
    state.grid = state.grid.map(() => ['', '', '', '', '']);
    save();
    renderGrid();
  };

  // ----- PDF import -----
  const drop = $('cp-drop'), input = $('cp-file');
  drop.addEventListener('click', () => input.click());
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => setFile(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { setFile(input.files[0]); input.value = ''; });

  function setFile(f) {
    showError('');
    if (!f) return;
    if (!/\.pdf$/i.test(f.name)) return showError('يرجى اختيار ملف بصيغة PDF');
    if (f.size > MAX_MB * 1048576) return showError(`حجم الملف يتجاوز ${MAX_MB} ميجابايت`);
    state.file = f;
    $('cp-file-list').innerHTML = `<li>${esc(f.name)} <button title="إزالة">✕</button></li>`;
    $('cp-file-list').querySelector('button').onclick = () => { state.file = null; $('cp-file-list').innerHTML = ''; $('cp-run').disabled = true; };
    $('cp-run').disabled = false;
  }
  function showError(msg) { $('cp-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  const hasContent = () => state.grid.some(w => w.some(Boolean));

  $('cp-run').onclick = async () => {
    showError('');
    const s = +$('cp-from').value || 0, e = +$('cp-to').value || 0;
    if (s && e && e < s) return showError('صفحة النهاية يجب أن تكون بعد صفحة البداية');
    if (hasContent() && !confirm('سيتم استبدال محتوى الجدول الحالي بالدروس المستخرجة. هل تريد المتابعة؟')) return;
    const fd = new FormData();
    fd.append('files', state.file);
    fd.append('start_page', $('cp-from').value);
    fd.append('end_page', $('cp-to').value);
    fd.append('weeks', weekCount());
    fd.append('days_per_lesson', $('cp-dpl').value);
    busy($('cp-run'), true, 'جارٍ قراءة الملف...');
    $('cp-status').textContent = 'قد تستغرق القراءة دقيقة إذا كانت الصفحات مصوّرة.';
    try {
      const res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذر استخراج الدروس');
      state.lessons = body.lessons || [];
      state.grid = (body.grid || []).map(w => DAYS.map((_, i) => String(w?.[i] ?? '')));
      $('cp-weeks').value = state.grid.length || weekCount();
      $('cp-warnings').innerHTML = (body.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
      renderLessons();
      save();
      refreshDates();
      $('cp-plan').scrollIntoView({behavior: 'smooth'});
    } catch (err) { showError(err.message); }
    finally { busy($('cp-run'), false); $('cp-status').textContent = ''; }
  };

  function renderLessons() {
    $('cp-lessons').classList.toggle('hidden', !state.lessons.length);
    $('cp-count').textContent = state.lessons.length;
    let unit = null;
    $('cp-lesson-list').innerHTML = state.lessons.map(l => {
      const head = l.unit && l.unit !== unit ? `<small>${esc(l.unit)}: </small>` : '';
      unit = l.unit;
      return `<li>${head}${esc(l.title)}</li>`;
    }).join('');
  }

  $('cp-redistribute').onclick = () => {
    if (!state.lessons.length) return;
    if (hasContent() && !confirm('سيتم إعادة توزيع الدروس المستخرجة واستبدال تعديلاتك على الجدول. هل تريد المتابعة؟')) return;
    const slots = weekCount() * 5;
    const per = Math.max(1, Math.min(+$('cp-dpl').value || 1, Math.floor(slots / state.lessons.length)));
    const seqList = state.lessons.flatMap(l => Array(per).fill(l.title));
    $('cp-warnings').innerHTML = '';
    const cells = Array(slots).fill('');
    if (seqList.length <= slots) seqList.forEach((t, i) => { cells[i] = t; });
    else {
      const base = Math.floor(seqList.length / slots), extra = seqList.length % slots;
      let pos = 0;
      for (let i = 0; i < slots; i++) {
        const take = base + (i < extra ? 1 : 0);
        cells[i] = [...new Set(seqList.slice(pos, pos + take))].join('\n');
        pos += take;
      }
      $('cp-warnings').innerHTML = '<div class="alert">عدد الدروس أكبر من الأيام المتاحة، فتم وضع أكثر من درس في بعض الأيام.</div>';
    }
    setFlat(cells);
    save();
    renderGrid();
  };

  // ----- logo & export -----
  $('cp-logo-btn').onclick = () => $('cp-logo').click();
  $('cp-logo').onchange = () => {
    const f = $('cp-logo').files[0];
    if (!f) return;
    if (f.size > 2 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 2 ميجابايت');
    const r = new FileReader();
    r.onload = () => { state.logo = r.result; $('cp-logo-preview').src = r.result; toggleLogo(true); };
    r.readAsDataURL(f);
  };
  $('cp-logo-clear').onclick = () => { state.logo = null; $('cp-logo').value = ''; toggleLogo(false); };
  function toggleLogo(on) { $('cp-logo-preview').classList.toggle('hidden', !on); $('cp-logo-clear').classList.toggle('hidden', !on); }
  // signed-in users: start with the logo saved in their profile (still replaceable or removable here)
  document.addEventListener('profile:logo', e => { if (!state.logo) { state.logo = e.detail; $('cp-logo-preview').src = e.detail; toggleLogo(true); } });

  document.querySelectorAll('[data-cp-export]').forEach(btn => btn.onclick = async () => {
    const fmt = btn.dataset.cpExport;
    if (!$('cp-start').value) return alert('يرجى تحديد تاريخ بداية الأسبوع الأول');
    const header = {subject: $('cp-subject').value, stage: $('cp-stage').value, teacher: $('cp-teacher').value,
      organization: $('cp-organization').value,
      term: $('cp-term').value, title: $('cp-title').value, start_date: $('cp-start').value,
      weeks: weekCount(), calendar: $('cp-calendar').value};
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({header, grid: state.grid, logo: state.logo})});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `curriculum-plan.${fmt}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { alert(err.message); }
    finally { busy(btn, false); }
  });

  if (!restore()) $('cp-weeks').value = $('cp-weeks').value || 10;
  if (!$('cp-start').value) $('cp-start').value = nextSunday();
  state.grid.length = Math.min(state.grid.length, weekCount());
  resizeGrid();
  renderLessons();
  renderGrid();
  refreshDates();

  // drafts, reopening from "ملفاتي" and quick preview (workflow.js)
  const header = () => ({subject: $('cp-subject').value, stage: $('cp-stage').value, teacher: $('cp-teacher').value,
    organization: $('cp-organization').value, term: $('cp-term').value, title: $('cp-title').value,
    start_date: $('cp-start').value, weeks: weekCount(), calendar: $('cp-calendar').value});
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({
    id: TOOL, formats: ['pdf', 'xlsx'],
    title: () => $('cp-title').value.trim() || $('cp-subject').value.trim(),
    collect: () => (state.grid.some(w => w.some(Boolean)) || $('cp-subject').value.trim()
      ? {header: header(), grid: state.grid, lessons: state.lessons, logo: state.logo} : null),
    apply: d => {
      const h = d.header || {};
      const map = {subject: 'subject', stage: 'stage', teacher: 'teacher', organization: 'organization', term: 'term',
        title: 'title', start_date: 'start', calendar: 'calendar'};
      Object.entries(map).forEach(([k, id]) => { if (h[k] != null && h[k] !== '') $('cp-' + id).value = h[k]; });
      state.grid = (Array.isArray(d.grid) ? d.grid : []).map(w => DAYS.map((_, i) => String(w?.[i] ?? '')));
      state.lessons = Array.isArray(d.lessons) ? d.lessons : [];
      $('cp-weeks').value = Math.max(1, Math.min(maxWeeks(), state.grid.length || +h.weeks || 10));
      resizeGrid();
      save();
      renderLessons();
      renderGrid();
      refreshDates();
    },
  });
})();
