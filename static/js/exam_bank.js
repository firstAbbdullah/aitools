// «من بنك الأسئلة» in معد الأسئلة: pick the grade, the subject and the term, then the units and lessons, then how many
// questions of each kind; they are drawn at random from the teacher's bank and added as main questions.
// A drawn question can be swapped for another one of its kind from the same lessons.
(() => {
  const $ = id => document.getElementById(`eb-${id}`);
  if (!$('bank') || window.ExamBank) return;
  const KINDS = {tf: 'صح وخطأ', mcq: 'اختيار من متعدد', essay: 'مقالي'};
  const LEVELS = {'': 'كل المستويات', easy: 'سهل', medium: 'متوسط', hard: 'صعب'};
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const signedIn = () => document.body.dataset.signedIn === '1';
  const shuffle = a => { for (let i = a.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [a[i], a[j]] = [a[j], a[i]]; } return a; };
  async function call(url) {
    const res = await fetch(url).catch(() => { throw new Error('تعذّر الاتصال بالخادم.'); });
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر قراءة بنك الأسئلة.');
    return body;
  }
  // a bank question as an item of the exam (only what the paper needs)
  const usable = q => (q.text || '').trim() && (q.kind !== 'mcq' || (q.choices || []).filter(c => (c || '').trim()).length >= 2);
  // the bank's answer goes with it (the choice's place among those kept), for the Google Forms copy
  const keep = q => q.choices.map((c, k) => [c, k]).filter(([c]) => (c || '').trim());
  const asItem = q => q.kind === 'mcq' ? {text: q.text, choices: keep(q).map(([c]) => c), answer: keep(q).findIndex(([, k]) => k === q.answer), bq: q.id}
    : q.kind === 'essay' ? {text: q.text, lines: q.lines ?? 3, bq: q.id}
    : {text: q.text, answer: typeof q.answer === 'boolean' ? q.answer : undefined, bq: q.id};

  let list = null, subject = null, rest = {};  // rest: the questions of the last draw not used yet, by kind
  const box = $('bank-body');
  $('bank-open').onclick = async () => {
    const open = $('bank').classList.toggle('hidden') === false;
    $('bank-open').setAttribute('aria-expanded', String(open));
    if (open) { await start(); $('bank').scrollIntoView({behavior: 'smooth', block: 'center'}); }
  };

  async function start() {
    if (!signedIn()) {
      box.innerHTML = '<p class="fp-hint">سجّل الدخول، ثم احفظ أسئلتك في «بنك الأسئلة» من حسابك، لتسحبها هنا في كل اختبار.</p>';
      return;
    }
    box.innerHTML = '<p class="muted"><span class="spinner"></span> جارٍ قراءة بنك الأسئلة…</p>';
    let terms;
    try { const body = await call('/profile/question-bank'); list = body.grades.filter(g => g.subjects.length); terms = body.terms; }
    catch (err) { box.innerHTML = `<div class="alert error">${esc(err.message)}</div>`; return; }
    if (!list.length) {
      box.innerHTML = '<p class="fp-hint">بنك أسئلتك فارغ. أضف صفوفك وموادها ووحداتها ودروسها وأسئلتها من <a href="/classes" target="_blank" rel="noopener">صفوفي</a>، ثم ارجع هنا.</p>';
      return;
    }
    box.innerHTML = `<div class="eb-bank-pick">
        <label class="field">الصف<select data-k="grade">${list.map(g => `<option value="${g.id}">${esc(g.name)}</option>`).join('')}</select></label>
        <label class="field">المادة<select data-k="subject"></select></label>
        <label class="field">الفصل الدراسي<select data-k="term"></select></label>
      </div><div class="eb-bank-tree" id="eb-bank-tree"></div>`;
    const sel = k => box.querySelector(`[data-k="${k}"]`);
    const subjects = () => {
      const g = list.find(x => x.id === Number(sel('grade').value));
      sel('subject').innerHTML = g.subjects.map(x => `<option value="${x.id}">${esc(x.name)}</option>`).join('');
      termsOf();
    };
    const termsOf = async () => {
      const tree = $('bank-tree');
      tree.innerHTML = '<p class="muted"><span class="spinner"></span></p>';
      try { subject = (await call(`/profile/question-bank/subjects/${sel('subject').value}`)).subject; }
      catch (err) { tree.innerHTML = `<div class="alert error">${esc(err.message)}</div>`; return; }
      const have = Object.keys(terms).filter(k => subject.terms[k].units.some(u => u.lessons.length));
      sel('term').innerHTML = (have.length ? have : Object.keys(terms)).map(k => `<option value="${k}">${esc(terms[k])}</option>`).join('');
      load();
    };
    sel('grade').onchange = subjects; sel('subject').onchange = termsOf; sel('term').onchange = load;
    subjects();
  }

  function units() { return subject ? subject.terms[box.querySelector('[data-k="term"]').value]?.units || [] : []; }
  function load() {
    const tree = $('bank-tree');
    const us = units().filter(u => u.lessons.length);
    if (!us.length) { tree.innerHTML = '<p class="fp-hint">لا توجد دروس في هذا الفصل الدراسي بعد.</p>'; return; }
    tree.innerHTML = `<fieldset class="eb-bank-units"><legend>الوحدات والدروس</legend>${us.map(u => `
        <div class="eb-bank-unit"><label class="check-row eb-bank-u"><input type="checkbox" data-unit="${esc(u.id)}"> <b><bdi>${esc(u.name)}</bdi></b></label>
        <div class="eb-bank-lessons">${u.lessons.map(l => `<label class="check-row"><input type="checkbox" data-lesson="${esc(l.id)}" data-of="${esc(u.id)}">
          <bdi>${esc(l.name)}</bdi> <small class="muted">(${l.questions.filter(usable).length})</small></label>`).join('')}</div></div>`).join('')}
      </fieldset>
      <div class="eb-bank-counts">
        <label class="field">المستوى<select id="eb-bank-level">${Object.entries(LEVELS).map(([k, v]) => `<option value="${k}">${v}</option>`).join('')}</select></label>
        ${Object.entries(KINDS).map(([k, v]) => `<label class="field">${v} <small class="muted" data-have="${k}"></small>
          <input type="number" min="0" value="0" inputmode="numeric" data-count="${k}"></label>`).join('')}
      </div>
      <div class="row"><button type="button" class="btn" id="eb-bank-draw">اسحب الأسئلة</button><span class="muted" id="eb-bank-note" aria-live="polite"></span></div>
      <div id="eb-bank-msg"></div>`;
    tree.querySelectorAll('[data-unit]').forEach(c => {
      c.onchange = () => { tree.querySelectorAll(`[data-of="${c.dataset.unit}"]`).forEach(l => { l.checked = c.checked; }); have(); };
    });
    tree.querySelectorAll('[data-lesson]').forEach(c => {
      c.onchange = () => {
        const all = [...tree.querySelectorAll(`[data-of="${c.dataset.of}"]`)];
        const u = tree.querySelector(`[data-unit="${c.dataset.of}"]`);
        u.checked = all.every(x => x.checked); u.indeterminate = !u.checked && all.some(x => x.checked);
        have();
      };
    });
    $('bank-level').onchange = have;
    $('bank-draw').onclick = draw;
    have();
  }

  function pool() {
    const tree = $('bank-tree');
    const ids = new Set([...tree.querySelectorAll('[data-lesson]:checked')].map(c => c.dataset.lesson));
    const level = $('bank-level').value, used = window.ExamBuilder ? window.ExamBuilder.used() : new Set();
    const out = {tf: [], mcq: [], essay: []};
    for (const u of units()) for (const l of u.lessons) if (ids.has(l.id)) {
      for (const q of l.questions) if (usable(q) && (!level || q.level === level) && !used.has(q.id)) out[q.kind].push(q);
    }
    return {out, lessons: ids.size};
  }
  function have() {
    const {out, lessons} = pool();
    for (const k of Object.keys(KINDS)) {
      const n = out[k].length, inp = $('bank-tree').querySelector(`[data-count="${k}"]`);
      $('bank-tree').querySelector(`[data-have="${k}"]`).textContent = lessons ? `(متوفر ${n})` : '';
      inp.max = String(n);
      if (Number(inp.value) > n) inp.value = String(n);
    }
    $('bank-note').textContent = lessons ? '' : 'اختر درسًا واحدًا على الأقل.';
  }
  function draw() {
    const msg = (t, err) => { $('bank-msg').innerHTML = t ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(t)}</div>` : ''; };
    const {out, lessons} = pool();
    if (!lessons) return msg('اختر درسًا واحدًا على الأقل.', true);
    const EB = window.ExamBuilder;
    if (!EB) return msg('تعذّر إضافة الأسئلة؛ أعد تحميل الصفحة.', true);
    const parts = [], short = [];
    rest = {};
    for (const k of ['tf', 'mcq', 'essay']) {
      const want = Math.max(0, Math.floor(Number($('bank-tree').querySelector(`[data-count="${k}"]`).value) || 0));
      if (!want) continue;
      const list = shuffle(out[k].slice());
      const take = list.slice(0, Math.min(want, list.length, EB.limits.items));
      rest[k] = list.slice(take.length);
      if (take.length < want) short.push(`${KINDS[k]}: ${take.length} من ${want}`);
      if (take.length) parts.push({type: k, title: EB.instructions[k], marks: '', items: take.map(asItem)});
    }
    if (!parts.length) return msg('حدد عدد الأسئلة من نوع واحد على الأقل.', true);
    const added = EB.addParts(parts);
    const n = parts.slice(0, added).reduce((t, p) => t + p.items.length, 0);
    const qs = n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : n <= 10 ? `${n} أسئلة` : `${n} سؤالًا`;
    const main = added === 1 ? 'سؤال رئيسي واحد' : added === 2 ? 'سؤالين رئيسيين' : `${added} أسئلة رئيسية`;
    msg(`أُضيف من البنك ${qs} في ${main}.` +
        (short.length ? ` لم يكفِ المتوفر في: ${short.join('، ')}.` : '') + (added < parts.length ? ' وصل الاختبار إلى حد الأسئلة الرئيسية.' : ''));
    have();
  }

  window.ExamBank = {
    canSwap: kind => (rest[kind] || []).length > 0,
    swap(kind, id) {
      const list = rest[kind] || [];
      const used = window.ExamBuilder ? window.ExamBuilder.used() : new Set();
      const i = list.findIndex(q => !used.has(q.id));
      if (i < 0) return null;
      const [q] = list.splice(i, 1);
      const old = subject && Object.values(subject.terms).flatMap(t => t.units.flatMap(u => u.lessons.flatMap(l => l.questions))).find(x => x.id === id);
      if (old) list.push(old);  // the one taken out can come back on a later swap
      return asItem(q);
    },
  };
})();
