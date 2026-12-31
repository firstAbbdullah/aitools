(() => {
  const TOOL = 'class_activities';
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const LETTERS = ['أ', 'ب', 'ج', 'د', 'هـ', 'و', 'ز', 'ح', 'ط', 'ي'];
  const KINDS = {'مفهوم': '#0F4C5C', 'سؤال': '#2F6B4A', 'أكمل': '#8E5410', 'تطبيق': '#5B4A7A'};
  const MODES = {groups: 'مجموعات صغيرة', pairs: 'ثنائيات', whole: 'نشاط صفي شامل'};
  const ORD = ['الأولى', 'الثانية', 'الثالثة', 'الرابعة', 'الخامسة', 'السادسة', 'السابعة', 'الثامنة', 'التاسعة', 'العاشرة'];
  const state = {src: 'text', file: null, logo: null, pack: null, tab: 'guide', scores: {}};

  // ----- source tabs & file -----
  document.querySelectorAll('#ca-setup [data-src]').forEach(t => t.onclick = () => {
    state.src = t.dataset.src;
    document.querySelectorAll('#ca-setup [data-src]').forEach(x => x.classList.toggle('active', x === t));
    $('ca-src-text').classList.toggle('hidden', state.src !== 'text');
    $('ca-src-pdf').classList.toggle('hidden', state.src !== 'pdf');
  });
  const drop = $('ca-drop'), input = $('ca-file');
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
    $('ca-file-list').innerHTML = `<li>${esc(f.name)} <button title="إزالة">✕</button></li>`;
    $('ca-file-list').querySelector('button').onclick = () => { state.file = null; $('ca-file-list').innerHTML = ''; };
  }

  $('ca-logo-btn').onclick = () => $('ca-logo').click();
  $('ca-logo').onchange = () => {
    const f = $('ca-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return showError('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => { state.logo = r.result; $('ca-logo-preview').src = r.result; toggleLogo(true); };
    r.readAsDataURL(f);
  };
  $('ca-logo-clear').onclick = () => { state.logo = null; $('ca-logo').value = ''; toggleLogo(false); };
  function toggleLogo(on) { $('ca-logo-preview').classList.toggle('hidden', !on); $('ca-logo-clear').classList.toggle('hidden', !on); }
  // signed-in users: start with the logo saved in their profile (still replaceable or removable here)
  document.addEventListener('profile:logo', e => { if (!state.logo) { state.logo = e.detail; $('ca-logo-preview').src = e.detail; toggleLogo(true); } });

  function showError(msg) { $('ca-error').innerHTML = msg ? `<div class="alert error">${esc(msg)}</div>` : ''; }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  const settings = () => ({title: $('ca-title').value.trim(), stage: $('ca-stage').value.trim(),
    teacher: $('ca-teacher').value.trim(), organization: $('ca-organization').value.trim(), mode: $('ca-mode').value,
    duration: $('ca-duration').value, groups: $('ca-groups').value});

  // ----- the smart preparation: shown when the admin turned it on; subscribers, the same daily count as the lesson builder -----
  state.smart = {on: false};
  function smartButton() {
    const b = $('ca-smart'), st = state.smart, left = $('ca-smart-left');
    b.classList.toggle('hidden', !st.on);
    left.classList.toggle('hidden', !st.on);
    $('ca-run').classList.toggle('secondary', !!(st.on && st.allowed && st.left));
    if (!st.on) return;
    b.disabled = !st.allowed || !st.left;
    left.innerHTML = !st.allowed
      ? (st.reason === 'guest' ? 'الإعداد بالذكاء الاصطناعي للمشتركين: <a href="/login">سجّل دخولك</a>.' : 'الإعداد بالذكاء الاصطناعي للمشتركين: <a href="/pricing">اطّلع على الباقات</a>.')
      : st.left ? `باقي لك اليوم: ${st.left} من ${st.daily} (مشتركة مع مُعدّ الدروس)` : `استخدمت إعداداتك لليوم (${st.daily}). يتجدد الحد غدًا، وتقدر تستخدم «إعداد الأنشطة» الآن.`;
  }
  async function loadSmart() {
    try { const r = await fetch(`/tools/${TOOL}/smart`); if (r.ok) state.smart = await r.json(); } catch (_) {}
    smartButton();
  }
  loadSmart();
  $('ca-smart').onclick = () => run(true, $('ca-smart'));

  // ----- generate -----
  $('ca-run').onclick = () => run(false, $('ca-run'));
  async function run(smart, btn) {
    showError('');
    let res;
    busy(btn, true, 'جارٍ إعداد الأنشطة...');
    try {
      if (state.src === 'text') {
        if ($('ca-text').value.trim().length < 40) throw new Error('الصق نص الدرس أو مفاهيمه أولًا (سطرين على الأقل).');
        res = await fetch(`/tools/${TOOL}/action/generate`, {method: 'POST', headers: {'Content-Type': 'application/json'},
          body: JSON.stringify({...settings(), text: $('ca-text').value, ...(smart ? {ai: '1'} : {})})});
      } else {
        if (!state.file) throw new Error('يرجى اختيار ملف PDF أولًا.');
        const s = +$('ca-from').value || 0, e = +$('ca-to').value || 0;
        if (s && e && e < s) throw new Error('صفحة النهاية يجب أن تكون بعد صفحة البداية');
        const fd = new FormData();
        fd.append('files', state.file);
        Object.entries(settings()).forEach(([k, v]) => fd.append(k, v));
        fd.append('start_page', $('ca-from').value);
        fd.append('end_page', $('ca-to').value);
        if (smart) fd.append('ai', '1');
        $('ca-status').textContent = 'قد تستغرق القراءة دقيقة إذا كانت الصفحات مصوّرة.';
        res = await fetch(`/tools/${TOOL}/process`, {method: 'POST', body: fd});
      }
      const body = await res.json().catch(() => ({}));
      if (!res.ok) throw new Error(body.detail || 'تعذر إعداد الأنشطة');
      state.pack = body;
      state.scores = {};
      if (!$('ca-title').value && body.header?.title) $('ca-title').value = body.header.title;
      renderHeader();
      render();
      $('ca-result').classList.remove('hidden');
      $('ca-result').scrollIntoView({behavior: 'smooth'});
    } catch (err) { showError(err.message); }
    finally { busy(btn, false); $('ca-status').textContent = ''; if (smart) loadSmart(); else smartButton(); }
  }

  // keep header in sync with the setup fields after generation
  ['ca-title', 'ca-stage', 'ca-teacher', 'ca-organization', 'ca-mode', 'ca-duration', 'ca-groups'].forEach(id => $(id).addEventListener('change', () => {
    const p = state.pack;
    if (!p) return;
    const s = settings();
    const n = Math.max(2, Math.min(10, parseInt(s.groups, 10) || 4));
    const word = s.mode === 'groups' ? 'المجموعة' : 'الفريق';
    const auto = t => /^(المجموعة|الفريق) /.test(t);
    const teams = Array.from({length: n}, (_, i) => {
      const old = p.header.teams[i];
      return old && !(auto(old) && id === 'ca-mode') ? old : (word === 'المجموعة' ? `${word} ${ORD[i]}` : `${word} ${i + 1}`);
    });
    Object.assign(p.header, {title: s.title, stage: s.stage, teacher: s.teacher, organization: s.organization, mode: s.mode, mode_label: MODES[s.mode],
      duration: Math.max(10, Math.min(120, parseInt(s.duration, 10) || 40)), groups: n, teams});
    p.rounds.forEach(r => r.items.forEach(it => { if (it.team >= n) it.team = it.team % n; }));
    renderHeader();
    render();
  }));

  const ACT_COLORS = ['#9CC5E8', '#F2C14E', '#B8DDC8', '#E8B4C8', '#D7CFC0'];
  const ACT_DOTS = ['#2F6E9E', '#B8860B', '#1F6B4C', '#8E4B6B', '#6b665c'];
  const TEAM_COLORS = ['#2F6E9E', '#B8860B', '#1F6B4C', '#8E4B6B', '#5B4A7A', '#A33A2B', '#0F4C5C', '#7A5C2E', '#3D6B8E', '#6B3D5C'];
  const mins = a => parseInt(String(a.duration || '').replace(/[٠-٩]/g, d => '٠١٢٣٤٥٦٧٨٩'.indexOf(d)), 10) || 0;
  // the board: the lesson, the counts, and the lesson time split between the activities
  function renderHeader() {
    const p = state.pack, h = p.header;
    const qs = p.rounds.reduce((a, r) => a + r.items.length, 0);
    const n = {guide: p.activities.length, cards: p.cards.length, challenge: qs, quick: p.true_false.length + p.matching.length};
    document.querySelectorAll('#ca-tabs [data-n]').forEach(e => { e.textContent = n[e.dataset.n]; });
    const acts = p.activities.map((a, i) => [a, mins(a), i]).filter(x => x[1] > 0);
    const meta = [h.stage, `${h.mode_label || MODES[h.mode] || ''}${h.teams?.length ? ` · ${h.teams.length} ${h.mode === 'groups' ? 'مجموعات' : 'فرق'}` : ''}`, h.duration ? `${h.duration} دقيقة` : '']
      .filter(Boolean).map(x => `<span>${esc(x)}</span>`).join('');
    $('ca-summary').innerHTML = `<h2>${esc(h.title || 'أنشطة الدرس')}</h2><div class="ca-meta">${meta}</div>
      <div class="ca-counts"><div><b>${p.cards.length}</b><span>بطاقة</span></div><div><b>${qs}</b><span>سؤال تحدي</span></div>
        <div><b>${p.true_false.length}</b><span>صح أم خطأ</span></div><div><b>${p.matching.length}</b><span>ربط</span></div></div>
      ${acts.length ? `<div class="ca-time"><small>وقت الحصة</small><div class="ca-bar">${acts.map(([a, m, i]) =>
        `<div style="flex:${m};background:${ACT_COLORS[i % ACT_COLORS.length]}" title="${esc(a.name)}"><span>${esc(a.name)} · ${m} د</span></div>`).join('')}</div></div>` : ''}`;
    $('ca-smart-foot').classList.toggle('hidden', !p.meta?.ai);
    $('ca-warnings').innerHTML = (p.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
  }

  document.querySelectorAll('#ca-tabs .tab').forEach(t => t.onclick = () => {
    state.tab = t.dataset.tab;
    document.querySelectorAll('#ca-tabs .tab').forEach(x => x.classList.toggle('active', x === t));
    render();
  });

  // ----- editors -----
  const field = (label, path, value, o = {}) => {
    const attrs = `data-path="${path}" ${o.type ? `data-type="${o.type}"` : ''}`;
    const v = o.type === 'lines' ? (value || []).join('\n') : value;
    const ctl = o.area ? `<textarea rows="${o.rows || 2}" ${attrs}>${esc(v)}</textarea>` : `<input type="text" value="${esc(v)}" ${attrs}>`;
    return `<label class="field ${o.full ? 'full-row' : ''}">${label}${ctl}</label>`;
  };
  const sel = (path, value, items, type, label = '') => `${label ? `<label class="field">${label}` : ''}<select data-path="${path}" data-type="${type}">${
    items.map(([v, t]) => `<option value="${v}" ${String(v) === String(value) ? 'selected' : ''}>${esc(t)}</option>`).join('')}</select>${label ? '</label>' : ''}`;
  const smartOn = () => state.pack?.meta?.ai && state.pack?.meta?.ai_ref;
  const again = (path, label = '↻ سؤال آخر') => smartOn() && !/^rounds\.\d+$/.test(path) ? `<button type="button" class="btn secondary sm" data-again="${path}">${label}</button>` : '';
  const del = path => `${again(path, /^cards\./.test(path) ? '↻ بطاقة أخرى' : /^matching\./.test(path) ? '↻ مفهوم آخر' : /^true_false\./.test(path) ? '↻ عبارة أخرى' : '↻ سؤال آخر')}<button type="button" class="btn secondary sm" data-del="${path}" title="حذف">حذف</button>`;
  const add = (list, label) => `<button type="button" class="btn secondary sm" data-add="${list}">＋ ${label}</button>`;
  const item = (title, path, body) => `<div class="edit-item"><div class="edit-head"><b>${title}</b>${del(path)}</div><div class="edit-grid">${body}</div></div>`;

  const VIEWS = {
    guide: p => `${p.concepts?.length ? `<p class="ca-concepts"><b>المفاهيم المستخرجة:</b> ${p.concepts.map(c => esc(c.term)).join(' • ')}</p>` : ''}<div class="ca-acts">` +
      p.activities.map((a, i) => `<article class="ca-act">
        <header class="ca-act-h"><span class="ca-n" style="background:${ACT_DOTS[i % ACT_DOTS.length]}">${i + 1}</span>
          <input type="text" class="ca-act-name" value="${esc(a.name)}" data-path="activities.${i}.name" aria-label="اسم النشاط">
          <input type="text" class="ca-act-t" value="${esc(a.duration)}" data-path="activities.${i}.duration" aria-label="المدة المقترحة"></header>
        <div class="ca-act-b">
          <label class="ca-lbl">الهدف<textarea rows="3" data-path="activities.${i}.objective">${esc(a.objective)}</textarea></label>
          <div class="ca-lbl">الأدوات</div>
          <ul class="ca-mats">${(a.materials || []).map((m, k) => `<li><input type="checkbox" aria-label="جهّزت هذي الأداة"><input type="text" value="${esc(m)}" data-path="activities.${i}.materials.${k}" aria-label="أداة"></li>`).join('')}</ul>
          <button type="button" class="ca-more" data-add="activities.${i}.materials">＋ أداة</button>
          <div class="ca-lbl">خطوات التنفيذ</div>
          <ol class="ca-steps">${(a.steps || []).map((s, k) => `<li><textarea rows="2" data-path="activities.${i}.steps.${k}" aria-label="الخطوة ${k + 1}">${esc(s)}</textarea></li>`).join('')}</ol>
          <button type="button" class="ca-more" data-add="activities.${i}.steps">＋ خطوة</button>
        </div></article>`).join('') + '</div><p class="muted ca-tip">كل نص هنا تقدر تعدّله، والتعديل يطلع في الملفات. اللي تمسح نصه ما يطلع.</p>',
    cards: p => `<div class="ca-cards">${p.cards.map((c, i) => `<div class="ca-card"><span class="ca-cut" aria-hidden="true">✂</span>
        <div class="ca-card-head" style="background:${KINDS[c.kind] || '#45413B'}"><span>بطاقة ${i + 1}</span>
          ${sel(`cards.${i}.kind`, c.kind, Object.keys(KINDS).map(k => [k, k]), 'str')}${del(`cards.${i}`)}</div>
        <textarea rows="3" data-path="cards.${i}.front" aria-label="الوجه الأمامي" placeholder="السؤال أو المفهوم">${esc(c.front)}</textarea>
        <div class="fold">اطوِ هنا</div>
        <textarea rows="3" class="back" data-path="cards.${i}.back" aria-label="الوجه الخلفي" placeholder="الإجابة أو الشرح أو المثال">${esc(c.back)}</textarea>
      </div>`).join('')}</div><div style="margin-top:14px">${add('cards', 'بطاقة')}</div>`,
    challenge: p => {
      const teams = p.header.teams;
      const opts = teams.map((t, k) => [k, t]);
      const totals = teams.map((_, k) => p.rounds.reduce((a, _r, j) => a + (+state.scores[`${k}.${j}`] || 0), 0) + (+state.scores[`${k}.x`] || 0));
      return `<h3>لوحة النقاط <span class="muted">(اكتب نقاط كل جولة أثناء الحصة، والمجموع يتحدّث)</span></h3>
        <div class="ca-teams">${teams.map((t, k) => `<div class="ca-team" style="--tc:${TEAM_COLORS[k % TEAM_COLORS.length]}" data-team="${k}">
          <input type="text" class="ca-team-name" value="${esc(t)}" data-path="header.teams.${k}" aria-label="اسم الفريق ${k + 1}">
          <b class="ca-tot" data-total="${k}">${totals[k]}</b>
          <div class="ca-rs">${p.rounds.map((r, j) => `<label>ج${j + 1}<input type="number" data-score="${k}.${j}" value="${esc(state.scores[`${k}.${j}`] ?? '')}" aria-label="${esc(t)}: الجولة ${j + 1}"></label>`).join('')}
            <label>إضافية<input type="number" data-score="${k}.x" value="${esc(state.scores[`${k}.x`] ?? '')}" aria-label="${esc(t)}: نقاط إضافية"></label></div></div>`).join('')}</div>
        <details class="ca-rules"><summary>قواعد اللعب (${p.rules.length})</summary>${field('', 'rules', p.rules, {area: true, rows: 6, type: 'lines', full: true})}</details>
        ${p.rounds.map((r, j) => `<div class="ca-round"><div class="ca-round-h"><input type="text" value="${esc(r.title)}" data-path="rounds.${j}.title" aria-label="عنوان الجولة">
          ${sel(`rounds.${j}.points`, r.points, [1, 2, 3, 4, 5].map(x => [x, `${x} نقطة`]), 'int')}${del(`rounds.${j}`)}</div>
          <div class="ca-qs">${r.items.map((it, i) => `<div class="ca-item-row" style="--tc:${TEAM_COLORS[(it.team || 0) % TEAM_COLORS.length]}">${sel(`rounds.${j}.items.${i}.team`, it.team, opts, 'int')}
            <textarea rows="2" data-path="rounds.${j}.items.${i}.question" placeholder="السؤال">${esc(it.question)}</textarea>
            <textarea rows="2" data-path="rounds.${j}.items.${i}.options" data-type="lines" placeholder="الخيارات (اختياري، خيار في كل سطر)">${esc((it.options || []).join('\n'))}</textarea>
            <textarea rows="2" data-path="rounds.${j}.items.${i}.answer" placeholder="الإجابة">${esc(it.answer)}</textarea>${del(`rounds.${j}.items.${i}`)}</div>`).join('')}
          <div class="ca-round-add">${add(`rounds.${j}.items`, 'سؤال')}</div></div></div>`).join('')}${add('rounds', 'جولة')}`;
    },
    quick: p => `<div class="ca-two"><section><h3>صح أم خطأ السريع (${p.true_false.length})</h3>${p.true_false.map((q, i) => `<div class="ca-tf">
        <textarea rows="2" data-path="true_false.${i}.statement" aria-label="العبارة ${i + 1}">${esc(q.statement)}</textarea>
        <div class="ca-st" role="group" aria-label="الإجابة"><button type="button" data-tf="${i}" data-v="true" class="${q.answer ? 'on y' : ''}" aria-pressed="${!!q.answer}">صح</button><button type="button" data-tf="${i}" data-v="false" class="${q.answer ? '' : 'on n'}" aria-pressed="${!q.answer}">خطأ</button></div>
        ${del(`true_false.${i}`)}
        <input type="text" class="ca-why" value="${esc(q.explanation)}" data-path="true_false.${i}.explanation" placeholder="التصحيح أو التوضيح" aria-label="التصحيح">
      </div>`).join('')}${add('true_false', 'عبارة')}</section>
      <section><h3>ربط المفاهيم (${p.matching.length})</h3><p class="muted">في الملف المطبوع تنخلط التعريفات، ومعها مفتاح الحل.</p>
      <div class="ca-match">${p.matching.map((m, i) => `<div class="ca-m-row"><div class="ca-m t"><b>${i + 1}</b><input type="text" value="${esc(m.term)}" data-path="matching.${i}.term" aria-label="المفهوم ${i + 1}"></div>
        <div class="ca-m d"><b>${LETTERS[i]}</b><textarea rows="2" data-path="matching.${i}.definition" aria-label="تعريف ${i + 1}">${esc(m.definition)}</textarea></div>${del(`matching.${i}`)}</div>`).join('')}</div>
      ${p.matching.length < LETTERS.length ? add('matching', 'مفهوم') : ''}</section></div>`,
  };

  function render() { $('ca-tab-body').innerHTML = VIEWS[state.tab](state.pack); markLeader(); }
  // the team ahead gets a mark, once someone has points and nobody shares the top
  function markLeader() {
    const els = [...document.querySelectorAll('#ca-tab-body [data-team]')];
    if (!els.length) return;
    const tot = els.map(e => +e.querySelector('[data-total]').textContent || 0);
    const max = Math.max(...tot);
    els.forEach((e, k) => e.classList.toggle('lead', max > 0 && tot[k] === max && tot.filter(x => x === max).length === 1));
  }

  function resolve(path) {
    const keys = path.split('.');
    let obj = state.pack;
    keys.slice(0, -1).forEach(k => obj = obj[k]);
    return [obj, keys.at(-1)];
  }
  function setPath(path, raw, type) {
    const [obj, key] = resolve(path);
    obj[key] = type === 'int' ? +raw : type === 'bool' ? raw === 'true' : type === 'lines' ? raw.split('\n').map(x => x.trim()).filter(Boolean) : raw;
  }
  const body = $('ca-tab-body');
  body.addEventListener('input', e => {
    const t = e.target;
    if (t.dataset.score !== undefined) {
      state.scores[t.dataset.score] = t.value;
      const k = t.dataset.score.split('.')[0];
      const total = state.pack.rounds.reduce((a, _r, j) => a + (+state.scores[`${k}.${j}`] || 0), 0) + (+state.scores[`${k}.x`] || 0);
      body.querySelector(`[data-total="${k}"]`).textContent = total;
      markLeader();
      return;
    }
    if (t.dataset.path && t.tagName !== 'SELECT' && t.dataset.type !== 'lines') setPath(t.dataset.path, t.value, t.dataset.type);
  });
  body.addEventListener('change', e => {
    const p = e.target.dataset.path;
    if (!p) return;
    setPath(p, e.target.value, e.target.dataset.type);
    if (/kind$|points$|team$|^header\.teams/.test(p)) render();
  });
  const BLANK = {
    cards: () => ({kind: 'سؤال', front: '', back: ''}),
    true_false: () => ({statement: '', answer: true, explanation: ''}),
    matching: () => ({term: '', definition: ''}),
    rounds: () => ({title: `الجولة ${state.pack.rounds.length + 1}`, points: 1, items: []}),
    items: list => ({team: list.length % state.pack.header.teams.length, question: '', options: [], answer: ''}),
  };
  // which kind of item a path holds, for "another one": the challenge's rounds are warm-up, choice, then the big challenge
  function kindOf(path) {
    const m = path.match(/^rounds\.(\d+)\.items\.\d+$/);
    if (m) return ['warm', 'choice'][+m[1]] || 'big';
    return {cards: 'card', true_false: 'act_tf', matching: 'match'}[path.split('.')[0]];
  }
  const textOf = x => x.front || x.question || x.statement || x.term || '';
  async function another(btn) {
    const path = btn.dataset.again, kind = kindOf(path);
    if (!kind || /^rounds\.\d+$/.test(path)) return;
    const [list, key] = resolve(path);
    busy(btn, true, '...');
    try {
      const res = await fetch(`/tools/${TOOL}/smart/again`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({ref: state.pack.meta.ai_ref, kind, team: list[+key].team ?? 0, avoid: list.map(textOf)})});
      const out = await res.json().catch(() => null);
      if (!res.ok || !out?.item) throw new Error(out?.detail || 'تعذّر الإعداد الآن؛ حاول بعد قليل.');
      list[+key] = out.item;
      renderHeader();
      render();
    } catch (err) { busy(btn, false); alert(err.message); }
  }
  body.addEventListener('click', e => {
    const ag = e.target.closest('[data-again]');
    if (ag) return another(ag);
    const tf = e.target.closest('[data-tf]');
    if (tf) { state.pack.true_false[+tf.dataset.tf].answer = tf.dataset.v === 'true'; return render(); }
    const d = e.target.closest('[data-del]'), a = e.target.closest('[data-add]');
    if (d) {
      if (!confirm('حذف هذا العنصر؟')) return;
      const [obj, key] = resolve(d.dataset.del);
      obj.splice(+key, 1);
      if (/^rounds\.\d+$/.test(d.dataset.del)) state.scores = {};
    } else if (a) {
      const path = a.dataset.add;
      const list = path.split('.').reduce((o, k) => o[k], state.pack);
      list.push(path.endsWith('items') ? BLANK.items(list) : /\.(steps|materials)$/.test(path) ? '' : BLANK[path]());
    } else return;
    renderHeader();
    render();
  });

  document.querySelectorAll('[data-ca-export]').forEach(btn => btn.onclick = async () => {
    const fmt = btn.dataset.caExport;
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmt}`, {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({pack: state.pack, logo: state.logo})});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `class-activities.${fmt}`;
      const link = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 4000);
    } catch (err) { alert(err.message); }
    finally { busy(btn, false); }
  });

  // drafts, reopening from "ملفاتي" and quick preview (workflow.js): the edited pack holds everything
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({
    id: TOOL, formats: ['pdf', 'xlsx'],
    title: () => state.pack?.header?.title || $('ca-title').value.trim(),
    collect: () => (state.pack ? {pack: state.pack, logo: state.logo} : null),
    apply: d => {
      if (!d.pack || typeof d.pack !== 'object' || !d.pack.header) return;
      state.pack = d.pack;
      state.scores = {};
      const h = state.pack.header;
      [['ca-title', 'title'], ['ca-stage', 'stage'], ['ca-teacher', 'teacher'], ['ca-organization', 'organization'],
        ['ca-mode', 'mode'], ['ca-duration', 'duration'], ['ca-groups', 'groups']].forEach(([id, k]) => { if (h[k] != null) $(id).value = h[k]; });
      showError('');
      renderHeader();
      render();
      $('ca-result').classList.remove('hidden');
    },
  });
})();
