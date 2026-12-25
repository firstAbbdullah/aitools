// بنك الأسئلة: subjects by grade, term and subject; each with units, lessons and questions; kept in the account,
// saved a moment after each change.
(() => {
  const $ = id => document.getElementById(`qb-${id}`);
  if (!$('list')) return;
  const CFG = JSON.parse($('config').textContent), L = CFG.limits;
  const D = window.Dictation;
  const LETTERS = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const rid = () => Math.random().toString(36).slice(2, 12);
  const ask = (t, o) => window.platformConfirm ? window.platformConfirm(t, o) : Promise.resolve(confirm(t));
  const qWord = n => n === 0 ? 'لا أسئلة' : n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : n <= 10 ? `${n} أسئلة` : `${n} سؤالًا`;
  const msg = (box, text, err) => { $(box).innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  async function call(url, init = {}) {
    if (init.json !== undefined) { init = {...init, headers: {'Content-Type': 'application/json'}, body: JSON.stringify(init.json)}; delete init.json; }
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت.'); });
    if (res.status === 401) { location.href = '/login?next=/question-bank'; throw new Error('سجّل الدخول من جديد.'); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر إتمام الطلب، أعد المحاولة.');
    return body;
  }

  // ---------- the subjects ----------
  let subjects = [], cur = null, lessonId = null;
  async function loadList() {
    try {
      const body = await call('/profile/question-bank');
      subjects = body.subjects;
      $('count').textContent = `${subjects.length}`;
      renderList();
      if (!subjects.length) openNew();
    } catch (err) { msg('msg', err.message, true); }
  }
  function renderList() {
    if (!subjects.length) { $('list').innerHTML = '<p class="muted qb-empty">لا توجد مواد بعد. ابدأ بمادة جديدة: اختر الصف والفصل والمادة.</p>'; return; }
    const grades = [...new Set(subjects.map(s => s.grade))].sort((a, b) => order(a) - order(b));
    $('list').innerHTML = grades.map(g => `<div class="qb-grade"><h3>${esc(g)}</h3><div class="qb-cards">${
      subjects.filter(s => s.grade === g).sort((a, b) => a.term.localeCompare(b.term, 'ar') || a.subject.localeCompare(b.subject, 'ar')).map(s => `
      <button type="button" class="qb-card${cur && cur.id === s.id ? ' on' : ''}" data-id="${s.id}">
        <b><bdi>${esc(s.subject)}</bdi></b><span>${esc(s.term)}</span>
        <small>${s.counts.units} وحدة · ${s.counts.lessons} درس · ${qWord(s.counts.questions)}</small></button>`).join('')}</div></div>`).join('');
    $('list').querySelectorAll('.qb-card').forEach(b => { b.onclick = () => open(Number(b.dataset.id)); });
  }
  const order = g => { const i = CFG.grades.indexOf(g); return i < 0 ? 99 : i; };

  // new subject
  const other = (sel, input) => { sel.onchange = () => { input.classList.toggle('hidden', sel.value !== '__other'); if (sel.value === '__other') input.focus(); }; };
  other($('grade'), $('grade-other')); other($('subject'), $('subject-other'));
  function openNew() { $('new').classList.remove('hidden'); $('grade').focus(); }
  $('new-btn').onclick = () => { openNew(); $('new').scrollIntoView({behavior: 'smooth', block: 'center'}); };
  $('new-cancel').onclick = () => $('new').classList.add('hidden');
  $('new').onsubmit = async e => {
    e.preventDefault(); msg('msg', '');
    const pick = (sel, input) => sel.value === '__other' ? input.value.trim() : sel.value;
    const data = {grade: pick($('grade'), $('grade-other')), term: $('term').value, subject: pick($('subject'), $('subject-other')), units: []};
    if (!data.grade) return msg('msg', 'اكتب الصف.', true);
    if (!data.subject) return msg('msg', 'اكتب اسم المادة.', true);
    try {
      const body = await call('/profile/question-bank', {method: 'POST', json: data});
      $('new').classList.add('hidden');
      subjects.unshift(body.subject); $('count').textContent = `${subjects.length}`;
      show(body.subject);
    } catch (err) { msg('msg', err.message, true); }
  };

  async function open(id) {
    if (cur && cur.id === id) return;
    await flush();
    try { show((await call(`/profile/question-bank/${id}`)).subject); }
    catch (err) { msg('msg', err.message, true); }
  }
  function show(subject) {
    cur = subject;
    const first = cur.units.find(u => u.lessons.length);
    lessonId = first ? first.lessons[0].id : null;
    $('editor').classList.remove('hidden');
    renderHead(); renderTree(); renderLesson(); renderList();
    history.replaceState(null, '', `#s${cur.id}`);
    $('editor').scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  function renderHead() {
    $('ed-h').innerHTML = `<bdi>${esc(cur.subject)}</bdi>`;
    $('ed-sub').textContent = `${cur.grade} · ${cur.term}`;
  }

  // ---------- saving ----------
  let timer = null, pending = null;
  function save() {
    $('saved').textContent = 'جارٍ الحفظ…';
    clearTimeout(timer);
    timer = setTimeout(flush, 700);
  }
  async function flush() {
    clearTimeout(timer); timer = null;
    if (!cur) return;
    if (pending) await pending;
    const snapshot = {grade: cur.grade, term: cur.term, subject: cur.subject, units: cur.units};
    pending = call(`/profile/question-bank/${cur.id}`, {method: 'PUT', json: snapshot}).then(body => {
      const i = subjects.findIndex(s => s.id === body.subject.id);
      if (i >= 0) subjects[i] = {...body.subject, units: undefined};
      $('saved').textContent = 'حُفظ'; msg('ed-msg', '');
      renderList();
    }).catch(err => { $('saved').textContent = ''; msg('ed-msg', `لم يُحفظ آخر تعديل: ${err.message}`, true); })
      .finally(() => { pending = null; });
    return pending;
  }
  window.addEventListener('beforeunload', e => { if (timer) { flush(); e.preventDefault(); } });

  // ---------- units and lessons ----------
  function renderTree() {
    const box = $('units');
    box.innerHTML = '';
    cur.units.forEach((u, ui) => {
      const div = document.createElement('div');
      div.className = 'qb-unit';
      div.innerHTML = `<div class="qb-unit-head"><input type="text" class="qb-unit-name" maxlength="${L.name}" aria-label="اسم الوحدة">
        <div class="qb-mini"><button type="button" data-a="up" aria-label="نقل الوحدة للأعلى">↑</button><button type="button" data-a="down" aria-label="نقل الوحدة للأسفل">↓</button><button type="button" data-a="del" aria-label="حذف الوحدة">×</button></div></div>
        <ul class="qb-lessons"></ul><button type="button" class="qb-add-lesson">+ درس</button>`;
      const name = div.querySelector('.qb-unit-name');
      name.value = u.name;
      name.oninput = () => { u.name = name.value; save(); };
      name.onchange = () => { if (!u.name.trim()) { u.name = `الوحدة ${ui + 1}`; name.value = u.name; save(); } };
      const a = k => div.querySelector(`[data-a="${k}"]`);
      a('up').disabled = ui === 0; a('down').disabled = ui === cur.units.length - 1;
      a('up').onclick = () => { [cur.units[ui - 1], cur.units[ui]] = [cur.units[ui], cur.units[ui - 1]]; save(); renderTree(); };
      a('down').onclick = () => { [cur.units[ui + 1], cur.units[ui]] = [cur.units[ui], cur.units[ui + 1]]; save(); renderTree(); };
      a('del').onclick = async () => {
        const n = u.lessons.reduce((t, l) => t + l.questions.length, 0);
        if (n && !await ask(`حذف «${u.name}» بدروسها و${qWord(n)}؟`, {title: 'حذف الوحدة؟', ok: 'حذف', danger: true})) return;
        cur.units.splice(ui, 1);
        if (u.lessons.some(l => l.id === lessonId)) lessonId = null;
        save(); renderTree(); renderLesson();
      };
      const ul = div.querySelector('.qb-lessons');
      u.lessons.forEach((le, li) => {
        const item = document.createElement('li');
        item.className = 'qb-lesson-item' + (le.id === lessonId ? ' on' : '');
        item.innerHTML = `<button type="button" class="qb-lesson-btn"><bdi>${esc(le.name)}</bdi><small>${le.questions.length}</small></button>
          <div class="qb-mini"><button type="button" data-a="ren" aria-label="إعادة تسمية الدرس">✎</button><button type="button" data-a="del" aria-label="حذف الدرس">×</button></div>`;
        item.querySelector('.qb-lesson-btn').onclick = () => { lessonId = le.id; renderTree(); renderLesson(); };
        item.querySelector('[data-a="ren"]').onclick = () => {
          const v = (prompt('اسم الدرس:', le.name) || '').trim().slice(0, L.name);
          if (v && v !== le.name) { le.name = v; save(); renderTree(); renderLesson(); }
        };
        item.querySelector('[data-a="del"]').onclick = async () => {
          if (le.questions.length && !await ask(`حذف «${le.name}» و${qWord(le.questions.length)}؟`, {title: 'حذف الدرس؟', ok: 'حذف', danger: true})) return;
          u.lessons.splice(li, 1);
          if (le.id === lessonId) lessonId = null;
          save(); renderTree(); renderLesson();
        };
        ul.appendChild(item);
      });
      div.querySelector('.qb-add-lesson').onclick = () => {
        if (u.lessons.length >= L.lessons) return msg('ed-msg', `الحد ${L.lessons} درسًا في الوحدة.`, true);
        const v = (prompt('اسم الدرس:', `الدرس ${u.lessons.length + 1}`) || '').trim().slice(0, L.name);
        if (!v) return;
        const le = {id: rid(), name: v, questions: []};
        u.lessons.push(le); lessonId = le.id;
        save(); renderTree(); renderLesson();
      };
      box.appendChild(div);
    });
    if (!cur.units.length) box.innerHTML = '<p class="muted qb-empty">لا وحدات بعد.</p>';
  }
  $('add-unit').onclick = () => {
    if (cur.units.length >= L.units) return msg('ed-msg', `الحد ${L.units} وحدة في المادة.`, true);
    cur.units.push({id: rid(), name: `الوحدة ${cur.units.length + 1}`, lessons: []});
    save(); renderTree();
    const inputs = $('units').querySelectorAll('.qb-unit-name');
    const last = inputs[inputs.length - 1]; last.focus(); last.select();
  };

  // ---------- the questions of the lesson ----------
  const findLesson = () => { for (const u of cur.units) for (const l of u.lessons) if (l.id === lessonId) return [u, l]; return [null, null]; };
  function renderLesson() {
    D && D.stop();
    const [u, le] = cur ? findLesson() : [null, null];
    $('no-lesson').classList.toggle('hidden', !!le);
    $('lesson-body').classList.toggle('hidden', !le);
    if (!le) return;
    $('lesson-h').innerHTML = `<bdi>${esc(u.name)}</bdi> ← <bdi>${esc(le.name)}</bdi>`;
    const counts = Object.keys(CFG.kinds).map(k => [k, le.questions.filter(q => q.kind === k).length]).filter(([, n]) => n);
    $('lesson-count').textContent = le.questions.length ? `${qWord(le.questions.length)}: ${counts.map(([k, n]) => `${CFG.kinds[k]} ${n}`).join('، ')}` : '';
    const box = $('qs');
    box.innerHTML = '';
    le.questions.forEach((q, i) => box.appendChild(questionNode(le, q, i)));
  }
  function withMic(field) {
    if (!D || !D.supported) return;
    const wrap = document.createElement('span');
    wrap.className = 'eb-with-mic';
    field.replaceWith(wrap); wrap.appendChild(field);
    const b = D.micFor(field); if (b) wrap.appendChild(b);
  }
  function questionNode(le, q, i) {
    const li = document.createElement('li');
    li.className = `qb-q kind-${q.kind}`;
    li.innerHTML = `<div class="qb-q-top"><span class="qb-kind">${esc(CFG.kinds[q.kind])}</span>
      <select class="qb-level" aria-label="مستوى السؤال"><option value="">المستوى</option>${Object.entries(CFG.levels).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</select>
      <div class="qb-mini"><button type="button" data-a="up" aria-label="نقل للأعلى">↑</button><button type="button" data-a="down" aria-label="نقل للأسفل">↓</button><button type="button" data-a="del" aria-label="حذف السؤال">×</button></div></div>
      <label class="qb-text"><span class="sr-only">نص السؤال ${i + 1}</span><textarea rows="2" maxlength="${L.text}" placeholder="${q.kind === 'tf' ? 'اكتب العبارة…' : 'اكتب السؤال…'}"></textarea></label>`;
    const ta = li.querySelector('textarea');
    ta.value = q.text || '';
    ta.oninput = () => { q.text = ta.value; save(); };
    withMic(ta);
    const lv = li.querySelector('.qb-level');
    lv.value = q.level || '';
    lv.onchange = () => { q.level = lv.value; save(); };
    const name = `qb-ans-${q.id}`;
    if (q.kind === 'mcq') {
      const box = document.createElement('div');
      box.className = 'qb-choices';
      q.choices.forEach((c, k) => {
        const row = document.createElement('div');
        row.className = 'qb-choice';
        row.innerHTML = `<label class="qb-right" title="الإجابة الصحيحة"><input type="radio" name="${name}"><span class="sr-only">الإجابة الصحيحة</span></label>
          <b aria-hidden="true">${LETTERS[k]})</b><input type="text" maxlength="${L.choice}" aria-label="الخيار ${LETTERS[k]}">${q.choices.length > 2 ? `<button type="button" class="eb-x sm" aria-label="حذف الخيار ${LETTERS[k]}">×</button>` : ''}`;
        const r = row.querySelector('input[type="radio"]'), t = row.querySelector('input[type="text"]');
        r.checked = q.answer === k;
        r.onchange = () => { q.answer = k; save(); };
        t.value = c || '';
        t.oninput = () => { q.choices[k] = t.value; save(); };
        const x = row.querySelector('.eb-x');
        if (x) x.onclick = () => { q.choices.splice(k, 1); if (q.answer === k) q.answer = null; else if (q.answer > k) q.answer--; save(); renderLesson(); };
        box.appendChild(row);
      });
      if (q.choices.length < L.choices) {
        const add = document.createElement('button');
        add.type = 'button'; add.className = 'btn secondary sm'; add.textContent = '+ خيار';
        add.onclick = () => { q.choices.push(''); save(); renderLesson(); };
        box.appendChild(add);
      }
      const tip = document.createElement('p');
      tip.className = 'qb-tip'; tip.textContent = 'اختر الدائرة بجانب الإجابة الصحيحة (اختياري).';
      box.appendChild(tip);
      li.appendChild(box);
    } else if (q.kind === 'tf') {
      const box = document.createElement('div');
      box.className = 'qb-tf';
      box.innerHTML = `<span>الإجابة:</span><label><input type="radio" name="${name}" value="1"> صح</label><label><input type="radio" name="${name}" value="0"> خطأ</label>`;
      box.querySelectorAll('input').forEach(r => {
        r.checked = q.answer === (r.value === '1');
        r.onchange = () => { q.answer = r.value === '1'; save(); };
      });
      li.appendChild(box);
    } else {
      const box = document.createElement('div');
      box.className = 'qb-essay';
      box.innerHTML = `<label class="eb-lines">أسطر الإجابة <select>${Array.from({length: L.lines + 1}, (_, n) => `<option value="${n}">${n}</option>`).join('')}</select></label>
        <label class="qb-model">الإجابة النموذجية (اختياري)<textarea rows="1" maxlength="${L.text}"></textarea></label>`;
      const sel = box.querySelector('select'), m = box.querySelector('textarea');
      sel.value = String(q.lines ?? 3);
      sel.onchange = () => { q.lines = Number(sel.value); save(); };
      m.value = q.answer || '';
      m.oninput = () => { q.answer = m.value; save(); };
      li.appendChild(box);
    }
    const a = k => li.querySelector(`.qb-q-top [data-a="${k}"]`);
    a('up').disabled = i === 0; a('down').disabled = i === le.questions.length - 1;
    a('up').onclick = () => { [le.questions[i - 1], le.questions[i]] = [le.questions[i], le.questions[i - 1]]; save(); renderLesson(); };
    a('down').onclick = () => { [le.questions[i + 1], le.questions[i]] = [le.questions[i], le.questions[i + 1]]; save(); renderLesson(); };
    a('del').onclick = async () => {
      if ((q.text || '').trim() && !await ask('حذف هذا السؤال من البنك؟', {title: 'حذف السؤال؟', ok: 'حذف', danger: true})) return;
      le.questions.splice(i, 1); save(); renderLesson(); renderTree();
    };
    return li;
  }
  document.querySelectorAll('[data-qb-add]').forEach(b => {
    b.onclick = () => {
      const [, le] = findLesson();
      if (!le) return;
      if (le.questions.length >= L.questions) return msg('ed-msg', `الحد ${L.questions} سؤال في الدرس.`, true);
      const kind = b.dataset.qbAdd;
      le.questions.push(kind === 'mcq' ? {id: rid(), kind, text: '', choices: ['', '', '', ''], answer: null, level: ''}
        : kind === 'tf' ? {id: rid(), kind, text: '', answer: null, level: ''} : {id: rid(), kind, text: '', lines: 3, answer: '', level: ''});
      renderLesson(); renderTree();
      const last = $('qs').lastElementChild;
      if (last) { last.scrollIntoView({behavior: 'smooth', block: 'center'}); last.querySelector('textarea').focus(); }
    };
  });
  $('voice-off').classList.toggle('hidden', !!(D && D.supported));

  // ---------- the subject's own details ----------
  $('ed-edit').onclick = () => {
    $('m-grade').value = cur.grade; $('m-term').value = cur.term; $('m-subject').value = cur.subject;
    $('meta').classList.remove('hidden'); $('m-grade').focus();
  };
  $('meta-cancel').onclick = () => $('meta').classList.add('hidden');
  $('meta').onsubmit = async e => {
    e.preventDefault();
    const was = {grade: cur.grade, term: cur.term, subject: cur.subject};
    Object.assign(cur, {grade: $('m-grade').value.trim(), term: $('m-term').value, subject: $('m-subject').value.trim()});
    await flush();
    if ($('ed-msg').textContent) { Object.assign(cur, was); return; }
    $('meta').classList.add('hidden'); renderHead();
  };
  $('ed-delete').onclick = async () => {
    const n = cur.units.reduce((t, u) => t + u.lessons.reduce((s, l) => s + l.questions.length, 0), 0);
    if (!await ask(`حذف مادة «${cur.subject}» (${cur.grade}، ${cur.term}) بكل وحداتها و${qWord(n)}؟ لا يمكن التراجع.`, {title: 'حذف المادة؟', ok: 'حذف', danger: true})) return;
    clearTimeout(timer); timer = null;
    try {
      await call(`/profile/question-bank/${cur.id}`, {method: 'DELETE'});
      subjects = subjects.filter(s => s.id !== cur.id); cur = null;
      $('editor').classList.add('hidden'); $('count').textContent = `${subjects.length}`;
      history.replaceState(null, '', location.pathname); renderList();
    } catch (err) { msg('ed-msg', err.message, true); }
  };

  loadList().then(() => {
    const m = location.hash.match(/^#s(\d+)$/);
    if (m && subjects.some(s => s.id === Number(m[1]))) open(Number(m[1]));
  });
})();
