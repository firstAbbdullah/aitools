// صفوفي: the tools inside a grade besides the question bank. question_bank.js opens them with ClassTools.open(kind, grade, ctx):
// كشف الطلاب، الغياب والحضور، سجل الدرجات، شهادات الشكر، الاختيار العشوائي والمجموعات، توزيع المنهج.
(() => {
  const box = () => document.getElementById('ct-body');
  if (!document.getElementById('qb-config')) return;
  const CFG = JSON.parse(document.getElementById('qb-config').textContent), L = CFG.limits;
  const ST = CFG.statuses;  // p حاضر، l متأخر، e غائب بعذر، a غائب
  const D = window.Dictation;
  let ctx = null, grade = null, roster = [], timer = null, saver = null, kind = null;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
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
      $('#ct-roster').innerHTML = roster.map((s, i) => `<li data-id="${esc(s.id)}"><span class="ct-n">${i + 1}</span>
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
        <span class="muted" id="ct-tally" aria-live="polite"></span>
      </div>
      <ol class="ct-att" id="ct-att"></ol>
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
      $('#ct-tally').textContent = Object.entries(n).filter(([, v]) => v).map(([k, v]) => `${ST[k]}: ${v}`).join(' · ') + (left ? `${Object.values(n).some(Boolean) ? ' · ' : ''}لم يُحضَّر: ${left}` : '');
    };
    const saveDay = () => later(() => ctx.call(url(`/attendance/${day}`), {method: 'PUT', json: {marks}}), 400);
    const render = () => {
      $('#ct-att').innerHTML = roster.map((s, i) => `<li data-id="${esc(s.id)}" class="${marks[s.id] ? 'st-' + marks[s.id] : ''}">
          <span class="ct-n">${i + 1}</span><span class="ct-name"><bdi>${esc(s.name)}</bdi></span>
          <span class="ct-st" role="radiogroup" aria-label="حالة ${esc(s.name)}">${Object.entries(ST).map(([k, v]) =>
            `<button type="button" role="radio" class="st-${k}${marks[s.id] === k ? ' on' : ''}" aria-checked="${marks[s.id] === k}" data-st="${k}">${v}</button>`).join('')}</span></li>`).join('');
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
      try { marks = (await ctx.call(url(`/attendance?start=${d}&end=${d}`))).days[d] || {}; }
      catch (err) { msg(err.message, true); marks = {}; }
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
      try { days = (await ctx.call(url(`/attendance?start=${r.start}&end=${r.end}`))).days; }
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
      if (nb) nb.onclick = () => {
        const suggest = subjects.find(n => !data.books.some(b => b.name === n)) || '';
        const name = (prompt('اسم السجل (مثل اسم المادة):', suggest) || '').trim().slice(0, L.name);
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
        tr.querySelector('.ct-pct').textContent = got.length && total ? `${Math.round(100 * t / total)}%` : '';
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
      $('#ct-rename-book').onclick = () => {
        const name = (prompt('الاسم الجديد للسجل:', book.name) || '').trim().slice(0, L.name);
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
  function certificates() {
    if (!roster.length) { box().innerHTML = noRoster(); return; }
    const hijri = new Intl.DateTimeFormat('ar-SA-u-ca-islamic-umalqura-nu-latn', {year: 'numeric', month: '2-digit', day: '2-digit'}).format(new Date());
    box().innerHTML = `
      <div class="ct-cert">
        <div class="ct-cert-form">
          <label class="field">عنوان الشهادة<input type="text" id="ct-title" maxlength="80" value="شهادة شكر وتقدير"></label>
          <label class="field">الشهادة لـ<select id="ct-gender"><option value="m">طالب</option><option value="f">طالبة</option></select></label>
          <label class="field ct-wide">نص الشهادة<textarea id="ct-text" rows="4" maxlength="${L.cert_text}"></textarea></label>
          <p class="hint ct-wide">يُستبدل {الاسم} باسم كل طالب، و{الصف} باسم الصف.</p>
          <label class="field">الصفة<input type="text" id="ct-role" maxlength="60" value="معلم المادة"></label>
          <label class="field">الاسم تحت التوقيع<input type="text" id="ct-signer" maxlength="80" placeholder="يُؤخذ من ملفك الشخصي إن تركته فارغًا"></label>
          <label class="field">التاريخ<input type="text" id="ct-date" maxlength="40" value="${esc(hijri)}"></label>
        </div>
        <div class="ct-cert-pick">
          <div class="row between"><b id="ct-picked"></b><span class="row"><button type="button" class="btn ghost sm" id="ct-all-on">تحديد الكل</button><button type="button" class="btn ghost sm" id="ct-all-off">إلغاء التحديد</button></span></div>
          <div class="ct-checks">${roster.map(s => `<label class="check-row"><input type="checkbox" value="${esc(s.id)}"> <bdi>${esc(s.name)}</bdi></label>`).join('')}</div>
        </div>
      </div>
      <div class="row"><button type="button" class="btn" id="ct-make">إنشاء الشهادات (PDF)</button><span class="muted">صفحة لكل طالب، بشعارك وألوان المنصة.</span></div>`;
    const text = $('#ct-text');
    const setText = () => { text.value = CFG.certificate[$('#ct-gender').value]; };
    setText();
    $('#ct-gender').onchange = () => { if (Object.values(CFG.certificate).includes(text.value) || !text.value.trim()) setText(); };
    const picked = () => $$('.ct-checks input:checked').map(c => c.value);
    const count = () => { const n = picked().length; $('#ct-picked').textContent = n ? `المحدَّدون: ${n}` : 'اختر الطلاب'; };
    $$('.ct-checks input').forEach(c => { c.onchange = count; });
    $('#ct-all-on').onclick = () => { $$('.ct-checks input').forEach(c => { c.checked = true; }); count(); };
    $('#ct-all-off').onclick = () => { $$('.ct-checks input').forEach(c => { c.checked = false; }); count(); };
    $('#ct-make').onclick = e => busy(e.currentTarget, async () => {
      if (!picked().length) throw new Error('اختر طالبًا واحدًا على الأقل.');
      const body = {students: picked(), title: $('#ct-title').value, body: text.value, role: $('#ct-role').value, date: $('#ct-date').value};
      if ($('#ct-signer').value.trim()) body.signer = $('#ct-signer').value;
      await download('/certificates', body, 'certificates.pdf');
    });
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

  const TOOLS = {students, attendance, marks, certificates, random, plan};
  window.ClassTools = {
    async open(k, g, c) {
      await flush();
      kind = k; grade = g; ctx = c; msg(''); saved('');
      box().innerHTML = '<p class="muted"><span class="spinner"></span> جارٍ التحميل…</p>';
      try { roster = (await ctx.call(url('/students'))).students; }
      catch (err) { box().innerHTML = ''; msg(err.message, true); return; }
      await TOOLS[k]();
      box().querySelectorAll('[data-goto]').forEach(b => {
        b.onclick = () => window.dispatchEvent(new CustomEvent('qb-goto', {detail: b.dataset.goto}));
      });
    },
    leave: flush,
  };
})();
