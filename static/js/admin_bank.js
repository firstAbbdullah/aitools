// Admin: «بنك منجزي». Textbook pages become a draft (units → lessons → questions); the admin reviews it (edits a
// question's words, drops what is wrong) and publishes it for every teacher whose subject is tied to that curriculum.
(() => {
  const $ = id => document.getElementById(id);
  if (!$('sec-bank')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const say = (text, kind) => { $('bank-msg').innerHTML = text ? `<div class="alert ${kind || 'ok'}" role="status">${esc(text)}</div>` : ''; };
  const ask = (text, opts) => window.platformConfirm ? window.platformConfirm(text, opts) : Promise.resolve(confirm(text));
  const when = v => v ? new Date(v).toLocaleString('ar', {dateStyle: 'medium', timeStyle: 'short'}) : '—';
  const LETTERS = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  const qWord = n => n === 0 ? 'لا أسئلة' : n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : n <= 10 ? `${n} أسئلة` : `${n} سؤالًا`;
  const KINDS = {mcq: 'اختيار من متعدد', tf: 'صح وخطأ', essay: 'مقالي'};
  async function call(url, opts = {}) {
    const json = typeof opts.body === 'string';
    const res = await fetch(url, {...opts, headers: json ? {'Content-Type': 'application/json'} : {}});
    if (res.status === 401) { location.reload(); throw new Error('انتهت جلسة الأدمن'); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'فشل الطلب');
    return body;
  }
  let cfg = null, drafts = [];

  function fillSubjects() {
    const subs = cfg.catalog.subjects[$('bank-grade').value] || {};
    $('bank-subject').innerHTML = '<option value="">— المادة —</option>' + Object.entries(subs).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
    $('bank-subject').disabled = !$('bank-grade').value;
  }
  async function load() {
    try { cfg = await call('/admin/api/bank'); } catch (err) { return say(err.message, 'error'); }
    if (!$('bank-grade').options.length) {
      $('bank-grade').innerHTML = '<option value="">— الصف —</option>' + Object.entries(cfg.catalog.stages).map(([st, sl]) => `<optgroup label="${esc(sl)}">${
        Object.entries(cfg.catalog.grades).filter(([k]) => k[0] === st).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('')}</optgroup>`).join('');
      $('bank-term').innerHTML = Object.entries(cfg.terms).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
      $('bank-grade').onchange = fillSubjects;
      fillSubjects();
    }
    $('bank-ai-off').innerHTML = cfg.ai ? '' : '<div class="alert">احفظ مفتاح Gemini في «الإعدادات» أولًا؛ استخراج الأسئلة يحتاجه.</div>';
    $('bank-go').disabled = !cfg.ai;
    drafts = cfg.drafts;
    renderDrafts();
    $('bank-public').innerHTML = cfg.public.length ? cfg.public.map(p => `<tr><td>${esc(p.label || p.catalog)}</td>${['1', '2', '3'].map(t =>
      `<td>${p.terms[t] || 0}${p.terms[t] ? ` <button type="button" class="btn ghost sm" data-clear="${esc(p.catalog)}" data-term="${t}">مسح</button>` : ''}</td>`).join('')}<td>${when(p.updated_at)}</td></tr>`).join('')
      : '<tr><td colspan="5" class="muted">لا شيء منشور بعد.</td></tr>';
    $('bank-public').querySelectorAll('[data-clear]').forEach(b => { b.onclick = async () => {
      if (!await ask(`مسح أسئلة ${cfg.terms[b.dataset.term]} من بنك منجزي لهذه المادة؟ لا يمس ما نسخه المعلمون لبنوكهم.`, {title: 'مسح من بنك منجزي؟', ok: 'مسح', danger: true})) return;
      try { await call(`/admin/api/bank/public/${b.dataset.clear}/${b.dataset.term}`, {method: 'DELETE'}); load(); } catch (err) { say(err.message, 'error'); }
    }; });
  }

  const units = d => d.data.terms[d.term].units;
  const qCount = d => units(d).reduce((t, u) => t + u.lessons.reduce((a, l) => a + l.questions.length, 0), 0);
  function answerLine(q) {
    if (q.kind === 'mcq') return `<div class="bank-choices">${q.choices.map((c, k) => `<span${k === q.answer ? ' class="ok"' : ''}>${LETTERS[k]}) ${window.MathText ? MathText.render(c) : esc(c)}</span>`).join('')}</div>`;
    if (q.kind === 'tf') return `<small class="muted">الإجابة: ${q.answer ? 'صح' : 'خطأ'}</small>`;
    return q.answer ? `<small class="muted">الإجابة: ${esc(q.answer)}</small>` : '';
  }
  function renderDrafts() {
    $('bank-drafts').innerHTML = drafts.length ? drafts.map((d, di) => `<details class="bank-draft"${di === 0 ? ' open' : ''}>
      <summary><b>${esc(d.label)}</b> · ${esc(cfg.terms[d.term])} · ${qWord(qCount(d))} <span class="muted">— ${esc(d.source)}</span></summary>
      ${units(d).map((u, ui) => `<div class="bank-unit"><label class="field">الوحدة<input type="text" value="${esc(u.name)}" data-d="${di}" data-unit="${ui}"></label>
        ${u.lessons.map((l, li) => `<div class="bank-lesson"><label class="field">الدرس<input type="text" value="${esc(l.name)}" data-d="${di}" data-lesson="${ui}.${li}"></label>
          <ol>${l.questions.map((q, qi) => `<li><div class="bank-q"><span class="badge">${KINDS[q.kind]}</span>
            <textarea rows="2" data-d="${di}" data-q="${ui}.${li}.${qi}">${esc(q.text)}</textarea>
            <button type="button" class="eb-x sm" data-drop="${di}.${ui}.${li}.${qi}" aria-label="حذف السؤال">×</button></div>${answerLine(q)}</li>`).join('')}</ol></div>`).join('')}</div>`).join('')}
      <div class="row"><button type="button" class="btn" data-publish="${di}">نشر في بنك منجزي</button>
        <button type="button" class="btn secondary" data-save="${di}">حفظ التعديلات</button>
        <button type="button" class="btn red sm" data-del="${di}">حذف المسودة</button></div></details>`).join('')
      : '<p class="muted">لا مسودات.</p>';
    const box = $('bank-drafts');
    box.querySelectorAll('[data-unit]').forEach(i => { i.oninput = () => { units(drafts[i.dataset.d])[i.dataset.unit].name = i.value; }; });
    box.querySelectorAll('[data-lesson]').forEach(i => { i.oninput = () => { const [u, l] = i.dataset.lesson.split('.'); units(drafts[i.dataset.d])[u].lessons[l].name = i.value; }; });
    box.querySelectorAll('[data-q]').forEach(i => { i.oninput = () => { const [u, l, q] = i.dataset.q.split('.'); units(drafts[i.dataset.d])[u].lessons[l].questions[q].text = i.value; }; });
    box.querySelectorAll('[data-drop]').forEach(b => { b.onclick = () => {
      const [d, u, l, q] = b.dataset.drop.split('.').map(Number);
      const lesson = units(drafts[d])[u].lessons[l];
      lesson.questions.splice(q, 1);
      if (!lesson.questions.length) units(drafts[d])[u].lessons.splice(l, 1);
      if (!units(drafts[d])[u].lessons.length) units(drafts[d]).splice(u, 1);
      renderDrafts();
    }; });
    const save = d => call(`/admin/api/bank/draft/${d.id}`, {method: 'PUT', body: JSON.stringify(d.data)});
    box.querySelectorAll('[data-save]').forEach(b => { b.onclick = async () => {
      try { await save(drafts[b.dataset.save]); say('حُفظت التعديلات.'); } catch (err) { say(err.message, 'error'); }
    }; });
    box.querySelectorAll('[data-publish]').forEach(b => { b.onclick = async () => {
      const d = drafts[b.dataset.publish];
      if (!await ask(`نشر ${qWord(qCount(d))} في «${d.label}» (${cfg.terms[d.term]})؟ تظهر لكل معلم ربط مادته بها.`, {title: 'نشر في بنك منجزي؟', ok: 'نشر'})) return;
      b.disabled = true;
      try { await save(d); const r = await call(`/admin/api/bank/draft/${d.id}/publish`, {method: 'POST'}); say(r.added ? `نُشر في بنك منجزي: ${qWord(r.added)}.` : 'هذه الأسئلة منشورة من قبل.'); load(); }
      catch (err) { b.disabled = false; say(err.message, 'error'); }
    }; });
    box.querySelectorAll('[data-del]').forEach(b => { b.onclick = async () => {
      if (!await ask('حذف هذه المسودة؟', {title: 'حذف المسودة؟', ok: 'حذف', danger: true})) return;
      try { await call(`/admin/api/bank/draft/${drafts[b.dataset.del].id}`, {method: 'DELETE'}); load(); } catch (err) { say(err.message, 'error'); }
    }; });
  }

  $('bank-form').onsubmit = async e => {
    e.preventDefault();
    if (!$('bank-grade').value || !$('bank-subject').value) return say('اختر الصف والمادة.', 'error');
    const f = $('bank-file').files[0];
    if (!f) return say('اختر ملف PDF.', 'error');
    if (f.size > 100 * 1024 * 1024) return say('الملف أكبر من 100 ميجابايت؛ قسّم الكتاب أو ارفع جزء الوحدة فقط.', 'error');
    const fd = new FormData();
    fd.append('file', f);
    fd.append('catalog', `${$('bank-grade').value}:${$('bank-subject').value}`);
    fd.append('term', $('bank-term').value);
    fd.append('start_page', $('bank-from').value);
    fd.append('end_page', $('bank-to').value);
    fd.append('per_lesson', $('bank-per').value);
    const btn = $('bank-go'); btn.disabled = true; const label = btn.textContent; btn.textContent = 'جارٍ الإعداد… قد يستغرق دقيقة أو أكثر';
    say('');
    try { await call('/admin/api/bank/draft', {method: 'POST', body: fd}).catch(err => {
        throw err instanceof TypeError ? new Error('انقطع الاتصال أثناء الرفع أو الإعداد؛ تأكد من الإنترنت، وجرّب صفحات أقل.') : err; }); say('جُهّزت المسودة؛ راجعها في الأسفل ثم انشرها.'); $('bank-file').value = ''; await load(); }
    catch (err) { say(err.message, 'error'); }
    finally { btn.disabled = !cfg?.ai; btn.textContent = label; }
  };
  load();
})();
