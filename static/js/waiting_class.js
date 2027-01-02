// حصة الانتظار: a whole period on the board for a class that is not the teacher's. No roster: the class plays in teams.
// The plan is parts of minutes (teams, a quiz, true or false, a touch race, the winners); the clock runs for the whole
// period and the teacher moves on when a part's time is up. The race is «سباق السيارات» of class_games.js.
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const show = s => window.MathText ? MathText.render(s) : esc(s);
  const shuffle = a => { const b = [...a]; for (let i = b.length - 1; i > 0; i--) { const j = Math.floor(Math.random() * (i + 1)); [b[i], b[j]] = [b[j], b[i]]; } return b; };
  const FX = () => window.GameFX || {play() {}, burst() {}, confetti() {}, celebrate() {}, shake() {}, muteBtn: () => '', bindMute() {}};
  const DATA = JSON.parse($('wc-data').textContent);
  const LET = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  const TONES = ['accent', 'second', 'third', 'fourth'];
  const TEAM_NAMES = ['الصقور', 'النجوم', 'الأبطال', 'النخبة'];
  const ORD = ['الأول', 'الثاني', 'الثالث', 'الرابع'];
  const SETUP = 'wc-setup-v1', TEAMS = 'wc-teams-v1';

  // the parts a period is made of; «need»: what questions the part plays with
  const PARTS = {
    teams: {name: 'تكوين الفرق', short: 'الفرق', need: ''},
    quiz: {name: 'مسابقة من البنك', short: 'مسابقة', need: 'mcq'},
    tf: {name: 'صح وخطأ السريعة', short: 'صح وخطأ', need: 'tf'},
    race: {name: 'سباق السيارات', short: 'سباق', need: 'any'},
    wheel: {name: 'عجلة الأسئلة', short: 'العجلة', need: ''},
    challenge: {name: 'تحدي الفرق', short: 'تحدي', need: ''},
    winner: {name: 'إعلان الفريق الفائز', short: 'الفائز', need: ''},
  };
  const minsWord = n => n === 1 ? 'دقيقة' : n === 2 ? 'دقيقتان' : n <= 10 ? `${n} دقائق` : `${n} دقيقة`;
  const qWord = n => n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : `${n} ${n <= 10 ? 'أسئلة' : 'سؤالًا'}`;

  // ---------------------------------------------------------------- the questions
  let banks = {public: [], school: []}, mine = [], mineSubjects = [];
  let src = 'public';
  const usable = q => q && q.text && (q.kind === 'mcq' ? Number.isInteger(q.answer) && (q.choices || [])[q.answer] && (q.choices || []).filter(Boolean).length >= 2
    : q.kind === 'tf' && typeof q.answer === 'boolean');
  const pool = () => (src === 'public' ? banks.public : src === 'school' ? banks.school : src === 'mine' ? mine : []).filter(usable);
  const kinds = () => { const p = pool(); return {mcq: p.filter(q => q.kind === 'mcq').length, tf: p.filter(q => q.kind === 'tf').length}; };
  const canPlay = need => { const k = kinds(); return !need || (need === 'mcq' ? k.mcq > 0 : need === 'tf' ? k.tf > 0 : k.mcq + k.tf > 0); };

  function fillSubjects() {
    const subs = DATA.subjects[$('wc-grade').value] || {};
    const was = $('wc-subject').value;
    $('wc-subject').innerHTML = Object.entries(subs).map(([k, v]) => `<option value="${k}">${esc(v)}</option>`).join('');
    if (subs[was]) $('wc-subject').value = was;
  }
  let loading = 0;
  async function loadBank() {
    const mine = ++loading;
    $('wc-have').textContent = 'جارٍ البحث عن الأسئلة…';
    try {
      const r = await fetch(`/tools/waiting_class/questions?catalog=${encodeURIComponent(`${$('wc-grade').value}:${$('wc-subject').value}`)}`);
      if (mine !== loading) return;
      banks = r.ok ? await r.json() : {public: [], school: []};
    } catch (_) { if (mine === loading) banks = {public: [], school: []}; }
    document.querySelector('[data-n="public"]').textContent = banks.public.length ? `(${qWord(banks.public.length)})` : '(ما فيه أسئلة للحين)';
    const sb = document.querySelector('[data-src="school"]');
    sb.classList.toggle('hidden', !banks.school.length);
    document.querySelector('[data-n="school"]').textContent = banks.school.length ? `(${qWord(banks.school.length)})` : '';
    if (src === 'school' && !banks.school.length) setSrc('public');
    if (src !== 'mine') refresh(true);
  }
  async function loadMineList() {
    if (mineSubjects.length) return;
    try {
      const r = await fetch('/profile/question-bank');
      const d = r.ok ? await r.json() : {grades: []};
      mineSubjects = d.grades.filter(g => !g.archived).flatMap(g => g.subjects.map(s => ({id: s.id, label: `${s.name}: ${g.name}`})));
    } catch (_) { mineSubjects = []; }
    $('wc-mine').innerHTML = mineSubjects.length ? mineSubjects.map(s => `<option value="${s.id}">${esc(s.label)}</option>`).join('') : '<option value="">لا توجد مواد في بنكك</option>';
    const saved = read(SETUP).mine;
    if (saved && mineSubjects.some(s => String(s.id) === String(saved))) $('wc-mine').value = saved;
  }
  async function loadMine() {
    mine = [];
    const id = $('wc-mine').value;
    if (id) {
      try {
        const r = await fetch(`/profile/question-bank/subjects/${id}`);
        const sub = r.ok ? (await r.json()).subject : null;
        mine = sub ? Object.values(sub.terms).flatMap(t => t.units.flatMap(u => u.lessons.flatMap(l => l.questions))) : [];
      } catch (_) { mine = []; }
    }
    refresh(true);
  }

  // ---------------------------------------------------------------- the plan
  let plan = [];
  function defaultPlan() {
    const total = Number($('wc-mins').value), k = kinds();
    const mid = total - 10;
    const five = x => Math.max(5, Math.round(x / 5) * 5);
    let middle;
    if (k.mcq && k.tf) { const q = five(mid * 0.4), t = five(mid * 0.25); middle = [['quiz', q], ['tf', t], ['race', Math.max(5, mid - q - t)]]; }
    else if (k.mcq + k.tf) { const a = five(mid * 0.55); middle = [[k.mcq ? 'quiz' : 'tf', a], ['race', Math.max(5, mid - a)]]; }
    else { const w = five(mid * 0.4); middle = [['wheel', w], ['challenge', Math.max(5, mid - w)]]; }
    return [['teams', 5], ...middle, ['winner', 5]].map(([type, mins]) => ({type, mins}));
  }
  const detail = p => {
    const k = kinds(), teams = Number($('wc-teams').value);
    return {
      teams: `الطلاب يتقسمون ${teams === 2 ? 'فريقين' : `${teams} فرق`}، وكل فريق يختار اسمه`,
      quiz: `${qWord(Math.min(k.mcq, Math.max(3, Math.round(p.mins * 0.7))))} اختيار من متعدد، 30 ثانية لكل سؤال`,
      tf: `${Math.min(k.tf, p.mins * 2)} عبارة، 10 ثوانٍ لكل عبارة`,
      race: 'لعبة لمس على السبورة بين الفرق، كل إجابة صحيحة تقدّم سيارة الفريق',
      wheel: 'تكتب أسئلة أو أسماء، والعجلة تختار منها، والفريق اللي يجاوب ياخذ نقطة',
      challenge: 'نشاط من اختيارك (أسئلة شفهية، تهجئة، ألغاز)، وتعطي النقاط للفرق بضغطة',
      winner: 'منصة تتويج بالنقاط اللي جمعها كل فريق',
    }[p.type];
  };
  const options = () => Object.entries(PARTS).filter(([k, v]) => k !== 'teams' && k !== 'winner' && canPlay(v.need));
  function renderPlan() {
    const total = Number($('wc-mins').value), sum = plan.reduce((a, p) => a + p.mins, 0);
    $('wc-total').textContent = sum === total ? minsWord(total) : `${minsWord(sum)} من ${minsWord(total)}`;
    $('wc-total').classList.toggle('wc-off', sum !== total);
    $('wc-steps').innerHTML = plan.map((p, i) => {
      const fixed = p.type === 'teams' || p.type === 'winner';
      return `<li class="wc-step" data-i="${i}">
        <span class="wc-min">${p.mins} د</span>
        <span class="wc-what"><b>${PARTS[p.type].name}</b><small>${esc(detail(p))}</small></span>
        <span class="wc-edit hidden">
          ${fixed ? '' : `<label class="field">الجزء<select data-e="type">${options().map(([k, v]) => `<option value="${k}"${k === p.type ? ' selected' : ''}>${v.name}</option>`).join('')}</select></label>`}
          <label class="field">الدقائق<select data-e="mins">${[2, 3, 5, 8, 10, 12, 15, 20, 25, 30].map(m => `<option${m === p.mins ? ' selected' : ''}>${m}</option>`).join('')}</select></label>
          ${fixed ? '' : '<button type="button" class="btn ghost sm" data-e="drop">حذف الجزء</button>'}
        </span>
        <button type="button" class="wc-swap" data-e="open" aria-expanded="false">تغيير</button></li>`;
    }).join('') + (options().length ? '<li class="wc-add"><button type="button" class="btn ghost sm" id="wc-add">إضافة جزء</button></li>' : '');
    $('wc-steps').querySelectorAll('.wc-step').forEach(li => {
      const p = plan[Number(li.dataset.i)];
      li.querySelector('[data-e="open"]').onclick = e => {
        const open = li.querySelector('.wc-edit').classList.toggle('hidden') === false;
        e.currentTarget.textContent = open ? 'تم' : 'تغيير';
        e.currentTarget.setAttribute('aria-expanded', String(open));
        if (!open) renderPlan();
      };
      const t = li.querySelector('[data-e="type"]');
      if (t) t.onchange = () => { p.type = t.value; li.querySelector('.wc-what b').textContent = PARTS[p.type].name; li.querySelector('.wc-what small').textContent = detail(p); saveSetup(); };
      li.querySelector('[data-e="mins"]').onchange = e => { p.mins = Number(e.target.value); li.querySelector('.wc-min').textContent = `${p.mins} د`; saveSetup(); renderTotal(); };
      const d = li.querySelector('[data-e="drop"]');
      if (d) d.onclick = () => { plan.splice(Number(li.dataset.i), 1); saveSetup(); renderPlan(); };
    });
    const add = $('wc-add');
    if (add) add.onclick = () => { plan.splice(plan.length - 1, 0, {type: options()[0][0], mins: 5}); saveSetup(); renderPlan(); };
    note();
  }
  function renderTotal() {
    const total = Number($('wc-mins').value), sum = plan.reduce((a, p) => a + p.mins, 0);
    $('wc-total').textContent = sum === total ? minsWord(total) : `${minsWord(sum)} من ${minsWord(total)}`;
    $('wc-total').classList.toggle('wc-off', sum !== total);
  }
  function note() {
    const k = kinds();
    const n = k.mcq + k.tf;
    $('wc-have').textContent = src === 'none' ? '' : n ? `متاح ${qWord(n)} تصلح للعب (${k.mcq} اختيار من متعدد، ${k.tf} صح وخطأ).`
      : src === 'mine' && !$('wc-mine').value ? '' : 'ما فيه أسئلة محدد جوابها هنا.';
    $('wc-note').textContent = n ? 'تُعرض الأسئلة اللي جوابها محدد فقط. الأسئلة المقالية ما تدخل في الألعاب.'
      : 'ما فيه أسئلة لهذا الاختيار، فطلعت لك خطة بألعاب ما تحتاج أسئلة: العجلة بقائمة تكتبها، والتحدي بين الفرق.';
  }
  // a new plan when what it can play with changed; `keep`: the teacher's own plan stays if it still fits
  function refresh(keep) {
    const fits = plan.length && plan.every(p => canPlay(PARTS[p.type].need));
    if (!keep || !fits) plan = defaultPlan();
    saveSetup(); renderPlan();
  }

  // ---------------------------------------------------------------- the setup kept in this browser
  function read(key) { try { return JSON.parse(localStorage.getItem(key) || '{}') || {}; } catch (_) { return {}; } }
  function saveSetup() {
    try {
      localStorage.setItem(SETUP, JSON.stringify({grade: $('wc-grade').value, subject: $('wc-subject').value, mins: $('wc-mins').value,
        teams: $('wc-teams').value, src, mine: $('wc-mine').value, plan}));
    } catch (_) { /* storage full */ }
  }
  function setSrc(s) {
    src = s;
    document.querySelectorAll('.wc-chip').forEach(c => { c.classList.toggle('on', c.dataset.src === s); c.setAttribute('aria-checked', String(c.dataset.src === s)); });
    $('wc-mine-f').classList.toggle('hidden', s !== 'mine');
  }

  // ---------------------------------------------------------------- the class: the clock, the rail and the teams
  let teams = [], at = 0, endAt = 0, partEnd = 0, tick = null, stopper = null;
  const stopPart = () => { if (stopper) { try { stopper(); } catch (_) { /* gone */ } stopper = null; } };
  const saveTeams = () => { try { localStorage.setItem(TEAMS, JSON.stringify({teams})); } catch (_) { /* full */ } };
  const mmss = s => { s = Math.max(0, Math.round(s)); return `${String(Math.floor(s / 60)).padStart(2, '0')}:${String(s % 60).padStart(2, '0')}`; };

  function drawScores(hide) {
    const el = $('wc-scores');
    el.classList.toggle('hidden', !!hide);
    el.style.setProperty('--n', teams.length);
    el.innerHTML = teams.map((t, k) => `<button type="button" class="wb-team" style="--tc:var(--${TONES[k % 4]})" data-k="${k}" aria-label="نقطة لـ${esc(t.name)}"><bdi>${esc(t.name)}</bdi> <b>${t.score}</b></button>`).join('');
    el.querySelectorAll('[data-k]').forEach(b => { b.onclick = () => give(Number(b.dataset.k)); });
  }
  function give(k, n = 1) {
    teams[k].score += n; saveTeams();
    const b = $('wc-scores').querySelector(`[data-k="${k}"]`);
    if (b) { b.querySelector('b').textContent = teams[k].score; b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop'); }
    FX().play('pop');
  }
  function drawRail() {
    $('wc-rail').innerHTML = plan.map((p, i) => `<i class="${i < at ? 'done' : i === at ? 'now' : ''}" style="--w:${p.mins}" title="${PARTS[p.type].name}">${PARTS[p.type].short}</i>`).join('');
  }
  function clock() {
    const now = Date.now(), left = (endAt - now) / 1000;
    $('wc-clock').textContent = mmss(left);
    $('wc-clock').parentElement.classList.toggle('low', left <= 300);
    if (left <= 0) $('wc-clock-l').textContent = 'انتهت الحصة';
    $('wc-over').classList.toggle('hidden', !(now >= partEnd && at < plan.length - 1));
  }
  const sub = text => { $('wc-sub').textContent = `الجزء ${at + 1} من ${plan.length}: ${PARTS[plan[at].type].name}${text ? `، ${text}` : ''}`; };
  const actions = html => { $('wc-actions').innerHTML = html; };
  const hint = t => { $('wc-hint').textContent = t; };

  function start() {
    teams = Array.from({length: Number($('wc-teams').value)}, (_, k) => ({name: TEAM_NAMES[k], score: 0}));
    saveTeams();
    const g = $('wc-grade'), s = $('wc-subject');
    $('wc-title').textContent = `حصة انتظار: ${s.options[s.selectedIndex]?.text || ''}، ${(g.options[g.selectedIndex]?.text || '').replace(/^الصف /, '')}`;
    endAt = Date.now() + plan.reduce((a, p) => a + p.mins, 0) * 60000;
    $('wc-setup').classList.add('hidden'); $('wc-board').classList.remove('hidden');
    $('wc-clock-l').textContent = 'باقي على نهاية الحصة';
    clearInterval(tick); tick = setInterval(clock, 500);
    go(0);
    $('wc-board').scrollIntoView({block: 'start'});
  }
  function go(i) {
    stopPart();
    at = i; partEnd = Date.now() + plan[i].mins * 60000;
    drawRail(); clock();
    const next = i < plan.length - 1 ? `<button type="button" class="wb-btn g" id="wc-next">الجزء التالي: ${PARTS[plan[i + 1].type].short}</button>` : '';
    actions(next); hint('اضغط على الفريق لتعطيه نقطة');
    drawScores(false);
    ({teams: partTeams, quiz: () => partQuiz('mcq'), tf: () => partQuiz('tf'), race: partRace, wheel: partWheel, challenge: partChallenge, winner: partWinner})[plan[i].type]();
    const n = $('wc-next'); if (n) n.onclick = () => go(at + 1);
  }
  $('wc-over-next').onclick = () => go(Math.min(at + 1, plan.length - 1));
  function end() {
    stopPart(); clearInterval(tick); tick = null;
    if (document.fullscreenElement) document.exitFullscreen?.();
    $('wc-board').classList.add('hidden'); $('wc-setup').classList.remove('hidden');
  }
  $('wc-end').onclick = () => { if (confirm('إنهاء الحصة والرجوع للتجهيز؟')) end(); };
  $('wc-full').onclick = () => { const b = $('wc-board'); if (document.fullscreenElement) document.exitFullscreen?.(); else (b.requestFullscreen || b.webkitRequestFullscreen)?.call(b); };
  document.addEventListener('fullscreenchange', () => { $('wc-full').textContent = document.fullscreenElement ? 'خروج من ملء الشاشة' : 'ملء الشاشة'; });

  // ---------------------------------------------------------------- 1. the teams
  function partTeams() {
    sub('');
    hint('اكتب اسم كل فريق، أو خلّ الأسماء المقترحة');
    $('wc-body').innerHTML = `<div class="wb-card"><p class="wb-big">قسّموا أنفسكم ${teams.length === 2 ? 'فريقين' : `${teams.length} فرق`}، وكل فريق يختار اسمه</p>
      <div class="wb-names">${teams.map((t, k) => `<label style="--tc:var(--${TONES[k % 4]})"><span>الفريق ${ORD[k]}</span><input type="text" maxlength="24" value="${esc(t.name)}" data-k="${k}"></label>`).join('')}</div></div>`;
    $('wc-body').querySelectorAll('input').forEach(inp => { inp.oninput = () => { teams[Number(inp.dataset.k)].name = inp.value.trim() || TEAM_NAMES[Number(inp.dataset.k)]; saveTeams(); drawScores(false); }; });
  }

  // ---------------------------------------------------------------- 2. the quiz, 3. true or false
  function partQuiz(kind) {
    const secs = kind === 'tf' ? 10 : 30;
    const qs = shuffle(pool().filter(q => q.kind === kind));
    let i = 0, timer = null;
    stopper = () => clearInterval(timer);
    const one = () => {
      clearInterval(timer);
      if (i >= qs.length) { $('wc-body').innerHTML = `<div class="wb-card"><p class="wb-big">خلصت الأسئلة</p><p class="wb-muted">انتقل للجزء التالي.</p></div>`; sub(''); return; }
      const q = qs[i];
      sub(`${kind === 'tf' ? 'العبارة' : 'السؤال'} ${i + 1} من ${qs.length}`);
      const choices = kind === 'tf' ? [['صح', true], ['خطأ', false]] : q.choices.map((c, k) => [c, k]).filter(([c]) => c);
      $('wc-body').innerHTML = `<div class="wb-card">
        <div class="wb-kind">${kind === 'tf' ? 'صح أو خطأ' : 'اختيار من متعدد'} · <span id="wc-qt">${secs} ثانية</span></div>
        <div class="wb-bar"><i id="wc-qbar"></i></div>
        <div class="wb-text"><bdi>${show(q.text)}</bdi></div>
        <div class="wb-ch${kind === 'tf' ? ' tf' : ''}">${choices.map(([c, v], k) => `<button type="button" data-v="${String(v)}"><span>${kind === 'tf' ? (v ? '✓' : '✗') : LET[k]}</span><bdi>${show(c)}</bdi></button>`).join('')}</div>
        <div class="wb-verdict" id="wc-verdict" aria-live="polite"></div></div>`;
      const right = String(q.answer);
      let over = false;
      const reveal = picked => {
        if (over) return; over = true; clearInterval(timer);
        $('wc-body').querySelectorAll('.wb-ch button').forEach(b => { b.disabled = true; b.classList.add(b.dataset.v === right ? 'right' : b.dataset.v === picked ? 'wrong' : 'dim'); });
        const v = $('wc-verdict');
        if (picked != null) { v.textContent = picked === right ? 'إجابة صحيحة!' : 'إجابة خاطئة'; v.className = 'wb-verdict ' + (picked === right ? 'yes' : 'no'); FX().play(picked === right ? 'right' : 'wrong'); }
        $('wc-reveal').disabled = true;
        hint('أي فريق جاوب صح؟ اضغط عليه لتعطيه نقطة');
      };
      $('wc-body').querySelectorAll('.wb-ch button').forEach(b => { b.onclick = () => reveal(b.dataset.v); });
      const nextPart = at < plan.length - 1 ? `<button type="button" class="wb-btn g" id="wc-next">الجزء التالي: ${PARTS[plan[at + 1].type].short}</button>` : '';
      actions(`<button type="button" class="wb-btn g" id="wc-reveal">إظهار الإجابة</button><button type="button" class="wb-btn" id="wc-q-next">${kind === 'tf' ? 'العبارة التالية' : 'السؤال التالي'}</button>${nextPart}`);
      $('wc-reveal').onclick = () => reveal(null);
      $('wc-q-next').onclick = () => { i += 1; one(); };
      const n = $('wc-next'); if (n) n.onclick = () => go(at + 1);
      hint('اضغط على الفريق لتعطيه نقطة');
      let left = secs;
      const draw = () => { const t = $('wc-qt'), b = $('wc-qbar'); if (!t) return; t.textContent = left > 0 ? `${left} ثانية` : 'انتهى الوقت'; b.style.width = `${100 * left / secs}%`; t.classList.toggle('low', left <= 5); };
      draw();
      timer = setInterval(() => { left -= 1; draw(); if (left <= 0) { clearInterval(timer); FX().play('wrong'); } }, 1000);
    };
    one();
  }

  // ---------------------------------------------------------------- 4. the race: «سباق السيارات» of class_games.js
  function partRace() {
    sub('');
    drawScores(true);
    hint('كل فريق دوره يجاوب على السبورة، والإجابة الصحيحة تقدّم سيارته');
    $('wc-body').innerHTML = '<div id="wc-game"></div>';
    const box = () => $('wc-game');
    const kit = {
      $: s => document.querySelector(s), $$: s => [...document.querySelectorAll(s)], esc, shuffle, TONES, FX: FX(),
      box, roster: [], teamsNote: () => '', msg: () => {}, fullBtn: () => '', bindFull: () => {},
      setStop: fn => { stopper = fn; },
      loadTeams: () => ({teams}), saveTeams: t => { teams = t.teams; saveTeams(); },
      rightText: q => q.kind === 'mcq' && Number.isInteger(q.answer) ? (q.choices[q.answer] || '').trim() : '',
      bankPicker: async el => { el.innerHTML = ''; return {ready: true, pool: test => pool().filter(test)}; },
      results: title => { box().innerHTML = `<div class="wb-card"><p class="wb-big">${esc(title)}</p><p class="wb-muted">النقاط انحسبت لكل فريق. انتقل للجزء التالي.</p></div>`; drawScores(false); },
      auto: {empty: 'ما فيه أسئلة تصلح للسباق. انتقل للجزء التالي.'},
    };
    if (!window.ClassGames || !window.ClassGames.play.cars) { box().innerHTML = '<div class="wb-card"><p class="wb-big">تعذّر فتح السباق</p></div>'; return; }
    window.ClassGames.play.cars(kit);
  }

  // ---------------------------------------------------------------- 5. the wheel: it picks from a list the teacher types
  function partWheel() {
    sub('');
    const saved = read(SETUP).wheel || '';
    $('wc-body').innerHTML = `<div class="wb-card wb-wheel-wrap">
      <div class="wb-wheel-side"><label class="wb-label" for="wc-wlist">اكتب كل سؤال أو اسم في سطر</label>
        <textarea id="wc-wlist" rows="7" maxlength="3000" placeholder="اذكر ثلاثة من مصادر الطاقة&#10;ما عاصمة المملكة؟&#10;اذكر كلمة تبدأ بحرف الميم">${esc(saved)}</textarea>
        <button type="button" class="wb-btn" id="wc-spin">دوّر العجلة</button></div>
      <div class="wb-wheel-box"><span class="wb-pointer" aria-hidden="true">▼</span><div class="wb-wheel" id="wc-wheel"></div><p class="wb-picked" id="wc-picked" aria-live="polite"></p></div></div>`;
    let turn = 0;
    const items = () => $('wc-wlist').value.split('\n').map(s => s.trim()).filter(Boolean).slice(0, 24);
    const paint = () => {
      const it = items(), n = Math.max(it.length, 1), w = $('wc-wheel');
      const cols = ['#F2C14E', '#6CC4A1', '#E98C72', '#7FB0DE'];
      w.style.background = `conic-gradient(${Array.from({length: n}, (_, k) => `${cols[k % 4]} ${k * 360 / n}deg ${(k + 1) * 360 / n}deg`).join(',')})`;
      w.innerHTML = it.map((t, k) => `<span style="--a:${(k + 0.5) * 360 / n}deg"><bdi>${esc(t.length > 18 ? t.slice(0, 17) + '…' : t)}</bdi></span>`).join('');
    };
    paint();
    $('wc-wlist').oninput = () => { paint(); try { const s = read(SETUP); s.wheel = $('wc-wlist').value; localStorage.setItem(SETUP, JSON.stringify(s)); } catch (_) { /* full */ } };
    let rot = 0;
    $('wc-spin').onclick = () => {
      const it = items();
      if (!it.length) { $('wc-picked').textContent = 'اكتب سطرًا واحدًا على الأقل.'; return; }
      const k = Math.floor(Math.random() * it.length), n = it.length;
      rot += 360 * 5 + (360 - (k + 0.5) * 360 / n) - (rot % 360);
      $('wc-wheel').style.transform = `rotate(${rot}deg)`;
      $('wc-picked').textContent = '';
      $('wc-spin').disabled = true; FX().play('spin');
      setTimeout(() => {
        $('wc-spin').disabled = false;
        const who = teams[turn % teams.length].name; turn += 1;
        $('wc-picked').innerHTML = `<bdi>${esc(it[k])}</bdi><small>الدور على «${esc(who)}»</small>`;
        FX().play('right');
      }, 3200);
    };
    hint('الفريق اللي يجاوب صح، اضغط عليه لتعطيه نقطة');
  }

  // ---------------------------------------------------------------- 6. the challenge: any activity, the teacher gives the points
  function partChallenge() {
    sub('');
    $('wc-body').innerHTML = `<div class="wb-card"><p class="wb-big">تحدي الفرق</p>
      <p class="wb-muted">اسأل أسئلة شفهية، أو تهجئة، أو ألغاز، أو أي نشاط تختاره. اضغط على الفريق اللي يفوز بالجولة.</p>
      <div class="wb-minus">${teams.map((t, k) => `<button type="button" class="wb-btn g sm" data-m="${k}">−1 لـ<bdi>${esc(t.name)}</bdi></button>`).join('')}</div></div>`;
    $('wc-body').querySelectorAll('[data-m]').forEach(b => { b.onclick = () => { const k = Number(b.dataset.m); if (teams[k].score > 0) give(k, -1); }; });
  }

  // ---------------------------------------------------------------- 7. the winners
  function partWinner() {
    sub('');
    const order = teams.map((t, k) => ({...t, k})).sort((a, b) => b.score - a.score);
    const top = order[0], tie = order.length > 1 && order[1].score === top.score;
    const podium = [order[1], order[0], order[2]].filter(Boolean);
    $('wc-body').innerHTML = `<div class="wb-card wb-win"><p class="wb-big">${!top.score ? 'ما أحد جمع نقاط' : tie ? 'تعادل على المركز الأول!' : `الفائز: «${esc(top.name)}»`}</p>
      <div class="wb-podium">${podium.map(t => { const place = order.indexOf(t); return `<div class="wb-place p${place + 1}" style="--tc:var(--${TONES[t.k % 4]})"><b><bdi>${esc(t.name)}</bdi></b><span>${t.score}</span><i>${place + 1}</i></div>`; }).join('')}</div>
      ${order.length > 3 ? `<p class="wb-muted">المركز الرابع: «${esc(order[3].name)}» (${order[3].score})</p>` : ''}</div>`;
    drawScores(true);
    hint('شكرًا لكم، حصة ممتعة');
    if (top.score) setTimeout(() => FX().celebrate($('wc-board')), 300);
  }

  // ---------------------------------------------------------------- the setup page
  const saved = read(SETUP);
  if (saved.grade && DATA.subjects[saved.grade]) $('wc-grade').value = saved.grade;
  fillSubjects();
  if (saved.subject && DATA.subjects[$('wc-grade').value][saved.subject]) $('wc-subject').value = saved.subject;
  if (saved.mins) $('wc-mins').value = saved.mins;
  if (saved.teams) $('wc-teams').value = saved.teams;
  if (Array.isArray(saved.plan)) plan = saved.plan.filter(p => p && PARTS[p.type] && Number.isFinite(p.mins)).map(p => ({type: p.type, mins: Math.max(1, Math.min(60, Math.round(p.mins)))}));
  setSrc(saved.src && document.querySelector(`[data-src="${saved.src}"]`) ? saved.src : 'public');
  $('wc-grade').onchange = () => { fillSubjects(); plan = []; loadBank(); };
  $('wc-subject').onchange = () => { plan = []; loadBank(); };
  $('wc-mins').onchange = () => refresh(false);
  $('wc-teams').onchange = () => { saveSetup(); renderPlan(); };
  $('wc-mine').onchange = () => { plan = []; loadMine(); };
  document.querySelectorAll('.wc-chip').forEach(c => {
    c.onclick = async () => {
      setSrc(c.dataset.src); plan = [];
      if (src === 'mine') { await loadMineList(); await loadMine(); } else refresh(false);
    };
  });
  $('wc-go').onclick = () => {
    $('wc-error').classList.add('hidden');
    if (!plan.length) return;
    if (plan.some(p => !canPlay(PARTS[p.type].need))) { $('wc-error').textContent = 'فيه جزء يحتاج أسئلة ما هي موجودة؛ غيّره أو احذفه.'; $('wc-error').classList.remove('hidden'); return; }
    start();
  };
  (async () => {
    await loadBank();
    if (src === 'mine') { await loadMineList(); await loadMine(); }
  })();
})();
