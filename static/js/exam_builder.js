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
  }
  function total() {
    const n = S.parts.reduce((a, p) => a + p.items.filter(i => (i.text || '').trim()).length, 0);
    const m = S.parts.reduce((a, p) => a + (parseFloat(p.marks) > 0 ? parseFloat(p.marks) : 0), 0);
    $('total').textContent = n ? `${itemsWord(n)}${m ? ` — المجموع ${marksWord(m)}` : ''}` : '';
  }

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
      const body = await (await post(`/tools/${TOOL}/process`, fd, 'رفع النموذج')).json();
      form = {token: body.token, name: body.name, marker: body.marker};
      sessionStorage.setItem(FORM, JSON.stringify(form));
      showForm();
    } catch (err) { showError('form-error', err.message); }
    finally { drop.classList.remove('busy'); label.textContent = was; }
  }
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
  }
  $('no-form').onclick = () => { S.noForm = true; save(); showForm(); if (!S.parts.length) addPart('mcq'); };
  $('form-change').onclick = () => { form = null; sessionStorage.removeItem(FORM); S.noForm = false; save(); showForm(); $('editor').classList.add('hidden'); };

  // ---------- voice: the browser's own speech recognition ----------
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, recBtn = null;
  $(SR ? 'voice-tip' : 'voice-off').classList.remove('hidden');
  function micFor(field) {
    if (!SR) return null;
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'eb-mic'; b.title = 'إملاء بالصوت'; b.setAttribute('aria-label', 'إملاء بالصوت');
    b.setAttribute('aria-pressed', 'false');
    b.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/></svg>';
    b.onclick = () => toggleMic(b, field);
    return b;
  }
  function stopMic() {
    if (rec) { rec.stopped = true; try { rec.stop(); } catch (_) { /* already stopped */ } }
  }
  // ---------- the notice at the top of the screen: asking for the microphone, and how to allow it ----------
  const UA = navigator.userAgent || '';
  const DEVICE = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1) ? 'ios'
    : /Android/.test(UA) ? 'android'
    : /Safari/.test(UA) && !/Chrome|Chromium|Edg\//.test(UA) ? 'mac-safari' : 'desktop';
  const HOW = {
    desktop: ['اضغط رمز القفل 🔒 (أو رمز الإعدادات) بجانب عنوان الموقع أعلى المتصفح.',
              'بجانب «الميكروفون» اختر «السماح».', 'حدّث الصفحة، ثم اضغط زر المايك مرة أخرى.'],
    android: ['اضغط رمز الإعدادات بجانب عنوان الموقع أعلى الشاشة.', 'اختر «الأذونات» ثم «الميكروفون» واجعله «السماح».',
              'ارجع للصفحة واضغط زر المايك. وإن بقي مقفلًا: من إعدادات الجوال ← التطبيقات ← Chrome ← الأذونات ← الميكروفون ← السماح.'],
    ios: ['اضغط «aA» (أو رمز الصفحة) بجانب عنوان الموقع.', 'اختر «إعدادات موقع الويب»، واجعل «الميكروفون» على «سماح».',
          'ارجع للصفحة واضغط زر المايك. وإن بقي مقفلًا: الإعدادات ← Safari ← الميكروفون ← سماح.'],
    'mac-safari': ['من شريط القوائم اختر Safari ← «إعدادات لهذا الموقع».', 'اجعل «الميكروفون» على «سماح».',
                   'اضغط زر المايك مرة أخرى.'],
  };
  const notice = document.createElement('div');
  notice.className = 'eb-notice hidden';
  notice.id = 'eb-notice';
  document.body.appendChild(notice);
  let noticeTimer = null;
  function hideNotice() { clearTimeout(noticeTimer); notice.classList.add('hidden'); notice.innerHTML = ''; }
  function showNotice(kind, title, text, steps, retry) {
    clearTimeout(noticeTimer);
    notice.className = `eb-notice ${kind}`;
    notice.setAttribute('role', kind === 'info' ? 'status' : 'alert');
    notice.innerHTML = `<div class="eb-notice-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/></svg></div>
      <div class="eb-notice-body"><b>${esc(title)}</b>${text ? `<p>${esc(text)}</p>` : ''}
      ${steps ? `<ol>${steps.map(x => `<li>${esc(x)}</li>`).join('')}</ol>` : ''}
      <div class="eb-notice-acts">${retry ? '<button type="button" class="btn sm" data-n="retry">حاول مرة أخرى</button>' : ''}<button type="button" class="btn secondary sm" data-n="close">إغلاق</button></div></div>`;
    notice.querySelector('[data-n="close"]').onclick = hideNotice;
    const again = notice.querySelector('[data-n="retry"]');
    if (again) again.onclick = () => { hideNotice(); retry(); };
    if (kind === 'info') noticeTimer = setTimeout(hideNotice, 9000);
  }
  const blocked = retry => showNotice('warn', 'المايك مقفل لهذا الموقع',
    'الإملاء بالصوت يحتاج إذنك باستخدام المايك. افتحه هكذا:', HOW[DEVICE], retry);
  async function micState() {
    try { return (await navigator.permissions.query({name: 'microphone'})).state; } catch (_) { return 'unknown'; }
  }

  async function toggleMic(btn, field) {
    if (rec && recBtn === btn) return stopMic();
    stopMic();
    const again = () => toggleMic(btn, field);
    const state = await micState();
    if (state === 'denied') return blocked(again);
    if (state === 'prompt') {
      showNotice('info', 'اسمح باستخدام المايك', 'سيسألك المتصفح الآن (أعلى الشاشة) عن إذن المايك: اختر «السماح»، ثم تكلّم.');
    }
    const policy = document.permissionsPolicy || document.featurePolicy;
    if (policy && policy.allowsFeature && !policy.allowsFeature('microphone')) {
      return showNotice('warn', 'الإملاء بالصوت غير متاح في هذه الصفحة', 'حدّث الصفحة ثم حاول مرة أخرى؛ وإن تكرر فاكتب السؤال بلوحة المفاتيح.');
    }
    const r = new SR();
    r.lang = 'ar-SA'; r.interimResults = true;
    r.continuous = DEVICE !== 'ios';  // Safari on iPhone stops writing in continuous mode
    const base = field.value.trim();
    let finalText = '', heard = false;
    r.onresult = ev => {
      if (!heard) { heard = true; if (notice.classList.contains('info')) hideNotice(); }
      let interim = '';
      for (let i = ev.resultIndex; i < ev.results.length; i++) {
        const t = ev.results[i][0].transcript;
        if (ev.results[i].isFinal) finalText += (finalText ? ' ' : '') + t.trim(); else interim += t;
      }
      const spoken = [finalText, interim.trim()].filter(Boolean).join(' ');
      field.value = [base, spoken].filter(Boolean).join(' ').slice(0, Number(field.maxLength) > 0 ? field.maxLength : 2000);
      field.dispatchEvent(new Event('input', {bubbles: true}));
    };
    let failed = false;
    r.onaudiostart = () => {
      showNotice('info', 'أسمعك الآن… تكلّم', 'يُكتب كلامك في الخانة وأنت تتكلم. اضغط زر المايك مرة أخرى للإيقاف.');
    };
    r.onerror = ev => {
      failed = true;
      if (ev.error === 'aborted') return;
      if (ev.error === 'not-allowed' || ev.error === 'service-not-allowed') return blocked(again);
      if (ev.error === 'audio-capture') return showNotice('warn', 'لم نجد مايكًا', 'تأكد أن المايك موصول وغير مستخدم في برنامج آخر، ثم حاول مرة أخرى.', null, again);
      if (ev.error === 'no-speech') return showNotice('info', 'لم نسمع صوتًا', 'اضغط زر المايك وتكلّم بوضوح قريبًا منه.');
      if (ev.error === 'network') return showNotice('warn', 'تعذّر الإملاء بالصوت', 'الإملاء يحتاج اتصالًا بالإنترنت، ويعمل في Chrome وEdge وSafari (لا يعمل في Brave وOpera). تحقق من ذلك ثم حاول مرة أخرى.', null, again);
      if (ev.error === 'language-not-supported') return showNotice('warn', 'المتصفح لا يدعم الإملاء بالعربية', 'جرّب Chrome أو Edge أو Safari.');
      showNotice('warn', 'تعذّر الإملاء بالصوت', 'حاول مرة أخرى، أو استخدم زر المايك في لوحة مفاتيح الجوال.', null, again);
    };
    r.onend = () => {
      if (!heard && !failed && rec === r && !r.stopped) {
        showNotice('warn', 'لم يُكتب شيء', 'تأكد أن المايك الصحيح مختار في المتصفح وغير مكتوم، وتكلّم قريبًا منه بعد ضغط الزر.', null, again);
      } else if (heard && notice.classList.contains('info')) hideNotice();
      btn.classList.remove('on'); btn.setAttribute('aria-pressed', 'false');
      if (rec === r) { rec = null; recBtn = null; }
    };
    rec = r; recBtn = btn;
    btn.classList.add('on'); btn.setAttribute('aria-pressed', 'true');
    showError('error', '');
    try { r.start(); field.focus(); } catch (_) { r.onend(); }
  }
  function withMic(field) {
    const wrap = document.createElement('span');
    wrap.className = 'eb-with-mic';
    field.replaceWith(wrap); wrap.appendChild(field);
    const b = micFor(field);
    if (b) wrap.appendChild(b);
    return wrap;
  }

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
        if (item.choices.length > 2) {
          const x = document.createElement('button');
          x.type = 'button'; x.className = 'eb-x sm'; x.setAttribute('aria-label', `حذف الخيار ${LETTERS[k]}`); x.textContent = '×';
          x.onclick = () => { item.choices.splice(k, 1); save(); render(); };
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
    } else if (part.type === 'essay') {
      const lab = document.createElement('label');
      lab.className = 'eb-lines';
      lab.innerHTML = `أسطر الإجابة <select>${Array.from({length: L.lines + 1}, (_, n) => `<option value="${n}">${n}</option>`).join('')}</select>`;
      const sel = lab.querySelector('select');
      sel.value = String(item.lines ?? 3);
      sel.onchange = () => { item.lines = Number(sel.value); save(); };
      li.appendChild(lab);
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
      node.querySelector('.eb-part-title').textContent = `السؤال ${ORD[pi] || pi + 1} — ${CFG.kinds[part.type]}`;
      const title = node.querySelector('[data-f="title"]'), marks = node.querySelector('[data-f="marks"]');
      title.value = part.title || ''; marks.value = part.marks ?? '';
      title.oninput = () => { part.title = title.value; save(); };
      marks.oninput = () => { part.marks = marks.value; save(); };
      const b = micFor(title);
      if (b) title.parentElement.appendChild(b);
      const list = node.querySelector('.eb-items');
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
    if (form) body.token = form.token;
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
  $('edit').onclick = () => {
    $('result').classList.add('hidden'); $('form-card').classList.remove('hidden'); $('editor').classList.remove('hidden');
  };

  showForm();
  render();
})();
