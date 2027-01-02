// صفوفي: the tools inside a grade besides the question bank. question_bank.js opens them with ClassTools.open(kind, grade, ctx):
// كشف الطلاب، الغياب والحضور، سجل الدرجات، شهادات الشكر، الاختيار العشوائي والمجموعات، توزيع المنهج.
(() => {
  const box = () => document.getElementById('ct-body');
  if (!document.getElementById('qb-config')) return;
  const CFG = JSON.parse(document.getElementById('qb-config').textContent), L = CFG.limits;
  const ST = CFG.statuses;  // p حاضر، l متأخر، e غائب بعذر، a غائب
  const STL = {p: 'ح', a: 'غ', l: 'م', e: 'ع'};  // the register's letters
  // a student's first letter in a circle, coloured by their place in the roster
  const AVT = ['accent', 'fourth', 'third', 'second'];
  const av = s => { const i = Math.max(0, roster.indexOf(s)); return `<span class="ct-av" style="--c:var(--${AVT[i % 4]})" aria-hidden="true">${esc((s.name || '؟').trim().charAt(0) || '؟')}</span>`; };
  const D = window.Dictation;
  let ctx = null, grade = null, roster = [], timer = null, saver = null, kind = null;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const show = s => window.MathText ? MathText.render(s) : esc(s);  // a question's «$…$» drawn as an equation
  const rid = () => Math.random().toString(36).slice(2, 12);
  const $ = sel => box().querySelector(sel);
  const $$ = sel => [...box().querySelectorAll(sel)];
  const msg = (text, err) => { document.getElementById('ct-msg').innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  const saved = t => { document.getElementById('ct-saved').textContent = t; };
  const toast = (t, k) => window.platformToast ? window.platformToast(t, k) : null;
  const iso = d => `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`;
  const today = () => iso(new Date());
  const shift = (s, n) => { const d = new Date(`${s}T12:00:00`); d.setDate(d.getDate() + n); return iso(d); };
  const dayName = s => new Date(`${s}T12:00:00`).toLocaleDateString('ar-SA-u-ca-islamic-umalqura-nu-latn', {weekday: 'long', day: 'numeric', month: 'long', year: 'numeric'});
  const sWord = n => n === 1 ? 'طالب واحد' : n === 2 ? 'طالبان' : n >= 3 && n <= 10 ? `${n} طلاب` : `${n} طالبًا`;
  const shuffle = a => { a = [...a]; for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  const url = p => `/profile/classes/${grade.id}${p}`;
  const noRoster = () => `<div class="ct-empty"><p>لا يوجد طلاب في هذا الصف بعد.</p><button type="button" class="btn" data-goto="students">أضف الطلاب في «كشف الطلاب»</button></div>`;

  // saving a moment after the last change; leaving a tool sends what is waiting
  function later(fn, wait = 700) {
    saved('جارٍ الحفظ…');
    clearTimeout(timer);
    saver = fn;
    timer = setTimeout(flush, wait);
  }
  async function flush() {
    if (!timer) return;
    clearTimeout(timer); timer = null;
    const fn = saver; saver = null;
    try { await fn(); saved('حُفظ'); msg(''); }
    catch (err) { saved(''); msg(`لم يُحفظ آخر تعديل: ${err.message}`, true); }
  }
  window.addEventListener('beforeunload', e => { if (timer) { flush(); e.preventDefault(); } });

  async function download(path, body, fallback) {
    const res = await fetch(url(path), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
      .catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت.'); });
    if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.detail || 'تعذّر إنشاء الملف.'); }
    const blob = await res.blob();
    const cd = res.headers.get('Content-Disposition') || '';
    const m = cd.match(/filename\*=UTF-8''([^;]+)/i);
    const a = document.createElement('a');
    a.href = URL.createObjectURL(blob);
    a.download = m ? decodeURIComponent(m[1]) : fallback;
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  }
  async function busy(btn, fn) {
    if (btn.disabled) return;
    const html = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = `<span class="spinner"></span> ${btn.textContent.trim()}`;
    try { await fn(); } catch (err) { msg(err.message, true); } finally { btn.disabled = false; btn.innerHTML = html; }
  }

  // ---------------------------------------------------------------- كشف الطلاب
  function students() {
    const saveRoster = () => later(async () => {
      const body = await ctx.call(url('/students'), {method: 'PUT', json: {students: roster}});
      roster = body.students; ctx.onRoster(roster.length);
    });
    box().innerHTML = `
      <div class="ct-roster-head row between"><b id="ct-count"></b>
        <div class="row"><button type="button" class="btn ghost sm" id="ct-sort">ترتيب أبجدي</button></div></div>
      <ol class="ct-roster" id="ct-roster"></ol>
      <div class="ct-add">
        <label class="field">أضف أسماء (كل اسم في سطر)<textarea id="ct-names" rows="4" placeholder="سعد محمد العتيبي&#10;خالد فهد القحطاني"></textarea></label>
        <div class="row ct-add-actions">
          <button type="button" class="btn" id="ct-add">+ إضافة</button>
          <label class="btn secondary" for="ct-file">استيراد من ملف Excel</label>
          <input type="file" id="ct-file" accept=".xlsx,.xls,.csv,.txt" hidden>
          <span class="muted ct-hint">يُقرأ عمود الأسماء من الملف (مثل كشف نور).</span>
        </div>
      </div>`;
    const ta = $('#ct-names');
    ta.dataset.dictLines = '1';
    if (D && D.supported) D.withMic(ta);
    const render = () => {
      $('#ct-count').textContent = roster.length ? `${sWord(roster.length)} (الحد ${L.students})` : 'لا يوجد طلاب بعد';
      $('#ct-roster').innerHTML = roster.map((s, i) => `<li data-id="${esc(s.id)}"><span class="ct-n">${i + 1}</span>${av(s)}
          <input type="text" value="${esc(s.name)}" maxlength="${L.name}" aria-label="اسم الطالب ${i + 1}">
          <button type="button" class="icon-btn" data-del aria-label="حذف ${esc(s.name)}" title="حذف">×</button></li>`).join('');
      $$('#ct-roster li').forEach(li => {
        const s = roster.find(x => x.id === li.dataset.id);
        li.querySelector('input').oninput = e => { s.name = e.target.value; saveRoster(); };
        li.querySelector('[data-del]').onclick = async () => {
          if (!await ctx.ask(`حذف «${s.name}» من الكشف؟ يُحذف معه حضوره ودرجاته.`, {title: 'حذف الطالب؟', ok: 'حذف', danger: true})) return;
          roster = roster.filter(x => x !== s); render(); saveRoster();
        };
      });
    };
    const add = names => {
      const have = new Set(roster.map(s => s.name.trim()));
      let n = 0, over = 0;
      for (const raw of names) {
        const name = raw.replace(/^\s*\d+\s*[-.)]\s*/, '').trim().slice(0, L.name);
        if (!name || have.has(name)) continue;
        if (roster.length >= L.students) { over++; continue; }
        roster.push({id: rid(), name}); have.add(name); n++;
      }
      render(); if (n) saveRoster();
      msg(over ? `أُضيف ${n}، وبقي ${over} لأن الحد ${L.students} طالبًا.` : n ? '' : 'لا أسماء جديدة لإضافتها.', !!over || !n);
      return n;
    };
    $('#ct-add').onclick = () => { if (add(ta.value.split(/\n|،(?=\s*\S)/))) ta.value = ''; };
    $('#ct-sort').onclick = () => { roster.sort((a, b) => a.name.localeCompare(b.name, 'ar')); render(); saveRoster(); };
    $('#ct-file').onchange = async e => {
      const f = e.target.files[0]; e.target.value = '';
      if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      try {
        const res = await fetch(url('/students/import'), {method: 'POST', body: fd});
        const body = await res.json().catch(() => ({}));
        if (!res.ok) throw new Error(body.detail || 'تعذّرت قراءة الملف.');
        const n = add(body.names);
        if (n) toast(`أُضيف ${sWord(n)} من الملف.`, 'ok');
      } catch (err) { msg(err.message, true); }
    };
    render();
  }

  // ---------------------------------------------------------------- الغياب والحضور
  // التقويم الدراسي: the name of the holiday a day falls in ([[start, end, title]]), or ''
  const offOf = (d, hol) => ((hol || []).find(([a, b]) => a <= d && d <= b) || [])[2] || '';
  async function attendance() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let day = today(), marks = {};
    const monthStart = () => { const d = new Date(); return iso(new Date(d.getFullYear(), d.getMonth(), 1)); };
    box().innerHTML = `
      <div class="ct-day row">
        <button type="button" class="btn ghost sm" id="ct-prev" aria-label="اليوم السابق">→</button>
        <label class="field ct-date">اليوم<input type="date" id="ct-day"></label>
        <button type="button" class="btn ghost sm" id="ct-next" aria-label="اليوم التالي">←</button>
        <b class="ct-dayname" id="ct-dayname"></b>
      </div>
      <div class="row ct-day-actions">
        <button type="button" class="btn secondary sm" id="ct-all">الكل حاضر</button>
        <button type="button" class="btn ghost sm" id="ct-clear">مسح تحضير اليوم</button>
      </div>
      <div class="ct-tally" id="ct-tally" aria-live="polite"></div>
      <ol class="ct-att" id="ct-att"></ol>
      <p class="ct-legend muted">ح حاضر · غ غائب · م متأخر · ع غائب بعذر</p>
      <section class="ct-report" aria-labelledby="ct-rep-h">
        <h3 id="ct-rep-h">التقرير والكشف</h3>
        <p class="muted">اختر الفترة التي تريدها، في أي وقت.</p>
        <div class="row ct-presets" role="group" aria-label="فترات جاهزة">
          <button type="button" class="ct-chip" data-range="week">هذا الأسبوع</button>
          <button type="button" class="ct-chip" data-range="month">هذا الشهر</button>
          <button type="button" class="ct-chip" data-range="30">آخر 30 يومًا</button>
          <button type="button" class="ct-chip" data-range="90">آخر 90 يومًا</button>
        </div>
        <div class="ct-range">
          <label class="field">من<input type="date" id="ct-from"></label>
          <label class="field">إلى<input type="date" id="ct-to"></label>
          <label class="field">التاريخ في الملف<select id="ct-cal">${Object.entries(CFG.calendars).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
        </div>
        <div class="row ct-exports">
          <button type="button" class="btn" data-exp="pdf">تقرير PDF</button>
          <button type="button" class="btn secondary" data-exp="xlsx">تقرير Excel</button>
          <button type="button" class="btn ghost" data-blank="pdf">كشف فارغ للطباعة (PDF)</button>
          <button type="button" class="btn ghost" data-blank="xlsx">كشف فارغ (Excel)</button>
        </div>
        <div id="ct-summary"></div>
      </section>`;
    const counts = () => {
      const n = {p: 0, l: 0, e: 0, a: 0};
      roster.forEach(s => { if (marks[s.id]) n[marks[s.id]]++; });
      const left = roster.length - Object.values(n).reduce((a, b) => a + b, 0);
      $('#ct-tally').innerHTML = ['p', 'a', 'l', 'e'].filter(k => n[k]).map(k => `<span class="st-${k}">${ST[k]} ${n[k]}</span>`).join('') + (left ? `<span>لم يُحضَّر ${left}</span>` : '');
    };
    const saveDay = () => later(() => ctx.call(url(`/attendance/${day}`), {method: 'PUT', json: {marks}}), 400);
    const render = () => {
      $('#ct-att').innerHTML = roster.map((s, i) => `<li data-id="${esc(s.id)}" class="${marks[s.id] ? 'st-' + marks[s.id] : ''}">
          <span class="ct-n">${i + 1}</span><span class="ct-name"><bdi>${esc(s.name)}</bdi></span>
          <span class="ct-st" role="radiogroup" aria-label="حالة ${esc(s.name)}">${['p', 'a', 'l', 'e'].map(k =>
            `<button type="button" role="radio" class="st-${k}${marks[s.id] === k ? ' on' : ''}" aria-checked="${marks[s.id] === k}" aria-label="${ST[k]}" title="${ST[k]}" data-st="${k}">${STL[k]}</button>`).join('')}</span></li>`).join('');
      $$('#ct-att li').forEach(li => li.querySelectorAll('[data-st]').forEach(b => {
        b.onclick = () => {
          const id = li.dataset.id;
          if (marks[id] === b.dataset.st) delete marks[id]; else marks[id] = b.dataset.st;
          li.className = marks[id] ? `st-${marks[id]}` : '';
          li.querySelectorAll('[data-st]').forEach(x => { const on = x.dataset.st === marks[id]; x.classList.toggle('on', on); x.setAttribute('aria-checked', String(on)); });
          counts(); saveDay();
        };
      }));
      counts();
    };
    const load = async d => {
      await flush();
      day = d; $('#ct-day').value = d; $('#ct-dayname').textContent = dayName(d);
      let off = '';
      try { const r = await ctx.call(url(`/attendance?start=${d}&end=${d}`)); marks = r.days[d] || {}; off = offOf(d, r.holidays); }
      catch (err) { msg(err.message, true); marks = {}; }
      if (off) $('#ct-dayname').insertAdjacentHTML('beforeend', ` <span class="ct-off">إجازة: ${esc(off)} — لا يُحسب في التقرير</span>`);
      render();
    };
    $('#ct-day').onchange = e => { if (e.target.value) load(e.target.value); };
    $('#ct-prev').onclick = () => load(shift(day, -1));
    $('#ct-next').onclick = () => load(shift(day, 1));
    $('#ct-all').onclick = () => { roster.forEach(s => { if (!marks[s.id]) marks[s.id] = 'p'; }); render(); saveDay(); };
    $('#ct-clear').onclick = () => { marks = {}; render(); saveDay(); };

    // the report: any period, on screen and as files
    const setRange = k => {
      const t = today();
      if (k === 'week') { const d = new Date(); const back = (d.getDay() + 7) % 7; $('#ct-from').value = shift(t, -back); }
      else if (k === 'month') $('#ct-from').value = monthStart();
      else $('#ct-from').value = shift(t, -(Number(k) - 1));
      $('#ct-to').value = t;
      summary();
    };
    $$('[data-range]').forEach(b => { b.onclick = () => setRange(b.dataset.range); });
    $('#ct-from').onchange = $('#ct-to').onchange = () => summary();
    const range = () => ({start: $('#ct-from').value, end: $('#ct-to').value, calendar: $('#ct-cal').value});
    async function summary() {
      const r = range();
      if (!r.start || !r.end) return;
      await flush();
      let days;
      try { const res = await ctx.call(url(`/attendance?start=${r.start}&end=${r.end}`)); days = Object.fromEntries(Object.entries(res.days).filter(([d]) => !offOf(d, res.holidays))); }
      catch (err) { $('#ct-summary').innerHTML = `<div class="alert error">${esc(err.message)}</div>`; return; }
      const n = Object.keys(days).length;
      if (!n) { $('#ct-summary').innerHTML = '<p class="muted">لم يُسجَّل حضور في هذه الفترة.</p>'; return; }
      const rows = roster.map((s, i) => {
        const c = {p: 0, l: 0, e: 0, a: 0};
        Object.values(days).forEach(m => { if (m[s.id]) c[m[s.id]]++; });
        const rec = c.p + c.l + c.e + c.a, rate = rec ? Math.round(100 * (c.p + c.l) / rec) : null;
        return `<tr><td>${i + 1}</td><td class="ct-tname"><bdi>${esc(s.name)}</bdi></td>${Object.keys(ST).map(k => `<td class="${c[k] && k !== 'p' ? 'st-' + k : ''}">${c[k]}</td>`).join('')}<td><b>${rate == null ? '—' : rate + '%'}</b></td></tr>`;
      }).join('');
      $('#ct-summary').innerHTML = `<p class="muted">${n === 1 ? 'يوم واحد مسجّل' : n === 2 ? 'يومان مسجّلان' : `${n} ${n <= 10 ? 'أيام مسجّلة' : 'يومًا مسجّلًا'}`} في الفترة.</p>
        <div class="table-wrap"><table class="ct-table"><thead><tr><th>م</th><th>الطالب</th>${Object.values(ST).map(v => `<th>${v}</th>`).join('')}<th>نسبة الحضور</th></tr></thead><tbody>${rows}</tbody></table></div>`;
    }
    $$('[data-exp]').forEach(b => { b.onclick = () => busy(b, async () => { await flush(); await download(`/attendance/export/${b.dataset.exp}`, range(), `attendance.${b.dataset.exp}`); }); });
    $$('[data-blank]').forEach(b => { b.onclick = () => busy(b, () => download(`/attendance/export/${b.dataset.blank}`, {...range(), blank: true}, `sheet.${b.dataset.blank}`)); });
    $('#ct-cal').value = 'hijri';
    setRange('month');
    await load(day);
  }

  // ---------------------------------------------------------------- سجل الدرجات
  async function marks() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let data;
    try { data = await ctx.call(url('/marks')); } catch (err) { msg(err.message, true); return; }
    let book = data.books[0] || null;
    const subjects = (grade.subjects || []).map(s => s.name);
    const saveBooks = () => later(async () => {
      const body = await ctx.call(url('/marks'), {method: 'PUT', json: {books: data.books}});
      // the server may give new ids to bad ones: keep the open book by position
      const at = data.books.indexOf(book);
      data.books.forEach((b, i) => { b.id = body.books[i].id; b.columns.forEach((c, j) => { c.id = body.books[i].columns[j].id; }); });
      book = data.books[at] || data.books[0] || null;
    });
    const fmt = x => x == null ? '' : (Math.round(x * 100) / 100).toString();
    box().innerHTML = `
      <div class="row ct-books" id="ct-books"></div>
      <div id="ct-book"></div>`;
    const renderBooks = () => {
      $('#ct-books').innerHTML = data.books.map(b => `<button type="button" class="ct-chip${b === book ? ' on' : ''}" data-b="${esc(b.id)}"><bdi>${esc(b.name)}</bdi></button>`).join('')
        + (data.books.length < L.books ? `<button type="button" class="btn secondary sm" id="ct-new-book">+ سجل جديد</button>` : '');
      $$('[data-b]').forEach(c => { c.onclick = () => { book = data.books.find(b => b.id === c.dataset.b); renderBooks(); renderBook(); }; });
      const nb = $('#ct-new-book');
      if (nb) nb.onclick = async () => {
        const suggest = subjects.find(n => !data.books.some(b => b.name === n)) || '';
        const name = await inlineName($('#ct-books'), {value: suggest, label: 'اسم السجل (مثل اسم المادة)', ok: 'إنشاء', max: L.name});
        if (!name) return;
        book = {id: rid(), name, columns: [{id: rid(), name: 'اختبار قصير', max: 10}, {id: rid(), name: 'مشاركة', max: 10}, {id: rid(), name: 'واجبات', max: 10}], values: {}};
        data.books.push(book); renderBooks(); renderBook(); saveBooks();
      };
    };
    const renderBook = () => {
      if (!book) { $('#ct-book').innerHTML = '<div class="ct-empty"><p>أنشئ سجلًا لكل مادة تدرّسها في هذا الصف، وأضف فيه أعمدة الدرجات.</p></div>'; return; }
      const total = book.columns.reduce((t, c) => t + Number(c.max || 0), 0);
      $('#ct-book').innerHTML = `
        <div class="row between ct-book-head">
          <div class="row"><button type="button" class="btn ghost sm" id="ct-rename-book">إعادة تسمية السجل</button><button type="button" class="btn red sm" id="ct-del-book">حذف السجل</button></div>
          <div class="row">${book.columns.length < L.columns ? '<button type="button" class="btn secondary sm" id="ct-add-col">+ عمود</button>' : ''}
            <button type="button" class="btn sm" data-mexp="pdf">PDF</button><button type="button" class="btn secondary sm" data-mexp="xlsx">Excel</button></div>
        </div>
        <div class="table-wrap"><table class="ct-table ct-marks">
          <thead><tr><th>م</th><th>الطالب</th>${book.columns.map(c => `<th data-c="${esc(c.id)}"><input class="ct-col-name" value="${esc(c.name)}" maxlength="40" aria-label="اسم العمود">
            <span class="ct-col-max">من <input type="number" class="ct-col-top" min="1" max="${L.mark}" value="${fmt(c.max)}" aria-label="الدرجة العظمى"></span>
            <button type="button" class="icon-btn" data-delcol title="حذف العمود" aria-label="حذف العمود ${esc(c.name)}">×</button></th>`).join('')}
            <th>المجموع<br><small>من ${fmt(total)}</small></th><th>النسبة</th></tr></thead>
          <tbody>${roster.map((s, i) => `<tr data-s="${esc(s.id)}"><td>${i + 1}</td><td class="ct-tname"><bdi>${esc(s.name)}</bdi></td>
            ${book.columns.map(c => `<td><input type="number" inputmode="decimal" min="0" max="${c.max}" step="any" data-c="${esc(c.id)}" value="${fmt(book.values[s.id]?.[c.id])}" aria-label="${esc(c.name)} — ${esc(s.name)}"></td>`).join('')}
            <td class="ct-total"></td><td class="ct-pct"></td></tr>`).join('')}</tbody></table></div>`;
      const totals = () => $$('.ct-marks tbody tr').forEach(tr => {
        const v = book.values[tr.dataset.s] || {};
        const got = book.columns.map(c => v[c.id]).filter(x => x != null);
        const t = got.reduce((a, b) => a + b, 0);
        tr.querySelector('.ct-total').textContent = got.length ? fmt(t) : '';
        const r = got.length && total ? Math.round(100 * t / total) : null;
        tr.querySelector('.ct-pct').innerHTML = r == null ? '' : `${r}%<i class="ct-bar${r < 50 ? ' lo' : r < 75 ? ' mid' : ''}"><i style="width:${Math.min(100, r)}%"></i></i>`;
        tr.querySelectorAll('input[data-c]').forEach(inp => { const c = book.columns.find(x => x.id === inp.dataset.c), x = v[c.id]; inp.classList.toggle('lo', x != null && x < c.max / 2); });
      });
      $$('.ct-marks tbody input').forEach(inp => {
        inp.oninput = () => {
          const sid = inp.closest('tr').dataset.s, col = book.columns.find(c => c.id === inp.dataset.c);
          const raw = inp.value.trim();
          const row = book.values[sid] = book.values[sid] || {};
          if (raw === '') delete row[col.id];
          else {
            let x = Number(raw);
            if (!Number.isFinite(x)) return;
            inp.classList.toggle('over', x > col.max || x < 0);
            x = Math.max(0, Math.min(col.max, x));
            row[col.id] = x;
          }
          totals(); saveBooks();
        };
        inp.onkeydown = e => {  // Enter moves down the column, as in a spreadsheet
          if (e.key !== 'Enter') return;
          e.preventDefault();
          const tr = inp.closest('tr').nextElementSibling;
          tr?.querySelector(`input[data-c="${inp.dataset.c}"]`)?.focus();
        };
      });
      $$('.ct-marks thead th[data-c]').forEach(th => {
        const col = book.columns.find(c => c.id === th.dataset.c);
        th.querySelector('.ct-col-name').oninput = e => { col.name = e.target.value.slice(0, 40); saveBooks(); };
        th.querySelector('.ct-col-top').onchange = e => { col.max = Math.max(1, Math.min(L.mark, Number(e.target.value) || 10)); saveBooks(); renderBook(); };
        th.querySelector('[data-delcol]').onclick = async () => {
          if (!await ctx.ask(`حذف عمود «${col.name}» بدرجاته؟`, {title: 'حذف العمود؟', ok: 'حذف', danger: true})) return;
          book.columns = book.columns.filter(c => c !== col);
          Object.values(book.values).forEach(v => { delete v[col.id]; });
          renderBook(); saveBooks();
        };
      });
      const ac = $('#ct-add-col');
      if (ac) ac.onclick = () => { book.columns.push({id: rid(), name: `درجة ${book.columns.length + 1}`, max: 10}); renderBook(); saveBooks(); $$('.ct-col-name').pop()?.select(); };
      $('#ct-rename-book').onclick = async () => {
        const name = await inlineName($('#ct-rename-book').closest('.row'), {value: book.name, label: 'الاسم الجديد للسجل', max: L.name});
        if (name) { book.name = name; renderBooks(); saveBooks(); }
      };
      $('#ct-del-book').onclick = async () => {
        if (!await ctx.ask(`حذف سجل «${book.name}» بكل درجاته؟ لا يمكن التراجع.`, {title: 'حذف السجل؟', ok: 'حذف', danger: true})) return;
        data.books = data.books.filter(b => b !== book); book = data.books[0] || null;
        renderBooks(); renderBook(); saveBooks();
      };
      $$('[data-mexp]').forEach(b => { b.onclick = () => busy(b, async () => { await flush(); await download(`/marks/export/${b.dataset.mexp}`, {book: book.id}, `marks.${b.dataset.mexp}`); }); });
      totals();
    };
    renderBooks(); renderBook();
  }

  // ---------------------------------------------------------------- شهادات الشكر والتقدير
  async function certificates() {
    const TT = s => (window.MJTerms ? window.MJTerms.t(s) : s);  // an institute's words in the boxes too (terms.js)
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let K;
    try { K = await ctx.call('/profile/certificates/kit'); } catch (err) { msg(err.message, true); return; }
    let style = {design: 'classic', color: 'design'};
    const hijri = new Intl.DateTimeFormat('ar-SA-u-ca-islamic-umalqura-nu-latn', {year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
    const colorOpts = () => `<option value="design">ألوان التصميم</option>${K.has_logo ? '<option value="logo">ألوان شعار مدرستي</option>' : ''}${Object.entries(K.colors).map(([k, c]) => `<option value="${k}">${esc(c.name)}</option>`).join('')}`;
    box().innerHTML = `
      <section class="ct-cd" aria-labelledby="ct-cd-h">
        <div class="row between"><h3 id="ct-cd-h" style="margin:0">التصميم</h3>
          <span class="row"><label class="field ct-cd-color">اللون<select id="ct-color">${colorOpts()}</select></label></span></div>
        <div class="ct-cd-mine" id="ct-mine"></div>
        <div class="ct-cd-grid" id="ct-designs" role="radiogroup" aria-label="تصميم الشهادة"></div>
        <div class="ct-cd-custom hidden" id="ct-custom">
          <p class="muted" style="margin:0">ارفع صورة شهادتك الفاضية (من المدرسة أو مصمّمة)، بالعرض. الموقع يكتب فوقها اسم الطالب والنص والتوقيع في المكان الذي تحدده، وتشوفه في المعاينة.</p>
          <div class="ct-bgs" id="ct-bgs"></div>
          <label class="btn secondary sm ct-bg-up">رفع صورة خلفية (PNG أو JPG)<input type="file" id="ct-bg-file" accept="image/png,image/jpeg" hidden></label>
          <div class="ct-cd-pos">
            <label class="check-row"><input type="checkbox" id="ct-p-title" checked> اكتب عنوان الشهادة</label>
            <label class="check-row"><input type="checkbox" id="ct-p-logo"> أضف شعار مدرستي</label>
            <label class="field">لون الكتابة<select id="ct-p-ink"><option value="dark">داكن</option><option value="primary">لون التصميم</option><option value="white">أبيض</option></select></label>
            ${[['title', 'مكان العنوان', 22], ['name', 'مكان الاسم', 45], ['body', 'مكان النص', 60], ['foot', 'مكان التوقيع والتاريخ', 85]].map(([k, l, v]) =>
              `<label class="field">${l} <small class="muted" data-pv="${k}">${v}%</small><input type="range" min="5" max="95" value="${v}" data-pos="${k}"></label>`).join('')}
          </div>
        </div>
      </section>
      <div class="ct-cert">
        <div class="ct-cert-form">
          <label class="field ct-wide">المناسبة<select id="ct-occ"><option value="">— اختر مناسبة لتعبئة العنوان والنص —</option>${K.occasions.map(o => `<option value="${o.id}">${esc(o.label)}</option>`).join('')}</select></label>
          <label class="field">عنوان الشهادة<input type="text" id="ct-title" maxlength="80" value="شهادة شكر وتقدير"></label>
          <label class="field">الشهادة لـ<select id="ct-gender"><option value="m">طالب</option><option value="f">طالبة</option></select></label>
          <label class="field ct-wide">نص الشهادة<textarea id="ct-text" rows="4" maxlength="${L.cert_text}"></textarea></label>
          <p class="hint ct-wide">يُستبدل {الاسم} باسم كل طالب، و{الصف} باسم الصف.</p>
          <label class="field">الصفة<input type="text" id="ct-role" maxlength="60" value="${esc(TT('معلم المادة'))}"></label>
          <label class="field">الاسم تحت التوقيع<input type="text" id="ct-signer" maxlength="80" placeholder="يُؤخذ من ملفك الشخصي إن تركته فارغًا"></label>
          <label class="field">التاريخ<input type="text" id="ct-date" maxlength="40" value="${esc(hijri)}"></label>
        </div>
        <div class="ct-cert-pick">
          <div class="row between"><b id="ct-picked"></b><span class="row"><button type="button" class="btn ghost sm" id="ct-all-on">تحديد الكل</button><button type="button" class="btn ghost sm" id="ct-all-off">إلغاء التحديد</button></span></div>
          <div class="ct-checks">${roster.map(s => `<label class="check-row"><input type="checkbox" value="${esc(s.id)}">${av(s)}<bdi>${esc(s.name)}</bdi></label>`).join('')}</div>
        </div>
      </div>
      <div class="row"><button type="button" class="btn" id="ct-make">معاينة الشهادات</button><button type="button" class="btn ghost" id="ct-save-tpl">حفظ كقالب…</button><span class="muted">تظهر على الشاشة أولًا، ثم تنزّلها PDF أو تطبعها. صفحة لكل طالب.</span></div>
      <div class="row ct-tpl-form hidden" id="ct-tpl-form"><label class="field">اسم القالب<input type="text" id="ct-tpl-name" maxlength="60" placeholder="مثل: شهادة التفوق — الفصل الأول"></label>
        <button type="button" class="btn sm" id="ct-tpl-ok">حفظ القالب</button><button type="button" class="btn ghost sm" id="ct-tpl-x">إلغاء</button>
        <span class="hint">يُحفظ التصميم واللون والعنوان والنص والتوقيع، وتستخدمه في أي صف بضغطة.</span></div>
      <section class="ct-preview hidden" id="ct-preview" aria-label="معاينة الشهادات" tabindex="-1">
        <div class="row between ct-preview-head">
          <b id="ct-pv-count" aria-live="polite"></b>
          <div class="row ct-preview-actions">
            <button type="button" class="btn" id="ct-pv-download">تنزيل PDF</button>
            <button type="button" class="btn secondary" id="ct-pv-print">طباعة</button>
            <button type="button" class="btn ghost" id="ct-pv-edit">تعديل النص</button>
          </div>
        </div>
        <div class="alert hidden ct-pv-stale" id="ct-pv-stale" role="status"><span>غيّرت شيئًا بعد المعاينة.</span> <button type="button" class="btn sm" id="ct-pv-refresh">تحديث المعاينة</button></div>
        <div class="ct-pv-stage">
          <button type="button" class="icon-btn ct-pv-nav" id="ct-pv-prev" aria-label="الشهادة السابقة">→</button>
          <img id="ct-pv-img" alt="">
          <button type="button" class="icon-btn ct-pv-nav" id="ct-pv-next" aria-label="الشهادة التالية">←</button>
        </div>
        <div class="ct-pv-thumbs" id="ct-pv-thumbs"></div>
      </section>`;
    const text = $('#ct-text');
    const occ = () => K.occasions.find(o => o.id === $('#ct-occ').value);
    const ready = () => [...Object.values(CFG.certificate), ...K.occasions.flatMap(o => [o.m, o.f])].map(TT);
    const setText = () => { const o = occ(); text.value = TT(o ? o[$('#ct-gender').value] : CFG.certificate[$('#ct-gender').value]); };
    setText();
    $('#ct-gender').onchange = () => { if (ready().includes(text.value) || !text.value.trim()) setText(); };
    $('#ct-occ').onchange = () => { const o = occ(); if (!o) return; $('#ct-title').value = TT(o.title); setText(); };
    // ---- the design: twelve ready ones, or the teacher's own background ----
    const drawDesigns = () => {
      $('#ct-designs').innerHTML = Object.entries(K.designs).map(([k, n]) => `<button type="button" role="radio" aria-checked="${style.design === k}" class="ct-cd-tile${style.design === k ? ' on' : ''}" data-design="${k}">
          <img loading="lazy" alt="" src="/profile/certificates/thumb/${k}?color=${['design', 'logo'].includes(style.color) ? 'design' : style.color}"><small>${esc(n)}</small></button>`).join('')
        + `<button type="button" role="radio" aria-checked="${style.design === 'custom'}" class="ct-cd-tile ct-cd-own${style.design === 'custom' ? ' on' : ''}" data-design="custom"><span>＋</span><small>تصميمي الخاص</small></button>`;
      $$('[data-design]').forEach(b => { b.onclick = () => { style.design = b.dataset.design; if (style.design === 'custom' && !style.background && K.backgrounds[0]) style.background = K.backgrounds[0].id; drawDesigns(); custom(); stale(); }; });
    };
    const drawBgs = () => {
      $('#ct-bgs').innerHTML = K.backgrounds.length ? K.backgrounds.map(b => `<div class="ct-bg${style.background === b.id ? ' on' : ''}"><button type="button" data-bg="${b.id}" aria-label="${esc(b.name)}"><img alt="" src="/profile/certificates/backgrounds/${b.id}"></button>
          <button type="button" class="icon-btn" data-bgdel="${b.id}" aria-label="حذف ${esc(b.name)}">×</button></div>`).join('') : '<p class="muted">لا توجد خلفيات بعد.</p>';
      $$('[data-bg]').forEach(b => { b.onclick = () => { style.background = b.dataset.bg; drawBgs(); stale(); }; });
      $$('[data-bgdel]').forEach(b => { b.onclick = async () => {
        if (!await ctx.ask('حذف هذه الخلفية؟ القوالب التي تستخدمها تحتاج خلفية أخرى.', {title: 'حذف الخلفية؟', ok: 'حذف'})) return;
        try { K.backgrounds = (await ctx.call(`/profile/certificates/backgrounds/${b.dataset.bgdel}`, {method: 'DELETE'})).backgrounds; if (style.background === b.dataset.bgdel) style.background = K.backgrounds[0]?.id || ''; drawBgs(); }
        catch (err) { msg(err.message, true); }
      }; });
    };
    const custom = () => {
      const on = style.design === 'custom';
      $('#ct-custom').classList.toggle('hidden', !on);
      if (!on) return;
      $('#ct-p-title').checked = style.title_on !== false; $('#ct-p-logo').checked = !!style.logo_on; $('#ct-p-ink').value = style.ink || 'dark';
      $$('[data-pos]').forEach(r => { const k = r.dataset.pos; if (style[`${k}_y`] != null) r.value = style[`${k}_y`]; $(`[data-pv="${k}"]`).textContent = `${r.value}%`; });
      drawBgs();
    };
    const readStyle = () => {
      const st = {design: style.design, color: $('#ct-color').value};
      if (st.design === 'custom') {
        Object.assign(st, {background: style.background || '', title_on: $('#ct-p-title').checked, logo_on: $('#ct-p-logo').checked, ink: $('#ct-p-ink').value});
        $$('[data-pos]').forEach(r => { st[`${r.dataset.pos}_y`] = Number(r.value); });
      }
      return st;
    };
    $('#ct-color').onchange = () => { style.color = $('#ct-color').value; drawDesigns(); };
    $$('[data-pos]').forEach(r => { r.oninput = () => { $(`[data-pv="${r.dataset.pos}"]`).textContent = `${r.value}%`; style[`${r.dataset.pos}_y`] = Number(r.value); }; });
    $('#ct-bg-file').onchange = async e => {
      const f = e.target.files[0]; e.target.value = ''; if (!f) return;
      const fd = new FormData(); fd.append('file', f);
      saved('جارٍ رفع الصورة…');
      try {
        const r = await fetch('/profile/certificates/backgrounds', {method: 'POST', body: fd});
        const b = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(b.detail || 'تعذّر رفع الصورة.');
        K.backgrounds = b.backgrounds; style.background = b.id; drawBgs(); saved(''); msg(''); stale();
      } catch (err) { saved(''); msg(err.message, true); }
    };
    // ---- the teacher's templates ----
    const drawMine = () => {
      $('#ct-mine').innerHTML = K.templates.length ? `<b>قوالبي:</b> ${K.templates.map(t => `<span class="ct-tpl"><button type="button" class="ct-chip" data-tpl="${t.id}">${esc(t.name)}</button><button type="button" class="icon-btn" data-tpldel="${t.id}" aria-label="حذف القالب ${esc(t.name)}">×</button></span>`).join('')}` : '';
      $$('[data-tpl]').forEach(b => { b.onclick = () => {
        const t = K.templates.find(x => x.id === b.dataset.tpl); if (!t) return;
        style = {...t.style}; $('#ct-color').value = style.color || 'design';
        $('#ct-title').value = t.title || 'شهادة شكر وتقدير'; $('#ct-gender').value = t.gender; text.value = t.body || text.value;
        $('#ct-role').value = t.role || ''; $('#ct-signer').value = t.signer || ''; $('#ct-occ').value = '';
        drawDesigns(); custom(); stale(); toast(`طُبّق القالب «${t.name}».`);
      }; });
      $$('[data-tpldel]').forEach(b => { b.onclick = async () => {
        const t = K.templates.find(x => x.id === b.dataset.tpldel);
        if (!await ctx.ask(`حذف القالب «${t.name}»؟`, {title: 'حذف القالب؟', ok: 'حذف'})) return;
        try { K.templates = (await ctx.call(`/profile/certificates/templates/${t.id}`, {method: 'DELETE'})).templates; drawMine(); } catch (err) { msg(err.message, true); }
      }; });
    };
    $('#ct-save-tpl').onclick = () => { $('#ct-tpl-form').classList.remove('hidden'); $('#ct-tpl-name').value ||= $('#ct-title').value; $('#ct-tpl-name').focus(); };
    $('#ct-tpl-x').onclick = () => $('#ct-tpl-form').classList.add('hidden');
    $('#ct-tpl-name').onkeydown = e => { if (e.key === 'Enter') $('#ct-tpl-ok').click(); };
    $('#ct-tpl-ok').onclick = async () => {
      const name = $('#ct-tpl-name').value.trim();
      if (!name) { $('#ct-tpl-name').focus(); return; }
      const same = K.templates.find(t => t.name === name);
      try {
        const r = await ctx.call('/profile/certificates/templates', {method: 'PUT', json: {template: {id: same?.id, name, style: readStyle(), title: $('#ct-title').value,
          body: text.value, role: $('#ct-role').value, signer: $('#ct-signer').value, gender: $('#ct-gender').value}}});
        K.templates = r.templates; drawMine(); $('#ct-tpl-form').classList.add('hidden'); toast(same ? `حُدّث القالب «${name}».` : `حُفظ القالب «${name}».`);
      } catch (err) { msg(err.message, true); }
    };
    drawDesigns(); drawMine(); custom();
    const picked = () => $$('.ct-checks input:checked').map(c => c.value);
    const count = () => { const n = picked().length; $('#ct-picked').textContent = n ? `المحدَّدون: ${n}` : 'اختر الطلاب'; };
    $$('.ct-checks input').forEach(c => { c.onchange = count; });
    $('#ct-all-on').onclick = () => { $$('.ct-checks input').forEach(c => { c.checked = true; }); count(); };
    $('#ct-all-off').onclick = () => { $$('.ct-checks input').forEach(c => { c.checked = false; }); count(); };
    try {  // sent from «نقاط الطلاب»: the students with the most points
      const pre = JSON.parse(sessionStorage.getItem('ct-cert-pick') || 'null');
      sessionStorage.removeItem('ct-cert-pick');
      if (pre && pre.grade === grade.id) {
        $$('.ct-checks input').forEach(c => { c.checked = pre.ids.includes(c.value); });
        if (pre.title) $('#ct-title').value = pre.title;
      }
    } catch (_) { /* nothing sent */ }
    const form = () => {
      if (!picked().length) throw new Error('اختر طالبًا واحدًا على الأقل.');
      const body = {students: picked(), title: $('#ct-title').value, body: text.value, role: $('#ct-role').value, date: $('#ct-date').value, style: readStyle()};
      if ($('#ct-signer').value.trim()) body.signer = $('#ct-signer').value;
      return body;
    };
    const formNow = () => { try { return JSON.stringify(form()); } catch (_) { return ''; } };
    // the preview shows the certificates as pictures; download and print make the PDF from the form as it is now
    let shownFor = '', pages = [], names = [], at = 0;
    const pv = $('#ct-preview');
    const stale = () => { if (!pv.classList.contains('hidden')) $('#ct-pv-stale').classList.toggle('hidden', formNow() === shownFor); };
    const show = i => {
      at = Math.max(0, Math.min(pages.length - 1, i));
      $('#ct-pv-img').src = pages[at];
      $('#ct-pv-img').alt = `شهادة ${names[at] || ''}`;
      $('#ct-pv-count').textContent = pages.length === 1 ? `شهادة واحدة: ${names[0]}` : `الشهادة ${at + 1} من ${pages.length}: ${names[at]}`;
      $('#ct-pv-prev').disabled = at === 0; $('#ct-pv-next').disabled = at === pages.length - 1;
      $$('#ct-pv-thumbs button').forEach((b, k) => b.classList.toggle('on', k === at));
    };
    const preview = async () => {
      const body = form();
      const res = await ctx.call(url('/certificates?preview=1'), {method: 'POST', json: body});
      pages = res.pages; names = res.names; shownFor = JSON.stringify(body);
      $('#ct-pv-thumbs').innerHTML = pages.length > 1 ? pages.map((p, k) => `<button type="button" aria-label="${esc(names[k])}"><img src="${p}" alt=""><small><bdi>${esc(names[k])}</bdi></small></button>`).join('') : '';
      $$('#ct-pv-thumbs button').forEach((b, k) => { b.onclick = () => show(k); });
      pv.classList.remove('hidden'); $('#ct-pv-stale').classList.add('hidden');
      show(Math.min(at, pages.length - 1));
    };
    async function pdf(body) {
      const res = await fetch(url('/certificates'), {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)})
        .catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت.'); });
      if (!res.ok) { const b = await res.json().catch(() => ({})); throw new Error(b.detail || 'تعذّر إنشاء الملف.'); }
      return res.blob();
    }
    $('#ct-make').onclick = e => busy(e.currentTarget, async () => { at = 0; await preview(); pv.scrollIntoView({behavior: 'smooth', block: 'start'}); });
    $('#ct-pv-refresh').onclick = e => busy(e.currentTarget, preview);
    $('#ct-pv-prev').onclick = () => show(at - 1);
    $('#ct-pv-next').onclick = () => show(at + 1);
    pv.addEventListener('keydown', e => { if (e.target.closest('input, textarea')) return; if (e.key === 'ArrowRight') show(at - 1); if (e.key === 'ArrowLeft') show(at + 1); });
    $('#ct-pv-edit').onclick = () => { text.focus(); text.scrollIntoView({behavior: 'smooth', block: 'center'}); };
    $('#ct-pv-download').onclick = e => busy(e.currentTarget, () => download('/certificates', form(), 'certificates.pdf'));
    $('#ct-pv-print').onclick = e => busy(e.currentTarget, async () => {
      const link = URL.createObjectURL(await pdf(form()));
      const frame = document.createElement('iframe');
      frame.className = 'ct-print-frame'; frame.title = 'طباعة الشهادات';
      const loaded = new Promise(done => { frame.onload = done; setTimeout(done, 5000); });
      frame.src = link; document.body.appendChild(frame);
      await loaded;
      try { frame.contentWindow.focus(); frame.contentWindow.print(); }
      catch (_) { window.open(link, '_blank'); }  // a browser that will not print from the page opens the file, to print it there
      setTimeout(() => { frame.remove(); URL.revokeObjectURL(link); }, 60000);
    });
    box().querySelector('.ct-cert').addEventListener('input', stale);
    box().querySelector('.ct-cert').addEventListener('change', stale);
    box().querySelector('.ct-cd').addEventListener('change', stale);
    count();
  }

  // ---------------------------------------------------------------- الاختيار العشوائي والمجموعات
  async function random() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let present = null;
    try { present = (await ctx.call(url(`/attendance?start=${today()}&end=${today()}`))).days[today()] || null; } catch (_) { present = null; }
    let left = [], history = [];
    const tones = ['accent', 'second', 'third', 'fourth'];
    box().innerHTML = `
      <label class="check-row ct-present"><input type="checkbox" id="ct-only"${present ? ' checked' : ' disabled'}> الحاضرون اليوم فقط ${present ? '' : '<small class="muted">(لم يُحضَّر اليوم بعد)</small>'}</label>
      <div class="ct-random">
        <section class="ct-pick-box">
          <h3>من يجاوب؟</h3>
          <div class="ct-picked" id="ct-picked-name" aria-live="polite">—</div>
          <div class="row"><button type="button" class="btn" id="ct-pick">اختر طالبًا</button><button type="button" class="btn ghost sm" id="ct-reset">من جديد</button></div>
          <p class="muted" id="ct-left"></p>
          <ol class="ct-history" id="ct-history"></ol>
        </section>
        <section class="ct-groups-box">
          <h3>المجموعات</h3>
          <div class="ct-range">
            <label class="field">التقسيم<select id="ct-mode"><option value="n">عدد المجموعات</option><option value="size">عدد الطلاب في كل مجموعة</option></select></label>
            <label class="field">العدد<input type="number" id="ct-k" min="2" max="40" value="4"></label>
          </div>
          <div class="row"><button type="button" class="btn" id="ct-split">قسّم</button><button type="button" class="btn ghost sm hidden" id="ct-copy">نسخ</button></div>
          <div class="ct-groups" id="ct-groups"></div>
        </section>
      </div>`;
    const pool = () => roster.filter(s => !($('#ct-only').checked && present) || ['p', 'l'].includes(present[s.id]));
    const reset = () => { left = shuffle(pool()); history = []; $('#ct-history').innerHTML = ''; $('#ct-picked-name').textContent = '—'; note(); };
    const note = () => { $('#ct-left').textContent = left.length ? `لم يُختر بعد: ${left.length} من ${pool().length}` : 'اختير الجميع؛ اضغط «من جديد».'; };
    $('#ct-only').onchange = reset;
    $('#ct-reset').onclick = reset;
    $('#ct-pick').onclick = () => {
      if (!left.length) return note();
      const btn = $('#ct-pick'), out = $('#ct-picked-name'), names = pool().map(s => s.name);
      btn.disabled = true;
      const quiet = matchMedia('(prefers-reduced-motion: reduce)').matches;
      let k = 0;
      const spin = setInterval(() => { out.textContent = names[Math.floor(Math.random() * names.length)]; out.classList.add('rolling'); if (++k > (quiet ? 0 : 14)) done(); }, 70);
      function done() {
        clearInterval(spin);
        const s = left.shift();
        out.textContent = s.name; out.classList.remove('rolling');
        history.unshift(s.name);
        $('#ct-history').innerHTML = history.slice(1, 8).map(n => `<li><bdi>${esc(n)}</bdi></li>`).join('');
        btn.disabled = false; note();
      }
    };
    let groups = [];
    $('#ct-split').onclick = () => {
      const list = shuffle(pool()), k = Math.max(1, Math.min(40, Number($('#ct-k').value) || 2));
      const n = $('#ct-mode').value === 'n' ? Math.min(k, list.length) : Math.max(1, Math.ceil(list.length / k));
      groups = Array.from({length: n}, () => []);
      list.forEach((s, i) => groups[i % n].push(s.name));
      $('#ct-groups').innerHTML = groups.map((g, i) => `<div class="ct-group" style="--tc:var(--${tones[i % 4]})"><b>المجموعة ${i + 1}</b><ol>${g.map(x => `<li><bdi>${esc(x)}</bdi></li>`).join('')}</ol></div>`).join('');
      $('#ct-copy').classList.remove('hidden');
    };
    $('#ct-copy').onclick = async () => {
      const t = groups.map((g, i) => `المجموعة ${i + 1}:\n${g.map((x, j) => `${j + 1}. ${x}`).join('\n')}`).join('\n\n');
      try { await navigator.clipboard.writeText(t); toast('نُسخت المجموعات.', 'ok'); } catch (_) { msg('تعذّر النسخ؛ حدّد النص وانسخه يدويًا.', true); }
    };
    reset();
  }

  // ---------------------------------------------------------------- توزيع المنهج: the bank's lessons into the planner
  async function plan() {
    const subs = grade.subjects || [];
    if (!subs.length) {
      box().innerHTML = '<div class="ct-empty"><p>أضف مادة ووحداتها ودروسها في «بنك الأسئلة»، ثم وزّعها هنا على أسابيع الفصل.</p><button type="button" class="btn" data-goto="bank">افتح بنك الأسئلة</button></div>';
      return;
    }
    box().innerHTML = `
      <p class="muted">اختر المادة والفصل الدراسي، فتنتقل وحداته ودروسه من بنك الأسئلة إلى «موزّع المنهج» لتوزيعها على أسابيع الفصل وتصديرها.</p>
      <div class="ct-range">
        <label class="field">المادة<select id="ct-sub">${subs.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label>
        <label class="field">الفصل الدراسي<select id="ct-term">${Object.entries(CFG.terms).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
      </div>
      <div id="ct-lessons"></div>
      <div class="row"><button type="button" class="btn" id="ct-to-plan" disabled>افتح في موزّع المنهج</button></div>`;
    let subject = null;
    const show = () => {
      const units = subject ? subject.terms[$('#ct-term').value].units.filter(u => u.lessons.length) : [];
      const n = units.reduce((t, u) => t + u.lessons.length, 0);
      $('#ct-lessons').innerHTML = n ? `<ol class="ct-plan">${units.map(u => `<li><b><bdi>${esc(u.name)}</bdi></b><ul>${u.lessons.map(l => `<li><bdi>${esc(l.name)}</bdi></li>`).join('')}</ul></li>`).join('')}</ol>`
        : '<p class="fp-hint">لا توجد دروس في هذا الفصل الدراسي بعد. أضفها في «بنك الأسئلة».</p>';
      $('#ct-to-plan').disabled = !n;
    };
    const load = async () => {
      try { subject = (await ctx.call(`/profile/question-bank/subjects/${$('#ct-sub').value}`)).subject; } catch (err) { msg(err.message, true); subject = null; }
      const has = Object.keys(CFG.terms).find(k => subject && subject.terms[k].units.some(u => u.lessons.length));
      if (has && !subject.terms[$('#ct-term').value].units.some(u => u.lessons.length)) $('#ct-term').value = has;
      show();
    };
    $('#ct-sub').onchange = load; $('#ct-term').onchange = show;
    $('#ct-to-plan').onclick = () => {
      const t = $('#ct-term').value;
      const lessons = subject.terms[t].units.flatMap(u => u.lessons.map(l => ({title: l.name, unit: u.name})));
      sessionStorage.setItem('cp-handoff', JSON.stringify({subject: subject.name, stage: grade.name, term: CFG.terms[t], lessons}));
      location.href = '/#curriculum_planner';
    };
    await load();
  }

  // ================================================================ الألعاب التعليمية (everything on the teacher's screen)
  const GAMES = {honor: 'لوحة الشرف', points: 'نقاط الطلاب', quiz: 'مسابقة من البنك', tf: 'صح وخطأ السريعة', memory: 'بطاقات الذاكرة', bingo: 'بنغو', wheel: 'عجلة الحظ', teams: 'تحدي المجموعات'};
  const TONES = ['accent', 'second', 'third', 'fourth'];
  let stopper = null;  // stops a running timer or wheel when the teacher leaves the game
  const stop = () => { if (stopper) { try { stopper(); } catch (_) { /* gone */ } stopper = null; } };
  const FX = window.GameFX || {play() {}, muteBtn: () => '', bindMute() {}, burst() {}, confetti() {}, celebrate() {}, shake() {}, trophy: () => '', PALETTE: []};
  // the questions done, as dots in the board's head (none past 20)
  const dots = (i, n) => n > 1 && n <= 20 ? `<span class="ct-dots" aria-hidden="true">${Array.from({length: n}, (_, k) => `<i class="${k < i ? 'd' : k === i ? 'cur' : ''}"></i>`).join('')}</span>` : '';
  const fullBtn = () => `<span class="row gx-btns">${FX.muteBtn()}<button type="button" class="btn ghost sm ct-full" data-full>⛶ ملء الشاشة</button></span>`;
  function bindFull(stage) {
    FX.bindMute(stage);
    $$('[data-full]').forEach(b => {
      b.onclick = () => {
        if (document.fullscreenElement) document.exitFullscreen?.();
        else (stage.requestFullscreen || stage.webkitRequestFullscreen)?.call(stage);
      };
    });
  }
  async function presentToday() {
    try { return (await ctx.call(url(`/attendance?start=${today()}&end=${today()}`))).days[today()] || null; } catch (_) { return null; }
  }
  const teamsKey = () => `ct-teams-${grade.id}`;
  const loadTeams = () => { try { const t = JSON.parse(localStorage.getItem(teamsKey()) || 'null'); return t && Array.isArray(t.teams) ? t : null; } catch (_) { return null; } };
  // the points a team wins go, on «لوحة الشرف», to each of its members (sent a moment later, together)
  let awards = {}, awardTimer = null, awardGrade = null;
  function sendAwards() {
    clearTimeout(awardTimer); awardTimer = null;
    const a = awards, gid = awardGrade; awards = {};
    if (!gid || !Object.keys(a).length) return Promise.resolve();
    return fetch(`/profile/classes/${gid}/honor/award`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({awards: a}), keepalive: true}).catch(() => {});
  }
  window.addEventListener('pagehide', sendAwards);
  const memberIds = team => (team.ids && team.ids.length ? team.ids : (team.members || []).map(n => (roster.find(s => s.name === n) || {}).id)).filter(Boolean);
  function award(team, n) {
    if (!n || !grade) return;
    if (awardGrade && awardGrade !== grade.id) sendAwards();
    awardGrade = grade.id;
    memberIds(team).forEach(id => { awards[id] = (awards[id] || 0) + n; });
    clearTimeout(awardTimer); awardTimer = setTimeout(sendAwards, 1200);
  }
  // quiet: a reset, whose points are not taken away from the board
  const saveTeams = (t, quiet) => {
    if (!quiet) { const old = loadTeams(); if (old && old.teams.length === t.teams.length) t.teams.forEach((x, k) => award(x, x.score - (Number(old.teams[k].score) || 0))); }
    try { localStorage.setItem(teamsKey(), JSON.stringify(t)); } catch (_) { /* storage full */ }
  };

  const gameItems = () => [
      ['honor', 'ترتيب الطلاب هذا الفصل بنقاطهم في الصف والألعاب، على منصة تتويج، مع شهادات للأوائل وطباعة اللوحة', '<path d="M7 4.5h10v4a5 5 0 0 1-10 0z"/><path d="M7 6.5H4.5a2.5 2.5 0 0 0 3 3M17 6.5h2.5a2.5 2.5 0 0 1-3 3M12 13.5v3M8.5 19.5h7M9.5 16.5h5v3h-5z"/>'],
      ['points', 'تعطي الطالب نقاطًا على المشاركة والانضباط والواجب، وترتيب الصف على الشاشة', '<path d="M12 3.5l2.5 5.2 5.7.8-4.1 4 1 5.6L12 16.4l-5.1 2.7 1-5.6-4.1-4 5.7-.8z"/>'],
      ['quiz', 'أسئلة بنكك على الشاشة بمؤقت، وإظهار الإجابة، ونقاط للفرق', '<circle cx="12" cy="12" r="8.5"/><path d="M9.6 9.4a2.5 2.5 0 0 1 4.8.9c0 1.7-2.4 2.1-2.4 3.7M12 17h.01"/>'],
      ['tf', 'عبارات صح وخطأ من بنكك بمؤقت قصير، ونقطة للفريق الذي أجاب', '<path d="M4.5 12.5l3.5 3.5 6-7"/><path d="M14.5 14.5l5 5M19.5 14.5l-5 5"/>'],
      ['memory', 'بطاقات مقلوبة: طابق السؤال مع جوابه، والفرق تتناوب', '<rect x="3.5" y="4" width="7.5" height="10" rx="1.5"/><rect x="13" y="10" width="7.5" height="10" rx="1.5"/><path d="M7.2 7.5v3M15.5 13.5h2.5"/>'],
      ['bingo', 'بطاقات بنغو مختلفة لكل طالب تطبعها، وسحب الكلمات على الشاشة', '<rect x="3.5" y="3.5" width="17" height="17" rx="2"/><path d="M9.2 3.5v17M14.8 3.5v17M3.5 9.2h17M3.5 14.8h17"/><circle cx="12" cy="12" r="1.4"/>'],
      ['wheel', 'عجلة تدور وتختار طالبًا أو سؤالًا أو أي قائمة تكتبها', '<circle cx="12" cy="12" r="8.5"/><path d="M12 3.5v17M3.5 12h17M6 6l12 12M18 6L6 18"/><circle cx="12" cy="12" r="2"/>'],
      ['teams', 'قسّم الصف فرقًا تتنافس على النقاط طوال الحصة', '<circle cx="8" cy="8" r="2.5"/><circle cx="16" cy="8" r="2.5"/><path d="M3.5 18c.5-2.8 2.2-4.5 4.5-4.5s4 1.7 4.5 4.5M11.5 18c.5-2.8 2.2-4.5 4.5-4.5s4 1.7 4.5 4.5"/>'],
      ...((window.ClassGames && window.ClassGames.list) || []),  // the touch games of class_games.js
  ];
  // the games on three shelves; a game not named here goes on the last one
  const GAME_SHELVES = [
    ['نقاط الصف وتحفيزه', 'تُجمع نقاطها في لوحة الشرف.', ['honor', 'points', 'teams', 'wheel']],
    ['أسئلة من بنكك على الشاشة', 'تحتاج أسئلة في بنك هذا الصف.', ['quiz', 'tf', 'millionaire', 'memory', 'word', 'bingo']],
    ['سباقات الفرق باللمس', 'فريقان أو أكثر، وكل إجابة صحيحة تقدّم فريقها.', ['cars', 'tug', 'climb', 'fish', 'bubbles', 'moles', 'domino', 'puzzle']],
  ];
  const gameSvg = ico => `<svg class="ico" width="26" height="26" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ico}</svg>`;
  const lastKey = () => `ct-last-game-${grade.id}`;
  const getLast = () => { try { return localStorage.getItem(lastKey()) || ''; } catch (_) { return ''; } };
  const setLast = k => { try { localStorage.setItem(lastKey(), k); } catch (_) { return; } };
  function games() {
    const items = gameItems(), byKey = Object.fromEntries(items.map(x => [x[0], x]));
    const placed = new Set(GAME_SHELVES.flatMap(x => x[2]));
    const shelves = GAME_SHELVES.map(([t, n, ks], i) => [t, n, ks.filter(k => byKey[k]).concat(i === GAME_SHELVES.length - 1 ? items.map(x => x[0]).filter(k => !placed.has(k)) : [])]);
    const last = getLast();
    let ti = 0;
    box().innerHTML = shelves.map(([title, note, ks]) => `<section class="qb-shelf"><h3>${title}</h3><p class="muted qb-shelf-note">${note}</p><div class="qb-shelf-row">${ks.map(k => {
      const [, hint, ico] = byKey[k];
      return `<button type="button" class="qb-tool${k === last ? ' last' : ''}" style="--tc:var(--${TONES[ti++ % 4]})" data-goto="games-${k}">
        <span class="qb-hub-ico">${gameSvg(ico)}</span><span><b>${GAMES[k] || k}</b><small>${hint}</small>${k === last ? '<em class="qb-last">آخر ما لعبته</em>' : ''}</span></button>`;
    }).join('')}</div></section>`).join('');
    $$('[data-goto^="games-"]').forEach(b => b.addEventListener('click', () => setLast(b.dataset.goto.slice(6))));
  }

  // ---------------------------------------------------------------- لوحة الشرف
  async function gameHonor() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    await sendAwards();
    const d = await ctx.call(url('/honor'));
    const rows = d.rows, top = rows.filter(r => r.total > 0 && r.rank <= 3).slice(0, 3);
    const best = Math.max(1, ...rows.map(r => r.total));
    const term = d.term || 'هذا الفصل';
    const pts = n => n === 1 ? 'نقطة واحدة' : n === 2 ? 'نقطتان' : n >= 3 && n <= 10 ? `${n} نقاط` : `${n} نقطة`;
    const place = r => r ? `<div class="gx-place p${r.rank}"><span class="gx-crown" aria-hidden="true">${r.rank === 1 ? '👑' : r.rank === 2 ? '🥈' : '🥉'}</span>
        <span class="gx-avatar" aria-hidden="true">${esc([...r.name.trim()][0] || '')}</span><bdi class="gx-pname">${esc(r.name)}</bdi><b class="gx-pts">${pts(r.total)}</b>
        <div class="gx-step"><span>${r.rank}</span></div></div>` : '<div class="gx-place empty"></div>';
    const order = [top.find((r, k) => k === 1), top[0], top[2]];
    box().innerHTML = `
      <div class="ct-stage gx-honor" id="ct-stage">
        <div class="row between ct-stage-head"><b>لوحة الشرف — <bdi>${esc(term)}</bdi></b><div class="row">${fullBtn()}</div></div>
        ${top.length ? `<div class="gx-podium">${order.map(place).join('')}</div>`
          : '<p class="ct-picked gx-none">لا توجد نقاط بعد هذا الفصل. أعطِ نقاطًا في «نقاط الطلاب» أو العبوا بالفرق، وتظهر هنا.</p>'}
        <ol class="gx-ranks">${rows.map(r => `<li class="${r.total > 0 && r.rank <= 3 ? 'm' + r.rank : ''}" style="--w:${Math.max(0, r.total) / best * 100}%">
          <span class="gx-rank">${r.rank}</span><span class="gx-who"><bdi>${esc(r.name)}</bdi><small>الصف ${r.points} · الألعاب ${r.games}${r.notes ? ` · الملاحظات ${r.notes}` : ''}</small></span>
          <span class="gx-bar" aria-hidden="true"><i></i></span><b>${r.total}</b></li>`).join('')}</ol>
      </div>
      <div class="row ct-points-tools">
        <button type="button" class="btn" id="ct-h-cert">شهادات للأوائل</button>
        <button type="button" class="btn secondary" id="ct-h-pdf">طباعة اللوحة PDF</button>
        <button type="button" class="btn ghost" id="ct-h-term">بدء فصل جديد</button>
        <span class="muted">${d.since ? `منذ ${dayName(d.since)}. ` : ''}نقاط كل فريق في الألعاب تُضاف لأعضائه.</span>
      </div>
      <form class="inline-name hidden" id="ct-h-new"><label class="field">الفصل الجديد<select id="ct-h-name">${Object.values(CFG.terms).map(v => `<option>${esc(v)}</option>`).join('')}</select></label>
        <button type="submit" class="btn sm">ابدأ الفصل</button><button type="button" class="btn ghost sm" id="ct-h-cancel">إلغاء</button></form>
      ${d.past.length ? `<details class="ct-h-past"><summary>اللوحات السابقة (${d.past.length})</summary>${d.past.slice().reverse().map(b => `<div class="ct-h-old"><b><bdi>${esc(b.term || 'فصل سابق')}</bdi></b> <small class="muted">${b.since ? dayName(b.since) + ' – ' : ''}${b.until ? dayName(b.until) : ''}</small>
          <ol>${b.rows.filter(r => r.total > 0).slice(0, 10).map(r => `<li><bdi>${esc(r.name)}</bdi> <b>${r.total}</b></li>`).join('') || '<li class="muted">لا نقاط</li>'}</ol></div>`).join('')}</details>` : ''}`;
    bindFull($('#ct-stage'));
    if (top.length) { setTimeout(() => FX.celebrate($('#ct-stage')), 500); }
    $('#ct-h-cert').onclick = () => {
      if (!top.length) return msg('لا يوجد طالب لديه نقاط بعد.', true);
      const pick = rows.filter(r => r.total > 0 && r.rank <= 3).slice(0, 10).map(r => r.id);
      sessionStorage.setItem('ct-cert-pick', JSON.stringify({grade: grade.id, ids: pick, title: 'شهادة تميّز'}));
      window.dispatchEvent(new CustomEvent('qb-goto', {detail: 'certificates'}));
    };
    $('#ct-h-pdf').onclick = e => busy(e.currentTarget, () => download('/honor/file', {}, 'honor.pdf'));
    $('#ct-h-term').onclick = () => { $('#ct-h-new').classList.toggle('hidden'); $('#ct-h-name').focus(); };
    $('#ct-h-cancel').onclick = () => $('#ct-h-new').classList.add('hidden');
    $('#ct-h-new').onsubmit = async e => {
      e.preventDefault();
      const name = $('#ct-h-name').value;
      if (!await ctx.ask(`بدء «${name}»؟ تُحفظ اللوحة الحالية في «اللوحات السابقة»، ويبدأ كل الطلاب من الصفر في نقاط الصف ونقاط الألعاب والملاحظات.`, {title: 'فصل جديد؟', ok: 'ابدأ'})) return;
      try { await ctx.call(url('/honor/term'), {method: 'POST', json: {term: name}}); } catch (err) { return msg(err.message, true); }
      gameHonor();
    };
  }

  // ---------------------------------------------------------------- نقاط الطلاب
  async function gamePoints() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let data;
    try { data = await ctx.call(url('/points')); } catch (err) { msg(err.message, true); return; }
    let reason = data.reasons[0]?.id, undo = null, board = false;
    const savePoints = () => later(async () => { const b = await ctx.call(url('/points'), {method: 'PUT', json: data}); data.reasons.forEach((r, i) => { r.id = b.reasons[i].id; }); }, 500);
    const total = sid => Object.values(data.scores[sid] || {}).reduce((a, b) => a + b, 0);
    box().innerHTML = `
      <div class="ct-stage" id="ct-stage">
        <div class="row between ct-stage-head"><div class="row ct-reasons" id="ct-reasons" role="radiogroup" aria-label="سبب النقطة"></div>
          <div class="row">${fullBtn()}<button type="button" class="btn ghost sm" id="ct-board">الترتيب</button></div></div>
        <p class="muted ct-points-hint" id="ct-points-hint">اختر السبب ثم اضغط على الطالب.</p>
        <div class="ct-cards" id="ct-cards"></div>
      </div>
      <div class="row ct-points-tools">
        <button type="button" class="btn ghost sm" id="ct-undo" disabled>↶ تراجع</button>
        <button type="button" class="btn secondary sm" id="ct-reasons-edit">تعديل الأسباب</button>
        <button type="button" class="btn secondary sm" id="ct-top-cert">شهادات للأعلى نقاطًا</button>
        <button type="button" class="btn red sm" id="ct-reset">تصفير النقاط</button>
        <span class="muted" id="ct-since"></span>
      </div>
      <div id="ct-reason-editor" class="hidden"></div>`;
    const renderReasons = () => {
      if (!data.reasons.some(r => r.id === reason)) reason = data.reasons[0]?.id;
      $('#ct-reasons').innerHTML = data.reasons.map(r => `<button type="button" role="radio" aria-checked="${r.id === reason}" class="ct-reason${r.id === reason ? ' on' : ''}${r.value < 0 ? ' neg' : ''}" data-r="${esc(r.id)}">${esc(r.name)} <b dir="ltr">${r.value > 0 ? '+' : ''}${r.value}</b></button>`).join('');
      $$('[data-r]').forEach(b => { b.onclick = () => { reason = b.dataset.r; renderReasons(); }; });
    };
    const renderCards = () => {
      const list = board ? [...roster].sort((a, b) => total(b.id) - total(a.id)) : roster;
      let rank = 0, prev = null;
      $('#ct-cards').classList.toggle('board', board);
      $('#ct-cards').innerHTML = list.map((s, i) => {
        const t = total(s.id);
        if (t !== prev) { rank = i + 1; prev = t; }
        return `<button type="button" class="ct-card${board && rank <= 3 && t > 0 ? ' top' + rank : ''}" data-s="${esc(s.id)}" style="--tc:var(--${TONES[i % 4]})">
          ${board ? `<span class="ct-rank">${rank}</span>` : ''}<span class="ct-card-name"><bdi>${esc(s.name)}</bdi></span><b class="ct-card-pts">${t}</b></button>`;
      }).join('');
      $$('#ct-cards [data-s]').forEach(c => {
        c.onclick = () => {
          const r = data.reasons.find(x => x.id === reason);
          if (!r) return;
          const row = data.scores[c.dataset.s] = data.scores[c.dataset.s] || {};
          row[r.id] = (row[r.id] || 0) + r.value;
          undo = {sid: c.dataset.s, rid: r.id, v: r.value};
          $('#ct-undo').disabled = false;
          const name = roster.find(s => s.id === c.dataset.s)?.name;
          $('#ct-points-hint').textContent = `${r.name} (${r.value > 0 ? 'نقطة' : 'خصم'}${Math.abs(r.value) > 1 ? ' ×' + Math.abs(r.value) : ''}) لـ${name}`;
          renderCards(); savePoints();
          const el = box().querySelector(`#ct-cards [data-s="${c.dataset.s}"]`);
          el?.classList.add(r.value > 0 ? 'pop' : 'drop');
          FX.play(r.value > 0 ? 'right' : 'wrong');
          if (r.value > 0) FX.burst(el, {n: 26, power: 0.5});
        };
      });
      $('#ct-since').textContent = data.since ? `منذ ${dayName(data.since)}` : '';
    };
    $('#ct-board').onclick = () => { board = !board; $('#ct-board').textContent = board ? 'الأسماء بالترتيب الأصلي' : 'الترتيب'; renderCards(); };
    $('#ct-undo').onclick = () => {
      if (!undo) return;
      const row = data.scores[undo.sid] || {};
      row[undo.rid] = (row[undo.rid] || 0) - undo.v;
      if (!row[undo.rid]) delete row[undo.rid];
      undo = null; $('#ct-undo').disabled = true; $('#ct-points-hint').textContent = 'تم التراجع عن آخر نقطة.';
      renderCards(); savePoints();
    };
    $('#ct-reset').onclick = async () => {
      if (!await ctx.ask('تصفير نقاط جميع الطلاب والبدء من اليوم؟ لا يمكن التراجع.', {title: 'تصفير النقاط؟', ok: 'تصفير', danger: true})) return;
      data.scores = {}; data.since = today(); undo = null; $('#ct-undo').disabled = true;
      renderCards(); savePoints();
    };
    $('#ct-top-cert').onclick = () => {
      const top = [...roster].filter(s => total(s.id) > 0).sort((a, b) => total(b.id) - total(a.id));
      if (!top.length) return msg('لا يوجد طالب لديه نقاط بعد.', true);
      const cut = top.length > 3 ? total(top[2].id) : 0;
      const pick = top.filter(s => total(s.id) >= Math.max(cut, 1)).slice(0, 10).map(s => s.id);
      sessionStorage.setItem('ct-cert-pick', JSON.stringify({grade: grade.id, ids: pick, title: 'شهادة تميّز'}));
      window.dispatchEvent(new CustomEvent('qb-goto', {detail: 'certificates'}));
      };
    $('#ct-reasons-edit').onclick = () => {
      const ed = $('#ct-reason-editor');
      if (!ed.classList.contains('hidden')) { ed.classList.add('hidden'); return; }
      const draw = () => {
        ed.innerHTML = `<h3>أسباب النقاط</h3><ol class="ct-reason-list">${data.reasons.map((r, i) => `<li data-i="${i}">
            <input type="text" maxlength="30" value="${esc(r.name)}" aria-label="السبب">
            <select aria-label="قيمته">${[5, 4, 3, 2, 1, -1, -2, -3, -4, -5].map(v => `<option value="${v}"${v === r.value ? ' selected' : ''}>${v > 0 ? '+' : ''}${v}</option>`).join('')}</select>
            <button type="button" class="icon-btn" data-del aria-label="حذف السبب">×</button></li>`).join('')}</ol>
          ${data.reasons.length < 12 ? '<button type="button" class="btn secondary sm" id="ct-reason-add">+ سبب</button>' : ''}
          <p class="hint">حذف سبب يحذف نقاطه من مجموع الطلاب.</p>`;
        ed.querySelectorAll('li').forEach(li => {
          const r = data.reasons[Number(li.dataset.i)];
          li.querySelector('input').oninput = e => { r.name = e.target.value; renderReasons(); savePoints(); };
          li.querySelector('select').onchange = e => { r.value = Number(e.target.value); renderReasons(); savePoints(); };
          li.querySelector('[data-del]').onclick = async () => {
            if (data.reasons.length < 2) return msg('أبقِ سببًا واحدًا على الأقل.', true);
            if (!await ctx.ask(`حذف «${r.name}» ونقاطه؟`, {title: 'حذف السبب؟', ok: 'حذف', danger: true})) return;
            data.reasons = data.reasons.filter(x => x !== r);
            Object.values(data.scores).forEach(row => { delete row[r.id]; });
            draw(); renderReasons(); renderCards(); savePoints();
          };
        });
        const add = ed.querySelector('#ct-reason-add');
        if (add) add.onclick = () => { data.reasons.push({id: rid(), name: 'سبب جديد', value: 1}); draw(); renderReasons(); savePoints(); ed.querySelector('li:last-child input')?.select(); };
      };
      ed.classList.remove('hidden'); draw();
    };
    bindFull($('#ct-stage'));
    renderReasons(); renderCards();
  }

  // ---------------------------------------------------------------- تحدي المجموعات
  async function gameTeams() {
    const present = await presentToday();
    const draw = () => {
      const t = loadTeams();
      if (!t) return setup();
      const best = Math.max(...t.teams.map(x => x.score));
      box().innerHTML = `
        <div class="ct-stage" id="ct-stage">
          <div class="row between ct-stage-head"><b>${esc(t.title || 'تحدي المجموعات')}</b><div class="row">${fullBtn()}</div></div>
          <div class="ct-teams ct-teams-end" style="--n:${Math.min(t.teams.length, 4)}">${t.teams.map((x, i) => `<div class="ct-team${x.score === best && best > 0 ? ' lead' : ''}" style="--tc:var(--${TONES[i % 4]})" data-t="${i}">
              <input class="ct-team-name" value="${esc(x.name)}" maxlength="30" aria-label="اسم الفريق">
              <b class="ct-team-score" aria-live="polite">${x.score}</b>
              <div class="row ct-team-btns"><button type="button" class="btn" data-add="1" dir="ltr">+1</button><button type="button" class="btn secondary" data-add="3" dir="ltr">+3</button><button type="button" class="btn ghost" data-add="-1" dir="ltr">−1</button></div>
              ${x.members.length ? `<details><summary>الأعضاء (${x.members.length})</summary><ol>${x.members.map(m => `<li><bdi>${esc(m)}</bdi></li>`).join('')}</ol></details>` : ''}
            </div>`).join('')}</div>
        </div>
        <div class="row ct-points-tools"><button type="button" class="btn secondary sm" id="ct-zero">تصفير النتائج</button><button type="button" class="btn red sm" id="ct-new">تحدٍّ جديد</button>
          <span class="muted">الفرق محفوظة على هذا الجهاز وتستخدمها كل الألعاب. ${t.teams.some(x => memberIds(x).length) ? 'نقاط كل فريق تُضاف لأعضائه في «لوحة الشرف».' : 'هذه فرق بلا أعضاء، فلا تُحتسب نقاطها في «لوحة الشرف»؛ وزّع الطلاب في تحدٍّ جديد لتُحتسب.'}</span></div>`;
      $$('.ct-team').forEach(el => {
        const x = t.teams[Number(el.dataset.t)];
        el.querySelector('.ct-team-name').oninput = e => { x.name = e.target.value.slice(0, 30) || x.name; saveTeams(t); };
        el.querySelectorAll('[data-add]').forEach(b => { b.onclick = () => { const n = Number(b.dataset.add); x.score += n; saveTeams(t); draw(); const card = box().querySelector(`[data-t="${el.dataset.t}"]`); card?.classList.add(n > 0 ? 'pop' : 'drop'); FX.play(n > 0 ? (n > 1 ? 'right' : 'pop') : 'wrong'); if (n > 1) FX.burst(card); }; });
      });
      $('#ct-zero').onclick = () => { t.teams.forEach(x => { x.score = 0; }); saveTeams(t, true); draw(); };
      $('#ct-new').onclick = async () => { if (!await ctx.ask('إنهاء التحدي الحالي وتكوين فرق جديدة؟', {title: 'تحدٍّ جديد؟', ok: 'نعم'})) return; localStorage.removeItem(teamsKey()); setup(); };
      bindFull($('#ct-stage'));
    };
    const setup = () => {
      box().innerHTML = `
        <div class="ct-range">
          <label class="field">عدد الفرق<select id="ct-n">${[2, 3, 4, 5, 6, 7, 8].map(n => `<option${n === 4 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
          <label class="field">الأعضاء<select id="ct-fill">${roster.length ? '<option value="auto">توزيع الطلاب عشوائيًا</option>' : ''}<option value="none">فرق بأسماء فقط</option></select></label>
        </div>
        ${roster.length ? `<label class="check-row ct-present"><input type="checkbox" id="ct-only"${present ? ' checked' : ' disabled'}> الحاضرون اليوم فقط ${present ? '' : '<small class="muted">(لم يُحضَّر اليوم بعد)</small>'}</label>` : ''}
        <button type="button" class="btn" id="ct-start">ابدأ التحدي</button>`;
      $('#ct-start').onclick = () => {
        const n = Number($('#ct-n').value);
        const pool = roster.filter(s => !($('#ct-only')?.checked && present) || ['p', 'l'].includes(present[s.id]));
        const teams = Array.from({length: n}, (_, i) => ({name: `الفريق ${i + 1}`, score: 0, members: [], ids: []}));
        if ($('#ct-fill').value === 'auto') shuffle(pool).forEach((s, i) => { teams[i % n].members.push(s.name); teams[i % n].ids.push(s.id); });
        saveTeams({teams, at: today()}); FX.play('whoosh'); draw();
      };
    };
    draw();
  }

  // ---------------------------------------------------------------- عجلة الحظ
  async function gameWheel() {
    const present = await presentToday();
    box().innerHTML = `
      <div class="ct-wheel-wrap">
        <div class="ct-stage ct-wheel-stage" id="ct-stage">
          <div class="row between ct-stage-head"><b id="ct-wheel-count"></b>${fullBtn()}</div>
          <div class="ct-wheel-box"><span class="ct-pointer" aria-hidden="true">▼</span><canvas id="ct-wheel" width="520" height="520" role="img" aria-label="عجلة الحظ"></canvas></div>
          <div class="ct-picked" id="ct-wheel-out" aria-live="polite">—</div>
          <div class="row ct-wheel-btns"><button type="button" class="btn" id="ct-spin">أدر العجلة</button></div>
        </div>
        <div class="ct-wheel-side">
          <label class="field">في العجلة<select id="ct-src">${roster.length ? '<option value="students">طلاب الصف</option>' : ''}<option value="list">قائمة أكتبها</option></select></label>
          ${roster.length ? `<label class="check-row"><input type="checkbox" id="ct-only"${present ? ' checked' : ' disabled'}> الحاضرون اليوم فقط</label>` : ''}
          <label class="check-row"><input type="checkbox" id="ct-drop" checked> احذف الفائز من العجلة بعد اختياره</label>
          <label class="field hidden" id="ct-list-f">كل سطر خانة في العجلة<textarea id="ct-list" rows="7" placeholder="سؤال 1&#10;سؤال 2&#10;جائزة"></textarea></label>
          <button type="button" class="btn ghost sm" id="ct-refill">أعد كل الأسماء</button>
        </div>
      </div>`;
    const cv = $('#ct-wheel'), g = cv.getContext('2d');
    const colors = FX.PALETTE.length ? FX.PALETTE : TONES.map(t => getComputedStyle(document.documentElement).getPropertyValue(`--${t}`).trim() || '#164E3B');
    let lastSlice = -1;
    let items = [], angle = 0, spinning = false, raf = null;
    const source = () => {
      if ($('#ct-src').value === 'list') return $('#ct-list').value.split('\n').map(x => x.trim()).filter(Boolean).slice(0, 80);
      return roster.filter(s => !($('#ct-only')?.checked && present) || ['p', 'l'].includes(present[s.id])).map(s => s.name);
    };
    const refill = () => { items = source(); draw(); };
    function draw() {
      if (!cv.isConnected) return;
      const n = items.length, R = cv.width / 2;
      g.clearRect(0, 0, cv.width, cv.height);
      $('#ct-wheel-count').textContent = n ? `في العجلة: ${n}` : 'العجلة فارغة';
      $('#ct-spin').disabled = !n || spinning;
      if (!n) { g.fillStyle = '#ddd'; g.beginPath(); g.arc(R, R, R - 4, 0, 2 * Math.PI); g.fill(); return; }
      const step = 2 * Math.PI / n;
      for (let i = 0; i < n; i++) {
        const a0 = angle + i * step - Math.PI / 2;
        g.beginPath(); g.moveTo(R, R); g.arc(R, R, R - 4, a0, a0 + step); g.closePath();
        const grad = g.createRadialGradient(R, R, R * 0.12, R, R, R);
        const c = colors[(n % colors.length === 1 && i === n - 1 && n > 1) ? (i + 1) % colors.length : i % colors.length];
        grad.addColorStop(0, '#ffffff'); grad.addColorStop(0.18, c); grad.addColorStop(1, c);
        g.fillStyle = grad; g.fill();
        g.strokeStyle = 'rgba(255,255,255,.9)'; g.lineWidth = 3; g.stroke();
        // names on the left half are turned the other way, so no name reads upside down
        const mid = a0 + step / 2, flip = Math.cos(mid) < 0;
        g.save(); g.translate(R, R); g.rotate(flip ? mid + Math.PI : mid); g.direction = 'rtl'; g.textAlign = flip ? 'left' : 'right'; g.fillStyle = '#fff';
        const fs = Math.max(11, Math.min(24, 300 / n + 8));
        g.font = `800 ${fs}px ${getComputedStyle(document.body).fontFamily}`;
        g.shadowColor = 'rgba(0,0,0,.35)'; g.shadowBlur = 3; g.shadowOffsetY = 1;
        let label = items[i]; const maxW = R - 40;
        while (g.measureText(label).width > maxW && label.length > 3) label = label.slice(0, -2);
        if (label !== items[i]) label += '…';
        g.fillText(label, flip ? -(R - 18) : R - 18, fs / 3); g.restore();
      }
      // the rim with its lights, and the hub
      g.beginPath(); g.arc(R, R, R - 6, 0, 2 * Math.PI); g.lineWidth = 10; g.strokeStyle = '#FFC21A'; g.stroke();
      for (let k = 0; k < 24; k++) { const a = k / 24 * 2 * Math.PI + angle; g.beginPath(); g.arc(R + Math.cos(a) * (R - 6), R + Math.sin(a) * (R - 6), 3.6, 0, 2 * Math.PI); g.fillStyle = k % 2 ? '#fff' : '#FFF3B0'; g.fill(); }
      const hub = g.createRadialGradient(R - 8, R - 8, 4, R, R, 34);
      hub.addColorStop(0, '#FFF6C9'); hub.addColorStop(0.6, '#FFC21A'); hub.addColorStop(1, '#D98A00');
      g.beginPath(); g.arc(R, R, 32, 0, 2 * Math.PI); g.fillStyle = hub; g.fill(); g.lineWidth = 4; g.strokeStyle = '#fff'; g.stroke();
      // a tick each time a slice passes the pointer
      const at = Math.floor((((-angle) % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI) / step);
      if (spinning && at !== lastSlice) FX.play('tick');
      lastSlice = at;
    }
    $('#ct-spin').onclick = () => {
      if (spinning || !items.length) return;
      spinning = true; $('#ct-spin').disabled = true; $('#ct-wheel-out').classList.add('rolling'); $('#ct-wheel-out').textContent = '…';
      const n = items.length, step = 2 * Math.PI / n, win = Math.floor(Math.random() * n);
      // the pointer is at the top: the winning slice's middle ends there
      const target = -(win * step + step / 2) + (Math.random() - 0.5) * step * 0.6;
      const quiet = matchMedia('(prefers-reduced-motion: reduce)').matches;
      const start = angle, turns = quiet ? 0 : 6, end = target + 2 * Math.PI * (Math.ceil((start - target) / (2 * Math.PI)) + turns);
      const t0 = performance.now(), dur = quiet ? 1 : 4200;
      const tick = now => {
        const k = Math.min(1, (now - t0) / dur), e = 1 - Math.pow(1 - k, 4);
        angle = start + (end - start) * e; draw();
        if (k < 1) { raf = requestAnimationFrame(tick); return; }
        angle = ((angle % (2 * Math.PI)) + 2 * Math.PI) % (2 * Math.PI);
        spinning = false;
        $('#ct-wheel-out').textContent = items[win]; $('#ct-wheel-out').classList.remove('rolling');
        FX.play('win'); FX.confetti($('#ct-stage'), {n: 110, y: 0.4});
        if ($('#ct-drop').checked) setTimeout(() => { if (!spinning) { items.splice(win, 1); draw(); } }, 1400);
        else draw();
      };
      raf = requestAnimationFrame(tick);
    };
    stopper = () => cancelAnimationFrame(raf);
    $('#ct-src').onchange = () => { $('#ct-list-f').classList.toggle('hidden', $('#ct-src').value !== 'list'); if ($('#ct-only')) $('#ct-only').closest('label').classList.toggle('hidden', $('#ct-src').value === 'list'); refill(); };
    $('#ct-list').oninput = () => { if (!spinning) refill(); };
    if ($('#ct-only')) $('#ct-only').onchange = refill;
    $('#ct-refill').onclick = refill;
    if (!roster.length) $('#ct-list-f').classList.remove('hidden');
    bindFull($('#ct-stage'));
    refill();
  }

  // ---------------------------------------------------------------- مسابقة من البنك
  async function gameQuiz() {
    const subs = grade.subjects || [];
    if (!subs.length) {
      box().innerHTML = '<div class="ct-empty"><p>أضف مادة وأسئلتها في «بنك الأسئلة» أولًا، ثم العب بها هنا.</p><button type="button" class="btn" data-goto="bank">افتح بنك الأسئلة</button></div>';
      return;
    }
    let subject = null;
    box().innerHTML = `
      <div class="ct-range">
        <label class="field">المادة<select id="ct-sub">${subs.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label>
        <label class="field">الفصل الدراسي<select id="ct-term">${Object.entries(CFG.terms).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
        <label class="field">الوحدة<select id="ct-unit"></select></label>
        <label class="field">عدد الأسئلة<input type="number" id="ct-count" min="1" max="50" value="10"></label>
        <label class="field">وقت كل سؤال<select id="ct-secs"><option value="0">بلا مؤقت</option><option value="15">15 ثانية</option><option value="30" selected>30 ثانية</option><option value="45">45 ثانية</option><option value="60">دقيقة</option><option value="120">دقيقتان</option></select></label>
      </div>
      <div class="row ct-kinds">${Object.entries(CFG.kinds).map(([k, v]) => `<label class="check-row"><input type="checkbox" value="${k}"${k !== 'essay' ? ' checked' : ''}> ${esc(v)}</label>`).join('')}</div>
      <p class="muted" id="ct-have"></p>
      <div class="row"><button type="button" class="btn" id="ct-play" disabled>ابدأ المسابقة</button><span class="muted" id="ct-teams-note"></span></div>`;
    const units = () => subject ? subject.terms[$('#ct-term').value].units : [];
    const usable = q => q.text && (q.kind !== 'mcq' || (q.choices || []).filter(Boolean).length >= 2);
    const pool = () => {
      const kinds = new Set($$('.ct-kinds input:checked').map(c => c.value)), u = $('#ct-unit').value;
      return units().filter(x => !u || x.id === u).flatMap(x => x.lessons.flatMap(l => l.questions)).filter(q => kinds.has(q.kind) && usable(q));
    };
    const have = () => {
      const n = pool().length;
      $('#ct-have').textContent = !n ? 'لا توجد أسئلة بهذه الاختيارات.' : n === 1 ? 'متاح سؤال واحد.' : n === 2 ? 'متاح سؤالان.' : `متاح ${n} ${n <= 10 ? 'أسئلة' : 'سؤالًا'}.`;
      $('#ct-play').disabled = !n;
    };
    const fillUnits = () => {
      $('#ct-unit').innerHTML = '<option value="">كل الوحدات</option>' + units().filter(u => u.lessons.some(l => l.questions.length)).map(u => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('');
      have();
    };
    const load = async () => {
      try { subject = (await ctx.call(`/profile/question-bank/subjects/${$('#ct-sub').value}`)).subject; } catch (err) { msg(err.message, true); subject = null; }
      const k = Object.keys(CFG.terms).find(t => subject && subject.terms[t].units.some(u => u.lessons.some(l => l.questions.length)));
      if (k) $('#ct-term').value = k;
      fillUnits();
    };
    $('#ct-sub').onchange = load; $('#ct-term').onchange = fillUnits; $('#ct-unit').onchange = have;
    $$('.ct-kinds input').forEach(c => { c.onchange = have; });
    const t = loadTeams();
    $('#ct-teams-note').textContent = t ? `تُحتسب النقاط لفرق «تحدي المجموعات» (${t.teams.length}).` : 'لتحتسب نقاطًا للفرق كوّنها أولًا في «تحدي المجموعات».';
    $('#ct-play').onclick = () => play(shuffle(pool()).slice(0, Math.max(1, Math.min(50, Number($('#ct-count').value) || 10))), Number($('#ct-secs').value));
    await load();

    function play(qs, secs) {
      let i = 0, shown = false, timer = null, left = 0;
      const LET = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
      const teams = loadTeams();
      const one = () => {
        clearInterval(timer); shown = false;
        const q = qs[i];
        const choices = q.kind === 'mcq' ? q.choices.map((c, k) => [c, k]).filter(([c]) => c) : q.kind === 'tf' ? [['صح', true], ['خطأ', false]] : [];
        box().innerHTML = `
          <div class="ct-stage ct-quiz ct-board" id="ct-stage">
            <div class="row between ct-stage-head"><b>سؤال ${i + 1} <small>من ${qs.length}</small></b>${dots(i, qs.length)}<div class="row"><span class="ct-timer" id="ct-timer"></span>${fullBtn()}</div></div>
            ${secs ? '<div class="ct-timebar"><i id="ct-timebar"></i></div>' : ''}
            <div class="ct-q-kind">${esc(CFG.kinds[q.kind])}</div>
            <div class="ct-q-text"><bdi>${show(q.text)}</bdi></div>
            ${choices.length ? `<ol class="ct-choices${q.kind === 'tf' ? ' tf' : ''}">${choices.map(([c, v], k) => `<li style="--tc:var(--${TONES[k % 4]})" data-v="${String(v)}"><button type="button" class="ct-choice"><span>${q.kind === 'tf' ? '' : LET[k]}</span><bdi>${show(c)}</bdi></button></li>`).join('')}</ol><div class="ct-verdict" id="ct-verdict" aria-live="polite"></div>`
              : `<div class="ct-essay-answer hidden" id="ct-essay">${q.answer ? `<b>الإجابة النموذجية:</b> <bdi>${esc(q.answer)}</bdi>` : 'لا توجد إجابة نموذجية لهذا السؤال.'}</div>`}
            <div class="row ct-quiz-btns"><button type="button" class="btn" id="ct-show">إظهار الإجابة</button><button type="button" class="btn secondary" id="ct-next">${i + 1 < qs.length ? 'السؤال التالي ←' : 'النتيجة'}</button></div>
            ${teams ? `<div class="ct-quiz-teams" id="ct-quiz-teams" style="--n:${Math.min(teams.teams.length, 4)}">${teams.teams.map((x, k) => `<button type="button" class="ct-qteam" style="--tc:var(--${TONES[k % 4]})" data-k="${k}"><bdi>${esc(x.name)}</bdi> <b>${x.score}</b></button>`).join('')}<small class="muted">اضغط الفريق الذي أجاب صحيحًا (+1)</small></div>` : ''}
          </div>`;
        bindFull($('#ct-stage'));
        $('#ct-show').onclick = () => reveal();
        // on a smart board a student touches the choice: right turns green, a wrong one red with the right one shown
        $$('.ct-choices li').forEach(li => { li.querySelector('.ct-choice').onclick = () => reveal(li.dataset.v); });
        $('#ct-next').onclick = () => { clearInterval(timer); i += 1; if (i < qs.length) one(); else end(); };
        $$('.ct-qteam').forEach(b => {
          b.onclick = () => { const x = teams.teams[Number(b.dataset.k)]; x.score += 1; saveTeams(teams); b.querySelector('b').textContent = x.score; b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop'); };
        });
        if (secs) {
          left = secs;
          const show = () => { $('#ct-timer').textContent = `${left} ث`; $('#ct-timer').style.setProperty('--p', `${100 * left / secs}%`); const bar = $('#ct-timebar'); if (bar) bar.style.width = `${100 * left / secs}%`; $('#ct-timer').classList.toggle('low', left <= 5); };
          show();
          timer = setInterval(() => { left -= 1; show(); if (left <= 0) { clearInterval(timer); $('#ct-timer').textContent = 'انتهى الوقت'; } }, 1000);
          stopper = () => clearInterval(timer);
        }
      };
      const reveal = picked => {
        if (shown) return; shown = true; clearInterval(timer);
        const q = qs[i];
        if (q.kind === 'essay') { $('#ct-essay').classList.remove('hidden'); return; }
        const right = q.kind === 'mcq' ? String(q.answer) : q.answer === true ? 'true' : q.answer === false ? 'false' : null;
        $$('.ct-choices li').forEach(li => { li.classList.add(li.dataset.v === right ? 'right' : li.dataset.v === picked ? 'wrong' : 'dim'); li.querySelector('.ct-choice').disabled = true; });
        if (picked !== undefined && right !== null) {
          const v = $('#ct-verdict');
          v.textContent = picked === right ? 'إجابة صحيحة!' : 'إجابة خاطئة';
          v.className = 'ct-verdict ' + (picked === right ? 'yes' : 'no');
          FX.play(picked === right ? 'right' : 'wrong');
          if (picked === right) FX.burst($(`.ct-choices li[data-v="${right}"]`)); else FX.shake($(`.ct-choices li[data-v="${picked}"]`));
        }
        if (right === null || right === 'null') $('#ct-show').insertAdjacentHTML('afterend', '<span class="muted">لم تُحدَّد الإجابة الصحيحة في البنك.</span>');
      };
      const end = () => results('انتهت المسابقة', `أحسنتم! ${qs.length === 1 ? 'سؤال واحد' : `${qs.length} ${qs.length <= 10 ? 'أسئلة' : 'سؤالًا'}`}`, gameQuiz, 'مسابقة جديدة');
      one();
    }
  }


  // ---------------------------------------------------------------- shared by صح وخطأ، بطاقات الذاكرة، بنغو
  // the selects for a subject of the grade, a term and a unit; pool(filter) gives the questions chosen
  async function bankPicker(el, onChange) {
    const subs = grade.subjects || [];
    if (!subs.length) { el.innerHTML = '<p class="muted">لا توجد مواد في «بنك الأسئلة» لهذا الصف بعد.</p>'; return {pool: () => [], ready: false}; }
    el.innerHTML = `<div class="ct-range">
        <label class="field">المادة<select data-p="sub">${subs.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></label>
        <label class="field">الفصل الدراسي<select data-p="term">${Object.entries(CFG.terms).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
        <label class="field">الوحدة<select data-p="unit"></select></label></div>`;
    const q = k => el.querySelector(`[data-p="${k}"]`);
    let subject = null;
    const units = () => subject ? subject.terms[q('term').value].units : [];
    const fill = () => {
      q('unit').innerHTML = '<option value="">كل الوحدات</option>' + units().filter(u => u.lessons.some(l => l.questions.length)).map(u => `<option value="${esc(u.id)}">${esc(u.name)}</option>`).join('');
      onChange();
    };
    const load = async () => {
      try { subject = (await ctx.call(`/profile/question-bank/subjects/${q('sub').value}`)).subject; } catch (err) { msg(err.message, true); subject = null; }
      const k = Object.keys(CFG.terms).find(t => subject && subject.terms[t].units.some(u => u.lessons.some(l => l.questions.length)));
      if (k) q('term').value = k;
      fill();
    };
    q('sub').onchange = load; q('term').onchange = fill; q('unit').onchange = onChange;
    await load();
    return {ready: true, pool: test => {
      const u = q('unit').value;
      return units().filter(x => !u || x.id === u).flatMap(x => x.lessons.flatMap(l => l.questions.map(q => Object.assign({}, q, {lesson: l.name})))).filter(test);
    }};
  }
  const rightText = q => q.kind === 'mcq' && Number.isInteger(q.answer) ? (q.choices[q.answer] || '').trim() : '';
  // the teams of «تحدي المجموعات» as buttons: a click gives the team a point
  function teamButtons(where, hint) {
    const t = loadTeams();
    if (!t) return null;
    where.innerHTML = `<div class="ct-quiz-teams" style="--n:${Math.min(t.teams.length, 4)}">${t.teams.map((x, k) => `<button type="button" class="ct-qteam" style="--tc:var(--${TONES[k % 4]})" data-k="${k}"><bdi>${esc(x.name)}</bdi> <b>${x.score}</b></button>`).join('')}<small class="muted">${esc(hint)}</small></div>`;
    const add = (k, n = 1) => {
      const x = t.teams[k]; x.score += n; saveTeams(t);
      const b = where.querySelector(`[data-k="${k}"]`);
      if (b) { b.querySelector('b').textContent = x.score; b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop'); }
      FX.play('pop');
    };
    where.querySelectorAll('[data-k]').forEach(b => { b.onclick = () => add(Number(b.dataset.k)); });
    return {teams: t.teams, add};
  }
  const teamsNote = () => { const t = loadTeams(); return t ? `تُحتسب النقاط لفرق «تحدي المجموعات» (${t.teams.length}).` : 'لتحتسب نقاطًا للفرق كوّنها أولًا في «تحدي المجموعات».'; };
  const qCount = n => n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : `${n} ${n <= 10 ? 'أسئلة' : 'سؤالًا'}`;

  // ---------------------------------------------------------------- صح وخطأ السريعة
  async function gameTf() {
    box().innerHTML = `<div id="ct-pick-bank"></div>
      <div class="ct-range">
        <label class="field">عدد العبارات<input type="number" id="ct-count" min="1" max="50" value="10"></label>
        <label class="field">وقت كل عبارة<select id="ct-secs"><option value="5">5 ثوانٍ</option><option value="10" selected>10 ثوانٍ</option><option value="15">15 ثانية</option><option value="20">20 ثانية</option><option value="0">بلا مؤقت</option></select></label>
      </div>
      <p class="muted" id="ct-have"></p>
      <div class="row"><button type="button" class="btn" id="ct-play" disabled>ابدأ</button><span class="muted">${esc(teamsNote())}</span></div>`;
    const usable = q => q.kind === 'tf' && q.text && typeof q.answer === 'boolean';
    let picker;
    const have = () => {
      const n = picker ? picker.pool(usable).length : 0;
      $('#ct-have').textContent = n ? `متاح ${n === 1 ? 'عبارة واحدة' : n === 2 ? 'عبارتان' : `${n} ${n <= 10 ? 'عبارات' : 'عبارة'}`} صح وخطأ.` : 'لا توجد أسئلة صح وخطأ (بإجابة محددة) بهذه الاختيارات. أضفها في «بنك الأسئلة».';
      $('#ct-play').disabled = !n;
    };
    picker = await bankPicker($('#ct-pick-bank'), have);
    have();
    $('#ct-play').onclick = () => play(shuffle(picker.pool(usable)).slice(0, Math.max(1, Math.min(50, Number($('#ct-count').value) || 10))), Number($('#ct-secs').value));

    function play(qs, secs) {
      let i = 0, timer = null, shown = false;
      const one = () => {
        clearInterval(timer); shown = false;
        const q = qs[i];
        box().innerHTML = `
          <div class="ct-stage ct-quiz ct-tf ct-board" id="ct-stage">
            <div class="row between ct-stage-head"><b>عبارة ${i + 1} <small>من ${qs.length}</small></b>${dots(i, qs.length)}<div class="row"><span class="ct-timer" id="ct-timer"></span>${fullBtn()}</div></div>
            ${secs ? '<div class="ct-timebar"><i id="ct-timebar"></i></div>' : ''}
            <div class="ct-q-text ct-tf-text"><bdi>${show(q.text)}</bdi></div>
            <div class="ct-tf-pick"><button type="button" class="ct-tf-btn yes" data-tf="true">صح</button><button type="button" class="ct-tf-btn no" data-tf="false">خطأ</button></div>
            <div class="ct-tf-answer" id="ct-tf-answer" aria-live="polite"></div>
            <div class="row ct-quiz-btns ct-center"><button type="button" class="btn ghost" id="ct-show">إظهار الإجابة</button><button type="button" class="btn secondary" id="ct-next">${i + 1 < qs.length ? 'التالية ←' : 'النتيجة'}</button></div>
            <div id="ct-teams-bar"></div>
          </div>`;
        bindFull($('#ct-stage'));
        teamButtons($('#ct-teams-bar'), 'اضغط الفريق الذي أجاب صحيحًا (+1)');
        const reveal = picked => {
          if (shown) return; shown = true; clearInterval(timer);
          const el = $('#ct-tf-answer');
          $$('[data-tf]').forEach(b => { b.disabled = true; b.classList.add(b.dataset.tf === String(q.answer) ? 'right' : 'dim'); if (b.dataset.tf === picked && picked !== String(q.answer)) b.classList.add('wrong'); });
          if (picked === undefined) { el.textContent = `الإجابة: ${q.answer ? 'صح' : 'خطأ'}`; el.className = 'ct-tf-answer ' + (q.answer ? 'yes' : 'no'); }
          else {
            const good = picked === String(q.answer); el.textContent = good ? 'إجابة صحيحة!' : `إجابة خاطئة — الصحيح: ${q.answer ? 'صح' : 'خطأ'}`; el.className = 'ct-tf-answer ' + (good ? 'yes' : 'no');
            FX.play(good ? 'right' : 'wrong');
            const b = $(`[data-tf="${picked}"]`);
            if (good) FX.burst(b); else FX.shake(b);
          }
        };
        $('#ct-show').onclick = () => reveal();
        $$('[data-tf]').forEach(b => { b.onclick = () => reveal(b.dataset.tf); });
        $('#ct-next').onclick = () => { clearInterval(timer); i += 1; if (i < qs.length) one(); else end(); };
        if (secs) {
          let left = secs;
          const show = () => { $('#ct-timer').textContent = `${left} ث`; $('#ct-timer').style.setProperty('--p', `${100 * left / secs}%`); $('#ct-timebar').style.width = `${100 * left / secs}%`; $('#ct-timer').classList.toggle('low', left <= 3); };
          show();
          timer = setInterval(() => { left -= 1; show(); if (left > 0 && left <= 3) FX.play('tick'); if (left <= 0) { FX.play('wrong'); reveal(); $('#ct-timer').textContent = 'انتهى الوقت'; } }, 1000);
          stopper = () => clearInterval(timer);
        }
      };
      const end = () => results('انتهت جولة صح وخطأ', `أحسنتم! ${qs.length === 1 ? 'عبارة واحدة' : `${qs.length} ${qs.length <= 10 ? 'عبارات' : 'عبارة'}`}`, gameTf);
      one();
    }
  }
  // the end of a round: the teams in even columns, the button centred below them
  function results(title, plain, again, label = 'جولة جديدة') {
    const tm = loadTeams();
    const best = tm ? Math.max(...tm.teams.map(x => x.score)) : 0;
    const ranked = tm ? tm.teams.map((x, k) => ({...x, k})).sort((a, b) => b.score - a.score) : [];
    const leaders = ranked.filter(x => x.score === best && best > 0);
    const won = !tm ? '' : leaders.length === 1 ? `<bdi>${esc(leaders[0].name)}</bdi> فاز!` : leaders.length > 1 ? 'تعادل في الصدارة!' : 'لا نقاط في هذه الجولة';
    const PLACE = ['الأول', 'الثاني', 'الثالث'];
    const step = (x, r) => x ? `<div class="ct-pod-pl p${r + 1}" style="--tc:var(--${TONES[x.k % 4]});--h:${Math.round(best ? 46 + 94 * Math.max(0, x.score) / best : 46)}px"><b class="ct-pod-nm"><bdi>${esc(x.name)}</bdi>${x.score === best && best > 0 ? ' 👑' : ''}</b><span class="ct-pod-st">${x.score}</span><small>${PLACE[r]}</small></div>` : '';
    box().innerHTML = `<div class="ct-stage ct-board" id="ct-stage"><div class="row between ct-stage-head"><b>${esc(title)}</b>${fullBtn()}</div>
      ${FX.trophy()}
      ${tm ? `<h3 class="ct-won">${won}</h3><p class="ct-won-sub">${esc(plain)}</p>
        <div class="ct-pod">${step(ranked[1], 1)}${step(ranked[0], 0)}${step(ranked[2], 2)}</div>
        ${ranked.length > 3 ? `<div class="ct-pod-rest">${ranked.slice(3).map(x => `<span style="--tc:var(--${TONES[x.k % 4]})"><bdi>${esc(x.name)}</bdi> · ${x.score}</span>`).join('')}</div>` : ''}`
        : `<p class="ct-picked">${esc(plain)}</p>`}
      <div class="ct-end-row"><button type="button" class="btn" id="ct-again">${esc(label)}</button></div></div>`;
    bindFull($('#ct-stage'));
    $('#ct-stage').classList.add('ct-results');
    FX.celebrate($('#ct-stage'));
    $('#ct-again').onclick = () => { if (document.fullscreenElement) document.exitFullscreen?.(); again(); };
  }

  // ---------------------------------------------------------------- بطاقات الذاكرة
  async function gameMemory() {
    box().innerHTML = `
      <div class="ct-range">
        <label class="field">الأزواج من<select id="ct-src"><option value="bank">بنك الأسئلة (السؤال وإجابته)</option><option value="list">قائمة أكتبها</option></select></label>
        <label class="field">عدد الأزواج<select id="ct-pairs">${[4, 6, 8, 10, 12].map(n => `<option${n === 6 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>
      </div>
      <div id="ct-pick-bank"></div>
      <label class="field hidden" id="ct-list-f">كل سطر زوج: الكلمة = معناها<textarea id="ct-list" rows="7" placeholder="ماء = H₂O&#10;شمس = نجم&#10;Apple = تفاحة"></textarea></label>
      <p class="muted" id="ct-have"></p>
      <div class="row"><button type="button" class="btn" id="ct-play" disabled>ابدأ</button><span class="muted">${esc(teamsNote())}</span></div>`;
    const usable = q => q.text && ((q.kind === 'mcq' && rightText(q)) || (q.kind === 'essay' && (q.answer || '').trim() && q.answer.length <= 60));
    const fromList = () => $('#ct-list').value.split('\n').map(l => l.split(/\s*[=:]\s*/)).filter(p => p.length >= 2 && p[0].trim() && p.slice(1).join(' ').trim()).map(p => [p[0].trim().slice(0, 60), p.slice(1).join(' ').trim().slice(0, 60)]);
    let picker = null;
    const pairs = () => $('#ct-src').value === 'list' ? fromList() : (picker ? picker.pool(usable).map(q => [q.text, q.kind === 'mcq' ? rightText(q) : q.answer.trim()]) : []);
    const have = () => {
      const n = pairs().length, want = Number($('#ct-pairs').value);
      $('#ct-have').textContent = n >= 2 ? `متاح ${n} ${n <= 10 ? 'أزواج' : 'زوجًا'}${n < want ? `؛ ستلعب بـ${n}` : ''}.` : ($('#ct-src').value === 'list' ? 'اكتب زوجين على الأقل، كل زوج في سطر بينهما «=».' : 'لا توجد أسئلة اختيار من متعدد بإجابة محددة (أو مقالية بإجابة قصيرة) بهذه الاختيارات.');
      $('#ct-play').disabled = n < 2;
    };
    $('#ct-src').onchange = () => { const list = $('#ct-src').value === 'list'; $('#ct-list-f').classList.toggle('hidden', !list); $('#ct-pick-bank').classList.toggle('hidden', list); have(); };
    $('#ct-pairs').onchange = have; $('#ct-list').oninput = have;
    picker = await bankPicker($('#ct-pick-bank'), have);
    if (!picker.ready) { $('#ct-src').value = 'list'; $('#ct-src').onchange(); }
    have();
    $('#ct-play').onclick = () => play(shuffle(pairs()).slice(0, Number($('#ct-pairs').value)));

    function play(chosen) {
      // each pair is two cards: the question (or word) and its answer
      const cards = shuffle(chosen.flatMap(([a, b], k) => [{k, side: 'q', text: a}, {k, side: 'a', text: b}]));
      let open = [], found = 0, tries = 0, turn = 0, lock = false;
      box().innerHTML = `
        <div class="ct-stage" id="ct-stage">
          <div class="row between ct-stage-head"><b id="ct-mem-status" aria-live="polite"></b><div class="row">${fullBtn()}</div></div>
          <div class="ct-mem" style="--cols:${cards.length <= 16 ? 4 : cards.length <= 20 ? 5 : 6}">${cards.map((c, i) => `<button type="button" class="ct-mem-card" data-i="${i}" aria-label="بطاقة ${i + 1}"><span class="ct-mem-back">${i + 1}</span><span class="ct-mem-face ${c.side}"><bdi>${esc(c.text)}</bdi></span></button>`).join('')}</div>
          <div id="ct-teams-bar"></div>
        </div>`;
      bindFull($('#ct-stage'));
      const bar = teamButtons($('#ct-teams-bar'), 'يلعب الفرق بالتناوب؛ الزوج الصحيح نقطة للفريق صاحب الدور.');
      const status = () => {
        const who = bar ? `دور «${bar.teams[turn].name}» — ` : '';
        $('#ct-mem-status').textContent = `${who}وُجد ${found} من ${chosen.length} · محاولات: ${tries}`;
        if (bar) $$('#ct-teams-bar .ct-qteam').forEach((b, k) => b.classList.toggle('turn', k === turn));
      };
      status();
      $$('.ct-mem-card').forEach(b => {
        b.onclick = () => {
          if (lock || b.classList.contains('up') || b.classList.contains('done')) return;
          b.classList.add('up'); open.push(b); FX.play('flip');
          if (open.length < 2) return;
          tries += 1;
          const [x, y] = open.map(o => cards[Number(o.dataset.i)]);
          if (x.k === y.k && x.side !== y.side) {
            open.forEach(o => o.classList.add('done')); FX.play('right'); FX.burst(open[1], {n: 30}); open = []; found += 1;
            if (bar) bar.add(turn);
            status();
            if (found === chosen.length) setTimeout(() => results('اكتملت البطاقات', `أحسنتم! ${tries} محاولة`, gameMemory), 900);
          } else {
            lock = true;
            setTimeout(() => FX.play('wrong'), 500);
            setTimeout(() => {
              open.forEach(o => o.classList.remove('up')); open = []; lock = false;
              if (bar) turn = (turn + 1) % bar.teams.length;
              status();
            }, 1600);
            status();
          }
        };
      });
    }
  }

  // ---------------------------------------------------------------- بنغو
  const bingoKey = () => `ct-bingo-${grade.id}`;
  const loadBingo = () => { try { const g = JSON.parse(localStorage.getItem(bingoKey()) || 'null'); return g && Array.isArray(g.cards) ? g : null; } catch (_) { return null; } };
  const saveBingo = g => { try { localStorage.setItem(bingoKey(), JSON.stringify(g)); } catch (_) { /* storage full */ } };
  const FREE = '★';
  async function gameBingo() {
    const g = loadBingo();
    if (g) return bingoPlay(g);
    box().innerHTML = `
      <div class="ct-range">
        <label class="field">الكلمات من<select id="ct-src"><option value="list">قائمة أكتبها</option><option value="bank">إجابات بنك الأسئلة</option></select></label>
        <label class="field">حجم البطاقة<select id="ct-size"><option value="3">3×3</option><option value="4" selected>4×4</option><option value="5">5×5 (الوسط مجاني)</option></select></label>
        <label class="field">البطاقات<select id="ct-for">${roster.length ? `<option value="students">بطاقة لكل طالب (${sWord(roster.length)})</option>` : ''}<option value="count">عدد أحدده</option></select></label>
        <label class="field${roster.length ? ' hidden' : ''}" id="ct-n-f">عدد البطاقات<input type="number" id="ct-n" min="1" max="80" value="30"></label>
        <label class="field">العنوان<input type="text" id="ct-title" maxlength="60" value="بنغو"></label>
      </div>
      <div id="ct-pick-bank" class="hidden"></div>
      <label class="field" id="ct-list-f">كل سطر كلمة (أو رقم)<textarea id="ct-list" rows="7" placeholder="التبخر&#10;التكثف&#10;الهطول"></textarea></label>
      <label class="check-row hidden" id="ct-ask-f"><input type="checkbox" id="ct-ask" checked> عند السحب اعرض السؤال، والطلاب يبحثون عن إجابته في بطاقاتهم</label>
      <p class="muted" id="ct-have"></p>
      <div class="row"><button type="button" class="btn" id="ct-make">إنشاء البطاقات</button></div>`;
    const usable = q => q.text && rightText(q) && rightText(q).length <= 30;
    let picker = null;
    const items = () => {
      if ($('#ct-src').value === 'list') {
        const seen = new Set();
        return $('#ct-list').value.split('\n').map(x => x.trim().slice(0, 30)).filter(x => x && !seen.has(x) && seen.add(x)).map(w => ({word: w}));
      }
      const seen = new Map();
      (picker ? picker.pool(usable) : []).forEach(q => { const w = rightText(q); if (!seen.has(w)) seen.set(w, {word: w, ask: q.text}); });
      return [...seen.values()];
    };
    const need = () => { const n = Number($('#ct-size').value); return n * n - (n === 5 ? 1 : 0); };
    const have = () => {
      const n = items().length, k = need();
      $('#ct-have').textContent = n >= k ? `متاح ${n} كلمة؛ كل بطاقة فيها ${k}.` + (n < k + 4 ? ' أضف كلمات أكثر لتختلف البطاقات أكثر.' : '') : `تحتاج ${k} كلمة على الأقل لهذا الحجم (عندك ${n}).`;
      $('#ct-make').disabled = n < k;
    };
    $('#ct-src').onchange = async () => {
      const bank = $('#ct-src').value === 'bank';
      $('#ct-list-f').classList.toggle('hidden', bank); $('#ct-pick-bank').classList.toggle('hidden', !bank); $('#ct-ask-f').classList.toggle('hidden', !bank);
      if (bank && !picker) picker = await bankPicker($('#ct-pick-bank'), have);
      have();
    };
    $('#ct-for').onchange = () => $('#ct-n-f').classList.toggle('hidden', $('#ct-for').value !== 'count');
    $('#ct-size').onchange = have; $('#ct-list').oninput = have;
    have();
    $('#ct-make').onclick = () => {
      const words = items(), size = Number($('#ct-size').value);
      if (words.length < need()) return;
      const names = $('#ct-for').value === 'students' ? roster.map(s => s.name) : Array.from({length: Math.max(1, Math.min(80, Number($('#ct-n').value) || 30))}, () => '');
      const seen = new Set();
      const cards = names.map(name => {
        let cells;
        for (let t = 0; t < 20; t++) {  // try for cards that are not the same
          cells = shuffle(words.map(w => w.word)).slice(0, need());
          if (size === 5) cells.splice(12, 0, FREE);
          if (!seen.has([...cells].sort().join('|'))) break;
        }
        seen.add([...cells].sort().join('|'));
        return {name, cells};
      });
      const game = {title: $('#ct-title').value.trim() || 'بنغو', size, words, cards, drawn: [], ask: $('#ct-src').value === 'bank' && $('#ct-ask').checked, at: today()};
      saveBingo(game); bingoPlay(game, true);
    };
  }
  function bingoPlay(g, fresh) {
    const left = () => g.words.filter(w => !g.drawn.includes(w.word));
    const lines = cells => {
      const n = g.size, hit = k => cells[k] === FREE || g.drawn.includes(cells[k]), out = [];
      for (let r = 0; r < n; r++) if ([...Array(n).keys()].every(c => hit(r * n + c))) out.push({kind: 'صف', k: [...Array(n).keys()].map(c => r * n + c)});
      for (let c = 0; c < n; c++) if ([...Array(n).keys()].every(r => hit(r * n + c))) out.push({kind: 'عمود', k: [...Array(n).keys()].map(r => r * n + c)});
      if ([...Array(n).keys()].every(i => hit(i * n + i))) out.push({kind: 'قطر', k: [...Array(n).keys()].map(i => i * n + i)});
      if ([...Array(n).keys()].every(i => hit(i * n + n - 1 - i))) out.push({kind: 'قطر', k: [...Array(n).keys()].map(i => i * n + n - 1 - i)});
      return out;
    };
    box().innerHTML = `
      ${fresh ? '<div class="alert ok" role="status">أُنشئت البطاقات. نزّلها واطبعها ووزّعها، ثم ابدأ السحب.</div>' : ''}
      <div class="row ct-points-tools">
        <button type="button" class="btn secondary sm" id="ct-pdf">تنزيل البطاقات (PDF)</button>
        <span class="muted">${g.cards.length === 1 ? 'بطاقة واحدة' : `${g.cards.length} ${g.cards.length <= 10 ? 'بطاقات' : 'بطاقة'}`} ${g.size}×${g.size}، بطاقتان في كل صفحة.</span>
        <button type="button" class="btn red sm" id="ct-new">لعبة جديدة</button>
      </div>
      <div class="ct-stage ct-board ct-bingo" id="ct-stage">
        <div class="row between ct-stage-head"><b id="ct-b-count"></b><div class="row">${fullBtn()}</div></div>
        <div class="ct-b-call" id="ct-b-call" aria-live="polite">—</div>
        <div class="ct-b-sub" id="ct-b-sub"></div>
        <div class="ct-end-row"><button type="button" class="btn" id="ct-draw">سحب</button></div>
        <div class="ct-b-drawn" id="ct-b-drawn"></div>
        <form class="ct-b-check" id="ct-b-check"><label class="field">تحقق من بطاقة رقم<input type="number" id="ct-b-n" min="1" inputmode="numeric"></label><button type="submit" class="btn secondary">تحقق</button></form>
        <div id="ct-b-card"></div>
      </div>`;
    bindFull($('#ct-stage'));
    const render = () => {
      const n = g.drawn.length;
      $('#ct-b-count').innerHTML = `سُحب ${n} <small>من ${g.words.length}</small>`;
      $('#ct-draw').disabled = !left().length;
      $('#ct-b-drawn').innerHTML = g.drawn.map((w, i) => `<span class="ct-chip${i === n - 1 ? ' on' : ''}"><bdi>${esc(w)}</bdi></span>`).join('');
      if (!n) { $('#ct-b-call').textContent = 'اضغط «سحب» لتبدأ'; $('#ct-b-sub').textContent = ''; }
    };
    const showCall = w => {
      if (g.ask && w.ask) { $('#ct-b-call').innerHTML = `<bdi>${esc(w.ask)}</bdi>`; $('#ct-b-call').classList.add('ask'); $('#ct-b-sub').innerHTML = `<button type="button" class="btn ghost sm" id="ct-b-reveal">إظهار الإجابة</button>`; $('#ct-b-reveal').onclick = () => { $('#ct-b-sub').innerHTML = `الإجابة: <b><bdi>${esc(w.word)}</bdi></b>`; }; }
      else { $('#ct-b-call').innerHTML = `<bdi>${esc(w.word)}</bdi>`; $('#ct-b-call').classList.remove('ask'); $('#ct-b-sub').textContent = ''; }
    };
    $('#ct-draw').onclick = () => {
      const pool = left();
      if (!pool.length) return;
      const w = pool[Math.floor(Math.random() * pool.length)];
      g.drawn.push(w.word); saveBingo(g);
      render(); showCall(w);
      $('#ct-b-call').classList.remove('pop'); void $('#ct-b-call').offsetWidth; $('#ct-b-call').classList.add('pop');
      FX.play('pop');
    };
    $('#ct-b-check').onsubmit = e => {
      e.preventDefault();
      const k = Number($('#ct-b-n').value), card = g.cards[k - 1];
      if (!card) { $('#ct-b-card').innerHTML = `<p class="alert error">لا توجد بطاقة بهذا الرقم (من 1 إلى ${g.cards.length}).</p>`; return; }
      const won = lines(card.cells), on = new Set(won.flatMap(l => l.k));
      $('#ct-b-card').innerHTML = `<p class="ct-b-verdict ${won.length ? 'yes' : 'no'}">${won.length ? `بنغو! بطاقة ${k}${card.name ? ` (${esc(card.name)})` : ''} أكملت ${won.length === 1 ? won[0].kind : `${won.length} خطوط`}.` : `بطاقة ${k}${card.name ? ` (${esc(card.name)})` : ''} لم تكمل خطًّا بعد.`}</p>
        <div class="ct-b-grid" style="--n:${g.size}">${card.cells.map((c, i) => `<span class="${c === FREE ? 'free' : g.drawn.includes(c) ? 'hit' : ''}${on.has(i) ? ' line' : ''}"><bdi>${c === FREE ? 'مجاني' : esc(c)}</bdi></span>`).join('')}</div>`;
      if (won.length) FX.celebrate($('#ct-stage')); else FX.play('wrong');
    };
    $('#ct-pdf').onclick = e => busy(e.currentTarget, () => download('/bingo', {title: g.title, size: g.size, words: g.words.map(w => w.word), cards: g.cards}, 'bingo.pdf'));
    $('#ct-new').onclick = async () => {
      if (!await ctx.ask('إنهاء هذه اللعبة وإنشاء بطاقات جديدة؟ البطاقات المطبوعة لن تصلح للعبة الجديدة.', {title: 'لعبة جديدة؟', ok: 'نعم'})) return;
      localStorage.removeItem(bingoKey()); gameBingo();
    };
    render();
    if (g.drawn.length) { const w = g.words.find(x => x.word === g.drawn[g.drawn.length - 1]); if (w) showCall(w); }
  }

  // ---------- الاختبارات القصيرة: «فصلي بالجوال» (a QR code on the class screen) or «إلكتروني» (a link sent home) ----------
  const fmtN = x => (Math.round(x * 100) / 100).toString();
  const when = v => new Date(v).toLocaleString('ar-SA-u-ca-gregory', {day: 'numeric', month: 'short', hour: 'numeric', minute: '2-digit'});
  const localInput = iso => { if (!iso) return ''; const d = new Date(iso); d.setMinutes(d.getMinutes() - d.getTimezoneOffset()); return d.toISOString().slice(0, 16); };
  const STATE = {open: ['مفتوح', 'ok'], soon: ['لم يبدأ', 'warn'], closed: ['مغلق', 'no']};
  const MQ_ICON = {class: '<rect x="6.5" y="2.5" width="11" height="19" rx="2"/><path d="M10.5 18.5h3"/>', online: '<circle cx="12" cy="12" r="9"/><path d="M3 12h18M12 3a14 14 0 0 1 0 18M12 3a14 14 0 0 0 0 18"/>'};
  let SHOWS = {}, MODES = {}, KEEPS = {}, LIM = {};
  const tries = n => n === 2 ? 'محاولتان' : `${n} محاولات`;
  const mins = m => m === 1 ? 'دقيقة' : m === 2 ? 'دقيقتان' : m <= 10 ? `${m} دقائق` : `${m} دقيقة`;
  const took = s => s == null ? '—' : s < 60 ? `${s} ث` : `${Math.floor(s / 60)} د ${s % 60 ? (s % 60) + ' ث' : ''}`;
  async function mquiz() {
    let data;
    try { data = await ctx.call(url('/quizzes')); } catch (err) { msg(err.message, true); return; }
    SHOWS = data.show; MODES = data.modes; KEEPS = data.keep; LIM = data.limits;
    box().innerHTML = `<div class="row between"><p class="muted" style="margin:0">اختر أسئلة من «بنك الأسئلة»، ثم اختر: <b>فصلي بالجوال</b> يحله الطلاب في الفصل من رمز QR على الشاشة، أو <b>إلكتروني</b> ترسل رابطه للطالب أو ولي أمره فيحله من البيت.</p>
        <div class="row"><button type="button" class="btn secondary" id="mq-impact">قياس الأثر</button><button type="button" class="btn" id="mq-new">+ اختبار جديد</button></div></div>
      <div class="table-wrap"><table class="list"><thead><tr><th>الاختبار</th><th>النوع</th><th>الأسئلة</th><th>سلّموا</th><th>الحالة</th><th>أُنشئ</th><th></th></tr></thead><tbody>
      ${data.quizzes.map(q => { const [st, tone] = STATE[q.state] || STATE.open; return `<tr><td><b><bdi>${esc(q.title)}</bdi></b></td>
        <td><span class="badge">${esc(MODES[q.mode])}</span></td><td>${q.questions}</td><td>${q.answers}${q.solving ? ` <span class="badge warn">${q.solving} يحل الآن</span>` : ''}</td>
        <td><span class="badge ${tone}">${st}</span>${q.mode === 'online' && q.state === 'open' && q.closes_at ? `<br><small class="muted">حتى ${when(q.closes_at)}</small>` : ''}</td><td>${when(q.created_at)}</td>
        <td><button type="button" class="btn secondary sm" data-open="${q.id}">فتح</button></td></tr>`; }).join('') || '<tr><td colspan="7" class="muted">لا توجد اختبارات بعد.</td></tr>'}
      </tbody></table></div>`;
    $('#mq-new').onclick = () => mquizNew(data.max);
    $('#mq-impact').onclick = () => impactView(data.quizzes);
    $$('[data-open]').forEach(b => { b.onclick = () => mquizOne(Number(b.dataset.open)); });
  }
  // the online quiz's choices: the same form when making it and when changing it later
  function onlineForm(st) {
    st = st || {};
    const closes = st.closes_at ? 'custom' : 'none';
    return `<fieldset class="mq-set" id="mq-set"><legend>إعدادات الاختبار الإلكتروني</legend>
      <div class="mq-set-grid">
        <label class="field">مدة إتاحة الاختبار
          <select id="mq-window"><option value="none" ${closes === 'none' ? 'selected' : ''}>مفتوح حتى أغلقه بنفسي</option><option value="1">يوم واحد من الآن</option><option value="2">يومان من الآن</option><option value="7">أسبوع من الآن</option><option value="custom" ${closes === 'custom' ? 'selected' : ''}>من وقت إلى وقت أحدده</option></select></label>
        <label class="field mq-custom">يُفتح<input type="datetime-local" id="mq-opens" value="${localInput(st.opens_at)}"></label>
        <label class="field mq-custom">يُغلق<input type="datetime-local" id="mq-closes" value="${localInput(st.closes_at)}"></label>
        <label class="field">مؤقت الحل بالدقائق<input type="number" id="mq-minutes" min="0" max="${LIM.minutes}" value="${st.minutes || ''}" placeholder="بدون مؤقت"><small class="muted">يبدأ عند دخول الطالب</small></label>
        <label class="field">رمز الدخول (اختياري)<input type="text" id="mq-code" maxlength="20" value="${esc(st.code || '')}" placeholder="بدون رمز: يدخل كل من لديه الرابط"></label>
        <label class="field">عدد المحاولات<select id="mq-attempts">${Array.from({length: LIM.attempts}, (_, i) => `<option value="${i + 1}" ${(st.attempts || 1) === i + 1 ? 'selected' : ''}>${i + 1}</option>`).join('')}</select></label>
        <label class="field mq-keep">الدرجة المحسوبة<select id="mq-keep">${Object.entries(KEEPS).map(([k, v]) => `<option value="${k}" ${(st.keep || 'best') === k ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
        <label class="field">عرض الأسئلة<select id="mq-paging"><option value="all">كلها في صفحة واحدة</option><option value="one" ${st.paging === 'one' ? 'selected' : ''}>سؤال سؤال</option></select></label>
        <label class="field">شهادة شكر لمن يحصل على<select id="mq-cert"><option value="">بدون شهادة</option>${[100, 95, 90, 85, 80, 75, 70, 60, 50].map(p => `<option value="${p}" ${st.cert === p ? 'selected' : ''}>${p}% فأكثر</option>`).join('')}</select></label>
      </div>
      <div class="row mq-checks">
        <label class="check-row"><input type="checkbox" id="mq-shq" ${st.shuffle_q ? 'checked' : ''}> خلط ترتيب الأسئلة لكل طالب</label>
        <label class="check-row"><input type="checkbox" id="mq-shc" ${st.shuffle_c ? 'checked' : ''}> خلط ترتيب الخيارات</label>
        <label class="check-row mq-after"><input type="checkbox" id="mq-after" ${st.after_close ? 'checked' : ''}> لا تظهر النتيجة إلا بعد إغلاق الاختبار</label>
      </div></fieldset>`;
  }
  function wireOnline() {
    const sync = () => {
      const w = $('#mq-window').value, custom = w === 'custom';
      $$('.mq-custom').forEach(x => { x.hidden = !custom; });
      $('.mq-keep').hidden = $('#mq-attempts').value === '1';
      $('.mq-after').hidden = w === 'none';
    };
    $('#mq-window').onchange = $('#mq-attempts').onchange = sync; sync();
  }
  function readOnline() {
    const w = $('#mq-window').value, now = new Date();
    let opens = null, closes = null;
    if (w === 'custom') {
      opens = $('#mq-opens').value ? new Date($('#mq-opens').value) : null;
      closes = $('#mq-closes').value ? new Date($('#mq-closes').value) : null;
      if (!closes) throw new Error('حدد وقت إغلاق الاختبار.');
    } else if (w !== 'none') closes = new Date(now.getTime() + Number(w) * 864e5);
    return {opens_at: opens && opens.toISOString(), closes_at: closes && closes.toISOString(), minutes: Number($('#mq-minutes').value) || 0,
      code: $('#mq-code').value.trim(), attempts: Number($('#mq-attempts').value), keep: $('#mq-keep').value, paging: $('#mq-paging').value,
      cert: $('#mq-cert').value ? Number($('#mq-cert').value) : null, shuffle_q: $('#mq-shq').checked, shuffle_c: $('#mq-shc').checked,
      after_close: $('#mq-after').checked && w !== 'none'};
  }
  async function mquizNew(max) {
    const KIND = {mcq: 'اختيار', tf: 'صح وخطأ', essay: 'مقالي'};
    box().innerHTML = `<button type="button" class="btn ghost sm" id="mq-back">→ الاختبارات</button>
      <div class="mq-modes" role="radiogroup" aria-label="نوع الاختبار">${Object.entries(MODES).map(([k, v], i) => `<label class="mq-mode"><input type="radio" name="mq-mode" value="${k}" ${i ? '' : 'checked'}>
        <svg viewBox="0 0 24 24" width="26" height="26" fill="none" stroke="currentColor" stroke-width="1.7" aria-hidden="true">${MQ_ICON[k]}</svg>
        <b>${esc(v)}</b><small class="muted">${k === 'class' ? 'رمز QR على شاشة الفصل، والطلاب يحلون الآن من جوالاتهم' : 'رابط ترسله للطالب أو ولي أمره، بمؤقت ومدة إتاحة وخيارات أكثر'}</small></label>`).join('')}</div>
      <div class="ct-range"><label class="field">عنوان الاختبار<input type="text" id="mq-title" maxlength="80" placeholder="اختبار قصير"></label>
      <label class="field">بعد الإرسال يرى الطالب<select id="mq-show">${Object.entries(SHOWS).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label></div>
      <div id="mq-online" hidden>${onlineForm()}</div>
      <div id="mq-pick"></div>
      <div class="row between"><label class="check-row"><input type="checkbox" id="mq-all"> تحديد الكل</label><span class="muted" id="mq-count"></span></div>
      <p class="muted mq-marknote">درجة كل سؤال 1، وتقدر تغيّرها في الخانة بجانب السؤال بعد تحديده.</p>
      <div id="mq-pool" class="mq-pool"></div>
      <div class="row"><button type="button" class="btn" id="mq-make">إنشاء الاختبار والرابط</button></div>`;
    $('#mq-back').onclick = mquiz;
    wireOnline();
    const mode = () => box().querySelector('input[name=mq-mode]:checked').value;
    $$('input[name=mq-mode]').forEach(r => { r.onchange = () => { $('#mq-online').hidden = mode() !== 'online'; }; });
    let pool = [];
    const count = () => {
      const on = $$('#mq-pool input[type=checkbox]:checked'), n = on.length;
      const total = on.reduce((a, c) => a + (Number(c.closest('.mq-pick').querySelector('.mq-w').value) || 1), 0);
      $('#mq-count').textContent = `المختار ${n} من ${pool.length}` + (n ? ` · مجموع الدرجات ${fmtN(total)}` : '') + (n > max ? ` — الحد ${max}` : '');
      $$('#mq-pool .mq-pick').forEach(l => { l.querySelector('.mq-w').hidden = !l.querySelector('input[type=checkbox]').checked; });
    };
    let picker = null;
    const usable = q => q.kind === 'essay' || (q.kind === 'mcq' ? Number.isInteger(q.answer) : typeof q.answer === 'boolean');
    const renderPool = () => {
      pool = picker ? picker.pool(usable) : [];
      $('#mq-pool').innerHTML = pool.map((q, i) => `<div class="mq-pick"><label><input type="checkbox" value="${i}"><span class="badge">${KIND[q.kind]}</span> <bdi>${esc(q.text)}</bdi></label>
          <input type="number" class="mq-w" min="0.5" max="${LIM.mark}" step="0.5" value="1" aria-label="درجة السؤال" hidden></div>`).join('')
        || '<p class="muted">لا توجد أسئلة لها إجابة محددة في هذا الاختيار.</p>';
      $('#mq-all').checked = false; count();
    };
    picker = await bankPicker($('#mq-pick'), () => { if (picker) renderPool(); });
    if (!picker.ready) { $('#mq-make').disabled = true; return; }
    renderPool();
    box().addEventListener('change', e => { if (e.target.closest('#mq-pool')) count(); });
    box().addEventListener('input', e => { if (e.target.classList.contains('mq-w')) count(); });
    $('#mq-all').onchange = e => { $$('#mq-pool input[type=checkbox]').forEach((c, i) => { c.checked = e.target.checked && i < max; }); count(); };
    $('#mq-make').onclick = e => busy(e.currentTarget, async () => {
      const on = $$('#mq-pool input[type=checkbox]:checked');
      if (!on.length) throw new Error('اختر سؤالًا واحدًا على الأقل.');
      const qs = on.map(c => pool[Number(c.value)]), marks = {};
      on.forEach((c, i) => { const w = Number(c.closest('.mq-pick').querySelector('.mq-w').value) || 1; if (w !== 1) marks[qs[i].id] = w; });
      const m = mode(), settings = m === 'online' ? Object.assign(readOnline(), {marks}) : {marks};
      const q = await ctx.call(url('/quizzes'), {method: 'POST', json: {title: $('#mq-title').value, show: $('#mq-show').value, questions: qs, mode: m, settings}});
      mquizOne(q.id);
    });
  }
  async function mquizOne(id) {
    let q, books = [];
    const load = async () => { q = await ctx.call(url(`/quizzes/${id}`)); };
    try { await load(); books = (await ctx.call(url('/marks'))).books; } catch (err) { msg(err.message, true); return; }
    const online = q.mode === 'online', st = q.settings || {};
    const opts = sel => `<option value="">— اختر الطالب —</option>` + roster.map(s => `<option value="${esc(s.id)}" ${s.id === sel ? 'selected' : ''}>${esc(s.name)}</option>`).join('');
    const essays = q.questions.filter(x => x.kind === 'essay');
    const markOf = qid => (st.marks || {})[qid] || 1;
    const share = `${q.title}\n${q.link}${st.code ? `\nرمز الدخول: ${st.code}` : ''}`;
    box().innerHTML = `<button type="button" class="btn ghost sm" id="mq-back">→ الاختبارات</button>
      <div class="mq-share${online ? ' mq-share-wide' : ''}">
        ${online ? '' : `<img src="${url(`/quizzes/${id}/qr.svg`)}" alt="رمز QR لرابط الاختبار" class="mq-qr" id="mq-qr">`}
        <div class="grid">
          <h3 style="margin:0"><bdi>${esc(q.title)}</bdi> <span class="badge">${esc(MODES[q.mode])}</span> <span class="badge ${STATE[q.state][1]}" id="mq-state">${STATE[q.state][0]}</span></h3>
          <div class="row invite-row"><input type="text" readonly dir="ltr" value="${esc(q.link)}" id="mq-link" aria-label="رابط الاختبار"><button type="button" class="btn secondary sm" id="mq-copy">نسخ</button></div>
          <div class="row">${online ? `<a class="btn sm" id="mq-wa" target="_blank" rel="noopener" href="https://wa.me/?text=${encodeURIComponent(share)}">إرسال عبر واتساب</a>
              <button type="button" class="btn secondary sm" id="mq-copy-all">نسخ الرابط مع ${st.code ? 'الرمز' : 'العنوان'}</button>` : '<button type="button" class="btn sm" id="mq-screen">⛶ اعرض على الشاشة</button>'}
            <label class="check-row"><input type="checkbox" id="mq-open" ${q.is_open ? 'checked' : ''}> يستقبل إجابات</label></div>
          ${online ? `<p class="muted mq-sum">${[st.closes_at ? `متاح حتى ${when(st.closes_at)}` : 'متاح حتى تغلقه', st.opens_at ? `يُفتح ${when(st.opens_at)}` : '', st.minutes ? `مؤقت ${mins(st.minutes)}` : 'بدون مؤقت',
              st.code ? `رمز الدخول: ${esc(st.code)}` : 'بدون رمز دخول', (st.attempts || 1) > 1 ? `${tries(st.attempts)} (${esc(KEEPS[st.keep || 'best'])})` : 'محاولة واحدة',
              st.cert ? `شهادة لمن يحصل على ${st.cert}%` : ''].filter(Boolean).join(' · ')}</p>` : ''}
          <label class="field">بعد الإرسال يرى الطالب<select id="mq-show">${Object.entries(SHOWS).map(([k, v]) => `<option value="${k}" ${k === q.show ? 'selected' : ''}>${esc(v)}</option>`).join('')}</select></label>
        </div>
      </div>
      ${online ? `<details class="mq-edit"><summary>تعديل الإعدادات</summary>${onlineForm(st)}<button type="button" class="btn secondary" id="mq-save-set">حفظ الإعدادات</button></details>` : ''}
      <div class="row between"><h3 style="margin:0">الطلاب <span class="badge" id="mq-n"></span></h3><div class="row"><button type="button" class="btn sm" id="mq-stats">التحليل والتقارير</button><button type="button" class="btn ghost sm" id="mq-refresh">تحديث</button></div></div>
      <div class="table-wrap"><table class="list"><thead><tr><th><input type="checkbox" id="mq-pick-all" aria-label="تحديد الكل للسجل" checked></th><th>الاسم كما كتبه</th><th>الطالب في الكشف</th><th>الدرجة</th>${online ? '<th>الحالة</th><th>المدة</th><th title="عدد مرات مغادرة صفحة الاختبار">خرج من الصفحة</th>' : ''}<th>الوقت</th><th></th></tr></thead><tbody id="mq-rows"></tbody></table></div>
      <div id="mq-essay"></div>
      <div class="mq-tomarks card"><h3 style="margin-top:0">نقل الدرجات إلى سجل الدرجات</h3>
        <p class="muted">لا تُنقل الدرجات إلا بضغطك. يُضاف للطلاب المحددين في الجدول، ممن ربطتهم بالكشف، عمود جديد درجته العظمى ${fmtN(q.max)}.</p>
        <div class="ct-range">${books.length ? `<label class="field">السجل<select id="mq-book">${books.map(b => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select></label>` : ''}
        <label class="field">اسم العمود<input type="text" id="mq-col" maxlength="40" value="${esc(q.title.slice(0, 40))}"></label></div>
        <button type="button" class="btn secondary" id="mq-push">انقل الدرجات للسجل</button></div>
      <div class="row"><button type="button" class="btn ghost sm danger" id="mq-del">حذف الاختبار</button></div>`;
    const unpicked = new Set();
    const rows = () => {
      const done = q.submissions.filter(s => s.status === 'done').length, solving = q.submissions.length - done;
      $('#mq-n').textContent = done + (solving ? ` · ${solving} يحل الآن` : '');
      $('#mq-state').textContent = STATE[q.state][0]; $('#mq-state').className = 'badge ' + STATE[q.state][1];
      $('#mq-rows').innerHTML = q.submissions.map(s => `<tr${s.status === 'started' ? ' class="mq-live"' : ''}><td><input type="checkbox" data-pick="${s.id}" aria-label="للسجل" ${unpicked.has(s.id) || s.status !== 'done' ? '' : 'checked'} ${s.status !== 'done' ? 'disabled' : ''}></td>
        <td><bdi>${esc(s.name)}</bdi></td>
        <td><select data-link="${s.id}" aria-label="الطالب">${opts(q.matches[s.id])}</select></td>
        <td>${s.status === 'done' || s.attempts ? `<b>${fmtN(s.score.total)}</b> من ${fmtN(s.score.max)}${s.score.waiting ? ` <span class="badge warn">${s.score.waiting} للتصحيح</span>` : ''}` : '—'}</td>
        ${online ? `<td>${s.status === 'started' ? '<span class="badge warn">يحل الآن</span>' : '<span class="badge ok">سلّم</span>'}${s.attempts > 1 ? ` <small class="muted">${tries(s.attempts)}</small>` : ''}</td>
          <td>${took(s.seconds)}</td><td>${s.leaves ? `<span class="badge ${s.leaves > 2 ? 'no' : 'warn'}">${s.leaves}</span>` : '0'}</td>` : ''}
        <td>${when(s.created_at)}</td>
        <td class="actions">${essays.length && s.status === 'done' ? `<button type="button" class="btn secondary sm" data-essay="${s.id}">تصحيح المقالي</button>` : ''}<button type="button" class="btn ghost sm" data-drop="${s.id}">حذف</button></td></tr>`).join('')
        || `<tr><td colspan="${online ? 9 : 6}" class="muted">لم يدخل أحد بعد. تتحدث القائمة تلقائيًا.</td></tr>`;
    };
    rows();
    const refresh = async () => { try { await load(); rows(); } catch (_) { /* keep the last list */ } };
    const tick = setInterval(() => { if (!document.hidden && q.state !== 'closed') refresh(); }, 8000);
    stopper = () => clearInterval(tick);
    $('#mq-back').onclick = () => { stop(); mquiz(); };
    $('#mq-refresh').onclick = refresh;
    $('#mq-stats').onclick = () => { stop(); quizStats(id, () => mquizOne(id)); };
    const copy = async (text, done) => { try { await navigator.clipboard.writeText(text); toast(done); } catch (_) { $('#mq-link').select(); } };
    $('#mq-copy').onclick = () => copy(q.link, 'نُسخ الرابط.');
    if (online) {
      $('#mq-copy-all').onclick = () => copy(share, 'نُسخ الرابط مع ' + (st.code ? 'الرمز.' : 'العنوان.'));
      wireOnline();
      $('#mq-save-set').onclick = e => busy(e.currentTarget, async () => {
        q = await ctx.call(url(`/quizzes/${id}`), {method: 'POST', json: {settings: Object.assign(readOnline(), {marks: st.marks || {}})}});
        toast('حُفظت الإعدادات.'); stop(); mquizOne(id);
      });
    } else $('#mq-screen').onclick = () => {
      const d = document.createElement('div');
      d.className = 'mq-big'; d.tabIndex = -1;
      d.innerHTML = `<div class="mq-big-in"><h2><bdi>${esc(q.title)}</bdi></h2><img src="${url(`/quizzes/${id}/qr.svg`)}" alt="رمز QR"><p dir="ltr">${esc(q.link)}</p><p class="muted">امسح الرمز بكاميرا الجوال · اضغط في أي مكان للإغلاق</p></div>`;
      d.onclick = () => { if (document.fullscreenElement) document.exitFullscreen?.(); d.remove(); };
      document.body.appendChild(d); d.requestFullscreen?.().catch(() => {});
      d.focus();
    };
    const patch = async body => { q = await ctx.call(url(`/quizzes/${id}`), {method: 'POST', json: body}); rows(); };
    $('#mq-open').onchange = e => patch({is_open: e.target.checked}).then(() => toast(e.target.checked ? 'الاختبار يستقبل إجابات.' : 'أُغلق الاختبار.')).catch(err => msg(err.message, true));
    $('#mq-show').onchange = e => patch({show: e.target.value}).catch(err => msg(err.message, true));
    $('#mq-pick-all').onchange = e => { q.submissions.forEach(s => { if (e.target.checked) unpicked.delete(s.id); else unpicked.add(s.id); }); rows(); };
    $('#mq-rows').onchange = async e => {
      const pick = e.target.closest('[data-pick]');
      if (pick) { if (pick.checked) unpicked.delete(Number(pick.dataset.pick)); else unpicked.add(Number(pick.dataset.pick)); return; }
      const sel = e.target.closest('[data-link]'); if (!sel) return;
      try { q = await ctx.call(url(`/quizzes/${id}/answers/${sel.dataset.link}`), {method: 'POST', json: {student_id: sel.value || null}}); rows(); }
      catch (err) { msg(err.message, true); }
    };
    $('#mq-rows').onclick = async e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.drop) {
        const s = q.submissions.find(x => x.id === Number(b.dataset.drop));
        if (!await ctx.ask(`حذف «${s.name}» وإجاباته؟ يستطيع الطالب البدء من جديد بعد الحذف.`, {title: 'حذف الإجابة؟', ok: 'حذف'})) return;
        try { q = await ctx.call(url(`/quizzes/${id}/answers/${s.id}`), {method: 'DELETE'}); rows(); $('#mq-essay').innerHTML = ''; } catch (err) { msg(err.message, true); }
      } else if (b.dataset.essay) essayPanel(Number(b.dataset.essay));
    };
    function essayPanel(sid) {
      const s = q.submissions.find(x => x.id === sid); if (!s) return;
      const steps = m => Array.from({length: m * 2 + 1}, (_, i) => i / 2);
      $('#mq-essay').innerHTML = `<div class="card mq-essay"><h3 style="margin-top:0">تصحيح المقالي: <bdi>${esc(s.name)}</bdi></h3>
        ${essays.map(x => { const m = markOf(x.id); return `<div class="mq-e"><p><b><bdi>${esc(x.text)}</bdi></b> <span class="muted">(من ${fmtN(m)})</span></p>${x.answer ? `<p class="muted">الإجابة النموذجية: <bdi>${esc(x.answer)}</bdi></p>` : ''}
          <p class="mq-e-ans"><bdi>${esc(s.answers[x.id] || '— لم يجب —')}</bdi></p>
          ${m === 1 ? `<div class="row" role="radiogroup" aria-label="درجة السؤال">${[[0, 'صفر'], [0.5, 'نصف درجة'], [1, 'درجة كاملة']].map(([v, l]) => `<label class="check-row"><input type="radio" name="e-${esc(x.id)}" value="${v}" ${s.essay[x.id] === v ? 'checked' : ''}> ${l}</label>`).join('')}</div>`
            : `<label class="field mq-e-mark">الدرجة<select name="e-${esc(x.id)}"><option value="">— لم تُصحح —</option>${steps(m).map(v => `<option value="${v}" ${s.essay[x.id] === v ? 'selected' : ''}>${fmtN(v)}</option>`).join('')}</select></label>`}</div>`; }).join('')}
        <button type="button" class="btn" id="mq-e-save">حفظ الدرجات</button></div>`;
      $('#mq-e-save').onclick = ev => busy(ev.currentTarget, async () => {
        const marks = {};
        essays.forEach(x => {
          const c = box().querySelector(`input[name="e-${CSS.escape(x.id)}"]:checked`) || box().querySelector(`select[name="e-${CSS.escape(x.id)}"]`);
          if (c && c.value !== '') marks[x.id] = Number(c.value);
        });
        q = await ctx.call(url(`/quizzes/${id}/answers/${sid}`), {method: 'POST', json: {essay: marks}}); rows();
        const next = q.submissions.find(x => x.status === 'done' && x.score.waiting);
        if (next) essayPanel(next.id); else { $('#mq-essay').innerHTML = ''; toast('صُحّحت كل الإجابات المقالية.'); }
      });
      $('#mq-essay').scrollIntoView({block: 'start'});
    }
    $('#mq-push').onclick = e => busy(e.currentTarget, async () => {
      const subs = q.submissions.filter(s => s.status === 'done' && !unpicked.has(s.id)).map(s => s.id);
      if (!subs.length) throw new Error('حدد طالبًا واحدًا على الأقل في الجدول.');
      const r = await ctx.call(url(`/quizzes/${id}/to-marks`), {method: 'POST', json: {book: $('#mq-book')?.value, name: $('#mq-col').value, subs}});
      toast(`نُقلت ${r.added === 1 ? 'درجة طالب واحد' : r.added + ' درجات'} إلى «${r.book}» في عمود «${r.column}».`);
    });
    $('#mq-del').onclick = async () => {
      if (!await ctx.ask('حذف الاختبار وكل إجاباته؟ يتوقف الرابط.', {title: 'حذف الاختبار؟', ok: 'حذف'})) return;
      try { await ctx.call(url(`/quizzes/${id}`), {method: 'DELETE'}); stop(); mquiz(); } catch (err) { msg(err.message, true); }
    };
  }

  // ---------- تحليل الاختبار: the class, each student, and the reports ----------
  const LEVEL_TONE = {'سهل': 'ok', 'متوسط': 'warn', 'صعب': 'no'};
  const kids = n => n === 0 ? '0' : n === 1 ? 'طالب' : n === 2 ? 'طالبان' : n <= 10 ? `${n} طلاب` : `${n} طالبًا`;
  const tile = (v, k) => `<div class="qs-tile"><b>${v}</b><span>${esc(k)}</span></div>`;
  // a share's level: easy (80% and up), medium (40% and up), hard; the colour comes from the CSS class
  const lvl = v => v >= 80 ? 'ok' : v >= 40 ? 'mid' : 'no';
  function arc(c, r, a0, a1) {  // clockwise from the top, angles in radians
    const p = a => `${(c + r * Math.sin(a)).toFixed(2)} ${(c - r * Math.cos(a)).toFixed(2)}`;
    return `M${p(a0)} A${r} ${r} 0 ${a1 - a0 > Math.PI ? 1 : 0} 1 ${p(a1)}`;
  }
  // one share on a ring with a rounded end; the number in the middle unless `bare`
  function ring(v, size = 86, thick = 10, bare = false) {
    const r = (size - thick) / 2, c = size / 2, end = 2 * Math.PI * Math.min(Math.max(v, 0), 99.9) / 100;
    return `<svg class="qs-ring" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${fmtN(v)}%">
      <circle class="qs-track" cx="${c}" cy="${c}" r="${r}" stroke-width="${thick}"/>
      ${v > 0 ? `<path class="qs-lv-${lvl(v)}" d="${arc(c, r, 0, end)}" stroke-width="${thick}" stroke-linecap="round"/>` : ''}
      ${bare ? '' : `<text x="${c}" y="${c}" dy=".35em" font-size="${(size / 5.2).toFixed(1)}">${fmtN(v)}%</text>`}</svg>`;
  }
  // a donut of parts {v, cls, t}; a small gap between segments, each one's words in its tooltip
  function donut(parts, center, sub, size = 150, thick = 26) {
    const live = parts.filter(p => p.v > 0), total = live.reduce((s, p) => s + p.v, 0) || 1;
    const r = (size - thick) / 2, c = size / 2, gap = live.length > 1 ? 2 / r : 0;
    let a = 0, out = '';
    live.forEach(p => {
      const span = 2 * Math.PI * p.v / total;
      out += live.length === 1
        ? `<circle class="${p.cls}" cx="${c}" cy="${c}" r="${r}" stroke-width="${thick}"><title>${esc(p.t)}</title></circle>`
        : `<path class="${p.cls}" d="${arc(c, r, a + gap / 2, a + span - gap / 2)}" stroke-width="${thick}"><title>${esc(p.t)}</title></path>`;
      a += span;
    });
    return `<svg class="qs-ring qs-donut" width="${size}" height="${size}" viewBox="0 0 ${size} ${size}" role="img" aria-label="${esc(parts.map(p => p.t).join('، '))}">
      <circle class="qs-track" cx="${c}" cy="${c}" r="${r}" stroke-width="${thick}"/>${out}
      <text x="${c}" y="${c - (sub ? 4 : 0)}" dy=".35em" font-size="${(size / 6.2).toFixed(1)}">${center}</text>
      ${sub ? `<text class="qs-sub-t" x="${c}" y="${c + size / 7}" dy=".35em" font-size="${(size / 13).toFixed(1)}">${esc(sub)}</text>` : ''}</svg>`;
  }
  const legend = items => `<ul class="qs-legend">${items.map(([cls, label, v]) => `<li class="${v === 0 ? 'zero' : ''}"><i class="${cls}"></i><span><bdi>${esc(label)}</bdi></span><b>${v ?? ''}</b></li>`).join('')}</ul>`;
  const ringCard = (name, v) => `<div class="qs-rcard">${ring(v)}<span><bdi>${esc(name)}</bdi></span><span class="badge ${LEVEL_TONE[v >= 80 ? 'سهل' : v >= 40 ? 'متوسط' : 'صعب']}">${v >= 80 ? 'سهل' : v >= 40 ? 'متوسط' : 'صعب'}</span></div>`;
  async function quizStats(id, back) {
    let a;
    try { a = await ctx.call(url(`/quizzes/${id}/analysis`)); } catch (err) { msg(err.message, true); return; }
    const lessons = a.lessons.length > 1 || (a.lessons[0] && a.lessons[0].lesson !== 'بدون درس محدد');
    // the bands run from the highest down, so the highest is the darkest step of the accent
    const bands = (a.bands || []).map((b, i) => ({v: b.count, cls: `qs-seq${i}`, t: `${b.label}%: ${kids(b.count)}`, label: b.label + '%'}));
    const failed = a.sent - a.passed;
    box().innerHTML = `<button type="button" class="btn ghost sm" id="qs-back">→ الاختبار</button>
      <div class="row between"><div><h3 style="margin:0">تحليل: <bdi>${esc(a.title)}</bdi></h3>${a.sent ? `<p class="muted qs-sub">${kids(a.sent)} سلّموا · الدرجة العظمى ${fmtN(a.max)}</p>` : ''}</div>
        <div class="row"><button type="button" class="btn sm" id="qs-pdf">تقرير الصف PDF</button><button type="button" class="btn secondary sm" id="qs-xlsx">Excel</button>
          <button type="button" class="btn secondary sm" id="qs-all">تقارير الطلاب PDF</button></div></div>
      ${!a.sent ? '<p class="muted">لم يسلّم أحد هذا الاختبار بعد.</p>' : `
      <div class="qs-tiles">${tile(`${fmtN(a.avg)} <small>من ${fmtN(a.max)}</small>`, 'المتوسط')}${tile(fmtN(a.high), 'أعلى درجة')}${tile(fmtN(a.low), 'أدنى درجة')}${tile(a.sent, 'سلّموا')}</div>
      ${a.waiting ? `<p class="alert" role="status">${a.waiting} من الطلاب لديهم إجابات مقالية لم تُصحح، وتُحسب صفرًا حتى تصحيحها.</p>` : ''}
      <div class="qs-cols">
        <section class="qs-card"><h4>توزيع الدرجات</h4><p class="muted qs-sub">عدد الطلاب في كل فئة</p>
          <div class="qs-donut-row">${donut(bands, a.sent, a.sent === 1 ? 'طالب' : a.sent === 2 ? 'طالبان' : a.sent <= 10 ? 'طلاب' : 'طالبًا')}${legend(bands.map(b => [b.cls, b.label, b.v]))}</div></section>
        <section class="qs-card"><h4>النجاح</h4><p class="muted qs-sub">50% فأكثر</p>
          <div class="qs-donut-row">${donut([{v: a.passed, cls: 'qs-pass', t: `ناجح: ${a.passed}`}, {v: failed, cls: 'qs-fail', t: `يحتاج دعمًا: ${failed}`}], fmtN(a.pass_pct) + '%', 'نسبة النجاح')}
            ${legend([['qs-pass', 'ناجح', a.passed], ['qs-fail', 'يحتاج دعمًا', failed]])}</div></section>
        <section class="qs-card"><h4>متوسط الصف</h4><p class="muted qs-sub">نسبة المتوسط من الدرجة العظمى</p>
          <div class="qs-donut-row">${ring(a.avg_pct, 150, 22)}<ul class="qs-legend"><li><i class="qs-lv-${lvl(a.avg_pct)}"></i><span>المتوسط ${fmtN(a.avg)} من ${fmtN(a.max)}</span><b></b></li>
            <li><span></span><span class="muted">الوسيط ${fmtN(a.median)} · أعلى ${fmtN(a.high)} · أدنى ${fmtN(a.low)}</span><b></b></li></ul></div></section>
      </div>
      ${lessons ? `<section class="qs-card qs-block"><h4>مستوى الصف في كل درس</h4><p class="muted qs-sub">نسبة الإجابات الصحيحة، الأضعف أولًا</p>
        <div class="qs-rings">${a.lessons.map(x => ringCard(x.lesson, x.share)).join('')}</div></section>` : ''}
      <section class="qs-card qs-block"><h4>الأسئلة</h4><p class="muted qs-sub">نسبة من أجاب صحيحًا في كل سؤال</p>
        <div class="qs-qs">${a.questions.map(q => `<div class="qs-qcard">${ring(q.share, 64, 8)}<div><p><bdi>${q.n}. ${show(q.text)}</bdi></p>
          <div class="qs-meta"><span class="badge ${LEVEL_TONE[q.level]}">${q.level}</span>${lessons ? `<span><bdi>${esc(q.lesson)}</bdi></span>` : ''}
          <span>· الخيار الخاطئ الأكثر: ${q.trap ? `<bdi>${show(q.trap.text)}</bdi> (${q.trap.count})` : '—'}</span></div></div></div>`).join('')}</div></section>
      <section class="qs-card qs-block"><h4>الطلاب</h4>
      <div class="table-wrap"><table class="list"><thead><tr><th>م</th><th>الطالب</th><th>الدرجة</th><th>النسبة</th><th></th></tr></thead><tbody id="qs-students">
        ${a.students.map((s, i) => `<tr><td>${i + 1}</td><td><bdi>${esc(s.name)}</bdi></td><td>${fmtN(s.total)} من ${fmtN(a.max)}${s.waiting ? ' <span class="badge warn">للتصحيح</span>' : ''}</td>
          <td><span class="qs-pill">${ring(s.pct, 30, 5, true)}<b>${fmtN(s.pct)}%</b></span></td>
          <td class="actions"><button type="button" class="btn secondary sm" data-one="${s.id}">التفاصيل</button><button type="button" class="btn ghost sm" data-one-pdf="${s.id}">PDF</button></td></tr>`).join('')}</tbody></table></div></section>
      <div id="qs-one"></div>`}`;
    $('#qs-back').onclick = back;
    const file = (btn, body, name) => busy(btn, () => download(`/quizzes/${id}/report`, body, name));
    $('#qs-pdf').onclick = e => file(e.currentTarget, {}, 'تحليل.pdf');
    $('#qs-xlsx').onclick = e => file(e.currentTarget, {fmt: 'xlsx'}, 'تحليل.xlsx');
    $('#qs-all').onclick = e => file(e.currentTarget, {kind: 'students'}, 'تقارير-الطلاب.pdf');
    if (!a.sent) { $('#qs-all').disabled = true; return; }
    $('#qs-students').onclick = async e => {
      const b = e.target.closest('button'); if (!b) return;
      if (b.dataset.onePdf) return file(b, {kind: 'students', subs: [Number(b.dataset.onePdf)]}, 'تقرير-الطالب.pdf');
      let s;
      try { s = await ctx.call(url(`/quizzes/${id}/analysis/${b.dataset.one}`)); } catch (err) { msg(err.message, true); return; }
      const STATE = {right: ['صحيحة', 'ok'], wrong: ['خاطئة', 'no'], part: ['جزئية', 'warn'], pending: ['للتصحيح', 'warn']};
      $('#qs-one').innerHTML = `<div class="card qs-student"><div class="qs-donut-row">${ring(s.pct, 96, 12)}<div><h3 style="margin:0"><bdi>${esc(s.name)}</bdi></h3>
        <p class="muted" style="margin:2px 0 6px">${fmtN(s.total)} من ${fmtN(s.max)}</p>
        ${s.strong.length ? `<p style="margin:2px 0">نقاط القوة: <b>${s.strong.map(esc).join('، ')}</b></p>` : ''}${s.weak.length ? `<p style="margin:2px 0">يحتاج دعمًا في: <b>${s.weak.map(esc).join('، ')}</b></p>` : ''}</div></div>
        ${s.lessons.length > 1 ? `<div class="qs-rings">${s.lessons.map(x => ringCard(x.lesson, x.share)).join('')}</div>` : ''}
        <div class="table-wrap"><table class="list"><thead><tr><th>م</th><th>السؤال</th><th>إجابته</th><th>الصحيحة</th><th>الدرجة</th></tr></thead><tbody>
        ${s.questions.map(r => `<tr><td>${r.n}</td><td><bdi>${show(r.text)}</bdi></td><td><bdi>${show(r.mine)}</bdi></td><td><bdi>${show(r.right)}</bdi></td>
          <td><span class="badge ${STATE[r.state][1]}">${STATE[r.state][0]}</span> ${fmtN(r.got)} / ${fmtN(r.mark)}</td></tr>`).join('')}</tbody></table></div></div>`;
      $('#qs-one').scrollIntoView({block: 'start'});
    };
  }
  // ---------- قياس الأثر: a quiz before teaching and one after, for the same students ----------
  async function impactView(list) {
    const done = list.filter(q => q.answers);
    box().innerHTML = `<button type="button" class="btn ghost sm" id="qs-back">→ الاختبارات</button>
      <h3>قياس الأثر</h3>
      <p class="muted">اختر اختبارًا قبل التدريس واختبارًا بعده، ويُقارن مستوى الطلاب أنفسهم فيهما. يُربط كل طالب بكشف الصف، فتأكد من ربط الأسماء في صفحة كل اختبار.</p>
      ${done.length < 2 ? '<p class="alert">تحتاج اختبارين على الأقل سلّمهما طلاب.</p>' : `
      <div class="ct-range"><label class="field">الاختبار القبلي<select id="qs-pre">${done.map((q, i) => `<option value="${q.id}" ${i === done.length - 1 ? 'selected' : ''}>${esc(q.title)} — ${when(q.created_at)}</option>`).join('')}</select></label>
        <label class="field">الاختبار البعدي<select id="qs-post">${done.map((q, i) => `<option value="${q.id}" ${i === 0 ? 'selected' : ''}>${esc(q.title)} — ${when(q.created_at)}</option>`).join('')}</select></label></div>
      <div class="row"><button type="button" class="btn" id="qs-run">قارن</button></div>
      <div id="qs-impact"></div>`}`;
    $('#qs-back').onclick = mquiz;
    if (done.length < 2) return;
    $('#qs-run').onclick = e => busy(e.currentTarget, async () => {
      const pre = $('#qs-pre').value, post = $('#qs-post').value;
      const d = await ctx.call(url(`/impact?pre=${pre}&post=${post}`));
      const sign = x => (x > 0 ? '+' : '') + fmtN(x);
      $('#qs-impact').innerHTML = !d.rows.length ? '<p class="alert">لا يوجد طلاب حلّوا الاختبارين وارتبطوا بكشف الصف.</p>' : `
        <div class="qs-tiles">${tile(fmtN(d.pre_avg) + '%', 'متوسط القبلي')}${tile(fmtN(d.post_avg) + '%', 'متوسط البعدي')}${tile(`<bdi dir="ltr">${sign(d.change)}%</bdi>`, 'التغير')}${tile(d.gain == null ? '—' : fmtN(d.gain), 'الكسب المعدّل')}${tile(`${d.improved} من ${d.both}`, 'تحسّنوا')}</div>
        <p class="qs-verdict"><b>${esc(d.verdict)}</b></p>
        <p class="muted">الناجحون (50% فأكثر): ${d.pre_pass} قبل التدريس و${d.post_pass} بعده. تحسّن ${d.improved}، وثبت ${d.same}، وتراجع ${d.declined}.${d.only_pre || d.only_post ? ` ${d.only_pre + d.only_post} طالبًا حلّوا اختبارًا واحدًا فقط فلم يُحسبوا.` : ''}${d.unmatched ? ` ${d.unmatched} إجابة غير مربوطة بالكشف.` : ''}</p>
        <p class="muted qs-sub">الكسب المعدّل = (البعدي − القبلي) ÷ (100 − القبلي): كم تحقق من التحسن الممكن. 0.7 فأكثر أثر مرتفع، و0.3 فأكثر متوسط.</p>
        <div class="row"><button type="button" class="btn sm" id="qs-ipdf">تقرير PDF</button><button type="button" class="btn secondary sm" id="qs-ixlsx">Excel</button></div>
        <div class="table-wrap"><table class="list"><thead><tr><th>م</th><th>الطالب</th><th>القبلي</th><th>البعدي</th><th>التغير</th><th>الكسب المعدّل</th></tr></thead><tbody>
        ${d.rows.map((r, i) => `<tr><td>${i + 1}</td><td><bdi>${esc(r.name)}</bdi></td><td>${fmtN(r.pre)}%</td><td>${fmtN(r.post)}%</td>
          <td><span class="badge ${r.change > 0 ? 'ok' : r.change < 0 ? 'no' : ''}"><bdi dir="ltr">${sign(r.change)}</bdi></span></td><td>${r.gain == null ? '—' : fmtN(r.gain)}</td></tr>`).join('')}</tbody></table></div>`;
      if (d.rows.length) {
        $('#qs-ipdf').onclick = ev => busy(ev.currentTarget, () => download('/impact/report', {pre, post}, 'قياس-الأثر.pdf'));
        $('#qs-ixlsx').onclick = ev => busy(ev.currentTarget, () => download('/impact/report', {pre, post, fmt: 'xlsx'}, 'قياس-الأثر.xlsx'));
      }
    });
  }

  // ---------- سجل الملاحظات السلوكية: quick buttons or own words, for one student or several; a PDF per student ----------
  async function notes() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let data, editing = false;
    const picked = new Set();
    const name = id => roster.find(s => s.id === id)?.name || 'طالب محذوف';
    const load = async () => { data = await ctx.call(url('/notes')); };
    try { await load(); } catch (err) { msg(err.message, true); return; }
    box().innerHTML = `<p class="muted" style="margin-top:0">اختر طالبًا أو أكثر، ثم اضغط ملاحظة جاهزة أو اكتب ملاحظتك. الإيجابية تضيف نقطة في «لوحة الشرف» والسلبية تنقص نقطة.</p>
      <div class="row between"><label class="field" style="margin:0">التاريخ<input type="date" id="nt-day" value="${today()}" max="${today()}"></label>
        <div class="row"><button type="button" class="btn ghost sm" id="nt-all">تحديد الكل</button><button type="button" class="btn ghost sm" id="nt-none">إلغاء التحديد</button></div></div>
      <div class="nt-students" id="nt-students"></div>
      <div class="card nt-act">
        <div class="row between"><b id="nt-who">لم تختر طالبًا بعد</b><button type="button" class="btn ghost sm" id="nt-edit">تعديل الأزرار</button></div>
        <div class="nt-presets" id="nt-presets"></div>
        <div class="nt-own"><textarea id="nt-text" rows="2" maxlength="300" placeholder="أو اكتب ملاحظتك…" aria-label="ملاحظة بكلامك"></textarea>
          <div class="row"><button type="button" class="btn sm nt-good" data-own="good">+ إيجابية</button><button type="button" class="btn sm nt-bad" data-own="bad">− سلبية</button></div></div>
      </div>
      <h3 id="nt-list-h">آخر الملاحظات</h3>
      <div id="nt-list"></div>
      <div class="card nt-report"><h3 style="margin-top:0">تقرير طالب (PDF)</h3>
        <div class="ct-range"><label class="field">الطالب<select id="nt-r-st">${roster.map(s => `<option value="${esc(s.id)}">${esc(s.name)}</option>`).join('')}</select></label>
        <label class="field">من<input type="date" id="nt-r-a" value="${shift(today(), -90)}"></label><label class="field">إلى<input type="date" id="nt-r-b" value="${today()}"></label>
        <label class="field">التاريخ في التقرير<select id="nt-r-cal"><option value="hijri">هجري</option><option value="gregorian">ميلادي</option></select></label></div>
        <button type="button" class="btn secondary" id="nt-r-go">تنزيل التقرير</button></div>`;
    const renderStudents = () => {
      $('#nt-students').innerHTML = roster.map(s => {
        const c = data.counts[s.id] || {good: 0, bad: 0};
        return `<button type="button" class="nt-st${picked.has(s.id) ? ' on' : ''}" data-st="${esc(s.id)}" aria-pressed="${picked.has(s.id)}">${av(s)}<bdi>${esc(s.name)}</bdi>
          <small>${c.good ? `<span class="nt-g" dir="ltr">+${c.good}</span>` : ''}${c.bad ? `<span class="nt-b" dir="ltr">−${c.bad}</span>` : ''}</small></button>`;
      }).join('');
      const n = picked.size;
      $('#nt-who').textContent = !n ? 'لم تختر طالبًا بعد' : n === 1 ? `الملاحظة لـ ${name([...picked][0])}` : `الملاحظة لـ ${n === 2 ? 'طالبَين' : sWord(n)}`;
      if (n === 1) $('#nt-r-st').value = [...picked][0];
    };
    const renderPresets = () => {
      if (editing) {
        $('#nt-presets').innerHTML = `<div class="nt-pedit">${data.presets.map((p, i) => `<div class="row"><input type="text" maxlength="40" value="${esc(p.label)}" data-pl="${i}" aria-label="نص الزر">
            <select data-pk="${i}" aria-label="النوع"><option value="good" ${p.kind === 'good' ? 'selected' : ''}>إيجابية</option><option value="bad" ${p.kind === 'bad' ? 'selected' : ''}>سلبية</option></select>
            <button type="button" class="btn ghost sm" data-pd="${i}" aria-label="حذف الزر">✕</button></div>`).join('')}
          <div class="row"><button type="button" class="btn ghost sm" id="nt-padd">+ زر جديد</button><button type="button" class="btn sm" id="nt-psave">حفظ الأزرار</button></div></div>`;
        $$('[data-pl]').forEach(i => { i.oninput = () => { data.presets[+i.dataset.pl].label = i.value; }; });
        $$('[data-pk]').forEach(i => { i.onchange = () => { data.presets[+i.dataset.pk].kind = i.value; }; });
        $$('[data-pd]').forEach(b => { b.onclick = () => { data.presets = data.presets.filter((_, k) => k !== +b.dataset.pd); renderPresets(); }; });
        $('#nt-padd').onclick = () => { if (data.presets.length < 16) { data.presets.push({id: rid(), label: '', kind: 'good'}); renderPresets(); } };
        $('#nt-psave').onclick = e => busy(e.currentTarget, async () => {
          data.presets = (await ctx.call(url('/notes/presets'), {method: 'PUT', json: {presets: data.presets}})).presets;
          editing = false; renderPresets(); toast('حُفظت الأزرار.');
        });
        return;
      }
      $('#nt-presets').innerHTML = data.presets.map((p, i) => `<button type="button" class="btn sm ${p.kind === 'good' ? 'nt-good' : 'nt-bad'}" data-p="${i}">${p.kind === 'good' ? '+' : '−'} ${esc(p.label)}</button>`).join('')
        || '<p class="muted">لا توجد أزرار؛ اضغط «تعديل الأزرار».</p>';
      $$('[data-p]').forEach(b => { b.onclick = () => { const p = data.presets[+b.dataset.p]; send(b, p.kind, p.label, ''); }; });
    };
    const renderList = () => {
      const one = picked.size === 1 ? [...picked][0] : null;
      const items = (one ? data.notes.filter(n => n.student_id === one) : data.notes).slice(0, 40);
      $('#nt-list-h').textContent = one ? `ملاحظات ${name(one)}` : 'آخر الملاحظات';
      $('#nt-list').innerHTML = items.length ? `<ul class="nt-items">${items.map(n => `<li class="${n.kind}"><span class="nt-dot" aria-hidden="true">${n.kind === 'good' ? '+' : '−'}</span>
          <div><b><bdi>${esc(name(n.student_id))}</bdi></b> · <span class="muted">${esc(dayName(n.day))}</span><div><bdi>${esc([n.label, n.text].filter(Boolean).join(' — '))}</bdi></div></div>
          ${n.waiting ? '<span class="nt-wait">بانتظار الإرسال</span>' : `<button type="button" class="btn ghost sm" data-del="${n.id}">حذف</button>`}</li>`).join('')}</ul>`
        : '<p class="muted">لا توجد ملاحظات بعد.</p>';
      $$('[data-del]').forEach(b => { b.onclick = async () => {
        if (!await ctx.ask('حذف هذه الملاحظة؟ تُرجع نقطتها في لوحة الشرف.', {title: 'حذف الملاحظة؟', ok: 'حذف'})) return;
        try { await ctx.call(url('/notes/' + b.dataset.del), {method: 'DELETE'}); await load(); renderStudents(); renderList(); } catch (err) { msg(err.message, true); }
      }; });
    };
    async function send(btn, kind, label, textv) {
      if (!picked.size) { msg('اختر طالبًا واحدًا على الأقل.', true); return; }
      await busy(btn, async () => {
        const r = await ctx.call(url('/notes'), {method: 'POST', json: {students: [...picked], kind, label, text: textv, day: $('#nt-day').value || today()}});
        await load(); renderStudents(); renderList(); msg('');
        toast(`سُجّلت ملاحظة ${kind === 'good' ? 'إيجابية' : 'سلبية'} لـ ${r.added === 1 ? name([...picked][0]) : r.added === 2 ? 'طالبَين' : sWord(r.added)}.`);
      });
    }
    $('#nt-students').onclick = e => {
      const b = e.target.closest('[data-st]'); if (!b) return;
      if (picked.has(b.dataset.st)) picked.delete(b.dataset.st); else picked.add(b.dataset.st);
      renderStudents(); renderList();
    };
    $('#nt-all').onclick = () => { roster.forEach(s => picked.add(s.id)); renderStudents(); renderList(); };
    $('#nt-none').onclick = () => { picked.clear(); renderStudents(); renderList(); };
    $('#nt-edit').onclick = () => { editing = !editing; renderPresets(); };
    $$('[data-own]').forEach(b => { b.onclick = async () => {
      const t = $('#nt-text').value.trim();
      if (!t) { $('#nt-text').focus(); msg('اكتب الملاحظة أولًا.', true); return; }
      await send(b, b.dataset.own, '', t); $('#nt-text').value = '';
    }; });
    $('#nt-r-go').onclick = e => busy(e.currentTarget, () => download('/notes/report', {student: $('#nt-r-st').value, start: $('#nt-r-a').value, end: $('#nt-r-b').value, calendar: $('#nt-r-cal').value}, 'notes.pdf'));
    renderStudents(); renderPresets(); renderList();
  }

  // ---------- الخطة العلاجية: the students the teacher picks, the skills (bank lessons or typed), the ways of helping, two PDFs ----------
  async function remedial() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let data;
    try { data = await ctx.call(url('/remedial')); } catch (err) { msg(err.message, true); return; }
    const span = p => p.start && p.end ? `${dayName(p.start)} — ${dayName(p.end)}` : p.start ? `تبدأ ${dayName(p.start)}` : 'بدون مدة';
    box().innerHTML = `<p class="muted" style="margin-top:0">خطة للطلاب الذين يحتاجون علاجًا: اختر الطلاب والمهارات والأساليب، ثم نزّل خطة المجموعة أو صفحة لكل طالب.</p>
      <div class="row"><button type="button" class="btn" id="rm-new">+ خطة جديدة</button></div>
      <div id="rm-list" class="rm-list">${data.plans.length ? data.plans.slice().reverse().map(p => `<button type="button" class="card rm-item" data-open="${esc(p.id)}">
          <b>${esc(p.title || 'خطة علاجية')}</b><span class="muted">${esc(p.subject || '')}${p.subject ? ' · ' : ''}${sWord(p.students.length)} · ${esc(span(p))}</span></button>`).join('')
        : '<p class="muted">لا توجد خطط بعد.</p>'}</div>`;
    $('#rm-new').onclick = () => remedialOne({title: '', subject: (grade.subjects || [])[0]?.name || '', skills: [], methods: [], start: today(), end: shift(today(), 28), goal: '', students: []}, data);
    $$('[data-open]').forEach(b => { b.onclick = () => remedialOne(data.plans.find(p => p.id === b.dataset.open), data); });
  }

  function remedialOne(plan, data) {
    const isNew = !plan.id;
    plan = JSON.parse(JSON.stringify(plan));
    if (isNew) plan.id = [...crypto.getRandomValues(new Uint8Array(5))].map(b => b.toString(16).padStart(2, '0')).join('');
    const subs = grade.subjects || [];
    const chosen = () => new Map(plan.students.map(s => [s.id, s]));
    box().innerHTML = `<div class="row between"><button type="button" class="btn ghost sm" id="rm-back">→ الخطط</button>${isNew ? '' : '<button type="button" class="btn ghost sm" id="rm-del">حذف الخطة</button>'}</div>
      <div class="ct-range"><label class="field">عنوان الخطة<input type="text" id="rm-title" maxlength="80" placeholder="خطة علاجية" value="${esc(plan.title)}"></label>
        <label class="field">المادة<input type="text" id="rm-subject" maxlength="60" list="rm-subs" value="${esc(plan.subject)}"><datalist id="rm-subs">${subs.map(s => `<option value="${esc(s.name)}">`).join('')}</datalist></label>
        <label class="field">من<input type="date" id="rm-start" value="${esc(plan.start)}"></label><label class="field">إلى<input type="date" id="rm-end" value="${esc(plan.end)}"></label></div>
      <h3>الطلاب المشمولون بالخطة</h3>
      <div class="nt-students" id="rm-st"></div>
      <div id="rm-marks"></div>
      <h3>المهارات المستهدفة</h3>
      <ul class="rm-chips" id="rm-skills"></ul>
      <div class="row"><input type="text" id="rm-skill" maxlength="120" placeholder="اكتب مهارة ثم اضغط إضافة" aria-label="مهارة" style="flex:1;min-width:0"><button type="button" class="btn ghost sm" id="rm-skill-add">إضافة</button></div>
      ${subs.length ? `<details class="rm-bank"><summary>اختيار من دروس بنك الأسئلة</summary>
        <div class="row"><select id="rm-bsub" aria-label="المادة">${subs.map(s => `<option value="${s.id}">${esc(s.name)}</option>`).join('')}</select></div>
        <div id="rm-lessons" class="rm-lessons"></div></details>` : ''}
      <h3>الأساليب العلاجية</h3>
      <div class="rm-methods" id="rm-methods"></div>
      <div class="row"><input type="text" id="rm-method" maxlength="80" placeholder="أسلوب آخر…" aria-label="أسلوب آخر" style="flex:1;min-width:0"><button type="button" class="btn ghost sm" id="rm-method-add">إضافة</button></div>
      <label class="field">الهدف<textarea id="rm-goal" rows="2" maxlength="300" placeholder="مثال: أن يتقن الطالب المهارة بنسبة 80%">${esc(plan.goal)}</textarea></label>
      <div class="card rm-out"><h3 style="margin-top:0">تنزيل الخطة (PDF)</h3>
        <div class="ct-range"><label class="field">الشكل<select id="rm-mode">${Object.entries(data.modes).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select></label>
        <label class="field">التاريخ في الملف<select id="rm-cal"><option value="hijri">هجري</option><option value="gregorian">ميلادي</option></select></label></div>
        <button type="button" class="btn secondary" id="rm-go">تنزيل</button></div>`;
    const send = async () => { const r = await ctx.call(url('/remedial'), {method: 'PUT', json: {plan}});
      data.plans = data.plans.some(p => p.id === r.plan.id) ? data.plans.map(p => p.id === r.plan.id ? r.plan : p) : [...data.plans, r.plan]; };
    const save = () => later(send);
    const renderStudents = () => {
      const m = chosen();
      $('#rm-st').innerHTML = roster.map(s => `<button type="button" class="nt-st${m.has(s.id) ? ' on' : ''}" data-st="${esc(s.id)}" aria-pressed="${m.has(s.id)}"><bdi>${esc(s.name)}</bdi></button>`).join('');
      const list = plan.students.filter(s => roster.some(r => r.id === s.id));
      $('#rm-marks').innerHTML = list.length ? `<div class="table-wrap"><table class="rm-table"><thead><tr><th>الطالب</th><th>الدرجة قبل العلاج</th><th>ملاحظة</th></tr></thead><tbody>
        ${list.map(s => `<tr><td><bdi>${esc(roster.find(r => r.id === s.id).name)}</bdi></td><td><input type="text" maxlength="12" data-before="${esc(s.id)}" value="${esc(s.before)}" placeholder="مثل 4/10" aria-label="الدرجة قبل العلاج"></td>
          <td><input type="text" maxlength="120" data-note="${esc(s.id)}" value="${esc(s.note)}" aria-label="ملاحظة"></td></tr>`).join('')}</tbody></table></div>` : '<p class="muted">اضغط على أسماء الطلاب لاختيارهم.</p>';
      $$('[data-before]').forEach(i => { i.oninput = () => { plan.students.find(s => s.id === i.dataset.before).before = i.value; save(); }; });
      $$('[data-note]').forEach(i => { i.oninput = () => { plan.students.find(s => s.id === i.dataset.note).note = i.value; save(); }; });
    };
    const renderSkills = () => {
      $('#rm-skills').innerHTML = plan.skills.map((k, i) => `<li><bdi>${esc(k)}</bdi><button type="button" data-skd="${i}" aria-label="حذف المهارة">✕</button></li>`).join('') || '<li class="muted rm-none">لم تُضف مهارات بعد.</li>';
      $$('[data-skd]').forEach(b => { b.onclick = () => { plan.skills = plan.skills.filter((_, k) => k !== +b.dataset.skd); renderSkills(); renderLessons(); save(); }; });
    };
    const addSkill = t => { t = t.trim(); if (!t || plan.skills.includes(t)) return; if (plan.skills.length >= 15) { msg('الحد 15 مهارة.', true); return; } plan.skills.push(t); };
    let lessons = [];
    const renderLessons = () => {
      const el = $('#rm-lessons'); if (!el) return;
      el.innerHTML = lessons.length ? lessons.map(u => `<div class="rm-unit"><b>${esc(u.name)}</b>${u.lessons.map(l => `<label class="check-row"><input type="checkbox" data-les="${esc(l)}" ${plan.skills.includes(l) ? 'checked' : ''}> <bdi>${esc(l)}</bdi></label>`).join('')}</div>`).join('')
        : '<p class="muted">لا توجد دروس في هذه المادة.</p>';
      $$('[data-les]').forEach(c => { c.onchange = () => { if (c.checked) addSkill(c.dataset.les); else plan.skills = plan.skills.filter(k => k !== c.dataset.les); renderSkills(); save(); }; });
    };
    const loadLessons = async () => {
      try {
        const sub = (await ctx.call(`/profile/question-bank/subjects/${$('#rm-bsub').value}`)).subject;
        lessons = Object.values(sub.terms || {}).flatMap(t => t.units || []).map(u => ({name: u.name, lessons: (u.lessons || []).map(l => l.name)})).filter(u => u.lessons.length);
      } catch (err) { lessons = []; msg(err.message, true); }
      renderLessons();
    };
    const renderMethods = () => {
      const all = [...data.methods, ...plan.methods.filter(m => !data.methods.includes(m))];
      $('#rm-methods').innerHTML = all.map(m => `<label class="check-row"><input type="checkbox" data-m="${esc(m)}" ${plan.methods.includes(m) ? 'checked' : ''}> <bdi>${esc(m)}</bdi></label>`).join('');
      $$('[data-m]').forEach(c => { c.onchange = () => {
        if (c.checked && plan.methods.length >= 12) { c.checked = false; msg('الحد 12 أسلوبًا.', true); return; }
        plan.methods = c.checked ? [...plan.methods, c.dataset.m] : plan.methods.filter(m => m !== c.dataset.m); save();
      }; });
    };
    $('#rm-back').onclick = async () => { await flush(); remedial(); };
    if ($('#rm-del')) $('#rm-del').onclick = async () => {
      if (!await ctx.ask('حذف هذه الخطة؟', {title: 'حذف الخطة؟', ok: 'حذف'})) return;
      try { await ctx.call(url('/remedial/' + plan.id), {method: 'DELETE'}); remedial(); } catch (err) { msg(err.message, true); }
    };
    [['#rm-title', 'title'], ['#rm-subject', 'subject'], ['#rm-start', 'start'], ['#rm-end', 'end'], ['#rm-goal', 'goal']].forEach(([sel, k]) => { $(sel).oninput = () => { plan[k] = $(sel).value; save(); }; });
    $('#rm-st').onclick = e => {
      const b = e.target.closest('[data-st]'); if (!b) return;
      const id = b.dataset.st;
      plan.students = plan.students.some(s => s.id === id) ? plan.students.filter(s => s.id !== id) : [...plan.students, {id, before: '', note: ''}];
      renderStudents(); save();
    };
    const skillIn = () => { addSkill($('#rm-skill').value); $('#rm-skill').value = ''; renderSkills(); renderLessons(); save(); };
    $('#rm-skill-add').onclick = skillIn;
    $('#rm-skill').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); skillIn(); } };
    $('#rm-method-add').onclick = () => {
      const t = $('#rm-method').value.trim(); if (!t || plan.methods.includes(t)) return;
      if (plan.methods.length >= 12) { msg('الحد 12 أسلوبًا.', true); return; }
      plan.methods.push(t); $('#rm-method').value = ''; renderMethods(); save();
    };
    if ($('#rm-bsub')) { $('#rm-bsub').onchange = loadLessons; box().querySelector('.rm-bank').addEventListener('toggle', e => { if (e.target.open && !lessons.length) loadLessons(); }); }
    $('#rm-go').onclick = e => busy(e.currentTarget, async () => {
      await flush();
      if (!data.plans.some(p => p.id === plan.id)) await send();
      await download(`/remedial/${plan.id}/file`, {mode: $('#rm-mode').value, calendar: $('#rm-cal').value}, 'plan.pdf');
    });
    renderStudents(); renderSkills(); renderMethods();
  }

  // ---------- التقرير الشهري: a month of the grade in one PDF for the principal ----------
  async function monthly() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let months;
    try { months = (await ctx.call(url('/monthly'))).months; } catch (err) { msg(err.message, true); return; }
    const hij = months.filter(m => m.calendar === 'hijri'), gre = months.filter(m => m.calendar === 'gregorian');
    box().innerHTML = `<p class="muted" style="margin-top:0">تقرير للمدير عن شهر من الصف: الحضور والغياب (بدون أيام الإجازات)، والملاحظات السلوكية والطلاب الذين تكررت عليهم، والخطط العلاجية، والاختبارات القصيرة بالجوال، وأوائل لوحة الشرف. نزّله وأرسله للمدير.</p>
      <div class="ct-range"><label class="field">الشهر<select id="mo-month">
          <optgroup label="هجري">${hij.map((m, i) => `<option value="h${i}">${esc(m.label)}</option>`).join('')}</optgroup>
          <optgroup label="ميلادي">${gre.map((m, i) => `<option value="g${i}">${esc(m.label)}</option>`).join('')}</optgroup>
          <option value="custom">فترة أخرى…</option></select></label>
        <label class="field">من<input type="date" id="mo-a"></label><label class="field">إلى<input type="date" id="mo-b"></label>
        <label class="field">التاريخ في التقرير<select id="mo-cal"><option value="hijri">هجري</option><option value="gregorian">ميلادي</option></select></label></div>
      <button type="button" class="btn" id="mo-go">تنزيل التقرير الشهري (PDF)</button>`;
    const pick = () => {
      const v = $('#mo-month').value, m = v === 'custom' ? null : (v[0] === 'h' ? hij : gre)[+v.slice(1)];
      if (m) { $('#mo-a').value = m.start; $('#mo-b').value = m.end; $('#mo-cal').value = m.calendar; }
      return m;
    };
    $('#mo-month').onchange = pick;
    ['#mo-a', '#mo-b'].forEach(s => { $(s).onchange = () => { $('#mo-month').value = 'custom'; }; });
    pick();
    $('#mo-go').onclick = e => busy(e.currentTarget, () => {
      const v = $('#mo-month').value, m = v === 'custom' ? null : (v[0] === 'h' ? hij : gre)[+v.slice(1)];
      return download('/monthly/file', {start: $('#mo-a').value, end: $('#mo-b').value, calendar: $('#mo-cal').value, label: m ? m.label : ''}, 'monthly.pdf');
    });
  }

  // ---------------------------------------------------------------- تقارير أولياء الأمور
  async function parents() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let links = (await ctx.call(url('/reports'))).links;
    const wa = (s, l) => 'https://wa.me/?text=' + encodeURIComponent(`تقرير ${s.name} في ${grade.name}: ${l.url}`);
    const views = l => l.views ? `فُتح ${l.views === 1 ? 'مرة' : l.views === 2 ? 'مرتين' : l.views + ' مرات'}` : 'لم يُفتح بعد';
    const row = s => {
      const l = links[s.id];
      return `<li class="ct-rep" data-sid="${esc(s.id)}"><div class="ct-rep-top">${av(s)}<b><bdi>${esc(s.name)}</bdi></b>
        ${l ? `<span class="ct-tag ok">الرابط جاهز · ${views(l)}</span>` : '<span class="ct-tag">بلا رابط</span>'}
        <div class="row ct-rep-acts">${l
          ? `<a class="btn sm" href="${wa(s, l)}" target="_blank" rel="noopener">واتساب</a>
             <button type="button" class="btn secondary sm" data-copy>نسخ الرابط</button>
             <a class="btn ghost sm" href="${esc(l.url)}" target="_blank" rel="noopener">فتح</a>`
          : `<button type="button" class="btn sm" data-make>إنشاء الرابط</button>`}
          <a class="btn ghost sm" href="${url('/reports/' + encodeURIComponent(s.id) + '/pdf')}">PDF</a>
          ${l ? '<button type="button" class="btn ghost sm red-text" data-stop>إيقاف</button>' : ''}</div></div>
        <details class="ct-rep-note"${l && l.note ? ' open' : ''}><summary>ملاحظة المعلم في التقرير</summary>
          <textarea rows="2" maxlength="600" placeholder="مثال: متميز في المشاركة، ونحتاج متابعة الواجبات في البيت.">${esc(l ? l.note : '')}</textarea>
          <button type="button" class="btn ghost sm" data-note>حفظ الملاحظة</button></details></li>`;
    };
    const draw = () => {
      const n = Object.keys(links).length;
      box().innerHTML = `<p class="muted">لكل طالب رابط خاص يفتحه ولي أمره: غيابه ودرجاته ونقاطه وملاحظتك، بهوية مدرستك. يعرض الرابط دائمًا آخر ما سجّلته، ولا يظهر فيه أي طالب آخر.</p>
        <div class="row ct-rep-all">${n < roster.length ? `<button type="button" class="btn" id="rep-all">روابط للصف كله</button>` : ''}
          <a class="btn secondary" href="${url('/reports.zip')}">تقارير الصف PDF (ملف مضغوط)</a>
          ${n ? '<button type="button" class="btn ghost red-text" id="rep-stop">إيقاف كل الروابط</button>' : ''}</div>
        <ul class="ct-reps">${roster.map(row).join('')}</ul>`;
      const all = $('#rep-all');
      if (all) all.onclick = e => busy(e.currentTarget, async () => { links = (await ctx.call(url('/reports'), {method: 'POST'})).links; draw(); msg('أُنشئت روابط الطلاب.'); });
      const st = $('#rep-stop');
      if (st) st.onclick = async () => {
        const ok = window.platformConfirm ? await window.platformConfirm('إيقاف روابط كل الطلاب؟ لن تفتح لأحد، والروابط الجديدة تكون مختلفة.', {ok: 'إيقاف', danger: true}) : confirm('إيقاف كل الروابط؟');
        if (!ok) return;
        await ctx.call(url('/reports/all'), {method: 'DELETE'}); links = {}; draw();
      };
      $$('.ct-rep').forEach(li => {
        const sid = li.dataset.sid, s = roster.find(x => x.id === sid);
        const put = async note => { links[sid] = (await ctx.call(url('/reports/' + encodeURIComponent(sid)), {method: 'PUT', json: note === undefined ? {} : {note}})).link; };
        const b = (sel, fn) => { const el = li.querySelector(sel); if (el) el.onclick = fn; };
        b('[data-make]', e => busy(e.currentTarget, async () => { await put(); draw(); }));
        b('[data-note]', e => busy(e.currentTarget, async () => { await put(li.querySelector('textarea').value); draw(); toast ? toast('حُفظت الملاحظة.', 'ok') : msg('حُفظت الملاحظة.'); }));
        b('[data-copy]', async () => { try { await navigator.clipboard.writeText(links[sid].url); msg(`نُسخ رابط ${s.name}.`); } catch (e) { prompt('انسخ الرابط:', links[sid].url); } });
        b('[data-stop]', async () => { await ctx.call(url('/reports/' + encodeURIComponent(sid)), {method: 'DELETE'}); delete links[sid]; draw(); });
      });
    };
    draw();
  }

  // ---------------------------------------------------------------- تحليل الاختبار الورقي (paper_exams.py)
  const ORD = ['الأول', 'الثاني', 'الثالث', 'الرابع', 'الخامس', 'السادس', 'السابع', 'الثامن', 'التاسع', 'العاشر'];
  const qName = i => i < ORD.length ? `السؤال ${ORD[i]}` : `السؤال ${i + 1}`;
  const PKIND = {mcq: 'اختيار', tf: 'صح وخطأ', essay: 'مقالي', other: ''};
  const num = v => { const t = String(v ?? '').trim().replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d)).replace(/[٫,]/g, '.'); if (!t) return null; const x = Number(t); return Number.isFinite(x) ? x : NaN; };
  const fmt = x => String(Math.round(x * 100) / 100);
  // the last exam of «معد الأسئلة» kept in this browser: its parts and their marks
  function builderExam() {
    let S = null;
    try { S = JSON.parse(localStorage.getItem('exam_builder_draft') || 'null'); } catch (_) { return null; }
    const parts = (S && Array.isArray(S.parts) ? S.parts : []).filter(p => (p.items || []).some(i => (i.text || '').trim()));
    if (!parts.length) return null;
    return {title: (S.title || '').trim(), questions: parts.map((p, i) => ({name: qName(i), kind: PKIND[p.type] !== undefined ? p.type : 'other', max: num((String(p.marks || '').match(/[\d٠-٩]+(?:[.,٫][\d٠-٩]+)?/) || [''])[0]) || ''}))};
  }
  async function paper() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    let data;
    try { data = await ctx.call(url('/paper-exams')); } catch (err) { msg(err.message, true); return; }
    const list = data.exams.slice().reverse();
    box().innerHTML = `<p class="muted" style="margin-top:0">بعد ما تصحح الاختبار الورقي، اكتب درجة كل طالب في كل سؤال، ويطلع لك التحليل على طول.</p>
      <div class="row"><button type="button" class="btn" id="pe-new">+ اختبار جديد</button></div>
      <div class="rm-list">${list.length ? list.map(e => { const s = data.summaries[e.id] || {};
        return `<button type="button" class="card rm-item" data-open="${esc(e.id)}"><b>${esc(e.title)}</b><span class="muted">${esc(e.date)} · ${e.questions.length === 1 ? 'سؤال واحد' : e.questions.length + ' أسئلة'} · ${s.sat ? `${sWord(s.sat)}، المتوسط ${fmt(s.avg)} من ${fmt(s.max)}` : 'ما انرصدت الدرجات بعد'}</span></button>`; }).join('')
        : '<p class="muted">لا توجد اختبارات بعد.</p>'}</div>`;
    $('#pe-new').onclick = () => {
      if (data.exams.length >= data.limits.exams) { msg(`وصلت إلى الحد (${data.limits.exams} اختبارًا في الصف)؛ احذف اختبارًا قديمًا.`, true); return; }
      const b = builderExam();
      paperOne({title: b?.title || '', date: today(), pass: 50, source: b ? b.title || 'معد الأسئلة' : '', questions: b ? b.questions : [{name: qName(0), kind: 'other', max: ''}], marks: {}, absent: [], _new: true, _from: b ? 'builder' : 'own'}, data);
    };
    $$('[data-open]').forEach(b => { b.onclick = () => paperOne(data.exams.find(e => e.id === b.dataset.open), data); });
  }
  function paperOne(exam, data) {
    exam = JSON.parse(JSON.stringify(exam));
    if (!exam.id) exam.id = [...crypto.getRandomValues(new Uint8Array(4))].map(b => b.toString(16).padStart(2, '0')).join('');
    const built = builderExam();
    let editQs = !!exam._new && exam._from === 'own';
    const top = () => exam.questions.reduce((a, q) => a + (Number(q.max) || 0), 0);
    const valid = () => exam.questions.length && exam.questions.every(q => Number(q.max) > 0);
    const store = () => later(async () => {
      if (!valid()) throw new Error('اكتب درجة كل سؤال.');
      const r = await ctx.call(url('/paper-exams'), {method: 'PUT', json: {exam: {...exam, _new: undefined, _from: undefined}}});
      exam.questions = r.exam.questions; delete exam._new;
    });
    const passOpts = () => [40, 50, 60].map(p => `<option value="${p}"${exam.pass === p ? ' selected' : ''}>${p}%${top() ? ` (${fmt(top() * p / 100)} من ${fmt(top())})` : ''}</option>`).join('');
    const draw = () => {
      const absent = new Set(exam.absent);
      box().innerHTML = `<div class="row between"><button type="button" class="btn ghost sm" id="pe-back">→ الاختبارات</button>${exam._new ? '' : '<button type="button" class="btn ghost sm" id="pe-del">حذف الاختبار</button>'}</div>
        ${exam._new ? `<div class="pe-src" role="radiogroup" aria-label="الأسئلة ودرجاتها"><span>الأسئلة ودرجاتها:</span>
          ${built ? `<button type="button" class="pe-chip${exam._from === 'builder' ? ' on' : ''}" data-from="builder" role="radio" aria-checked="${exam._from === 'builder'}">من آخر اختبار في «معد الأسئلة»${built.title ? `: <bdi>${esc(built.title)}</bdi>` : ''}</button>` : ''}
          <button type="button" class="pe-chip${exam._from === 'own' ? ' on' : ''}" data-from="own" role="radio" aria-checked="${exam._from === 'own'}">أكتبها بنفسي</button>
          ${built ? '' : '<small class="muted">ما لقيت اختبارًا من «معد الأسئلة» في هذا المتصفح.</small>'}</div>` : ''}
        <div class="ct-range">
          <label class="field">اسم الاختبار<input type="text" id="pe-title" maxlength="80" placeholder="مثال: اختبار الفترة الأولى" value="${esc(exam.title)}"></label>
          <label class="field">التاريخ<input type="date" id="pe-date" value="${esc(exam.date)}"></label>
          <label class="field">درجة النجاح<select id="pe-pass">${passOpts()}</select></label>
        </div>
        <details class="pe-qs"${editQs ? ' open' : ''}><summary>الأسئلة ودرجاتها (${exam.questions.length === 1 ? 'سؤال واحد' : exam.questions.length + ' أسئلة'}، المجموع ${fmt(top())})</summary>
          <div id="pe-qrows">${exam.questions.map((q, i) => `<div class="row pe-qrow" data-i="${i}">
            <label class="field">السؤال<input type="text" maxlength="40" data-q="name" value="${esc(q.name)}"></label>
            <label class="field">النوع<select data-q="kind">${Object.entries({other: '—', mcq: 'اختيار', tf: 'صح وخطأ', essay: 'مقالي'}).map(([k, v]) => `<option value="${k}"${q.kind === k ? ' selected' : ''}>${v}</option>`).join('')}</select></label>
            <label class="field">الدرجة<input type="text" inputmode="decimal" data-q="max" value="${esc(q.max)}" class="pe-num"></label>
            ${exam.questions.length > 1 ? '<button type="button" class="btn ghost sm" data-q="drop">حذف</button>' : ''}</div>`).join('')}</div>
          ${exam.questions.length < data.limits.questions ? '<button type="button" class="btn secondary sm" id="pe-addq">+ سؤال</button>' : ''}
        </details>
        <div class="pe-wrap"><table class="pe-grid"><thead><tr><th>الطالب</th>${exam.questions.map(q => `<th>${esc(q.name)}<small>من ${esc(fmt(Number(q.max) || 0))}</small></th>`).join('')}<th>المجموع<small>من ${fmt(top())}</small></th></tr></thead>
          <tbody>${roster.map(s => absent.has(s.id)
            ? `<tr class="pe-absent"><td><button type="button" class="pe-name" data-abs="${esc(s.id)}" aria-label="${esc(s.name)}: غائب، اضغط للرجوع">${esc(s.name)}</button></td><td colspan="${exam.questions.length}">غائب يوم الاختبار</td><td>—</td></tr>`
            : `<tr data-s="${esc(s.id)}"><td><button type="button" class="pe-name" data-abs="${esc(s.id)}" title="اضغط لتعليمه غائب">${esc(s.name)}</button></td>${exam.questions.map(q => { const v = (exam.marks[s.id] || {})[q.id]; return `<td><input type="text" inputmode="decimal" class="pe-num" data-q="${esc(q.id)}" value="${v ?? ''}" aria-label="${esc(s.name)}: ${esc(q.name)}"></td>`; }).join('')}<td class="pe-tot"></td></tr>`).join('')}</tbody></table></div>
        <p class="muted pe-hint">الطالب الغائب تضغط على اسمه ويتعلّم «غائب». الخانة اللي درجتها أكبر من درجة السؤال تتلوّن بالأحمر ولا تنحفظ لين تصححها. والحفظ يصير تلقائي.</p>
        <div class="row"><button type="button" class="btn" id="pe-show">عرض التحليل</button></div>`;
      bind();
    };
    const rowTotal = tr => {
      const sid = tr.dataset.s, got = exam.marks[sid] || {};
      const all = exam.questions.every(q => got[q.id] !== undefined);
      const t = exam.questions.reduce((a, q) => a + (got[q.id] || 0), 0);
      const cell = tr.querySelector('.pe-tot');
      cell.textContent = all ? fmt(t) : Object.keys(got).length ? `${fmt(t)} …` : '—';
      cell.classList.toggle('low', all && top() && 100 * t / top() < exam.pass);
    };
    function bind() {
      const chips = box().querySelectorAll('[data-from]');
      chips.forEach(c => { c.onclick = () => {
        exam._from = c.dataset.from;
        if (exam._from === 'builder' && built) { exam.questions = built.questions.map(q => ({...q})); exam.source = built.title || 'معد الأسئلة'; if (!exam.title) exam.title = built.title; editQs = false; }
        else { exam.questions = [{name: qName(0), kind: 'other', max: ''}]; exam.source = ''; editQs = true; }
        exam.marks = {}; draw();
      }; });
      $('#pe-back').onclick = async () => { await flush(); paper(); };
      const del = $('#pe-del');
      if (del) del.onclick = async () => {
        if (!await ctx.ask('حذف الاختبار وكل درجاته؟', {title: 'حذف الاختبار؟', ok: 'حذف'})) return;
        clearTimeout(timer); timer = null;
        try { await ctx.call(url(`/paper-exams/${exam.id}`), {method: 'DELETE'}); paper(); } catch (err) { msg(err.message, true); }
      };
      $('#pe-title').oninput = e => { exam.title = e.target.value; store(); };
      $('#pe-date').onchange = e => { exam.date = e.target.value; store(); };
      $('#pe-pass').onchange = e => { exam.pass = Number(e.target.value); $$('tr[data-s]').forEach(rowTotal); store(); };
      box().querySelector('.pe-qs').ontoggle = e => { editQs = e.target.open; };
      $$('.pe-qrow').forEach(r => {
        const q = exam.questions[Number(r.dataset.i)];
        r.querySelector('[data-q="name"]').oninput = e => { q.name = e.target.value; store(); };
        r.querySelector('[data-q="kind"]').onchange = e => { q.kind = e.target.value; store(); };
        const mx = r.querySelector('[data-q="max"]');
        mx.onchange = () => { const v = num(mx.value); q.max = v && v > 0 ? v : ''; draw(); if (valid()) store(); };
        const d = r.querySelector('[data-q="drop"]');
        if (d) d.onclick = () => { exam.questions.splice(Number(r.dataset.i), 1); draw(); if (valid()) store(); };
      });
      const add = $('#pe-addq');
      if (add) add.onclick = () => { exam.questions.push({name: qName(exam.questions.length), kind: 'other', max: ''}); editQs = true; draw(); };
      $$('[data-abs]').forEach(b => { b.onclick = () => {
        const sid = b.dataset.abs, i = exam.absent.indexOf(sid);
        if (i >= 0) exam.absent.splice(i, 1); else { exam.absent.push(sid); delete exam.marks[sid]; }
        draw(); if (valid()) store();
      }; });
      $$('tr[data-s]').forEach(tr => {
        rowTotal(tr);
        tr.querySelectorAll('input[data-q]').forEach(inp => {
          inp.oninput = () => {
            const q = exam.questions.find(x => x.id === inp.dataset.q), v = num(inp.value), sid = tr.dataset.s;
            const bad = v !== null && (Number.isNaN(v) || v < 0 || v > Number(q.max));
            inp.classList.toggle('bad', bad); inp.setAttribute('aria-invalid', String(bad));
            if (bad) return;
            exam.marks[sid] = exam.marks[sid] || {};
            if (v === null) delete exam.marks[sid][q.id]; else exam.marks[sid][q.id] = v;
            rowTotal(tr);
            if (valid()) store();
          };
          inp.onkeydown = e => {  // Enter goes down the column, as in a register
            if (e.key !== 'Enter') return;
            e.preventDefault();
            const rows = $$('tr[data-s]'), k = rows.indexOf(tr), col = inp.dataset.q;
            const next = rows[k + 1]?.querySelector(`input[data-q="${CSS.escape(col)}"]`);
            if (next) next.focus();
          };
        });
      });
      // the questions' ids are given by the server: a new exam is saved before its marks can be typed
      if (!exam.questions.every(q => q.id)) {
        $$('tr[data-s] input').forEach(i => { i.disabled = true; });
        if (valid()) { later(async () => {
          const r = await ctx.call(url('/paper-exams'), {method: 'PUT', json: {exam: {...exam, _new: undefined, _from: undefined}}});
          exam.questions = r.exam.questions; exam.id = r.exam.id; delete exam._new; draw();
        }, 50); }
      }
      $('#pe-show').onclick = e => busy(e.currentTarget, async () => {
        if (!valid()) throw new Error('اكتب درجة كل سؤال.');
        await flush();
        paperReport(exam, data);
      });
    }
    draw();
  }
  async function paperReport(exam, data) {
    const a = await ctx.call(url(`/paper-exams/${exam.id}/analysis`));
    const books = (await ctx.call(url('/marks')).catch(() => ({books: []}))).books || [];
    const pctOf = x => `${fmt(x)}%`;
    const sat = a.sat;
    box().innerHTML = `<div class="row between"><button type="button" class="btn ghost sm" id="pe-edit">→ رصد الدرجات</button></div>
      <h3 class="pe-h">تحليل: <bdi>${esc(a.title)}</bdi></h3>
      <p class="muted">${esc(grade.name)} · ${sat ? `${sWord(sat)} اختبروا` : 'ما فيه طالب مكتملة درجاته'}${a.absent.length ? `، وغاب ${a.absent.length === 1 ? 'واحد' : sWord(a.absent.length)}` : ''}</p>
      ${a.missing.length ? `<p class="alert">درجاتهم ناقصة وما دخلوا في التحليل: ${a.missing.map(m => esc(m.name)).join('، ')}.</p>` : ''}
      ${sat ? `<div class="pe-sum">
          <div><b>${fmt(a.avg)} <small>من ${fmt(a.max)}</small></b><span>متوسط الصف</span></div>
          <div><b>${a.passed} من ${sat}</b><span>نجحوا (${pctOf(a.pass_pct)})</span></div>
          <div><b>${fmt(a.high)}</b><span>أعلى درجة</span></div>
          <div><b>${fmt(a.low)}</b><span>أقل درجة</span></div></div>
        <section class="pe-sec"><h4>متوسط كل سؤال</h4>${a.questions.map(q => `<div class="pe-qb${q.n === a.weakest ? ' weak' : ''}"><span>${esc(q.name)}${q.kind ? ` (${esc(q.kind)})` : ''}${q.n === a.weakest ? '<em>أضعف سؤال</em>' : ''}</span>
          <span class="pe-tr" role="img" aria-label="${esc(q.name)}: ${pctOf(q.share)}"><i style="width:${Math.max(0, Math.min(100, q.share))}%"></i></span><span class="pe-v">${pctOf(q.share)}</span></div>`).join('')}</section>
        <section class="pe-sec"><h4>توزيع الطلاب</h4><div class="pe-bands">${a.bands.map(b => `<div class="pe-band${b.fail ? ' fail' : ''}"><b>${b.count}</b><span>${esc(b.label)}</span></div>`).join('')}</div></section>
        <section class="pe-sec"><h4>دون النجاح (${a.below.length})</h4>${a.below.length ? `<ul class="pe-list">${a.below.map(s => `<li>${esc(s.name)}<small>${fmt(s.total)}</small></li>`).join('')}</ul>
          <button type="button" class="btn" id="pe-rem">خطة علاجية لهم</button>` : '<p class="muted">كل الطلاب نجحوا.</p>'}</section>
        <section class="pe-sec"><h4>إضافة المجموع لسجل الدرجات</h4><p class="muted">ما تنضاف الدرجات للسجل إلا إذا ضغطت الزر.</p>
          <div class="ct-range">${books.length ? `<label class="field">السجل<select id="pe-book">${books.map(b => `<option value="${esc(b.id)}">${esc(b.name)}</option>`).join('')}</select></label>` : ''}
          <label class="field">اسم العمود<input type="text" id="pe-col" maxlength="40" value="${esc(a.title)}"></label></div>
          <button type="button" class="btn secondary" id="pe-push">إضافة المجموع لسجل الدرجات</button></section>
        <div class="row"><button type="button" class="btn secondary" id="pe-pdf">تنزيل PDF</button><button type="button" class="btn secondary" id="pe-xlsx">تنزيل Excel</button></div>`
        : '<p class="muted">اكتب درجات الطلاب في كل الأسئلة، ويطلع التحليل.</p>'}`;
    $('#pe-edit').onclick = () => paperOne(exam, data);
    if (!sat) return;
    const rem = $('#pe-rem');
    if (rem) rem.onclick = e => busy(e.currentTarget, async () => {
      const d = await ctx.call(url('/remedial'));
      kind = 'remedial';
      const weak = a.weakest ? a.questions[a.weakest - 1] : null;
      remedialOne({title: `خطة علاجية: ${a.title}`, subject: (grade.subjects || [])[0]?.name || '', skills: weak ? [`${weak.name} في ${a.title}`] : [], methods: [],
        start: today(), end: shift(today(), 28), goal: `رفع مستوى الطلاب فوق درجة النجاح في ${a.title}.`,
        students: a.below.map(s => ({id: s.id, before: `${fmt(s.total)} من ${fmt(a.max)}`, note: ''}))}, d);
    });
    $('#pe-push').onclick = e => busy(e.currentTarget, async () => {
      const r = await ctx.call(url(`/paper-exams/${exam.id}/to-marks`), {method: 'POST', json: {book: $('#pe-book')?.value, name: $('#pe-col').value}});
      toast(`انضاف مجموع ${sWord(r.added)} إلى «${r.book}» في عمود «${r.column}».`);
    });
    $('#pe-pdf').onclick = e => busy(e.currentTarget, () => download(`/paper-exams/${exam.id}/report`, {fmt: 'pdf'}, 'تحليل.pdf'));
    $('#pe-xlsx').onclick = e => busy(e.currentTarget, () => download(`/paper-exams/${exam.id}/report`, {fmt: 'xlsx'}, 'تحليل.xlsx'));
  }

  const TOOLS = {students, mquiz, paper, notes, remedial, monthly, parents, attendance, marks, certificates, random, plan, games,
    'games-honor': gameHonor, 'games-points': gamePoints, 'games-quiz': gameQuiz, 'games-wheel': gameWheel, 'games-teams': gameTeams,
    'games-tf': gameTf, 'games-memory': gameMemory, 'games-bingo': gameBingo};
  // what class_games.js needs from here
  const KIT = {
    box, $, $$, esc, shuffle, msg, today, sWord, CFG, TONES, FX, fullBtn, bindFull, results, bankPicker, rightText, teamsNote,
    loadTeams, saveTeams, get grade() { return grade; }, get roster() { return roster; }, get ctx() { return ctx; },
    setStop(fn) { stopper = fn; },
  };
  window.addEventListener('mj-synced', () => {
    if (grade && (kind === 'notes' || kind === 'attendance') && box() && !document.querySelector('#ct-body input:focus')) window.ClassTools.open(kind, grade, ctx);
  });
  window.ClassTools = {
    GAMES,
    gameIcon: k => { const x = gameItems().find(i => i[0] === k); return x ? gameSvg(x[2]) : ''; },
    async open(k, g, c) {
      await flush(); stop();
      if (document.fullscreenElement) document.exitFullscreen?.();
      kind = k; grade = g; ctx = c; msg(''); saved('');
      box().innerHTML = '<p class="muted"><span class="spinner"></span> جارٍ التحميل…</p>';
      try { roster = (await ctx.call(url('/students'))).students; }
      catch (err) { box().innerHTML = ''; msg(err.message, true); return; }
      const more = k.startsWith('games-') && window.ClassGames && window.ClassGames.play[k.slice(6)];
      if (more) await more(KIT); else await TOOLS[k]();
      box().querySelectorAll('[data-goto]').forEach(b => {
        b.onclick = () => window.dispatchEvent(new CustomEvent('qb-goto', {detail: b.dataset.goto}));
      });
    },
    // what was saved without internet has been sent: show the server's copy of the open tool
    get kind() { return kind; },
    async leave() { stop(); sendAwards(); if (document.fullscreenElement) document.exitFullscreen?.(); await flush(); },
  };
})();
