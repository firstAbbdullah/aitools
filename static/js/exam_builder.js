// معد الأسئلة: the school's form (optional), then the questions in parts (multiple choice, true or false, written),
// typed or dictated with the browser's own speech recognition, then the exam built into the form as Word and PDF.
// The questions are kept in this browser (localStorage) so a reload or a closed tab loses nothing.
(() => {
  const $ = id => document.getElementById(`eb-${id}`);
  if (!$('drop') || window.__examBuilderReady) return;
  window.__examBuilderReady = true;
  const TOOL = 'exam_builder', DRAFT = 'exam_builder_draft', FORM = 'exam_builder_form';
  const CFG = JSON.parse($('config').textContent);
  const L = CFG.limits;
  const ORD = ['الأول', 'الثاني', 'الثالث', 'الرابع', 'الخامس', 'السادس', 'السابع', 'الثامن', 'التاسع', 'العاشر', 'الحادي عشر', 'الثاني عشر'];
  const LETTERS = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const showError = (box, msg) => { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; };
  const itemsWord = n => n === 1 ? 'فقرة واحدة' : n === 2 ? 'فقرتان' : n >= 3 && n <= 10 ? `${n} فقرات` : `${n} فقرة`;
  const marksWord = x => x === 1 ? 'درجة واحدة' : x === 2 ? 'درجتان' : Number.isInteger(x) && x >= 3 && x <= 10 ? `${x} درجات` : `${x} درجة`;

  async function post(url, body, step) {
    const init = body instanceof FormData ? {method: 'POST', body}
      : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.'); });
    if (!res.ok) {
      const b = await res.json().catch(() => null);
      if (b && typeof b.detail === 'string' && b.detail) throw new Error(b.detail);
      if (res.status === 413) throw new Error('حجم الملف أكبر من المسموح.');
      if (res.status === 429) throw new Error('طلبات كثيرة خلال وقت قصير؛ انتظر قليلًا ثم أعد المحاولة.');
      throw new Error(`تعذّر ${step}؛ أعد المحاولة.`);
    }
    return res;
  }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }

  // ---------- state, kept in this browser ----------
  const blankItem = type => type === 'mcq' ? {text: '', choices: ['', '', '', '']} : type === 'essay' ? {text: '', lines: 3} : {text: ''};
  let S = {title: '', digits: 'eastern', closing: $('closing').value, parts: []};
  let form = null;  // {token, name, marker}
  let built = null, view = null;
  try {
    const d = JSON.parse(localStorage.getItem(DRAFT) || 'null');
    if (d && Array.isArray(d.parts)) S = Object.assign(S, d);
  } catch (_) { /* a broken draft is dropped */ }
  try { form = JSON.parse(sessionStorage.getItem(FORM) || 'null'); } catch (_) { form = null; }
  let saveTimer = null;
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try { localStorage.setItem(DRAFT, JSON.stringify(S)); $('saved').textContent = 'حُفظت الأسئلة في هذا المتصفح'; }
      catch (_) { $('saved').textContent = ''; }
    }, 400);
    total();
    renderLive();
  }
  function total() {
    const n = S.parts.reduce((a, p) => a + p.items.filter(i => (i.text || '').trim()).length, 0);
    const m = S.parts.reduce((a, p) => a + (parseFloat(p.marks) > 0 ? parseFloat(p.marks) : 0), 0);
    $('total').textContent = n ? `${itemsWord(n)}${m ? ` — المجموع ${marksWord(m)}` : ''}` : '';
    drawMap(m);
  }
  // the side list: each main question, its marks, and what is still empty
  function drawMap(m) {
    const list = document.getElementById('eb-map-list');
    if (!list) return;
    list.innerHTML = S.parts.map((p, pi) => {
      const mk = parseFloat(p.marks) > 0 ? parseFloat(p.marks) : 0;
      return `<li><button type="button" data-eb-go="${pi}" class="eb-map-k-${p.type}"><i>${S.digits === 'latin' ? pi + 1 : (pi + 1).toLocaleString('ar-EG')}</i><span>${CFG.kinds[p.type]}</span><b>${mk || '—'}</b></button></li>`;
    }).join('') || '<li class="muted">ما فيه أسئلة بعد.</li>';
    document.getElementById('eb-map-marks').textContent = m ? marksWord(m) : '—';
    const written = S.parts.reduce((a, p) => a + p.items.filter(i => (i.text || '').trim()).length, 0);
    const empty = S.parts.map((p, pi) => [pi, p.items.filter(i => !(i.text || '').trim()).length]).filter(x => x[1]);
    const noMarks = S.parts.filter(p => !(parseFloat(p.marks) > 0)).length;
    const bits = [];
    if (written) bits.push(`مكتوب: ${itemsWord(written)}`);
    if (empty.length) bits.push(`فاضية: ${empty.map(([pi, n]) => `${n === 1 ? 'فقرة' : itemsWord(n)} في السؤال ${ORD[pi] || pi + 1}`).join('، ')}`);
    if (noMarks && S.parts.length) bits.push(noMarks === 1 ? 'سؤال بدون درجة' : `${noMarks} أسئلة بدون درجة`);
    document.getElementById('eb-map-left').textContent = bits.join(' · ');
  }
  document.getElementById('eb-map-list')?.addEventListener('click', e => {
    const b = e.target.closest("[data-eb-go]"); if (!b) return;
    const node = partsBox.children[+b.dataset.ebGo];
    if (node) { node.scrollIntoView({behavior: 'smooth', block: 'start'}); node.querySelector('[data-f="title"]')?.focus({preventScroll: true}); }
  });

  // ---------- step 1: the form ----------
  const drop = $('drop'), input = $('file'), maxMb = Number(drop.dataset.maxMb) || 20;
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => upload(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { upload(input.files[0]); input.value = ''; });

  async function upload(file) {
    showError('form-error', '');
    if (!file) return;
    const low = file.name.toLowerCase();
    if (low.endsWith('.doc')) return showError('form-error', 'النموذج بصيغة Word القديمة (doc)؛ افتحه في Word واحفظه بصيغة docx ثم ارفعه.');
    if (!low.endsWith('.docx')) return showError('form-error', `صيغة «${file.name}» غير مدعومة؛ النموذج ملف Word بصيغة docx.`);
    if (file.size > maxMb * 1048576) return showError('form-error', `حجم الملف يتجاوز ${maxMb} ميجابايت.`);
    if (!file.size) return showError('form-error', 'الملف فارغ.');
    const fd = new FormData(); fd.append('files', file);
    drop.classList.add('busy');
    const label = drop.querySelector('b'), was = label.textContent;
    label.textContent = 'جارٍ رفع النموذج…';
    try {
      loaded(await (await post(`/tools/${TOOL}/process`, fd, 'رفع النموذج')).json());
      picker && picker.offer(file);
    } catch (err) { showError('form-error', err.message); }
    finally { drop.classList.remove('busy'); label.textContent = was; }
  }
  function loaded(body, saved) {
    form = {token: body.token, name: saved ? saved.name : body.name, marker: body.marker};
    sessionStorage.setItem(FORM, JSON.stringify(form));
    S.noForm = false;
    showForm();
  }
  // a form kept in «نماذجي» (signed-in users)
  const picker = window.FormPicker && window.FormPicker.mount({
    kind: 'exam', tool: TOOL, box: $('forms'), saveBox: $('form-save'), onLoaded: loaded,
    onError: m => showError('form-error', m)});
  function showForm() {
    const has = !!form;
    $('drop-wrap').classList.toggle('hidden', has || S.noForm === true);
    $('form-done').classList.toggle('hidden', !has && S.noForm !== true);
    if (has) {
      $('form-name').innerHTML = `<bdi>${esc(form.name)}</bdi>`;
      $('form-info').textContent = form.marker ? 'وجدنا في النموذج سطر «الأسئلة»؛ ستحل الأسئلة محله.'
        : 'ستوضع الأسئلة بعد محتوى النموذج (لم نجد فيه سطر «الأسئلة»).';
    } else if (S.noForm) {
      $('form-name').textContent = 'بدون نموذج';
      $('form-info').textContent = 'يُجهَّز الاختبار في صفحة بسيطة بعنوانه.';
    }
    $('form-change').textContent = has ? 'تغيير النموذج' : 'رفع نموذج';
    $('editor').classList.toggle('hidden', !has && !S.noForm);
    $('headbox').classList.toggle('hidden', has || !S.noForm);
    renderHead();
  }
  // ---------- the head of an exam made without a form ----------
  // drawn as exam_builder._head writes it in Word, so the teacher sees what each choice gives
  const SAMPLE = {office: 'بالمدينة المنورة', school: 'متوسطة النور', subject: 'العلوم', grade: 'الثاني المتوسط', time: 'ساعتان', term: 'الدور الأول', marks: true};
  function headHTML(kind, h, title, parts) {
    const e = v => esc(v || '');
    title = title || (h.subject ? `اختبار مادة ${h.subject}` : 'اختبار');
    if (kind === 'none') return `<div class="hd hd-none"><b class="hd-title">${e(title)}</b></div>`;
    const sum = parts.reduce((a, p) => a + (parseFloat(p.marks) > 0 ? parseFloat(p.marks) : 0), 0);
    if (kind === 'short') return `<div class="hd hd-short"><b class="hd-title">${e(title)}</b>
      <table><tr><th>اسم الطالب:</th><td class="w"></td><th>الصف:</th><td>${e(h.grade)}</td></tr>
      <tr><th>المادة:</th><td>${e(h.subject)}</td><th>الدرجة:</th><td>${sum ? '/ ' + sum : ''}</td></tr></table></div>`;
    const office = h.office ? (h.office.startsWith('إدارة') ? h.office : 'إدارة التعليم ' + h.office) : '';
    const ministry = ['المملكة العربية السعودية', 'وزارة التعليم', office, h.school].filter(Boolean).map(e).join('<br>');
    const facts = [['المادة', h.subject], ['الصف', h.grade], ['الزمن', h.time]].filter(x => x[1]).map(x => `${x[0]}: ${e(x[1])}`).join('<br>');
    const n = Math.max(parts.length, 1);
    const marks = h.marks !== false ? `<table class="hd-marks"><tr><th></th>${Array.from({length: n}, (_, i) => `<th>السؤال ${ORD[i] || i + 1}</th>`).join('')}<th>المجموع</th></tr>
      <tr><th>الدرجة</th>${'<td></td>'.repeat(n)}<td></td></tr><tr><th>من</th>${parts.length ? parts.map(p => `<td>${e(p.marks)}</td>`).join('') : '<td></td>'}<td>${sum || ''}</td></tr></table>` : '';
    return `<div class="hd hd-${kind}"><table class="hd-top"><tr><td class="hd-min">${ministry}</td><td class="hd-mid">${e(title)}${h.term ? '<br>' + e(h.term) : ''}</td><td>${facts}</td></tr></table>
      <table class="hd-name"><tr><td>اسم الطالب: ..............................</td><td>رقم الجلوس: ........</td></tr></table>${marks}</div>`;
  }
  document.querySelectorAll('[data-thumb]').forEach(t => {
    t.innerHTML = headHTML(t.dataset.thumb, SAMPLE, 'اختبار نهاية الفصل', [{marks: 10}, {marks: 10}, {marks: 20}]);
  });
  function renderLive() {
    const box = $('headlive');
    if (box && S.header) box.innerHTML = headHTML(S.header.kind, S.header, S.title, S.parts);
  }
  function renderHead() {
    const h = S.header = Object.assign({kind: 'official', marks: true}, S.header || {});
    document.querySelectorAll('input[name=eb-head]').forEach(r => { r.checked = r.value === h.kind; });
    document.querySelectorAll('#eb-headfields [data-head]').forEach(i => {
      if (i.type === 'checkbox') i.checked = h[i.dataset.head] !== false; else i.value = h[i.dataset.head] || '';
    });
    document.querySelectorAll('#eb-headfields [data-for]').forEach(l => { l.hidden = !l.dataset.for.split(' ').includes(h.kind); });
    renderLive();
  }
  document.querySelectorAll('input[name=eb-head]').forEach(r => { r.onchange = () => { S.header.kind = r.value; save(); renderHead(); }; });
  document.querySelectorAll('#eb-headfields [data-head]').forEach(i => {
    i.oninput = i.onchange = () => { S.header[i.dataset.head] = i.type === 'checkbox' ? i.checked : i.value; save(); };
  });
  $('no-form').onclick = () => { S.noForm = true; save(); showForm(); if (!S.parts.length) addPart('mcq'); };
  $('form-change').onclick = () => { $('form-save').innerHTML = ''; form = null; sessionStorage.removeItem(FORM); S.noForm = false; save(); showForm(); $('editor').classList.add('hidden'); };

  // ---------- voice: the shared dictation (static/js/dictation.js) ----------
  const D = window.Dictation;
  const SR = D && D.supported;
  $(SR ? 'voice-tip' : 'voice-off').classList.remove('hidden');
  const micFor = field => D ? D.micFor(field) : null;
  const stopMic = () => D && D.stop();
  const withMic = field => D ? D.withMic(field) : field;

  // ---------- step 2: the questions ----------
  const partsBox = $('parts'), tpl = $('part-tpl');
  function addPart(type) {
    if (S.parts.length >= L.parts) return showError('error', `الحد ${L.parts} سؤالًا رئيسيًا في الاختبار.`);
    S.parts.push({type, title: CFG.instructions[type], marks: '', items: [blankItem(type)]});
    save(); render();
    const last = partsBox.lastElementChild;
    if (last) { last.scrollIntoView({behavior: 'smooth', block: 'center'}); last.querySelector('.eb-items textarea')?.focus(); }
  }
  document.querySelectorAll('[data-eb-add]').forEach(b => { b.onclick = () => addPart(b.dataset.ebAdd); });
  if (window.MathText) MathText.pad($('math'));

  // the correct answer, optional: the paper does not show it, the Google Forms copy marks with it
  function keyRow(item, options, label) {
    const row = document.createElement('div');
    row.className = 'eb-key';
    row.setAttribute('role', 'group');
    row.setAttribute('aria-label', 'الجواب الصحيح (اختياري)');
    row.innerHTML = `<span class="muted">${label}</span>`;
    options.forEach(([v, text]) => {
      const b = document.createElement('button');
      b.type = 'button';
      b.className = 'eb-key-btn';
      b.textContent = text;
      const on = item.answer === v;
      b.classList.toggle('on', on);
      b.setAttribute('aria-pressed', on ? 'true' : 'false');
      b.onclick = () => {
        if (item.answer === v) delete item.answer; else item.answer = v;
        row.querySelectorAll('.eb-key-btn').forEach((x, n) => {
          const sel = item.answer === options[n][0];
          x.classList.toggle('on', sel);
          x.setAttribute('aria-pressed', sel ? 'true' : 'false');
        });
        save();
      };
      row.appendChild(b);
    });
    return row;
  }

  function itemNode(part, item, i, pi) {
    const li = document.createElement('li');
    li.className = `eb-item eb-${part.type}`;
    const num = S.digits === 'latin' ? String(i + 1) : (i + 1).toLocaleString('ar-EG');
    li.innerHTML = `<div class="eb-item-row"><span class="eb-num" aria-hidden="true">${num}</span>
      <label class="eb-q"><span class="sr-only">نص الفقرة ${i + 1}</span><textarea rows="2" maxlength="${L.text}" placeholder="${part.type === 'tf' ? 'اكتب العبارة…' : 'اكتب السؤال…'}"></textarea></label>
      <button type="button" class="eb-x" data-act="del-item" aria-label="حذف الفقرة ${i + 1}">×</button></div>`;
    const ta = li.querySelector('textarea');
    ta.value = item.text || '';
    ta.oninput = () => { item.text = ta.value; save(); };
    withMic(ta);
    if (window.MathText) MathText.attach(ta);
    if (part.type === 'mcq') {
      const box = document.createElement('div');
      box.className = 'eb-choices';
      item.choices.forEach((c, k) => {
        const lab = document.createElement('label');
        lab.className = 'eb-choice';
        lab.innerHTML = `<b aria-hidden="true">${LETTERS[k]})</b><span class="sr-only">الخيار ${LETTERS[k]}</span><input type="text" maxlength="${L.choice}">`;
        const inp = lab.querySelector('input');
        inp.value = c || '';
        inp.oninput = () => { item.choices[k] = inp.value; save(); };
        withMic(inp);
        if (window.MathText) MathText.attach(inp);
        if (item.choices.length > 2) {
          const x = document.createElement('button');
          x.type = 'button'; x.className = 'eb-x sm'; x.setAttribute('aria-label', `حذف الخيار ${LETTERS[k]}`); x.textContent = '×';
          x.onclick = () => {
            item.choices.splice(k, 1);
            if (item.answer === k) delete item.answer; else if (item.answer > k) item.answer--;
            save(); render();
          };
          lab.appendChild(x);
        }
        box.appendChild(lab);
      });
      if (item.choices.length < L.choices) {
        const add = document.createElement('button');
        add.type = 'button'; add.className = 'btn secondary sm'; add.textContent = '+ خيار';
        add.onclick = () => { item.choices.push(''); save(); render(); };
        box.appendChild(add);
      }
      li.appendChild(box);
      li.appendChild(keyRow(item, item.choices.map((_, k) => [k, LETTERS[k]]), 'الجواب الصحيح:'));
    } else if (part.type === 'tf') {
      li.appendChild(keyRow(item, [[true, 'صح'], [false, 'خطأ']], 'الجواب:'));
    } else if (part.type === 'essay') {
      const lab = document.createElement('label');
      lab.className = 'eb-lines';
      lab.innerHTML = `أسطر الإجابة <select>${Array.from({length: L.lines + 1}, (_, n) => `<option value="${n}">${n}</option>`).join('')}</select>`;
      const sel = lab.querySelector('select');
      sel.value = String(item.lines ?? 3);
      sel.onchange = () => { item.lines = Number(sel.value); save(); };
      li.appendChild(lab);
    }
    if (item.bq && window.ExamBank && window.ExamBank.canSwap(part.type)) {  // drawn from بنك الأسئلة: another one like it
      const sw = document.createElement('button');
      sw.type = 'button'; sw.className = 'btn ghost sm eb-swap'; sw.textContent = 'سؤال آخر من البنك';
      sw.onclick = () => {
        const next = window.ExamBank.swap(part.type, item.bq);
        if (!next) return showError('error', 'لا توجد أسئلة أخرى من هذا النوع في الدروس المختارة.');
        part.items[i] = next; save(); render();
      };
      li.querySelector('.eb-item-row').after(sw);
    }
    li.querySelector('[data-act="del-item"]').onclick = () => {
      if (part.items.length === 1) { part.items[0] = blankItem(part.type); } else part.items.splice(i, 1);
      save(); render();
    };
    return li;
  }

  function render() {
    stopMic();
    partsBox.innerHTML = '';
    S.parts.forEach((part, pi) => {
      const node = tpl.content.firstElementChild.cloneNode(true);
      node.querySelector('[data-qn]').textContent = `السؤال ${ORD[pi] || pi + 1}`;
      node.querySelector('[data-kind]').textContent = CFG.kinds[part.type];
      node.classList.add(`eb-part-${part.type}`);
      const stamp = node.querySelector('[data-stamp]');
      const stampOf = () => { const v = parseFloat(part.marks); stamp.textContent = v > 0 ? String(v) : '؟'; };
      const title = node.querySelector('[data-f="title"]'), marks = node.querySelector('[data-f="marks"]');
      title.value = part.title || ''; marks.value = part.marks ?? '';
      title.oninput = () => { part.title = title.value; save(); };
      stampOf();
      marks.oninput = () => { part.marks = marks.value; stampOf(); save(); total(); };
      const b = micFor(title);
      if (b) title.parentElement.appendChild(b);
      const list = node.querySelector('.eb-items');
      if (part.type !== 'essay') {
        const tip = document.createElement('p');
        tip.className = 'muted eb-key-tip';
        tip.textContent = 'اختياري: حدد الجواب الصحيح تحت كل فقرة، فيصير نموذج Google Forms اختبارًا يصحح نفسه.';
        list.before(tip);
      }
      part.items.forEach((item, i) => list.appendChild(itemNode(part, item, i, pi)));
      node.querySelector('[data-act="add-item"]').onclick = () => {
        if (part.items.length >= L.items) return showError('error', `الحد ${L.items} فقرة في السؤال الواحد.`);
        part.items.push(blankItem(part.type)); save(); render();
        partsBox.children[pi]?.querySelector('.eb-items > li:last-child textarea')?.focus();
      };
      node.querySelector('[data-act="remove"]').onclick = () => {
        const filled = part.items.some(i => (i.text || '').trim());
        if (filled && !confirm(`حذف السؤال ${ORD[pi] || pi + 1} بكل فقراته؟`)) return;
        S.parts.splice(pi, 1); save(); render();
      };
      const up = node.querySelector('[data-act="up"]'), down = node.querySelector('[data-act="down"]');
      up.disabled = pi === 0; down.disabled = pi === S.parts.length - 1;
      up.onclick = () => { [S.parts[pi - 1], S.parts[pi]] = [S.parts[pi], S.parts[pi - 1]]; save(); render(); };
      down.onclick = () => { [S.parts[pi + 1], S.parts[pi]] = [S.parts[pi], S.parts[pi + 1]]; save(); render(); };
      partsBox.appendChild(node);
    });
    $('empty').classList.toggle('hidden', S.parts.length > 0);
    total();
  }

  $('title').value = S.title || '';
  $('title').oninput = () => { S.title = $('title').value; save(); };
  $('digits').value = S.digits === 'latin' ? 'latin' : 'eastern';
  $('digits').onchange = () => { S.digits = $('digits').value; save(); render(); };
  $('closing').value = S.closing ?? $('closing').value;
  $('closing').oninput = () => { S.closing = $('closing').value; save(); };
  withMic($('title'));
  $('clear').onclick = () => {
    if (!S.parts.length || !confirm('مسح كل الأسئلة؟ لا يمكن التراجع.')) return;
    S.parts = []; save(); render();
  };

  // ---------- step 3: build, preview, download ----------
  $('build').onclick = async () => {
    showError('error', '');
    stopMic();
    const filled = S.parts.reduce((a, p) => a + p.items.filter(i => (i.text || '').trim()).length, 0);
    if (!filled) return showError('error', 'اكتب نص سؤال واحد على الأقل.');
    const body = {title: S.title, digits: S.digits, closing: S.closing, parts: S.parts};
    if (form) body.token = form.token; else body.header = S.header;
    busy($('build'), true, 'جارٍ تجهيز الاختبار…');
    try {
      let out;
      try { out = await (await post(`/tools/${TOOL}/action/build`, body, 'تجهيز الاختبار')).json(); }
      catch (err) {
        if (form && /انتهت صلاحية/.test(err.message)) {  // the form left the server: ask for it again
          form = null; sessionStorage.removeItem(FORM); showForm();
        }
        throw err;
      }
      built = out.token;
      $('out-name').innerHTML = `<bdi>${esc(out.name)}</bdi>`;
      $('out-info').textContent = form ? `في نموذج «${form.name}»` : 'بدون نموذج';
      const keyed = S.parts.flatMap(p => p.type === 'essay' ? [] : p.items.filter(i => (i.text || '').trim()));
      const open = keyed.filter(i => i.answer === undefined || i.answer === null).length;
      $('key-note').textContent = !keyed.length ? 'نموذج الإجابة: الأسئلة كلها مقالية، فيطلع الاختبار نفسه ومكتوب عند كل سؤال «يصححه المعلم».'
        : open === keyed.length ? 'نموذج الإجابة: ما حددت الجواب الصحيح لأي فقرة؛ حدده في الأسئلة عشان يتعلّم في النموذج.'
        : open ? `نموذج الإجابة: نفس الاختبار والأجوبة الصحيحة معلّمة فيه. ${open === 1 ? 'فقرة وحدة' : `${open} فقرات`} بدون جواب محدد.`
        : 'نموذج الإجابة: نفس الاختبار والأجوبة الصحيحة معلّمة فيه.';
      $('key-menu').classList.add('hidden'); $('key-open').setAttribute('aria-expanded', 'false');
      $('facts').innerHTML = out.facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
      $('notes').innerHTML = (out.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
      $('editor').classList.add('hidden'); $('form-card').classList.add('hidden'); $('result').classList.remove('hidden');
      showError('result-error', '');
      $('result').scrollIntoView({behavior: 'smooth', block: 'start'});
      $('wait').classList.remove('hidden');
      try {
        const res = await post(`/tools/${TOOL}/preview`, {token: built}, 'عرض المعاينة');
        if (view) URL.revokeObjectURL(view);
        view = URL.createObjectURL(await res.blob());
        $('frame').src = view;
      } catch (err) { showError('result-error', `${err.message} يمكنك تنزيل ملف Word.`); }
      finally { $('wait').classList.add('hidden'); }
    } catch (err) { showError('error', err.message); }
    finally { busy($('build'), false); }
  };
  document.querySelectorAll('#eb-result [data-fmt]').forEach(btn => {
    btn.onclick = async () => {
      showError('result-error', '');
      if (btn.closest('#eb-key-menu')) {  // the menu closes, the key button shows the wait
        $('key-menu').classList.add('hidden'); $('key-open').setAttribute('aria-expanded', 'false');
        return keyDownload(btn);
      }
      busy(btn, true, 'جارٍ التنزيل…');
      try {
        const res = await post(`/tools/${TOOL}/export/${btn.dataset.fmt}`, {token: built}, 'تنزيل الملف');
        const cd = res.headers.get('Content-Disposition') || '';
        const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
        let name = `اختبار.${btn.dataset.fmt}`;
        try { if (star) name = decodeURIComponent(star[1]); } catch (_) { /* keep */ }
        const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: name});
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (err) { showError('result-error', err.message); }
      finally { busy(btn, false); }
    };
  });
  async function keyDownload(btn) {
    busy($('key-open'), true, 'جارٍ التنزيل…');
    try {
      const res = await post(`/tools/${TOOL}/export/${btn.dataset.fmt}`, {token: built}, 'تنزيل نموذج الإجابة');
      const star = (res.headers.get('Content-Disposition') || '').match(/filename\*=UTF-8''([^;]+)/i);
      let name = `نموذج الإجابة.${btn.dataset.fmt.replace('key-', '')}`;
      try { if (star) name = decodeURIComponent(star[1]); } catch (_) { /* keep */ }
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: name});
      document.body.appendChild(a); a.click(); a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { showError('result-error', err.message); }
    finally { busy($('key-open'), false); }
  }
  $('key-open').onclick = () => {
    const open = $('key-menu').classList.toggle('hidden') === false;
    $('key-open').setAttribute('aria-expanded', String(open));
  };
  $('edit').onclick = () => {
    $('gf').classList.add('hidden');
    $('result').classList.add('hidden'); $('form-card').classList.remove('hidden'); $('editor').classList.remove('hidden');
  };

  // ---------- Google Forms: lines of Apps Script that the teacher runs in her own Google account ----------
  const GF = 'exam_builder_gforms';
  let gfPrefs = {mode: 'add', url: '', page: 'أسئلة الاختبار', quiz: true};
  try { gfPrefs = Object.assign(gfPrefs, JSON.parse(localStorage.getItem(GF) || '{}')); } catch (_) { /* defaults */ }
  const gfSave = () => { try { localStorage.setItem(GF, JSON.stringify(gfPrefs)); } catch (_) { /* storage unavailable */ } };
  const plain = t => (window.MathText ? MathText.split(String(t || '')).map(([, s]) => s).join('') : String(t || '')).replace(/\s+/g, ' ').trim();
  const FORM_ID = /\/forms\/d\/([A-Za-z0-9_-]{20,})/;

  function gfQuestions() {
    const parts = [];
    let auto = 0, open = 0, nokey = 0, uneven = false;
    S.parts.forEach((p, pi) => {
      const items = [];
      p.items.forEach(it => {
        const text = plain(it.text);
        if (!text) return;
        if (p.type === 'mcq') {
          const kept = (it.choices || []).map((c, k) => [plain(c), k]).filter(([c]) => c);
          if (kept.length < 2) return;
          const answer = kept.findIndex(([, k]) => k === it.answer);
          items.push({type: 'mcq', text, choices: kept.map(([c]) => c), answer});
          if (answer >= 0) auto++; else nokey++;
        } else if (p.type === 'tf') {
          items.push({type: 'tf', text, answer: typeof it.answer === 'boolean' ? it.answer : null});
          if (typeof it.answer === 'boolean') auto++; else nokey++;
        } else { items.push({type: 'essay', text}); open++; }
      });
      if (!items.length) return;
      const marks = parseFloat(p.marks) > 0 ? parseFloat(p.marks) : 0;
      const each = marks ? Math.max(1, Math.round(marks / items.length)) : 1;
      if (marks && each * items.length !== marks) uneven = true;
      items.forEach(x => { x.points = each; });
      parts.push({title: `السؤال ${ORD[pi] || pi + 1}: ${plain(p.title) || CFG.kinds[p.type]}`, items});
    });
    return {parts, auto, open, nokey, uneven, count: auto + open + nokey};
  }

  function gfScript(q) {
    const data = {
      title: plain(S.title) || 'اختبار',
      url: gfPrefs.mode === 'add' ? gfPrefs.url.trim() : '',
      page: plain(gfPrefs.page) || 'أسئلة الاختبار',
      quiz: !!gfPrefs.quiz,
      parts: q.parts,
    };
    return `// منجزي: أسئلة «${data.title.replace(/[\r\n]/g, ' ')}» إلى Google Forms
// الصق هذه السطور في مشروع جديد على script.google.com ثم اضغط «تشغيل».
// ${data.url ? 'تُضاف الأسئلة في صفحة جديدة آخر النموذج، وما قبلها لا يتغير. كل تشغيل يضيفها مرة أخرى.' : 'يُنشأ نموذج جديد في حسابك باسم الاختبار.'}
const DATA = ${JSON.stringify(data, null, 1)};

function addQuestions() {
  const form = DATA.url ? FormApp.openByUrl(DATA.url) : FormApp.create(DATA.title);
  if (DATA.quiz) form.setIsQuiz(true);
  if (DATA.url) form.addPageBreakItem().setTitle(DATA.page);
  else form.setTitle(DATA.title);
  DATA.parts.forEach(function (part) {
    form.addSectionHeaderItem().setTitle(part.title);
    part.items.forEach(function (it) {
      let q;
      if (it.type === 'essay') {
        q = form.addParagraphTextItem().setTitle(it.text);
      } else {
        const names = it.type === 'tf' ? ['صح', 'خطأ'] : it.choices;
        const right = it.type === 'tf' ? (it.answer === null ? -1 : (it.answer ? 0 : 1)) : it.answer;
        q = form.addMultipleChoiceItem().setTitle(it.text);
        q.setChoices(names.map(function (name, k) {
          return DATA.quiz && right >= 0 ? q.createChoice(name, k === right) : q.createChoice(name);
        }));
        if (DATA.quiz && right < 0) { q.setRequired(true); return; }
      }
      q.setRequired(true);
      if (DATA.quiz) q.setPoints(it.points);
    });
  });
  Logger.log('تمت إضافة الأسئلة. رابط تعديل النموذج: ' + form.getEditUrl());
  Logger.log('رابط الطلاب: ' + form.getPublishedUrl());
}
`;
  }

  function gfRender() {
    const q = gfQuestions();
    const bits = [];
    if (q.auto) bits.push(`${q.auto} بإجابة محددة (تُصحح تلقائيًا)`);
    if (q.nokey) bits.push(`${q.nokey} بدون جواب محدد`);
    if (q.open) bits.push(`${q.open} مقالي يصححه المعلم`);
    $('gf-sum').textContent = q.count ? `${plain(S.title) || 'الاختبار'} — ${itemsWord(q.count)}: ${bits.join('، ')}.` : 'لا توجد أسئلة مكتوبة بعد.';
    document.querySelectorAll('[name="eb-gf-mode"]').forEach(r => { r.checked = r.value === gfPrefs.mode; r.closest('.gf-opt').classList.toggle('on', r.checked); });
    $('gf-url-box').classList.toggle('hidden', gfPrefs.mode !== 'add');
    $('gf-page-box').classList.toggle('hidden', gfPrefs.mode !== 'add');
    $('gf-url').value = gfPrefs.url; $('gf-page').value = gfPrefs.page; $('gf-quiz').checked = gfPrefs.quiz;
    const notes = [];
    if (gfPrefs.quiz && q.nokey) notes.push('الفقرات اللي بدون جواب محدد تنضاف بدون درجة؛ حدد جوابها في الأسئلة لو تبيها تنحسب.');
    if (gfPrefs.quiz && q.uneven) notes.push('درجة الفقرة في Google Forms رقم صحيح، فبعض الأسئلة قُرّبت درجة فقراتها؛ راجع المجموع في النموذج.');
    if (S.parts.some(p => p.items.some(i => window.MathText && MathText.has(i.text || '')))) notes.push('المعادلات تنكتب في النموذج كنص عادي كما كتبتها.');
    $('gf-notes').innerHTML = notes.map(n => `<div class="alert">${esc(n)}</div>`).join('');
    return q;
  }
  function gfReady() {
    showError('gf-error', '');
    const q = gfRender();
    if (!q.count) { showError('gf-error', 'اكتب نص سؤال واحد على الأقل.'); return null; }
    if (gfPrefs.mode === 'add') {
      const u = gfPrefs.url.trim();
      if (/\/forms\/d\/e\//.test(u)) { showError('gf-error', 'هذا رابط الطلاب. افتح النموذج للتعديل وانسخ الرابط من شريط العنوان (فيه ‎/edit‎).'); return null; }
      if (!FORM_ID.test(u) || !/^https:\/\/docs\.google\.com\//.test(u)) { showError('gf-error', 'الصق رابط النموذج من شريط العنوان وأنت تعدّله، يبدأ بـ https://docs.google.com/forms/d/'); return null; }
    }
    return gfScript(q);
  }
  $('gf-open').onclick = () => { gfRender(); $('gf').classList.remove('hidden'); $('gf').scrollIntoView({behavior: 'smooth', block: 'start'}); };
  document.querySelectorAll('[name="eb-gf-mode"]').forEach(r => { r.onchange = () => { gfPrefs.mode = r.value; gfSave(); gfRender(); }; });
  $('gf-url').oninput = () => { gfPrefs.url = $('gf-url').value; gfSave(); showError('gf-error', ''); };
  $('gf-page').oninput = () => { gfPrefs.page = $('gf-page').value; gfSave(); };
  $('gf-quiz').onchange = () => { gfPrefs.quiz = $('gf-quiz').checked; gfSave(); gfRender(); };
  $('gf-copy').onclick = async () => {
    const code = gfReady();
    if (!code) return;
    let ok = false;
    try { await navigator.clipboard.writeText(code); ok = true; } catch (_) {
      const ta = Object.assign(document.createElement('textarea'), {value: code});
      document.body.appendChild(ta); ta.select();
      try { ok = document.execCommand('copy'); } catch (_) { ok = false; }
      ta.remove();
    }
    $('gf-done').textContent = ok ? 'نُسخت السطور. الصقها في script.google.com.' : 'تعذّر النسخ؛ استخدم «تنزيل كملف».';
  };
  $('gf-file').onclick = () => {
    const code = gfReady();
    if (!code) return;
    const a = Object.assign(document.createElement('a'), {
      href: URL.createObjectURL(new Blob([code], {type: 'text/plain;charset=utf-8'})),
      download: `${(plain(S.title) || 'اختبار').replace(/[\\/:*?"<>|]/g, ' ').slice(0, 60)} - Google Forms.txt`,
    });
    document.body.appendChild(a); a.click(); a.remove();
    setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    $('gf-done').textContent = 'نزل الملف. افتحه وانسخ كل ما فيه إلى script.google.com.';
  };

  // بنك الأسئلة adds its questions through this
  window.ExamBuilder = {
    limits: L, instructions: CFG.instructions,
    used: () => new Set(S.parts.flatMap(p => p.items.map(i => i.bq).filter(Boolean))),
    addParts(parts) {
      const blank = S.parts.length === 1 && S.parts[0].items.every(i => !(i.text || '').trim());
      if (blank) S.parts = [];
      const room = L.parts - S.parts.length;
      S.parts.push(...parts.slice(0, room));
      save(); render();
      partsBox.lastElementChild?.scrollIntoView({behavior: 'smooth', block: 'center'});
      return Math.min(parts.length, room);
    },
  };
  showForm();
  render();
})();
