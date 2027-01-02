// صفوفي › الألعاب التعليمية: touch games for a smart board (or the teacher's device on a projector).
// class_tools.js opens them with ClassGames.play[name](kit); the kit gives its helpers (the box, the bank, the teams).
// Every game takes its questions from the grade's bank or from a list the teacher types («السؤال = الإجابة»).
// Each game is a drawn scene (SVG and CSS) with its own motion; the sounds and confetti are in game_fx.js.
(() => {
  const LET = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  let K;  // the kit of the game being played
  const $ = s => K.$(s), $$ = s => K.$$(s), esc = s => K.esc(s), show = s => window.MathText ? MathText.render(s) : esc(s);
  const FX = () => K.FX;
  const pick = a => a[Math.floor(Math.random() * a.length)];
  const rnd = (a, b) => a + Math.random() * (b - a);
  const qWord = n => n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : `${n} ${n <= 10 ? 'أسئلة' : 'سؤالًا'}`;
  const tone = k => `var(--${K.TONES[k % 4]})`;
  const SKIN = ['#F2C9A0', '#E0AC7E', '#C68C5E', '#F5D3B3'];

  // ---------------------------------------------------------------- where the questions come from
  // each item: {q: the question, a: its answer, opts: the choices to show (the answer among them), level}
  async function setup({title, hint, extra = '', test = () => true, min = 1, count = 10, maxCount = 30, start}) {
    const box = K.box();
    box.innerHTML = `
      ${hint ? `<p class="muted">${esc(hint)}</p>` : ''}
      <div class="ct-range">
        <label class="field">الأسئلة من<select id="cg-src"><option value="bank">بنك الأسئلة</option><option value="list">قائمة أكتبها</option></select></label>
        <label class="field">عدد الأسئلة<input type="number" id="cg-count" min="${min}" max="${maxCount}" value="${count}"></label>
        ${extra}
      </div>
      <div id="cg-bank"></div>
      <label class="field hidden" id="cg-list-f">كل سطر سؤال وإجابته بينهما «=»<textarea id="cg-list" rows="7" placeholder="عاصمة السعودية = الرياض&#10;5 × 6 = 30&#10;ضد كلمة طويل = قصير"></textarea></label>
      <p class="muted" id="cg-have"></p>
      <div class="row"><button type="button" class="btn" id="cg-play" disabled>ابدأ ${esc(title)}</button><span class="muted">${esc(K.teamsNote())}</span></div>`;
    let picker = null;
    const fromList = () => {
      const rows = $('#cg-list').value.split('\n').map(l => l.split(/\s*=\s*/)).filter(p => p.length >= 2 && p[0].trim() && p.slice(1).join('=').trim())
        .map(p => ({q: p[0].trim().slice(0, 200), a: p.slice(1).join('=').trim().slice(0, 60)}));
      const answers = [...new Set(rows.map(r => r.a))];
      return rows.map((r, i) => ({...r, level: i, opts: K.shuffle([r.a, ...K.shuffle(answers.filter(x => x !== r.a)).slice(0, 3)])}));
    };
    const fromBank = () => (picker ? picker.pool(q => q.text) : []).map(q => {
      if (q.kind === 'mcq' && K.rightText(q)) return {q: q.text, a: K.rightText(q), opts: K.shuffle([...new Set(q.choices.map(c => (c || '').trim()).filter(Boolean))]), level: {easy: 0, medium: 1, hard: 2}[q.level] ?? 1};
      if (q.kind === 'tf' && typeof q.answer === 'boolean') return {q: q.text, a: q.answer ? 'صح' : 'خطأ', opts: ['صح', 'خطأ'], level: {easy: 0, medium: 1, hard: 2}[q.level] ?? 1};
      return null;
    }).filter(Boolean);
    const items = () => ($('#cg-src').value === 'list' ? fromList() : fromBank()).filter(test);
    const have = () => {
      const n = items().length;
      $('#cg-have').textContent = n >= min ? `متاح ${qWord(n)}.` : (n ? `متاح ${qWord(n)}؛ تحتاج ${min} على الأقل.` : ($('#cg-src').value === 'list' ? 'اكتب الأسئلة، كل سؤال وإجابته في سطر بينهما «=».' : 'لا توجد أسئلة (اختيار من متعدد أو صح وخطأ بإجابة محددة) بهذه الاختيارات.'));
      $('#cg-play').disabled = n < min;
    };
    $('#cg-src').onchange = () => { const list = $('#cg-src').value === 'list'; $('#cg-list-f').classList.toggle('hidden', !list); $('#cg-bank').classList.toggle('hidden', list); have(); };
    $('#cg-list').oninput = have;
    box.querySelectorAll('.ct-range input, .ct-range select').forEach(el => { if (el.id !== 'cg-src') el.addEventListener('change', have); });
    if (K.auto) box.classList.add('hidden');  // حصة الانتظار: its questions are chosen already, the game starts at once
    picker = await K.bankPicker($('#cg-bank'), have);
    if (!picker.ready) { $('#cg-src').value = 'list'; $('#cg-src').onchange(); }
    have();
    $('#cg-play').onclick = () => {
      const n = Math.max(min, Math.min(maxCount, Number($('#cg-count').value) || count));
      start(K.shuffle(items()).slice(0, n), items());
    };
    if (K.auto) {
      box.classList.remove('hidden');
      if ($('#cg-play').disabled) { box.innerHTML = `<div class="ct-empty"><p>${esc(K.auto.empty || 'لا توجد أسئلة تناسب هذه اللعبة.')}</p></div>`; return; }
      $('#cg-count').value = Math.min(maxCount, items().length);
      $('#cg-play').onclick();
    }
  }
  const shortAnswers = it => it.a.length <= 24 && it.opts.every(o => o.length <= 30);

  // ---------------------------------------------------------------- timers that stop when the teacher leaves the game
  let timers = [];
  const later = (fn, ms) => { const st = document.getElementById('ct-stage'); const t = setTimeout(() => { if (st && st.isConnected) fn(); }, ms); timers.push(t); return t; };
  const every = (fn, ms) => { const t = setInterval(fn, ms); timers.push(t); return t; };
  const clearAll = () => { timers.forEach(t => { clearTimeout(t); clearInterval(t); }); timers = []; };

  // ---------------------------------------------------------------- the teams, whose turn it is, and their points
  function scoreBar(el, {hint = 'الدور على الفريق المحدَّد؛ اضغط فريقًا لتعطيه الدور.', onPick = null} = {}) {
    const t = K.loadTeams();
    if (!t) { el.innerHTML = ''; return {teams: null, turn: 0, give() {}, next() {}, name: () => ''}; }
    let turn = 0;
    const draw = () => {
      el.innerHTML = `<div class="ct-quiz-teams cg-scores" style="--n:${Math.min(t.teams.length, 4)}">${t.teams.map((x, k) => `<button type="button" class="ct-qteam${k === turn ? ' turn' : ''}" style="--tc:${tone(k)}" data-k="${k}"><span class="cg-av" aria-hidden="true">${k + 1}</span><bdi>${esc(x.name)}</bdi> <b>${x.score}</b></button>`).join('')}<small class="muted">${esc(hint)}</small></div>`;
      el.querySelectorAll('[data-k]').forEach(b => { b.onclick = () => { if (onPick) return onPick(Number(b.dataset.k)); turn = Number(b.dataset.k); draw(); if (bar.onTurn) bar.onTurn(); }; });
    };
    const bar = {
      teams: t.teams,
      get turn() { return turn; },
      set turn(v) { turn = v; draw(); },
      name: k => t.teams[k ?? turn].name,
      give(n = 1, k = turn) {
        t.teams[k].score += n; K.saveTeams(t); draw();
        const b = el.querySelector(`[data-k="${k}"]`);
        if (b) { b.classList.remove('pop'); void b.offsetWidth; b.classList.add('pop'); }
      },
      next() { turn = (turn + 1) % t.teams.length; draw(); },
    };
    draw();
    return bar;
  }
  const needTeams = (n = 2) => {
    const t = K.loadTeams();
    if (t && t.teams.length >= n) return true;
    K.box().innerHTML = `<div class="ct-empty"><p>هذه اللعبة تتنافس فيها الفرق؛ كوّن ${n === 2 ? 'فريقين على الأقل' : `${n} فرق على الأقل`} أولًا في «تحدي المجموعات».</p><button type="button" class="btn" data-goto="games-teams">كوّن الفرق</button></div>`;
    return false;
  };
  // a question with its choices as buttons to touch; done(right) after the colours show
  function askCard(el, it, done, {wait = 1150, suspense = false} = {}) {
    el.innerHTML = `<div class="ct-q-text cg-q"><bdi>${show(it.q)}</bdi></div>
      <ol class="ct-choices${it.opts.length === 2 ? ' tf' : ''}">${it.opts.map((o, k) => `<li style="--tc:${tone(k)}" data-k="${k}"><button type="button" class="ct-choice"><span>${LET[k] || ''}</span><bdi>${show(o)}</bdi></button></li>`).join('')}</ol>
      <div class="ct-verdict" aria-live="polite"></div>`;
    el.classList.remove('cg-in'); void el.offsetWidth; el.classList.add('cg-in');
    let over = false;
    el.querySelectorAll('.ct-choices li').forEach(li => {
      li.querySelector('button').onclick = () => {
        if (over) return; over = true;
        const right = it.opts[Number(li.dataset.k)] === it.a;
        el.querySelectorAll('.ct-choices button').forEach(b => { b.disabled = true; });
        const show = () => {
          li.classList.remove('picked');
          el.querySelectorAll('.ct-choices li').forEach(x => x.classList.add(it.opts[Number(x.dataset.k)] === it.a ? 'right' : x === li ? 'wrong' : 'dim'));
          const v = el.querySelector('.ct-verdict');
          v.textContent = right ? 'إجابة صحيحة!' : 'إجابة خاطئة';
          v.className = 'ct-verdict ' + (right ? 'yes' : 'no');
          FX().play(right ? 'right' : 'wrong');
          if (right) FX().burst(li); else FX().shake(li);
          later(() => done(right), wait);
        };
        if (suspense) { li.classList.add('picked'); FX().play('suspense'); later(show, 1500); } else show();
      };
    });
    return {hide(k) { const li = el.querySelector(`.ct-choices li[data-k="${k}"]`); if (li) li.classList.add('gone'); }};
  }
  // the stage: a scene for each game, with the full-screen and sound buttons
  const stage = (theme, body) => `<div class="ct-stage cg-stage cg-th-${theme}${theme === 'puzzle' ? ' ct-board' : ''}" id="ct-stage"><div class="row between ct-stage-head"><b id="cg-head" aria-live="polite"></b><div class="row">${K.fullBtn()}</div></div>${body}</div>`;
  const open = (theme, body) => { clearAll(); K.setStop(clearAll); K.box().innerHTML = stage(theme, body); K.bindFull($('#ct-stage')); };
  const head = text => { const h = $('#cg-head'); if (h) h.textContent = text; };
  const finish = (title, sub, again, label) => later(() => K.results(title, sub, again, label), 1300);

  // ---------------------------------------------------------------- drawings
  const fishSvg = (c, w = 120) => `<svg class="cg-fish-svg" viewBox="0 0 130 80" width="${w}" aria-hidden="true">
    <path d="M104 40 L128 16 Q122 40 128 64 Z" fill="${c}"/><path d="M110 40 L126 24 Q122 40 126 56 Z" fill="#fff" opacity=".25"/>
    <ellipse cx="60" cy="40" rx="52" ry="31" fill="${c}"/>
    <ellipse cx="56" cy="50" rx="40" ry="16" fill="#fff" opacity=".28"/>
    <path d="M44 10 Q62 -4 80 12 Z" fill="${c}"/><path d="M54 66 Q62 80 72 64 Z" fill="${c}" opacity=".85"/>
    <path d="M42 14 Q32 40 42 66" stroke="#fff" stroke-width="5" fill="none" opacity=".45"/><path d="M64 11 Q56 40 64 69" stroke="#fff" stroke-width="5" fill="none" opacity=".3"/>
    <ellipse cx="38" cy="22" rx="16" ry="5" fill="#fff" opacity=".35" transform="rotate(-18 38 22)"/>
    <circle cx="24" cy="34" r="11" fill="#fff"/><circle cx="21" cy="34" r="6" fill="#1b1b1b"/><circle cx="19" cy="31" r="2.2" fill="#fff"/>
    <path d="M10 49 Q17 56 25 49" stroke="#1b1b1b" stroke-width="3" fill="none" stroke-linecap="round"/><ellipse cx="34" cy="49" rx="5" ry="3" fill="#ff8fa3" opacity=".7"/></svg>`;
  const weed = (h, c, d) => `<svg class="cg-weed" style="--d:${d}s" width="60" height="${h}" viewBox="0 0 60 ${h}" aria-hidden="true"><path d="M30 ${h} C8 ${h * 0.72} 52 ${h * 0.5} 26 ${h * 0.26} C16 ${h * 0.13} 36 6 30 0" stroke="${c}" stroke-width="11" fill="none" stroke-linecap="round"/><path d="M34 ${h} C54 ${h * 0.76} 16 ${h * 0.56} 44 ${h * 0.32}" stroke="${c}" stroke-width="8" fill="none" stroke-linecap="round" opacity=".75"/></svg>`;
  const cloud = (x, y, w, d) => `<span class="cg-cloud" style="left:${x}%;top:${y}%;width:${w}px;--d:${d}s"></span>`;
  const carSvg = (k) => `<svg class="cg-car-svg" viewBox="0 0 210 84" width="170" height="68" aria-hidden="true">
    <defs><linearGradient id="cg-shine" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#fff" stop-opacity=".6"/><stop offset=".5" stop-color="#fff" stop-opacity="0"/><stop offset="1" stop-color="#000" stop-opacity=".18"/></linearGradient></defs>
    <ellipse cx="105" cy="78" rx="92" ry="5" fill="rgba(0,0,0,.32)"/>
    <path d="M168 36 L176 10 L204 10 L202 22 L184 22 L180 38z" fill="#20232a"/><rect x="172" y="6" width="34" height="7" rx="3" fill="var(--tc)"/>
    <path d="M8 56 Q6 42 22 39 L60 34 Q74 18 98 16 L130 16 Q150 18 160 33 L190 38 Q204 41 204 54 L202 64 L14 64 Q8 62 8 56z" fill="var(--tc)"/>
    <path d="M8 56 Q6 42 22 39 L60 34 Q74 18 98 16 L130 16 Q150 18 160 33 L190 38 Q204 41 204 54 L202 64 L14 64 Q8 62 8 56z" fill="url(#cg-shine)"/>
    <path d="M70 34 Q82 22 100 21 L114 21 L114 35z" fill="#A9E2FF"/><path d="M120 21 L130 21 Q144 23 152 35 L120 35z" fill="#A9E2FF"/><path d="M78 32 L92 22 L98 22 L84 33z" fill="#fff" opacity=".7"/>
    <circle cx="108" cy="30" r="8" fill="#fff"/><path d="M100 30 a8 8 0 0 1 16 0z" fill="var(--tc)"/><rect x="101" y="29" width="10" height="4" rx="2" fill="#20232a"/>
    <path d="M18 48 H196" stroke="#fff" stroke-width="5" opacity=".85"/><path d="M18 54 H196" stroke="#20232a" stroke-width="2" opacity=".25"/>
    <circle cx="136" cy="50" r="10" fill="#fff"/><text x="136" y="54.5" font-size="12" font-weight="800" text-anchor="middle" fill="#20232a" font-family="inherit">${k + 1}</text>
    <path d="M9 46 L22 43 L22 50 L8 51z" fill="#FFF3A0"/><path d="M198 44 L204 45 L204 52 L198 52z" fill="#ff3b3b"/>
    <g class="cg-wheel"><circle cx="48" cy="64" r="16" fill="#16181d"/><circle cx="48" cy="64" r="9" fill="#d9dde3"/><path d="M48 55v18M39 64h18M42 58l12 12M54 58L42 70" stroke="#8a8f99" stroke-width="2"/><circle cx="48" cy="64" r="3" fill="#555"/></g>
    <g class="cg-wheel"><circle cx="164" cy="64" r="16" fill="#16181d"/><circle cx="164" cy="64" r="9" fill="#d9dde3"/><path d="M164 55v18M155 64h18M158 58l12 12M170 58l-12 12" stroke="#8a8f99" stroke-width="2"/><circle cx="164" cy="64" r="3" fill="#555"/></g></svg>`;
  const flame = `<svg class="cg-flame" viewBox="0 0 90 40" width="90" height="40" aria-hidden="true"><defs><radialGradient id="cg-fire" cx=".05" cy=".5" r=".95"><stop offset="0" stop-color="#fffbe0"/><stop offset=".25" stop-color="#ffe14d"/><stop offset=".55" stop-color="#ff8a1a"/><stop offset=".85" stop-color="#ff3b1f" stop-opacity=".7"/><stop offset="1" stop-color="#ff3b1f" stop-opacity="0"/></radialGradient></defs><path d="M0 10 Q40 0 90 20 Q40 40 0 30 Z" fill="url(#cg-fire)"/><path d="M0 15 Q22 10 46 20 Q22 30 0 25 Z" fill="#fff" opacity=".75"/></svg>`;
  const climberSvg = k => `<svg viewBox="0 0 50 66" width="46" height="60" aria-hidden="true"><ellipse cx="25" cy="63" rx="12" ry="3" fill="rgba(0,0,0,.3)"/>
    <rect x="7" y="22" width="14" height="22" rx="5" fill="#9a6331"/><rect x="9" y="26" width="10" height="5" rx="2" fill="#c78a4c"/>
    <path d="M21 44 L15 60 M29 44 L35 60" stroke="#2f3e66" stroke-width="6.5" stroke-linecap="round"/><path d="M11 60h7M33 60h7" stroke="#222" stroke-width="5" stroke-linecap="round"/>
    <rect x="14" y="21" width="22" height="26" rx="9" fill="var(--tc)"/><path d="M16 32h18" stroke="#fff" stroke-width="3" opacity=".6"/>
    <path d="M33 28 L43 17" stroke="${SKIN[k % 4]}" stroke-width="5" stroke-linecap="round"/><path d="M43 17 L47 8 M39 10 L49 14" stroke="#596273" stroke-width="3" stroke-linecap="round"/>
    <path d="M16 30 L9 40" stroke="${SKIN[k % 4]}" stroke-width="5" stroke-linecap="round"/>
    <circle cx="25" cy="13" r="9" fill="${SKIN[k % 4]}"/><path d="M15 12 a10 10 0 0 1 20 0 z" fill="var(--tc)"/><rect x="14" y="10" width="22" height="4" rx="2" fill="#fff" opacity=".7"/>
    <circle cx="28.5" cy="15" r="1.6" fill="#222"/><path d="M25 19 q3 1.5 5 -.5" stroke="#a0523d" stroke-width="1.5" fill="none" stroke-linecap="round"/></svg>`;
  const kidSvg = k => `<svg class="cg-kid" viewBox="0 0 80 120" width="76" height="114" aria-hidden="true">
    <ellipse cx="38" cy="116" rx="26" ry="4" fill="rgba(0,0,0,.22)"/>
    <path d="M34 80 L18 112 M44 80 L50 112" stroke="#2f3e66" stroke-width="10" stroke-linecap="round"/><path d="M10 113h13M46 113h13" stroke="#1d1d1d" stroke-width="7" stroke-linecap="round"/>
    <g class="cg-kid-top">
      <rect x="24" y="42" width="30" height="42" rx="12" fill="var(--tc)"/><rect x="24" y="60" width="30" height="6" fill="#fff" opacity=".45"/>
      <path d="M46 52 L75 60" stroke="${SKIN[k % 4]}" stroke-width="8" stroke-linecap="round"/><path d="M40 58 L75 64" stroke="${SKIN[(k + 1) % 4]}" stroke-width="8" stroke-linecap="round"/>
      <circle cx="40" cy="27" r="15" fill="${SKIN[k % 4]}"/><path d="M25 25 a15 15 0 0 1 30 -4 q-8 -5 -14 2 q-8 -6 -16 2z" fill="${['#3b2a1e', '#1d1d1d', '#6b3e1f', '#2a1b12'][k % 4]}"/>
      <circle cx="47" cy="27" r="2.2" fill="#1d1d1d"/><path d="M44 35 q5 2 9 -2" stroke="#a0523d" stroke-width="2.2" fill="none" stroke-linecap="round"/><ellipse cx="44" cy="31" rx="3.5" ry="2" fill="#f4a0a0" opacity=".6"/>
      <path d="M50 18 l3 -3" stroke="#7ec8ff" stroke-width="2.5" stroke-linecap="round" class="cg-sweat"/>
    </g></svg>`;
  const moleSvg = () => `<svg class="cg-mole-svg" viewBox="0 0 100 96" width="100%" aria-hidden="true">
    <path d="M14 96 V54 a36 36 0 0 1 72 0 V96z" fill="#8B5A3C"/><path d="M28 96 V62 a22 21 0 0 1 44 0 V96z" fill="#D29A6E"/>
    <path d="M24 30 a12 12 0 0 1 6 -12" stroke="#a87250" stroke-width="5" fill="none" stroke-linecap="round"/>
    <g class="eye"><ellipse cx="37" cy="44" rx="7.5" ry="8.5" fill="#fff"/><circle cx="38" cy="45" r="4.5" fill="#1d1d1d"/><circle cx="39.5" cy="43" r="1.6" fill="#fff"/>
      <ellipse cx="63" cy="44" rx="7.5" ry="8.5" fill="#fff"/><circle cx="62" cy="45" r="4.5" fill="#1d1d1d"/><circle cx="63.5" cy="43" r="1.6" fill="#fff"/></g>
    <g class="xeye" stroke="#1d1d1d" stroke-width="3" stroke-linecap="round"><path d="M32 39l10 10M42 39L32 49M58 39l10 10M68 39L58 49"/></g>
    <ellipse cx="50" cy="58" rx="9.5" ry="7" fill="#FF7A9A"/><ellipse cx="47" cy="55.5" rx="3.2" ry="1.8" fill="#fff" opacity=".65"/>
    <rect x="45" y="64.5" width="10" height="8" rx="2" fill="#fff"/><path d="M50 64.5v8" stroke="#ddd" stroke-width="1.2"/>
    <path d="M36 60 L19 56 M36 64 L19 66 M64 60 L81 56 M64 64 L81 66" stroke="#5a3a26" stroke-width="1.6" stroke-linecap="round"/>
    <ellipse cx="28" cy="58" rx="5" ry="3" fill="#ff9aa8" opacity=".55"/><ellipse cx="72" cy="58" rx="5" ry="3" fill="#ff9aa8" opacity=".55"/>
    <ellipse cx="22" cy="84" rx="9" ry="6.5" fill="#E8A97E"/><ellipse cx="78" cy="84" rx="9" ry="6.5" fill="#E8A97E"/></svg>`;
  const hammerSvg = `<svg class="cg-hammer" viewBox="0 0 80 80" width="86" aria-hidden="true"><rect x="36" y="26" width="9" height="52" rx="4" fill="#a8733f"/><rect x="38" y="26" width="3" height="52" fill="#fff" opacity=".25"/><rect x="12" y="6" width="58" height="26" rx="8" fill="#e63946"/><rect x="12" y="6" width="58" height="9" rx="6" fill="#fff" opacity=".3"/><rect x="8" y="9" width="8" height="20" rx="3" fill="#b9232f"/><rect x="66" y="9" width="8" height="20" rx="3" fill="#b9232f"/></svg>`;

  // ---------------------------------------------------------------- 1. فقاعات الإجابة، 4. صيد الأسماك، 8. ضرب الخلد
  // answers move on the screen; touch the one that answers the question at the top
  const SCENE = {
    bubbles: () => `<div class="cg-rays"></div>
      ${Array.from({length: 22}, () => { const s = rnd(6, 22); return `<span class="cg-mini" style="left:${rnd(2, 97)}%;width:${s}px;height:${s}px;--d:${rnd(6, 13)}s;animation-delay:-${rnd(0, 12)}s"></span>`; }).join('')}
      <span class="cg-bgfish" style="top:18%;--d:22s">${fishSvg('#FF8A3D', 70)}</span><span class="cg-bgfish back" style="top:52%;--d:28s;animation-delay:-9s">${fishSvg('#C77DFF', 56)}</span><span class="cg-bgfish" style="top:72%;--d:19s;animation-delay:-14s">${fishSvg('#FFD93D', 44)}</span>
      <div class="cg-weeds">${weed(170, '#1f9e6d', 4)}${weed(120, '#2bbf7f', 5.5)}<span style="flex:1"></span>${weed(150, '#36c98a', 5)}${weed(200, '#1f9e6d', 4.4)}</div>
      <svg class="cg-sand" viewBox="0 0 1200 110" preserveAspectRatio="none" aria-hidden="true"><path d="M0 46 Q150 8 300 38 T600 32 T900 42 T1200 26 V110 H0z" fill="#F4D58D"/><path d="M0 72 Q200 48 420 66 T820 62 T1200 56 V110 H0z" fill="#E2B866"/><circle cx="210" cy="84" r="9" fill="#e9c27a"/><circle cx="980" cy="78" r="13" fill="#d8a95a"/><path d="M700 92 l9 -18 9 18z" fill="#ff8a65"/><path d="M420 96 q8 -14 16 0 q-8 6 -16 0z" fill="#ffb4a2"/></svg>`,
    fish: () => `<div class="cg-sky">${cloud(12, 14, 110, 60)}${cloud(62, 6, 150, 80)}<span class="cg-sun"></span>
        <svg class="cg-shore" viewBox="0 0 1200 60" preserveAspectRatio="none" aria-hidden="true"><path d="M0 60 Q120 10 260 34 T560 22 T880 30 T1200 14 V60z" fill="#5fae5b"/><path d="M0 60 Q200 36 420 46 T900 40 T1200 36 V60z" fill="#3f8f48"/></svg></div>
      <div class="cg-water"><svg class="cg-wave w1" viewBox="0 0 1200 40" preserveAspectRatio="none" aria-hidden="true"><path d="M0 20 Q75 0 150 20 T300 20 T450 20 T600 20 T750 20 T900 20 T1050 20 T1200 20 V40 H0z" fill="rgba(255,255,255,.35)"/></svg><svg class="cg-wave w2" viewBox="0 0 1200 40" preserveAspectRatio="none" aria-hidden="true"><path d="M0 20 Q75 40 150 20 T300 20 T450 20 T600 20 T750 20 T900 20 T1050 20 T1200 20 V40 H0z" fill="rgba(255,255,255,.2)"/></svg>
        ${Array.from({length: 12}, () => { const s = rnd(5, 14); return `<span class="cg-mini" style="left:${rnd(2, 97)}%;width:${s}px;height:${s}px;--d:${rnd(7, 13)}s;animation-delay:-${rnd(0, 12)}s"></span>`; }).join('')}
        <div class="cg-reeds"><svg viewBox="0 0 120 160" width="120" height="160" aria-hidden="true"><path d="M20 160 Q24 70 14 10M44 160 Q40 80 52 30M70 160 Q74 90 64 50" stroke="#2f7d4a" stroke-width="7" fill="none" stroke-linecap="round"/><ellipse cx="14" cy="18" rx="6" ry="16" fill="#8a5a2b"/><ellipse cx="52" cy="38" rx="6" ry="15" fill="#8a5a2b"/></svg><span style="flex:1"></span><svg viewBox="0 0 120 160" width="120" height="160" aria-hidden="true"><path d="M100 160 Q96 70 106 14M76 160 Q80 84 68 36" stroke="#2f7d4a" stroke-width="7" fill="none" stroke-linecap="round"/><ellipse cx="106" cy="22" rx="6" ry="16" fill="#8a5a2b"/></svg></div>
        <svg class="cg-sand" viewBox="0 0 1200 80" preserveAspectRatio="none" aria-hidden="true"><path d="M0 40 Q200 14 400 34 T800 28 T1200 30 V80 H0z" fill="#C8B07A"/><ellipse cx="300" cy="52" rx="30" ry="12" fill="#9f9a8f"/><ellipse cx="860" cy="50" rx="22" ry="10" fill="#8d877c"/></svg></div>
      <svg class="cg-boat" viewBox="0 0 220 120" width="200" aria-hidden="true"><path d="M150 10 Q182 4 214 16" stroke="#6b4423" stroke-width="5" fill="none" stroke-linecap="round"/><path d="M214 16 L214 120" stroke="rgba(255,255,255,.9)" stroke-width="1.5"/><path d="M20 70 H200 L176 104 H44 Z" fill="#c0392b"/><path d="M20 70 H200 L196 78 H24 Z" fill="#fff" opacity=".5"/><circle cx="118" cy="40" r="14" fill="#F2C9A0"/><path d="M102 38 a16 16 0 0 1 32 0 z" fill="#ffb703"/><rect x="104" y="52" width="28" height="22" rx="8" fill="#4d96ff"/><path d="M128 58 L152 14" stroke="#F2C9A0" stroke-width="6" stroke-linecap="round"/><circle cx="123" cy="40" r="2" fill="#222"/></svg>`,
    moles: () => `<div class="cg-sky">${cloud(8, 12, 120, 70)}${cloud(58, 4, 160, 90)}<span class="cg-sun"></span></div>
      <svg class="cg-hills" viewBox="0 0 1200 120" preserveAspectRatio="none" aria-hidden="true"><path d="M0 120 Q150 20 330 70 T700 50 T1000 60 T1200 30 V120z" fill="#8fd16f"/><path d="M0 120 Q260 60 520 90 T1200 70 V120z" fill="#6fbf4f"/>
        <g fill="#fff" stroke="#c9a46a" stroke-width="2">${Array.from({length: 24}, (_, k) => `<rect x="${k * 50 + 6}" y="74" width="12" height="40" rx="3"/>`).join('')}<rect x="0" y="84" width="1200" height="7"/><rect x="0" y="100" width="1200" height="7"/></g></svg>
      <div class="cg-flowers">${Array.from({length: 14}, (_, k) => `<span style="left:${rnd(1, 98)}%;bottom:${rnd(2, 90)}%;--c:${pick(['#ff4d6d', '#ffb703', '#ffffff', '#b15cff', '#4d96ff'])}"></span>`).join('')}</div>`,
  };
  function floating(mode, name, again) {
    return setup({title: '', test: shortAnswers, count: 8, min: 1, start: qs => {
      let i = 0, rights = 0;
      open(mode, `<div class="cg-ask" id="cg-ask"></div><div class="cg-field cg-${mode}" id="cg-field"><div class="cg-deco">${SCENE[mode]()}</div><div class="cg-layer" id="cg-layer"></div></div><div id="cg-teams"></div>`);
      const bar = scoreBar($('#cg-teams'));
      let qTimers = [];
      const track = t => { qTimers.push(t); timers.push(t); };
      const stopQ = () => { qTimers.forEach(t => { clearTimeout(t); clearInterval(t); }); qTimers = []; };
      const one = () => {
        stopQ();
        const it = qs[i];
        head(`${name} — سؤال ${i + 1} من ${qs.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`);
        $('#cg-ask').innerHTML = `<small>${mode === 'bubbles' ? 'افقع الفقاعة الصحيحة' : mode === 'fish' ? 'اصطد السمكة الصحيحة' : 'اضرب الخلد الذي يحمل الإجابة'}</small><bdi>${show(it.q)}</bdi>`;
        $('#cg-ask').classList.remove('cg-in'); void $('#cg-ask').offsetWidth; $('#cg-ask').classList.add('cg-in');
        const field = $('#cg-field'), layer = $('#cg-layer');
        layer.innerHTML = '';
        let done = false;
        const good = el => {
          if (mode === 'bubbles') { el.style.transform = getComputedStyle(el).transform; el.style.translate = getComputedStyle(el).translate; }
          done = true; el.classList.add('good'); rights += 1;
          FX().play(mode === 'bubbles' ? 'pop' : mode === 'fish' ? 'splash' : 'hit'); FX().play('right'); FX().burst(el, {n: 60});
          if (bar.teams) bar.give(1);
          later(() => { stopQ(); if (bar.teams) bar.next(); i += 1; if (i < qs.length) one(); else K.results(`انتهت ${name}`, `أحسنتم! ${rights} من ${qs.length}`, again); }, 1500);
        };
        const bad = el => { el.classList.add('bad'); FX().play('wrong'); FX().shake(el); };
        const opts = it.opts;
        if (mode === 'moles') {
          // nine holes; a mole holding a word pops up in one, then goes down again
          layer.innerHTML = Array.from({length: 9}, (_, k) => `<div class="cg-hole" data-h="${k}"><span class="cg-pit"></span><button type="button" class="cg-mole" tabindex="-1"><span class="cg-sign"><bdi></bdi></span>${moleSvg()}</button><span class="cg-dirt"></span><span class="cg-dizzy" aria-hidden="true">★ ✦ ★</span></div>`).join('');
          const up = () => {
            if (done) return;
            const free = [...layer.querySelectorAll('.cg-hole')].filter(h => !h.classList.contains('up'));
            if (!free.length) return;
            const h = pick(free), word = Math.random() < 0.4 ? it.a : pick(opts);
            const m = h.querySelector('.cg-mole');
            h.classList.remove('hit', 'miss'); m.classList.remove('good', 'bad'); m.querySelector('bdi').textContent = word; m.tabIndex = 0;
            m.onclick = () => {
              if (done || !h.classList.contains('up')) return;
              h.insertAdjacentHTML('beforeend', hammerSvg);
              track(setTimeout(() => h.querySelector('.cg-hammer')?.remove(), 450));
              if (word === it.a) { h.classList.add('hit'); good(m); }
              else { h.classList.add('miss'); bad(m); track(setTimeout(() => { h.classList.remove('up'); m.tabIndex = -1; }, 500)); }
            };
            h.classList.add('up');
            track(setTimeout(() => { if (!m.classList.contains('good')) { h.classList.remove('up'); m.tabIndex = -1; } }, 2300));
          };
          up(); track(setInterval(up, 950));
          return;
        }
        // bubbles rise from the sea floor; fish swim across the lake; each word comes back until it is touched
        const words = K.shuffle([...opts, ...(opts.length < 4 ? opts : [])]);
        const W = field.clientWidth, H = field.clientHeight;
        words.forEach((word, k) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.style.setProperty('--tc', mode === 'fish' ? FX().PALETTE[(i + k) % FX().PALETTE.length] : tone(k));
          if (mode === 'bubbles') {
            b.className = 'cg-bubble';
            b.innerHTML = `<bdi>${esc(word)}</bdi>`;
            b.style.left = `${3 + (k * 86 / words.length) + rnd(0, 4)}%`;
            b.style.setProperty('--rise', `${-(H + 260)}px`);
            b.style.animationDuration = `${rnd(8, 12)}s, ${rnd(2.4, 3.6)}s`;
            b.style.animationDelay = `${-rnd(0, 7)}s, ${-rnd(0, 3)}s`;
          } else {
            const c = FX().PALETTE[(i * 3 + k) % FX().PALETTE.length];
            b.className = 'cg-fish' + (k % 2 ? ' back' : '');
            b.innerHTML = `${fishSvg(c, 150)}<span class="cg-fish-tag"><bdi>${esc(word)}</bdi></span>`;
            b.style.top = `${24 + (k * 60 / words.length)}%`;
            b.style.setProperty('--dist', `${W + 300}px`);
            b.style.animationDuration = `${rnd(9, 14)}s, ${rnd(1.6, 2.4)}s`;
            b.style.animationDelay = `${-rnd(0, 9)}s, ${-rnd(0, 2)}s`;
          }
          b.onclick = () => {
            if (done || b.classList.contains('bad')) return;
            if (word !== it.a) return bad(b);
            if (mode === 'fish') {
              // the line drops on the fish and pulls it out of the water
              const fr = field.getBoundingClientRect(), r = b.getBoundingClientRect();
              b.style.animation = 'none'; b.style.transform = 'none'; b.style.translate = 'none';
              b.style.left = `${r.left - fr.left}px`; b.style.right = 'auto'; b.style.insetInlineStart = 'auto'; b.style.top = `${r.top - fr.top}px`;
              const line = document.createElement('span');
              line.className = 'cg-line'; line.style.left = `${r.left - fr.left + r.width / 2}px`;
              layer.appendChild(line);
              requestAnimationFrame(() => { line.style.height = `${r.top - fr.top + 20}px`; });
              track(setTimeout(() => { b.classList.add('caught'); b.style.top = '-200px'; line.style.height = '0px'; }, 420));
            }
            good(b);
          };
          layer.appendChild(b);
        });
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 2. سباق السيارات
  function countdown(then) {
    const s = $('#ct-stage');
    s.insertAdjacentHTML('beforeend', '<div class="cg-count" id="cg-count-o" aria-hidden="true"><b></b></div>');
    const o = $('#cg-count-o'), b = o.querySelector('b');
    ['3', '2', '1', 'انطلق!'].forEach((t, k) => later(() => {
      b.textContent = t; b.classList.remove('go'); void b.offsetWidth; b.classList.add('go');
      FX().play(k < 3 ? 'count' : 'go');
      if (k === 3) { later(() => o.remove(), 700); then(); }
    }, k * 750));
  }
  function cars(again) {
    if (!needTeams()) return;
    return setup({title: '', count: 20, maxCount: 60, extra: `<label class="field">طول المسار<select id="cg-len">${[4, 5, 6, 8, 10].map(n => `<option${n === 5 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`, start: (qs, all) => {
      const len = Number($('#cg-len').value);
      const teams = K.loadTeams().teams, pos = teams.map(() => 0);
      const pool = [...qs];
      const fans = ['#ff5a5f', '#ffb703', '#4d96ff', '#06d6a0', '#c77dff', '#f78c6b'];
      open('race', `<div class="cg-raceway">
          <div class="cg-sky">${cloud(6, 10, 120, 70)}${cloud(40, 4, 160, 90)}${cloud(78, 14, 100, 60)}<span class="cg-sun"></span></div>
          <svg class="cg-hills" viewBox="0 0 1200 80" preserveAspectRatio="none" aria-hidden="true"><path d="M0 80 Q150 0 320 50 T700 30 T1000 40 T1200 20 V80z" fill="#7ccf6a"/></svg>
          <svg class="cg-bunting" viewBox="0 0 1200 40" preserveAspectRatio="none" aria-hidden="true"><path d="M0 4 Q600 30 1200 4" stroke="#444" stroke-width="2" fill="none"/>${Array.from({length: 30}, (_, k) => { const x = 20 + k * 40, y = 4 + 26 * Math.sin(Math.PI * x / 1200); return `<path d="M${x} ${y} l16 0 l-8 18z" fill="${fans[k % 6]}"/>`; }).join('')}</svg>
          <div class="cg-crowd" id="cg-crowd">${Array.from({length: 46}, (_, k) => `<i style="--c:${fans[k % 6]};--s:${SKIN[k % 4]};animation-delay:-${rnd(0, 1)}s"></i>`).join('')}</div>
          <div class="cg-stands"></div>
          <div class="cg-track" id="cg-track">${teams.map((x, k) => `<div class="cg-lane" style="--tc:${tone(k)}"><span class="cg-lane-name"><bdi>${esc(x.name)}</bdi></span>
            <div class="cg-road" style="--len:${len}"><span class="cg-finish" aria-hidden="true"></span><span class="cg-start" aria-hidden="true"></span>
              ${Array.from({length: len - 1}, (_, s) => `<span class="cg-mark" style="--s:${s + 1}"></span>`).join('')}
              <span class="cg-car" data-car="${k}" style="--p:0"><span class="cg-speed" aria-hidden="true"><i></i><i></i><i></i></span>${flame}${carSvg(k)}<span class="cg-smoke" aria-hidden="true"><i></i><i></i><i></i></span></span></div></div>`).join('')}</div>
        </div><div id="cg-card"></div><div id="cg-teams"></div>`);
      const bar = scoreBar($('#cg-teams'));
      bar.onTurn = () => head(`سباق السيارات — الدور: ${bar.name()}`);
      const move = k => {
        const c = $(`[data-car="${k}"]`);
        c.style.setProperty('--p', pos[k]);
        c.classList.remove('moving'); void c.offsetWidth; c.classList.add('moving');
        FX().play('engine');
        $('#cg-crowd').classList.add('cheer');
        later(() => { c.classList.remove('moving'); $('#cg-crowd')?.classList.remove('cheer'); }, 1700);
      };
      const one = () => {
        if (!pool.length) pool.push(...K.shuffle(all));
        bar.onTurn();
        askCard($('#cg-card'), pool.shift(), right => {
          const k = bar.turn;
          if (right) { pos[k] += 1; bar.give(1); move(k); }
          if (pos[k] >= len) {
            const who = bar.name();
            later(() => { FX().celebrate($('#ct-stage')); head(`فاز «${who}»!`); }, 1300);
            finish(`فاز «${who}» بالسباق!`, '', again, 'سباق جديد');
            return;
          }
          bar.next(); later(one, right ? 900 : 0);
        });
      };
      countdown(() => {});
      one();
    }});
  }

  // ---------------------------------------------------------------- 5. تسلق الجبل
  function climb(again) {
    if (!needTeams()) return;
    return setup({title: '', count: 20, maxCount: 60, extra: `<label class="field">طول الجبل<select id="cg-len">${[4, 5, 6, 8, 10].map(n => `<option${n === 5 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`, start: (qs, all) => {
      const len = Number($('#cg-len').value);
      const teams = K.loadTeams().teams, n = teams.length, pos = teams.map(() => 0);
      const pool = [...qs];
      // each team climbs its own winding trail from the foot of the mountain to the top
      const trail = k => {
        const bx = n === 1 ? 500 : 190 + 620 * k / (n - 1);
        return Array.from({length: len + 1}, (_, i) => {
          const t = i / len, side = i % 2 ? 1 : -1;
          if (i === len) return [500 + (k - (n - 1) / 2) * 20, 92];
          return [bx + (500 - bx) * t + (i ? side * 30 * (1 - t) : 0), 520 - 430 * t];
        });
      };
      const trails = teams.map((_, k) => trail(k));
      const trees = Array.from({length: 34}, (_, k) => { const x = k * 31 + rnd(-6, 6), h = rnd(34, 58); return `<g transform="translate(${x} ${560 - rnd(0, 26)})"><rect x="-3" y="-10" width="6" height="12" fill="#6b4423"/><path d="M0 ${-h} L${h * 0.32} -10 L${-h * 0.32} -10Z" fill="${k % 3 ? '#2d7a46' : '#24663a'}"/><path d="M0 ${-h} L${h * 0.22} ${-h * 0.45} L${-h * 0.22} ${-h * 0.45}Z" fill="#3c9a58"/></g>`; }).join('');
      open('climb', `<div class="cg-mtn" id="cg-mtn">
          <svg class="cg-mtn-svg" viewBox="0 0 1000 560" preserveAspectRatio="none" aria-hidden="true">
            <defs>
              <linearGradient id="cg-msky" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#5BB8F5"/><stop offset=".7" stop-color="#CDEBFF"/><stop offset="1" stop-color="#F3FAFF"/></linearGradient>
              <linearGradient id="cg-rock" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#8E9BB8"/><stop offset=".55" stop-color="#6E7A99"/><stop offset="1" stop-color="#55607D"/></linearGradient>
              <linearGradient id="cg-far" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#B8C9E6"/><stop offset="1" stop-color="#DCE7F5"/></linearGradient>
              <linearGradient id="cg-snow" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#ffffff"/><stop offset="1" stop-color="#DDE9F7"/></linearGradient>
              <radialGradient id="cg-sunr" cx=".5" cy=".5" r=".5"><stop offset="0" stop-color="#FFF6B0"/><stop offset=".5" stop-color="#FFD84D"/><stop offset="1" stop-color="#FFD84D" stop-opacity="0"/></radialGradient>
            </defs>
            <rect width="1000" height="560" fill="url(#cg-msky)"/>
            <circle cx="850" cy="90" r="80" fill="url(#cg-sunr)"/><circle cx="850" cy="90" r="34" fill="#FFE066"/>
            <path d="M0 400 L90 300 L150 330 L250 220 L330 280 L380 250 L430 300 L520 330 L620 230 L700 280 L780 200 L860 260 L940 230 L1000 270 V560 H0z" fill="url(#cg-far)"/>
            <path d="M780 200 L810 222 L796 222 L790 236 L774 214z M250 220 L274 240 L258 240 L250 252 L236 238z" fill="#fff" opacity=".9"/>
            <path d="M-20 560 L80 470 L140 488 L230 380 L280 400 L360 270 L410 290 L470 160 L500 70 L540 140 L575 125 L640 250 L700 232 L780 360 L830 345 L920 450 L1020 480 V560z" fill="url(#cg-rock)"/>
            <path d="M500 70 L540 140 L575 125 L640 250 L700 232 L780 360 L830 345 L920 450 L1020 480 V560 H560 L520 380 L505 220z" fill="#3E4762" opacity=".32"/>
            <path d="M360 270 L330 330 M410 290 L392 360 M640 250 L668 320 M780 360 L760 420 M230 380 L210 430 M470 160 L455 230" stroke="#4A5470" stroke-width="5" stroke-linecap="round" opacity=".5"/>
            <path d="M440 210 L470 160 L500 70 L540 140 L575 125 L600 175 L580 170 L566 188 L548 172 L530 196 L512 176 L494 200 L478 182 L462 204z" fill="url(#cg-snow)"/>
            <path d="M500 70 L540 140 L575 125 L600 175 L580 170 L566 188 L548 172 L530 196 L512 176 L505 120z" fill="#C9D8EC" opacity=".8"/>
            <path d="M0 560 Q200 480 420 520 T820 500 T1000 520 V560z" fill="#6DBE5B"/>
            ${trees}
            ${trails.map((pts, k) => `<polyline points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="#fff" stroke-width="9" stroke-linecap="round" stroke-linejoin="round" opacity=".8"/><polyline points="${pts.map(p => p.join(',')).join(' ')}" fill="none" stroke="${tone(k)}" stroke-width="4.5" stroke-dasharray="2 10" stroke-linecap="round" stroke-linejoin="round"/>${pts.slice(1, -1).map(p => `<circle cx="${p[0]}" cy="${p[1]}" r="7" fill="#fff" stroke="${tone(k)}" stroke-width="3"/>`).join('')}`).join('')}
          </svg>
          ${cloud(8, 18, 120, 60)}${cloud(66, 30, 150, 80)}
          <span class="cg-summit" id="cg-summit" aria-hidden="true"><svg viewBox="0 0 40 60" width="40" height="60"><rect x="4" y="2" width="4" height="58" rx="2" fill="#6b4423"/><path d="M8 4 L38 12 L8 22z" fill="#fff" class="cg-summit-flag"/></svg></span>
          ${teams.map((x, k) => `<span class="cg-climber" data-c="${k}" style="--tc:${tone(k)};left:${trails[k][0][0] / 10}%;top:${trails[k][0][1] / 5.6}%">${climberSvg(k)}<small><bdi>${esc(x.name)}</bdi> <b>0/${len}</b></small></span>`).join('')}
        </div><div id="cg-card"></div><div id="cg-teams"></div>`);
      const bar = scoreBar($('#cg-teams'));
      bar.onTurn = () => head(`تسلق الجبل — الدور: ${bar.name()}`);
      const move = k => {
        const c = $(`[data-c="${k}"]`), [x, y] = trails[k][pos[k]];
        c.style.left = `${x / 10}%`; c.style.top = `${y / 5.6}%`;
        c.querySelector('b').textContent = `${pos[k]}/${len}`;
        c.classList.remove('moving'); void c.offsetWidth; c.classList.add('moving');
        FX().play('step');
      };
      const one = () => {
        if (!pool.length) pool.push(...K.shuffle(all));
        bar.onTurn();
        askCard($('#cg-card'), pool.shift(), right => {
          const k = bar.turn;
          if (right) { pos[k] += 1; bar.give(1); move(k); }
          if (pos[k] >= len) {
            const who = bar.name();
            const f = $('#cg-summit');
            f.style.setProperty('--tc', tone(k)); f.classList.add('won');
            later(() => { FX().celebrate($('#ct-stage')); head(`«${who}» وصل القمة!`); }, 1100);
            finish(`فاز «${who}» ووصل القمة!`, '', again, 'تسلق جديد');
            return;
          }
          bar.next(); later(one, right ? 700 : 0);
        });
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 3. شد الحبل
  function tug(again) {
    if (!needTeams()) return;
    const t = K.loadTeams().teams;
    return setup({title: '', count: 20, maxCount: 60, extra: `
      <label class="field">الفريق الأول<select id="cg-a">${t.map((x, k) => `<option value="${k}">${esc(x.name)}</option>`).join('')}</select></label>
      <label class="field">الفريق الثاني<select id="cg-b">${t.map((x, k) => `<option value="${k}"${k === 1 ? ' selected' : ''}>${esc(x.name)}</option>`).join('')}</select></label>
      <label class="field">قوة الشد للفوز<select id="cg-len">${[3, 4, 5, 6].map(n => `<option${n === 4 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`, start: (qs, all) => {
      const A = Number($('#cg-a').value), B = Number($('#cg-b').value), len = Number($('#cg-len').value);
      if (A === B) return K.msg('اختر فريقين مختلفين.', true);
      let p = 0, side = 0;  // p < 0 toward A (on the right), p > 0 toward B (on the left)
      const pool = [...qs];
      const teams = K.loadTeams();
      const x = teams.teams;
      const kids = (k, right) => [0, 1, 2].map(j => `<span class="cg-kidbox ${right ? 'r' : 'l'}" style="--tc:${tone(k)};--j:${j}">${kidSvg(k + j)}</span>`).join('');
      open('tug', `<div class="cg-tugfield" id="cg-tugfield">
          <div class="cg-sky">${cloud(10, 10, 130, 70)}${cloud(55, 4, 170, 90)}${cloud(84, 16, 100, 60)}<span class="cg-sun"></span></div>
          <svg class="cg-trees" viewBox="0 0 1200 70" preserveAspectRatio="none" aria-hidden="true">${Array.from({length: 26}, (_, k) => `<circle cx="${k * 48 + 20}" cy="${46 - (k % 3) * 6}" r="${30 + (k % 4) * 4}" fill="${k % 2 ? '#3f9a52' : '#4caf5f'}"/>`).join('')}</svg>
          <div class="cg-grass"></div>
          <span class="cg-mud" aria-hidden="true"></span>
          <span class="cg-goal r" style="--tc:${tone(A)}"><bdi>${esc(x[A].name)}</bdi></span><span class="cg-goal l" style="--tc:${tone(B)}"><bdi>${esc(x[B].name)}</bdi></span>
          <div class="cg-pull" id="cg-pull" style="--shift:0%">
            <span class="cg-rope" aria-hidden="true"></span><span class="cg-ribbon" aria-hidden="true"></span>
            <div class="cg-side r" data-side="0">${kids(A, true)}</div><div class="cg-side l" data-side="1">${kids(B, false)}</div>
          </div>
          <div class="cg-tug-score"><b style="--tc:${tone(A)}"><bdi>${esc(x[A].name)}</bdi></b><span id="cg-tug-meter"></span><b style="--tc:${tone(B)}"><bdi>${esc(x[B].name)}</bdi></b></div>
        </div><div id="cg-card"></div>`);
      const who = () => side === 0 ? A : B;
      const meter = () => {
        $('#cg-tug-meter').innerHTML = Array.from({length: 2 * len + 1}, (_, k) => { const v = k - len; return `<i class="${v === p ? 'on' : ''}${v === 0 ? ' mid' : ''}"></i>`; }).join('');
      };
      const draw = heave => {
        $('#cg-pull').style.setProperty('--shift', `${-p / len * 22}%`);
        $$('.cg-side').forEach(s => s.classList.toggle('turn', Number(s.dataset.side) === side));
        if (heave != null) { const s = $(`.cg-side[data-side="${heave}"]`); s.classList.remove('heave'); void s.offsetWidth; s.classList.add('heave'); }
        meter();
        head(`شد الحبل — الدور: ${x[who()].name}`);
      };
      const one = () => {
        if (!pool.length) pool.push(...K.shuffle(all));
        draw();
        askCard($('#cg-card'), pool.shift(), right => {
          if (right) { p += side === 0 ? -1 : 1; x[who()].score += 1; K.saveTeams(teams); FX().play('pull'); }
          draw(right ? side : null);
          if (Math.abs(p) >= len) {
            const winSide = p < 0 ? 0 : 1, w = x[winSide === 0 ? A : B].name;
            $(`.cg-side[data-side="${1 - winSide}"]`).classList.add('fall');
            later(() => { FX().play('splash'); FX().celebrate($('#ct-stage')); }, 700);
            finish(`فاز «${w}» بشد الحبل!`, '', again, 'جولة جديدة');
            return;
          }
          side = 1 - side; later(one, right ? 600 : 0);
        });
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 6. المليونير
  const LADDER = [100, 200, 300, 500, 1000, 2000, 4000, 8000, 16000, 32000, 64000, 125000, 250000, 500000, 1000000];
  function millionaire(again) {
    return setup({title: '', count: 10, min: 3, maxCount: 15, test: it => it.opts.length >= 3, hint: 'الأسئلة تبدأ بالسهل وتنتهي بالصعب، ومعك ثلاث وسائل مساعدة تُستخدم مرة واحدة.', start: (qs, all) => {
      qs = [...qs].sort((a, b) => a.level - b.level);
      const spare = K.shuffle(all.filter(x => !qs.includes(x)));
      const prizes = LADDER.slice(LADDER.length - qs.length);
      const safe = [Math.floor(qs.length / 3) - 1, Math.floor(2 * qs.length / 3) - 1].filter(x => x >= 0);
      let i = 0;
      const used = {half: false, friend: false, swap: false};
      open('mil', `<span class="cg-spot s1" aria-hidden="true"></span><span class="cg-spot s2" aria-hidden="true"></span><span class="cg-spot s3" aria-hidden="true"></span>
        <div class="cg-mil"><div class="cg-mil-main"><div class="cg-mil-logo" aria-hidden="true"><b>المليونير</b><i></i></div><div class="cg-life" id="cg-life"></div><div id="cg-card"></div><div class="ct-end-row"><button type="button" class="btn ghost" id="cg-quit">انسحب واحتفظ بالجائزة</button></div></div><ol class="cg-ladder" id="cg-ladder" reversed></ol></div>`);
      const fmt = n => n.toLocaleString('ar-SA-u-nu-latn');
      const won = () => i ? prizes[i - 1] : 0;
      const ladder = () => {
        $('#cg-ladder').innerHTML = prizes.map((n, k) => ({n, k})).reverse().map(({n, k}) => `<li class="${k === i ? 'now' : k < i ? 'done' : ''}${safe.includes(k) ? ' safe' : ''}"><span>${k + 1}</span><b>${fmt(n)}</b></li>`).join('');
      };
      const life = card => {
        $('#cg-life').innerHTML = `<button type="button" class="cg-life-btn" id="cg-half"${used.half ? ' disabled' : ''}><b>50:50</b><small>حذف إجابتين</small></button><button type="button" class="cg-life-btn" id="cg-friend"${used.friend ? ' disabled' : ''}><b>👥</b><small>اسأل زميلك</small></button><button type="button" class="cg-life-btn" id="cg-swap"${used.swap || !spare.length ? ' disabled' : ''}><b>🔄</b><small>تبديل السؤال</small></button><span class="cg-life-out" id="cg-life-out" aria-live="polite"></span>`;
        $('#cg-half').onclick = () => {
          used.half = true; $('#cg-half').disabled = true; FX().play('whoosh');
          const it = qs[i];
          K.shuffle(it.opts.map((o, k) => k).filter(k => it.opts[k] !== it.a)).slice(0, Math.max(1, it.opts.length - 2)).forEach(k => card.hide(k));
        };
        $('#cg-friend').onclick = () => {
          used.friend = true; $('#cg-friend').disabled = true; FX().play('key');
          const r = K.roster;
          $('#cg-life-out').textContent = r.length ? `اسأل: ${pick(r).name}` : 'اسأل زميلك بجانبك';
        };
        $('#cg-swap').onclick = () => { used.swap = true; FX().play('flip'); qs[i] = spare.shift(); one(); };
      };
      const end = (title, sub) => K.results(title, sub, again, 'لعبة جديدة');
      $('#cg-quit').onclick = () => end(`انسحبت بجائزة ${fmt(won())} نقطة`, `انسحبت بجائزة ${fmt(won())} نقطة`);
      const one = () => {
        ladder();
        head(`سؤال ${i + 1} من ${qs.length} على ${fmt(prizes[i])} نقطة`);
        const card = askCard($('#cg-card'), qs[i], right => {
          if (!right) {
            const kept = safe.filter(k => k < i).map(k => prizes[k]).pop() || 0;
            return end(`انتهت اللعبة — الجائزة ${fmt(kept)} نقطة`, `الجائزة ${fmt(kept)} نقطة`);
          }
          i += 1;
          if (i >= qs.length) { ladder(); return end(`مبروك! ربحت ${fmt(prizes[qs.length - 1])} نقطة`, `مبروك! ${fmt(prizes[qs.length - 1])} نقطة`); }
          one();
        }, {wait: 1500, suspense: true});
        life(card);
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 7. الكلمة السرية
  const LETTERS = 'ا ب ت ث ج ح خ د ذ ر ز س ش ص ض ط ظ ع غ ف ق ك ل م ن ه و ي ء ة ى أ إ آ ؤ ئ'.split(' ');
  const norm = c => ({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ؤ': 'و', 'ئ': 'ي'}[c] || c);
  const isWord = it => /^[\u0621-\u064A ]{2,16}$/.test(it.a.replace(/[\u064B-\u0652]/g, '')) && it.a.replace(/ /g, '').length >= 2;
  const heart = '<svg viewBox="0 0 24 22" width="34" height="31"><path d="M12 21 C5 15 1 11.5 1 7 A5.5 5.5 0 0 1 12 4.5 A5.5 5.5 0 0 1 23 7 C23 11.5 19 15 12 21z" fill="#FF4D6D" stroke="#fff" stroke-width="1.6"/><ellipse cx="7" cy="7" rx="2.5" ry="1.6" fill="#fff" opacity=".6"/></svg>';
  function secretWord(again) {
    return setup({title: '', count: 6, maxCount: 20, test: isWord, hint: 'الكلمة هي إجابة السؤال؛ الطلاب يلمسون الحروف، ولكل كلمة ست محاولات خاطئة.', start: qs => {
      let i = 0, solved = 0;
      open('word', `<div class="cg-floaties" aria-hidden="true">${Array.from({length: 18}, () => `<span style="left:${rnd(0, 96)}%;top:${rnd(0, 90)}%;--d:${rnd(6, 12)}s;font-size:${rnd(1.4, 3.4)}rem">${pick(LETTERS)}</span>`).join('')}</div>
        <div class="cg-hint" id="cg-hint"></div><div class="cg-word" id="cg-word" aria-live="polite"></div><div class="cg-lives" id="cg-lives"></div><div class="cg-keys" id="cg-keys"></div><div class="ct-end-row"><button type="button" class="btn secondary hidden" id="cg-next">الكلمة التالية ←</button></div><div id="cg-teams"></div>`);
      const bar = scoreBar($('#cg-teams'), {hint: 'اضغط الفريق الذي حلّ الكلمة (+2).', onPick: k => { bar.give(2, k); FX().play('pop'); }});
      const one = () => {
        const it = qs[i], word = it.a.replace(/[\u064B-\u0652]/g, '');
        const need = new Set([...word].filter(c => c !== ' ').map(norm));
        const got = new Set();
        let wrong = 0;
        head(`الكلمة السرية — ${i + 1} من ${qs.length}`);
        $('#cg-hint').innerHTML = `<small>التلميح</small><bdi>${show(it.q)}</bdi>`;
        $('#cg-next').classList.add('hidden');
        const draw = reveal => {
          $('#cg-word').innerHTML = [...word].map(c => c === ' ' ? '<span class="gap"></span>' : `<span class="${got.has(norm(c)) || reveal ? 'on' : ''}">${got.has(norm(c)) || reveal ? esc(c) : ''}</span>`).join('');
          $('#cg-lives').innerHTML = Array.from({length: 6}, (_, k) => `<span class="${k < wrong ? 'lost' : ''}" aria-hidden="true">${heart}</span>`).join('') + `<span class="sr-only">باقي ${6 - wrong} محاولات</span>`;
        };
        const over = win => {
          $$('#cg-keys button').forEach(b => { b.disabled = true; });
          draw(true);
          $('#cg-word').classList.add(win ? 'win' : 'lose');
          if (win) { solved += 1; FX().celebrate($('#ct-stage')); } else { FX().play('wrong'); FX().shake($('#cg-word')); }
          $('#cg-next').textContent = i + 1 < qs.length ? 'الكلمة التالية ←' : 'النتيجة';
          $('#cg-next').classList.remove('hidden');
        };
        $('#cg-word').className = 'cg-word';
        $('#cg-keys').innerHTML = LETTERS.map(c => `<button type="button" data-c="${c}">${c}</button>`).join('');
        $$('#cg-keys button').forEach(b => {
          b.onclick = () => {
            b.disabled = true;
            const c = norm(b.dataset.c);
            if (need.has(c)) { got.add(c); b.classList.add('good'); FX().play('right'); $$('#cg-keys button').forEach(x => { if (norm(x.dataset.c) === c) x.disabled = true; }); }
            else { wrong += 1; b.classList.add('bad'); FX().play('wrong'); }
            draw();
            if ([...need].every(x => got.has(x))) over(true);
            else if (wrong >= 6) over(false);
          };
        });
        draw();
      };
      $('#cg-next').onclick = () => { i += 1; if (i < qs.length) one(); else K.results('انتهت الكلمة السرية', `حُلّت ${solved} من ${qs.length}`, again); };
      one();
    }});
  }

  // ---------------------------------------------------------------- 9. الدومينو
  function domino(again) {
    return setup({title: '', count: 8, min: 3, maxCount: 16, test: shortAnswers, hint: 'كل قطعة فيها إجابة السؤال السابق وسؤال جديد؛ المس القطعة التي تجيب عن آخر سؤال في السلسلة.', start: qs => {
      const tiles = qs.map((it, k) => ({k, a: it.a, q: k + 1 < qs.length ? qs[k + 1].q : 'النهاية'}));
      let at = 0, tries = 0;
      open('domino', `<div class="cg-table"><div class="cg-chain" id="cg-chain"></div></div><p class="cg-chain-hint">المس القطعة التي تبدأ بإجابة السؤال الأخير:</p><div class="cg-tray" id="cg-tray"></div><div id="cg-teams"></div>`);
      const bar = scoreBar($('#cg-teams'));
      const tray = K.shuffle(tiles);
      const tile = (left, right, cls = '') => `<span class="cg-tile ${cls}"><span class="cg-tile-a"><bdi>${esc(left)}</bdi></span><span class="cg-tile-q"><bdi>${esc(right)}</bdi></span></span>`;
      const draw = fresh => {
        $('#cg-chain').innerHTML = tile('البداية', qs[0].q, 'start') + tiles.slice(0, at).map((t, k) => tile(t.a, t.q, 'placed' + (fresh && k === at - 1 ? ' fresh' : ''))).join('');
        $('#cg-tray').innerHTML = tray.filter(t => t.k >= at).map((t, j) => `<button type="button" class="cg-tile-btn" data-k="${t.k}" style="--r:${(j % 3 - 1) * 2}deg">${tile(t.a, t.q)}</button>`).join('');
        head(`الدومينو — ${at} من ${qs.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`);
        $$('#cg-tray [data-k]').forEach(b => {
          b.onclick = () => {
            tries += 1;
            if (Number(b.dataset.k) === at) {
              at += 1; if (bar.teams) bar.give(1);
              FX().play('right');
              draw(true);
              const last = $('#cg-chain').lastElementChild;
              last?.scrollIntoView({block: 'nearest', inline: 'nearest'});
              FX().burst(last, {n: 30});
              if (at >= qs.length) finish('اكتملت سلسلة الدومينو', `أحسنتم! ${tries} محاولة`, again);
            } else {
              FX().play('wrong'); FX().shake(b);
              b.classList.add('bad'); later(() => { b.classList.remove('bad'); if (bar.teams) { bar.next(); draw(); } }, 700);
            }
          };
        });
      };
      draw();
    }});
  }

  // ---------------------------------------------------------------- 10. الأحجية
  function puzzle(again) {
    return setup({title: '', count: 12, maxCount: 40, extra: `
      <label class="field">الصورة المخفية<input type="file" id="cg-img" accept="image/*"></label>
      <label class="field">ما في الصورة (يظهر عند الكشف)<input type="text" id="cg-img-name" maxlength="60" placeholder="مثل: برج المملكة"></label>
      <label class="field">القطع<select id="cg-grid"><option value="3">3×3</option><option value="4" selected>4×4</option><option value="5">5×5</option></select></label>`,
      hint: 'اختر صورة من جهازك؛ كل إجابة صحيحة تكشف قطعة، والفريق الذي يعرف الصورة أولًا يأخذ 3 نقاط.', start: (qs, all) => {
      const file = $('#cg-img').files[0];
      if (!file) return K.msg('اختر صورة أولًا.', true);
      const src = URL.createObjectURL(file), n = Number($('#cg-grid').value), label = $('#cg-img-name').value.trim();
      const order = K.shuffle([...Array(n * n).keys()]);
      const pool = [...qs];
      let shown = 0;
      open('puzzle', `<div class="cg-puzzle"><div class="cg-frame"><div class="cg-pic" style="--n:${n}"><img src="${src}" alt=""><div class="cg-covers">${Array.from({length: n * n}, (_, k) => `<span data-c="${k}" style="--tc:${FX().PALETTE[(Math.floor(k / n) * 3 + k) % FX().PALETTE.length]}"><b>${k + 1}</b></span>`).join('')}</div></div></div><div class="cg-puzzle-side"><div id="cg-card"></div><div class="ct-end-row"><button type="button" class="btn secondary" id="cg-guess">عرفوا الصورة!</button></div></div></div><div id="cg-teams"></div>`);
      K.setStop(() => { clearAll(); URL.revokeObjectURL(src); });
      const bar = scoreBar($('#cg-teams'));
      const reveal = (k, d = 0) => { const c = $(`.cg-covers [data-c="${k}"]`); if (c) { c.style.transitionDelay = `${d}ms`; c.classList.add('off'); } };
      const done = winner => {
        order.forEach((k, j) => reveal(k, j * 60));
        FX().celebrate($('#ct-stage'));
        $('#cg-card').innerHTML = `<p class="ct-picked">${label ? `الصورة: <bdi>${esc(label)}</bdi>` : 'كُشفت الصورة'}${winner != null ? `<br><small>3 نقاط لـ«${esc(bar.name(winner))}»</small>` : ''}</p>`;
        $('#cg-guess').textContent = 'لعبة جديدة'; $('#cg-guess').onclick = () => { URL.revokeObjectURL(src); again(); };
      };
      $('#cg-guess').onclick = () => {
        if (!bar.teams) return done(null);
        $('#cg-card').innerHTML = `<p class="muted">أي فريق عرف الصورة؟</p><div class="ct-quiz-teams" style="--n:${Math.min(bar.teams.length, 4)}">${bar.teams.map((x, k) => `<button type="button" class="ct-qteam" style="--tc:${tone(k)}" data-w="${k}"><bdi>${esc(x.name)}</bdi></button>`).join('')}</div>`;
        $$('[data-w]').forEach(b => { b.onclick = () => { bar.give(3, Number(b.dataset.w)); done(Number(b.dataset.w)); }; });
      };
      const one = () => {
        if (shown >= order.length) return done(null);
        if (!pool.length) pool.push(...K.shuffle(all));
        head(`الأحجية — كُشف ${shown} من ${order.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`);
        askCard($('#cg-card'), pool.shift(), right => {
          if (right) { reveal(order[shown]); shown += 1; if (bar.teams) bar.give(1); FX().play('flip'); }
          if (bar.teams) bar.next();
          one();
        });
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- the list shown in «الألعاب التعليمية»
  const icon = {
    bubbles: '<circle cx="8" cy="14" r="4.5"/><circle cx="16.5" cy="8" r="3.2"/><circle cx="17" cy="17" r="2.2"/><path d="M6.5 12.5a2 2 0 0 1 2-1.5"/>',
    cars: '<path d="M3.5 15.5v-3l3-4h9l4 4h1.5a1.5 1.5 0 0 1 1.5 1.5v1.5z"/><circle cx="8" cy="16.5" r="2"/><circle cx="17" cy="16.5" r="2"/>',
    tug: '<path d="M2.5 12h19"/><circle cx="4.5" cy="8" r="1.8"/><circle cx="19.5" cy="8" r="1.8"/><path d="M4.5 10v5l-2 4M19.5 10v5l2 4M12 10v4"/>',
    fish: '<path d="M3 12c3-4 8-5 12-3l4-3v12l-4-3c-4 2-9 1-12-3z"/><circle cx="8" cy="11" r=".8"/>',
    climb: '<path d="M2.5 20l7-12 3 4 3-6 6 14z"/><path d="M15.5 6V3l3 1.5-3 1.5"/>',
    millionaire: '<circle cx="12" cy="12" r="8.5"/><path d="M14.5 8.5h-3.5a2 2 0 0 0 0 4h2a2 2 0 0 1 0 4H9.5M12 6.5v11"/>',
    word: '<rect x="2.5" y="8" width="4.5" height="6" rx="1"/><rect x="9.75" y="8" width="4.5" height="6" rx="1"/><rect x="17" y="8" width="4.5" height="6" rx="1"/><path d="M4 17.5h1.5M11.25 17.5h1.5M18.5 17.5h1.5"/>',
    moles: '<path d="M3 18h18"/><path d="M7 18v-5a5 5 0 0 1 10 0v5"/><circle cx="10" cy="12" r=".8"/><circle cx="14" cy="12" r=".8"/><path d="M11 15h2"/>',
    domino: '<rect x="3" y="6" width="11" height="6" rx="1.2"/><rect x="10" y="12" width="11" height="6" rx="1.2"/><path d="M8.5 6v6M15.5 12v6"/>',
    puzzle: '<path d="M4 4h7v3a2 2 0 1 0 4 0V4h5v7h-3a2 2 0 1 0 0 4h3v5h-7v-3a2 2 0 1 0-4 0v3H4z"/>',
  };
  const play = {};
  const again = k => () => play[k](K);
  const GAMES = [
    ['bubbles', 'فقاعات الإجابة', 'فقاعات تصعد في البحر بالإجابات؛ افقع الفقاعة الصحيحة', () => floating('bubbles', 'فقاعات الإجابة', again('bubbles'))],
    ['cars', 'سباق السيارات', 'لكل فريق سيارة، وكل إجابة صحيحة تقدّمها نحو خط النهاية', () => cars(again('cars'))],
    ['tug', 'شد الحبل', 'فريقان يتناوبان، وكل إجابة صحيحة تسحب الحبل نحو الفريق', () => tug(again('tug'))],
    ['fish', 'صيد الأسماك', 'أسماك تسبح بالكلمات؛ اصطد السمكة التي تجيب عن السؤال', () => floating('fish', 'صيد الأسماك', again('fish'))],
    ['climb', 'تسلق الجبل', 'لكل فريق متسلق، وكل إجابة صحيحة ترفعه نحو القمة', () => climb(again('climb'))],
    ['millionaire', 'المليونير', 'أسئلة من السهل إلى الصعب بجوائز نقاط، ووسائل مساعدة', () => millionaire(again('millionaire'))],
    ['word', 'الكلمة السرية', 'كلمة مخفية والتلميح سؤالها؛ المس الحروف لتكشفها', () => secretWord(again('word'))],
    ['moles', 'ضرب الخلد', 'تطلع الخلود من الحفر بالإجابات؛ اضرب صاحب الإجابة الصحيحة', () => floating('moles', 'ضرب الخلد', again('moles'))],
    ['domino', 'الدومينو', 'قطع فيها إجابة وسؤال؛ صِلها لتكمل السلسلة', () => domino(again('domino'))],
    ['puzzle', 'الأحجية', 'صورة مغطاة بقطع، وكل إجابة صحيحة تكشف قطعة', () => puzzle(again('puzzle'))],
  ];
  GAMES.forEach(([k, , , fn]) => { play[k] = kit => { K = kit; clearAll(); return fn(); }; });
  window.ClassGames = {play, list: GAMES.map(([k, , hint]) => [k, hint, icon[k]])};
  if (window.ClassTools) GAMES.forEach(([k, name]) => { window.ClassTools.GAMES[k] = name; });
})();
