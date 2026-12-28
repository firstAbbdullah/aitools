// «اختبار إلكتروني»: the student types their name (and the code if there is one) and starts; the questions come in
// their own order, what is answered is saved as it goes (a cut connection or a closed page loses nothing), the timer
// sends the answers when it runs out, and leaving the page is counted for the teacher. Then the result, by the
// teacher's choice, and the certificate.
(() => {
  const $ = id => document.getElementById(id);
  const CFG = JSON.parse($('qo-cfg').textContent);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const rich = s => window.MathText ? MathText.render(s) : esc(s);
  const num = x => (Math.round(x * 100) / 100).toString();
  const KEY = 'qo-' + location.pathname;
  const when = v => new Date(v).toLocaleString('ar-SA-u-ca-gregory-nu-latn', {weekday: 'long', day: 'numeric', month: 'long', hour: 'numeric', minute: '2-digit'});
  const keep = () => { try { return JSON.parse(localStorage.getItem(KEY) || 'null') || {}; } catch (_) { return {}; } };
  const remember = d => { try { localStorage.setItem(KEY, JSON.stringify(d)); } catch (_) { /* private mode: the page still works */ } };
  const say = (t, kind) => { $('qo-msg').innerHTML = t ? `<div class="alert ${kind || 'error'}" role="${kind ? 'status' : 'alert'}">${esc(t)}</div>` : ''; };
  async function post(step, body) {
    const r = await fetch(`${location.pathname}/${step}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || 'تعذّر الاتصال؛ حاول مرة أخرى.');
    return d;
  }

  const facts = $('qo-facts');
  if (facts.dataset.closes) { $('qo-window').hidden = false; $('qo-window').textContent = 'متاح حتى ' + when(facts.dataset.closes); }

  // ---------- before starting ----------
  const form = $('qo-start');
  function showStart() {
    $('qo-paper').hidden = true; $('qo-done').hidden = true;
    if (CFG.state === 'soon') { say(`يبدأ الاختبار ${when(facts.dataset.opens)}. ارجع للرابط في وقته.`, 'info'); return; }
    if (CFG.state === 'closed') { say('انتهى وقت هذا الاختبار؛ لم يعد يستقبل إجابات.', 'info'); return; }
    form.hidden = false;
    const k = keep(); if (k.name) form.name.value = k.name;
  }
  form.onsubmit = async e => {
    e.preventDefault(); say('');
    const name = form.name.value.trim(), code = form.code ? form.code.value.trim() : '';
    if (name.length < 2) { form.name.focus(); return say('اكتب اسمك.'); }
    if (form.code && !code) { form.code.focus(); return say('اكتب رمز الدخول.'); }
    const btn = form.querySelector('button'); btn.disabled = true;
    try { begin(await post('start', {name, code, session: keep().session}), name, code); }
    catch (err) { say(err.message); } finally { btn.disabled = false; }
  };

  // ---------- solving ----------
  let paper, answers = {}, leaves = 0, timer = null, saver = null, dirty = false, sending = false, offset = 0, at = 0;
  function begin(p, name, code) {
    paper = p; answers = Object.assign({}, p.draft || {}); leaves = p.leaves || 0;
    remember({session: p.session, name: name || p.name, code: code ?? keep().code});
    offset = Date.parse(p.now) - Date.now();
    form.hidden = true; say(''); $('qo-done').hidden = true;
    const box = $('qo-paper'); box.hidden = false;
    const one = p.paging === 'one';
    box.innerHTML = `${p.deadline ? '<div class="qo-timer" id="qo-timer" role="timer" aria-live="off"></div>' : ''}
      <p class="muted">${esc(p.name)}${p.attempts > 1 ? ` · المحاولة ${p.attempt} من ${p.attempts}` : ''} · تُحفظ إجاباتك تلقائيًا</p>
      ${one ? `<nav class="qo-nav" id="qo-nav" aria-label="الأسئلة">${p.questions.map((q, i) => `<button type="button" data-go="${i}">${i + 1}</button>`).join('')}</nav>` : ''}
      <form id="qo-form" novalidate>${p.questions.map((q, i) => `
        <fieldset class="mq-q card" data-q="${esc(q.id)}" data-kind="${q.kind}" data-i="${i}"${one && i ? ' hidden' : ''}>
          <legend><span class="mq-n">${i + 1}</span> <bdi>${rich(q.text)}</bdi> <span class="qo-mark">${q.mark === 1 ? 'درجة' : q.mark === 2 ? 'درجتان' : num(q.mark) + ' درجات'}</span></legend>
          ${q.kind === 'mcq' ? q.choices.map(([v, c]) => `<label class="mq-opt"><input type="radio" name="q-${esc(q.id)}" value="${v}"> <bdi>${rich(c)}</bdi></label>`).join('')
            : q.kind === 'tf' ? `<div class="mq-tf"><label class="mq-opt"><input type="radio" name="q-${esc(q.id)}" value="true"> صح</label><label class="mq-opt"><input type="radio" name="q-${esc(q.id)}" value="false"> خطأ</label></div>`
            : `<textarea name="q-${esc(q.id)}" rows="4" maxlength="2000" aria-label="إجابتك"></textarea>`}
        </fieldset>`).join('')}
        ${one ? '<div class="row qo-steps"><button type="button" class="btn secondary" id="qo-prev">→ السابق</button><button type="button" class="btn secondary" id="qo-next">التالي ←</button></div>' : ''}
        <div id="qo-err"></div>
        <button class="btn mq-send" type="submit" id="qo-send">إرسال الإجابات</button>
      </form>`;
    const f = $('qo-form');
    p.questions.forEach(q => {  // what was saved before comes back
      const v = answers[q.id]; if (v === undefined) return;
      if (q.kind === 'essay') f.querySelector(`[name="q-${CSS.escape(q.id)}"]`).value = v;
      else { const el = f.querySelector(`[name="q-${CSS.escape(q.id)}"][value="${String(v)}"]`); if (el) el.checked = true; }
    });
    f.addEventListener('input', e => {
      const box = e.target.closest('[data-q]'); if (!box) return;
      const id = box.dataset.q, kind = box.dataset.kind, v = e.target.value;
      if (kind === 'essay') { if (v.trim()) answers[id] = v; else delete answers[id]; }
      else answers[id] = kind === 'mcq' ? Number(v) : v === 'true';
      dirty = true; marks();
    });
    f.onsubmit = e => { e.preventDefault(); finish(false); };
    if (one) {
      let cur = 0;
      const go = i => { cur = Math.max(0, Math.min(i, p.questions.length - 1)); f.querySelectorAll('[data-q]').forEach(x => { x.hidden = Number(x.dataset.i) !== cur; });
        $('qo-prev').disabled = cur === 0; $('qo-next').disabled = cur === p.questions.length - 1;
        $('qo-nav').querySelectorAll('button').forEach((b, i) => b.classList.toggle('on', i === cur)); };
      $('qo-prev').onclick = () => go(cur - 1); $('qo-next').onclick = () => go(cur + 1);
      $('qo-nav').onclick = e => { const b = e.target.closest('[data-go]'); if (b) go(Number(b.dataset.go)); };
      go(0);
    }
    marks();
    clearInterval(timer); clearInterval(saver);
    if (p.deadline) { at = Date.parse(p.deadline); tick(); timer = setInterval(tick, 1000); }
    saver = setInterval(() => { if (dirty) store(); }, 5000);
    scrollTo(0, 0);
  }
  function marks() {  // which questions are answered, on the strip of numbers
    const nav = $('qo-nav'); if (!nav) return;
    paper.questions.forEach((q, i) => nav.children[i].classList.toggle('done', answers[q.id] !== undefined));
  }
  function tick() {
    const left = Math.max(0, Math.round((at - (Date.now() + offset)) / 1000));
    const el = $('qo-timer');
    if (el) {
      const m = Math.floor(left / 60), s = left % 60;
      el.textContent = `الوقت المتبقي ${left >= 3600 ? Math.floor(m / 60) + ':' + String(m % 60).padStart(2, '0') : m}:${String(s).padStart(2, '0')}`;
      el.classList.toggle('low', left <= 60);
    }
    if (!left) finish(true);
  }
  async function store() {
    if (!paper || sending) return;
    dirty = false;
    try { const r = await post('save', {session: paper.session, answers, leaves}); if (r.done) show(await post('result', {session: paper.session})); }
    catch (_) { dirty = true; /* offline: tried again in a moment */ }
  }
  document.addEventListener('visibilitychange', () => {
    if (!paper || sending || $('qo-paper').hidden) return;
    if (document.hidden) { leaves++; dirty = true; store(); }
  });
  window.addEventListener('beforeunload', () => {
    if (paper && dirty && !sending) navigator.sendBeacon?.(`${location.pathname}/save`, new Blob([JSON.stringify({session: paper.session, answers, leaves})], {type: 'application/json'}));
  });
  async function finish(auto) {
    if (sending) return;
    if (!auto) {
      const empty = paper.questions.filter(q => answers[q.id] === undefined).length;
      if (empty && !confirm(`لم تجب عن ${empty === 1 ? 'سؤال واحد' : empty === 2 ? 'سؤالين' : empty + ' أسئلة'}. إرسال الإجابات؟`)) return;
    }
    sending = true; clearInterval(timer); clearInterval(saver);
    const btn = $('qo-send'); if (btn) btn.disabled = true;
    if (auto) $('qo-err').innerHTML = '<div class="alert info" role="status">انتهى الوقت؛ تُرسل إجاباتك…</div>';
    for (let n = 0; ; n++) {
      try { show(await post('send', {session: paper.session, answers, leaves})); return; }
      catch (err) {
        if (n >= 4 && !auto) { sending = false; if (btn) btn.disabled = false; $('qo-err').innerHTML = `<div class="alert error" role="alert">${esc(err.message)}</div>`; return; }
        await new Promise(r => setTimeout(r, 3000));  // a cut connection: the saved copy counts if it never returns
      }
    }
  }

  // ---------- after sending ----------
  function show(r) {
    sending = false; paper = null; clearInterval(timer); clearInterval(saver);
    $('qo-paper').hidden = true; form.hidden = true; say('');
    const name = keep().name || r.name || '';
    let html = `<div class="mq-result card"><h2>وصلت إجاباتك، شكرًا ${esc(name)}</h2>`;
    if (r.wait) html += `<p class="muted">تظهر النتيجة بعد إغلاق الاختبار ${esc(when(r.wait))}. افتح الرابط نفسه من هذا الجهاز.</p>`;
    else if (r.score) html += `<p class="mq-score"><b>${num(r.score.total)}</b> من ${num(r.score.max)}</p>` + (r.score.waiting ? `<p class="muted">وتبقى ${r.score.waiting === 1 ? 'إجابة مقالية' : r.score.waiting + ' إجابات مقالية'} يصححها معلمك؛ افتح الرابط لاحقًا لترى درجتك كاملة.</p>` : '');
    else html += '<p class="muted">سيعلن معلمك النتائج.</p>';
    html += '<div class="row qo-after">';
    if (r.cert) html += '<button type="button" class="btn" id="qo-cert">🏅 تنزيل شهادة الشكر</button>';
    if (r.again) html += `<button type="button" class="btn secondary" id="qo-again">محاولة جديدة (${r.attempt + 1} من ${r.attempts})</button>`;
    html += '</div></div>';
    if (r.review) html += r.review.map((q, i) => `<div class="mq-rev card ${q.ok === true ? 'ok' : q.ok === false ? 'no' : ''}">
        <p><span class="mq-n">${i + 1}</span> <bdi>${rich(q.text)}</bdi></p>
        ${q.kind === 'essay' ? `<p class="muted">إجابتك: <bdi>${esc(q.mine || '—')}</bdi></p>`
          : `<p>${q.ok ? '✓ إجابة صحيحة' : `✗ إجابتك: <bdi>${esc(q.kind === 'tf' ? (q.mine === undefined || q.mine === null ? '—' : q.mine ? 'صح' : 'خطأ') : (q.mine_text || '—'))}</bdi> — الصحيحة: <b><bdi>${rich(q.kind === 'tf' ? (q.right ? 'صح' : 'خطأ') : q.right)}</bdi></b>`}</p>`}</div>`).join('');
    const done = $('qo-done'); done.innerHTML = html; done.hidden = false; scrollTo(0, 0);
    if ($('qo-cert')) $('qo-cert').onclick = async e => {
      const b = e.currentTarget; b.disabled = true;
      try {
        const res = await fetch(`${location.pathname}/certificate/pdf`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({session: keep().session})});
        if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذّر تنزيل الشهادة.');
        const a = document.createElement('a'); a.href = URL.createObjectURL(await res.blob()); a.download = `شهادة-${name}.pdf`; a.click();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (err) { say(err.message); } finally { b.disabled = false; }
    };
    if ($('qo-again')) $('qo-again').onclick = async e => {
      e.currentTarget.disabled = true;
      const k = keep();
      try { begin(await post('start', {name: k.name, code: k.code || '', session: k.session}), k.name, k.code); }
      catch (err) { say(err.message); e.currentTarget.disabled = false; }
    };
  }

  // ---------- opening the page: carry on, or the result, or the start ----------
  (async () => {
    const k = keep();
    if (!k.session) return showStart();
    try {
      const r = await post('result', {session: k.session});
      if (r.started) begin(await post('start', {session: k.session, name: k.name, code: k.code || ''}), k.name, k.code);
      else show(r);
    } catch (_) { remember({name: k.name}); showStart(); }
  })();
})();
