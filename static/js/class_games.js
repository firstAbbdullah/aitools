// صفوفي › الألعاب التعليمية: touch games for a smart board (or the teacher's device on a projector).
// class_tools.js opens them with ClassGames.play[name](kit); the kit gives its helpers (the box, the bank, the teams).
// Every game takes its questions from the grade's bank or from a list the teacher types («السؤال = الإجابة»).
(() => {
  const LET = ['أ', 'ب', 'ج', 'د', 'هـ', 'و'];
  let K;  // the kit of the game being played
  const $ = s => K.$(s), $$ = s => K.$$(s), esc = s => K.esc(s);
  const pick = a => a[Math.floor(Math.random() * a.length)];
  const qWord = n => n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : `${n} ${n <= 10 ? 'أسئلة' : 'سؤالًا'}`;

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
    picker = await K.bankPicker($('#cg-bank'), have);
    if (!picker.ready) { $('#cg-src').value = 'list'; $('#cg-src').onchange(); }
    have();
    $('#cg-play').onclick = () => {
      const n = Math.max(min, Math.min(maxCount, Number($('#cg-count').value) || count));
      start(K.shuffle(items()).slice(0, n), items());
    };
  }
  const shortAnswers = it => it.a.length <= 24 && it.opts.every(o => o.length <= 30);

  // ---------------------------------------------------------------- the teams, whose turn it is, and their points
  function scoreBar(el, {hint = 'الدور على الفريق المحدَّد؛ اضغط فريقًا لتعطيه الدور.', onPick = null} = {}) {
    const t = K.loadTeams();
    if (!t) { el.innerHTML = ''; return {teams: null, turn: 0, give() {}, next() {}, name: () => ''}; }
    let turn = 0;
    const draw = () => {
      el.innerHTML = `<div class="ct-quiz-teams" style="--n:${Math.min(t.teams.length, 4)}">${t.teams.map((x, k) => `<button type="button" class="ct-qteam${k === turn ? ' turn' : ''}" style="--tc:var(--${K.TONES[k % 4]})" data-k="${k}"><bdi>${esc(x.name)}</bdi> <b>${x.score}</b></button>`).join('')}<small class="muted">${esc(hint)}</small></div>`;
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
  function askCard(el, it, done, {wait = 1100} = {}) {
    el.innerHTML = `<div class="ct-q-text cg-q"><bdi>${esc(it.q)}</bdi></div>
      <ol class="ct-choices${it.opts.length === 2 ? ' tf' : ''}">${it.opts.map((o, k) => `<li style="--tc:var(--${K.TONES[k % 4]})" data-k="${k}"><button type="button" class="ct-choice"><span>${LET[k] || ''}</span><bdi>${esc(o)}</bdi></button></li>`).join('')}</ol>
      <div class="ct-verdict" aria-live="polite"></div>`;
    let over = false;
    el.querySelectorAll('.ct-choices li').forEach(li => {
      li.querySelector('button').onclick = () => {
        if (over) return; over = true;
        const right = it.opts[Number(li.dataset.k)] === it.a;
        el.querySelectorAll('.ct-choices li').forEach(x => {
          x.querySelector('button').disabled = true;
          x.classList.add(it.opts[Number(x.dataset.k)] === it.a ? 'right' : x === li ? 'wrong' : 'dim');
        });
        const v = el.querySelector('.ct-verdict');
        v.textContent = right ? 'إجابة صحيحة!' : 'إجابة خاطئة';
        v.className = 'ct-verdict ' + (right ? 'yes' : 'no');
        setTimeout(() => done(right), wait);
      };
    });
    return {hide(k) { const li = el.querySelector(`.ct-choices li[data-k="${k}"]`); if (li) li.classList.add('gone'); }};
  }
  const stage = (head, body) => `<div class="ct-stage" id="ct-stage"><div class="row between ct-stage-head"><b id="cg-head" aria-live="polite">${head}</b><div class="row">${K.fullBtn()}</div></div>${body}</div>`;
  const bindFull = () => K.bindFull($('#ct-stage'));
  const again = fn => () => fn(K);

  // ---------------------------------------------------------------- 1. فقاعات الإجابة، 4. صيد الأسماك، 8. ضرب الخلد
  // answers float on the screen; touch the one that answers the question at the top
  function floating(mode, name, again) {
    return setup({title: '', test: shortAnswers, count: 8, min: 1, start: qs => {
      let i = 0, rights = 0, timers = [];
      const clear = () => { timers.forEach(t => clearTimeout(t) || clearInterval(t)); timers = []; };
      K.setStop(clear);
      K.box().innerHTML = stage('', `<div class="cg-ask" id="cg-ask"></div><div class="cg-field cg-${mode}" id="cg-field"></div><div id="cg-teams"></div>`);
      bindFull();
      const bar = scoreBar($('#cg-teams'));
      const one = () => {
        clear();
        const it = qs[i];
        $('#cg-head').textContent = `${name} — سؤال ${i + 1} من ${qs.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`;
        $('#cg-ask').innerHTML = `<bdi>${esc(it.q)}</bdi>`;
        const field = $('#cg-field');
        field.innerHTML = '';
        let done = false;
        const hit = (el, word) => {
          if (done || el.classList.contains('bad')) return;
          if (word === it.a) {
            done = true; el.classList.add('good'); rights += 1;
            if (bar.teams) bar.give(1);
            setTimeout(() => { if (bar.teams) bar.next(); i += 1; if (i < qs.length) one(); else K.results(`انتهت ${name}`, `أحسنتم! ${rights} من ${qs.length}`, again); }, 1000);
          } else el.classList.add('bad');
        };
        const opts = it.opts.length >= 3 ? it.opts : [...it.opts];
        if (mode === 'moles') {
          // nine holes; a mole with a word pops up in one, then goes down
          field.innerHTML = Array.from({length: 9}, (_, k) => `<div class="cg-hole" data-h="${k}"><button type="button" class="cg-mole" tabindex="-1"><bdi></bdi></button></div>`).join('');
          const up = () => {
            if (done) return;
            const free = [...field.querySelectorAll('.cg-hole')].filter(h => !h.classList.contains('up'));
            if (!free.length) return;
            const h = pick(free), word = Math.random() < 0.4 ? it.a : pick(opts);
            const m = h.querySelector('.cg-mole');
            m.classList.remove('good', 'bad'); m.querySelector('bdi').textContent = word; m.tabIndex = 0;
            m.onclick = () => hit(m, word);
            h.classList.add('up');
            timers.push(setTimeout(() => { if (!m.classList.contains('good')) { h.classList.remove('up'); m.tabIndex = -1; } }, 2200));
          };
          up(); timers.push(setInterval(up, 900));
          return;
        }
        // bubbles rise from the bottom; fish swim across; each word comes back until it is touched
        const words = K.shuffle([...opts, ...(opts.length < 4 ? opts : [])]);
        words.forEach((word, k) => {
          const b = document.createElement('button');
          b.type = 'button';
          b.className = mode === 'bubbles' ? 'cg-bubble' : 'cg-fish';
          b.style.setProperty('--tc', `var(--${K.TONES[k % 4]})`);
          b.innerHTML = `<bdi>${esc(word)}</bdi>`;
          if (mode === 'bubbles') { b.style.left = `${4 + (k * 88 / words.length) + Math.random() * 4}%`; b.style.animationDuration = `${7 + Math.random() * 4}s`; b.style.animationDelay = `${-Math.random() * 6}s`; }
          else { b.style.top = `${6 + (k * 80 / words.length)}%`; b.style.animationDuration = `${8 + Math.random() * 5}s`; b.style.animationDelay = `${-Math.random() * 8}s`; if (k % 2) b.classList.add('back'); }
          b.onclick = () => hit(b, word);
          field.appendChild(b);
        });
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 2. سباق السيارات، 5. تسلق الجبل
  function race(mode, name, again) {
    if (!needTeams()) return;
    return setup({title: '', count: 20, maxCount: 60, extra: `<label class="field">طول ${mode === 'cars' ? 'المسار' : 'الجبل'}<select id="cg-len">${[4, 5, 6, 8, 10].map(n => `<option${n === 5 ? ' selected' : ''}>${n}</option>`).join('')}</select></label>`, start: (qs, all) => {
      const len = Number($('#cg-len').value);
      const pos = K.loadTeams().teams.map(() => 0);
      let i = 0;
      const pool = [...qs];
      K.box().innerHTML = stage('', `<div class="cg-track cg-${mode}" id="cg-track"></div><div id="cg-card"></div><div id="cg-teams"></div>`);
      bindFull();
      const bar = scoreBar($('#cg-teams'));
      bar.onTurn = () => head();
      const car = tone => `<svg viewBox="0 0 64 32" width="64" height="32" aria-hidden="true"><path d="M6 22v-6l8-8h24l10 8h8a4 4 0 0 1 4 4v2z" fill="var(--${tone})"/><path d="M17 10h9v6h-14zM29 10h8l7 6H29z" fill="#fff" opacity=".85"/><circle cx="17" cy="24" r="5" fill="#222"/><circle cx="47" cy="24" r="5" fill="#222"/><circle cx="17" cy="24" r="2" fill="#ccc"/><circle cx="47" cy="24" r="2" fill="#ccc"/></svg>`;
      const climber = tone => `<svg viewBox="0 0 32 40" width="30" height="38" aria-hidden="true"><circle cx="16" cy="7" r="5" fill="var(--${tone})"/><path d="M16 12v14M16 16l-8 6M16 16l8-6M16 26l-6 10M16 26l6 10" stroke="var(--${tone})" stroke-width="3.2" stroke-linecap="round" fill="none"/></svg>`;
      const drawTrack = () => {
        const t = K.loadTeams().teams;
        $('#cg-track').innerHTML = mode === 'cars'
          ? t.map((x, k) => `<div class="cg-lane" style="--tc:var(--${K.TONES[k % 4]})"><span class="cg-lane-name"><bdi>${esc(x.name)}</bdi></span><div class="cg-road" style="--len:${len}"><span class="cg-car" style="--p:${pos[k]}">${car(K.TONES[k % 4])}</span><span class="cg-finish" aria-hidden="true"></span></div></div>`).join('')
          : `<div class="cg-mountain" style="--len:${len};--n:${t.length}"><svg class="cg-peak" viewBox="0 0 100 60" preserveAspectRatio="none" aria-hidden="true"><path d="M0 60L38 8l10 10 8-14 44 56z" fill="color-mix(in srgb,var(--fourth) 18%,var(--paper))"/><path d="M50 4l6 8-6-2-5 4z" fill="#fff"/></svg>${t.map((x, k) => `<div class="cg-rope" style="--tc:var(--${K.TONES[k % 4]})"><span class="cg-flag" aria-hidden="true">⛳</span><span class="cg-climber" style="--p:${pos[k]}">${climber(K.TONES[k % 4])}</span><span class="cg-rope-name"><bdi>${esc(x.name)}</bdi> <b>${pos[k]}/${len}</b></span></div>`).join('')}</div>`;
      };
      const head = () => { $('#cg-head').textContent = `${name} — الدور: ${bar.name()}`; };
      const one = () => {
        if (!pool.length) pool.push(...K.shuffle(all));
        const it = pool.shift();
        drawTrack(); head();
        askCard($('#cg-card'), it, right => {
          if (right) { pos[bar.turn] += 1; bar.give(1); }
          drawTrack();
          if (pos[bar.turn] >= len) {
            const who = bar.name();
            setTimeout(() => K.results(`فاز «${who}»!`, '', again, 'سباق جديد'), 1200);
            return;
          }
          bar.next(); i += 1; one();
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
      let p = 0, side = 0;  // p < 0 toward A (right), p > 0 toward B (left)
      const pool = [...qs];
      const teams = K.loadTeams();
      K.box().innerHTML = stage('', `<div class="cg-tug" id="cg-tug"></div><div id="cg-card"></div>`);
      bindFull();
      const who = () => side === 0 ? A : B;
      const draw = () => {
        const x = teams.teams;
        $('#cg-tug').innerHTML = `<div class="cg-tug-side" style="--tc:var(--${K.TONES[A % 4]})"><bdi>${esc(x[A].name)}</bdi></div>
          <div class="cg-tug-rope" style="--len:${len};--p:${p}"><span class="cg-tug-line"></span><span class="cg-tug-mid" aria-hidden="true"></span><span class="cg-tug-knot" aria-hidden="true"></span></div>
          <div class="cg-tug-side" style="--tc:var(--${K.TONES[B % 4]})"><bdi>${esc(x[B].name)}</bdi></div>`;
        $('#cg-head').textContent = `شد الحبل — الدور: ${x[who()].name}`;
      };
      const one = () => {
        if (!pool.length) pool.push(...K.shuffle(all));
        draw();
        askCard($('#cg-card'), pool.shift(), right => {
          if (right) { p += side === 0 ? -1 : 1; teams.teams[who()].score += 1; K.saveTeams(teams); }
          draw();
          if (Math.abs(p) >= len) { const w = teams.teams[p < 0 ? A : B].name; setTimeout(() => K.results(`فاز «${w}» بشد الحبل!`, '', again, 'جولة جديدة'), 1200); return; }
          side = 1 - side; one();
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
      K.box().innerHTML = stage('', `<div class="cg-mil"><div class="cg-mil-main"><div class="cg-life" id="cg-life"></div><div id="cg-card"></div><div class="ct-end-row"><button type="button" class="btn ghost" id="cg-quit">انسحب واحتفظ بالجائزة</button></div></div><ol class="cg-ladder" id="cg-ladder" reversed></ol></div>`);
      bindFull();
      const fmt = n => n.toLocaleString('ar-SA-u-nu-latn');
      const won = () => i ? prizes[i - 1] : 0;
      const ladder = () => {
        $('#cg-ladder').innerHTML = prizes.map((n, k) => ({n, k})).reverse().map(({n, k}) => `<li class="${k === i ? 'now' : k < i ? 'done' : ''}${safe.includes(k) ? ' safe' : ''}"><span>${k + 1}</span><b>${fmt(n)}</b></li>`).join('');
      };
      const life = card => {
        $('#cg-life').innerHTML = `<button type="button" class="cg-life-btn" id="cg-half"${used.half ? ' disabled' : ''}>حذف إجابتين</button><button type="button" class="cg-life-btn" id="cg-friend"${used.friend ? ' disabled' : ''}>اسأل زميلك</button><button type="button" class="cg-life-btn" id="cg-swap"${used.swap || !spare.length ? ' disabled' : ''}>تبديل السؤال</button><span class="cg-life-out" id="cg-life-out" aria-live="polite"></span>`;
        $('#cg-half').onclick = () => {
          used.half = true; $('#cg-half').disabled = true;
          const it = qs[i];
          K.shuffle(it.opts.map((o, k) => k).filter(k => it.opts[k] !== it.a)).slice(0, Math.max(1, it.opts.length - 2)).forEach(k => card.hide(k));
        };
        $('#cg-friend').onclick = () => {
          used.friend = true; $('#cg-friend').disabled = true;
          const r = K.roster;
          $('#cg-life-out').textContent = r.length ? `اسأل: ${pick(r).name}` : 'اسأل زميلك بجانبك';
        };
        $('#cg-swap').onclick = () => { used.swap = true; qs[i] = spare.shift(); one(); };
      };
      const end = (title, sub) => K.results(title, sub, again, 'لعبة جديدة');
      $('#cg-quit').onclick = () => end(`انسحبت بجائزة ${fmt(won())} نقطة`, `انسحبت بجائزة ${fmt(won())} نقطة`);
      const one = () => {
        ladder();
        $('#cg-head').textContent = `المليونير — سؤال ${i + 1} من ${qs.length} على ${fmt(prizes[i])} نقطة`;
        const card = askCard($('#cg-card'), qs[i], right => {
          if (!right) {
            const kept = safe.filter(k => k < i).map(k => prizes[k]).pop() || 0;
            return end(`انتهت اللعبة — الجائزة ${fmt(kept)} نقطة`, `الجائزة ${fmt(kept)} نقطة`);
          }
          i += 1;
          if (i >= qs.length) { ladder(); return end(`مبروك! ربحت ${fmt(prizes[qs.length - 1])} نقطة`, `مبروك! ${fmt(prizes[qs.length - 1])} نقطة`); }
          one();
        }, {wait: 1500});
        life(card);
      };
      one();
    }});
  }

  // ---------------------------------------------------------------- 7. الكلمة السرية
  const LETTERS = 'ا ب ت ث ج ح خ د ذ ر ز س ش ص ض ط ظ ع غ ف ق ك ل م ن ه و ي ء ة ى أ إ آ ؤ ئ'.split(' ');
  const norm = c => ({'أ': 'ا', 'إ': 'ا', 'آ': 'ا', 'ى': 'ي', 'ة': 'ه', 'ؤ': 'و', 'ئ': 'ي'}[c] || c);
  const isWord = it => /^[\u0621-\u064A ]{2,16}$/.test(it.a.replace(/[\u064B-\u0652]/g, '')) && it.a.replace(/ /g, '').length >= 2;
  function secretWord(again) {
    return setup({title: '', count: 6, maxCount: 20, test: isWord, hint: 'الكلمة هي إجابة السؤال؛ الطلاب يلمسون الحروف، ولكل كلمة ست محاولات خاطئة.', start: qs => {
      let i = 0, solved = 0;
      K.box().innerHTML = stage('', `<div class="cg-hint" id="cg-hint"></div><div class="cg-word" id="cg-word" aria-live="polite"></div><div class="cg-lives" id="cg-lives"></div><div class="cg-keys" id="cg-keys"></div><div class="ct-end-row"><button type="button" class="btn secondary hidden" id="cg-next">الكلمة التالية ←</button></div><div id="cg-teams"></div>`);
      bindFull();
      const bar = scoreBar($('#cg-teams'), {hint: 'اضغط الفريق الذي حلّ الكلمة (+2).', onPick: k => bar.give(2, k)});
      const one = () => {
        const it = qs[i], word = it.a.replace(/[\u064B-\u0652]/g, '');
        const need = new Set([...word].filter(c => c !== ' ').map(norm));
        const got = new Set();
        let wrong = 0;
        $('#cg-head').textContent = `الكلمة السرية — ${i + 1} من ${qs.length}`;
        $('#cg-hint').innerHTML = `<small>التلميح</small><bdi>${esc(it.q)}</bdi>`;
        $('#cg-next').classList.add('hidden');
        const draw = (reveal) => {
          $('#cg-word').innerHTML = [...word].map(c => c === ' ' ? '<span class="gap"></span>' : `<span class="${got.has(norm(c)) || reveal ? 'on' : ''}">${got.has(norm(c)) || reveal ? esc(c) : ''}</span>`).join('');
          $('#cg-lives').innerHTML = Array.from({length: 6}, (_, k) => `<span class="${k < wrong ? 'lost' : ''}" aria-hidden="true">♥</span>`).join('') + `<span class="sr-only">باقي ${6 - wrong} محاولات</span>`;
        };
        const over = win => {
          $$('#cg-keys button').forEach(b => { b.disabled = true; });
          draw(true);
          $('#cg-word').classList.add(win ? 'win' : 'lose');
          if (win) solved += 1;
          $('#cg-next').textContent = i + 1 < qs.length ? 'الكلمة التالية ←' : 'النتيجة';
          $('#cg-next').classList.remove('hidden');
        };
        $('#cg-word').className = 'cg-word';
        $('#cg-keys').innerHTML = LETTERS.map(c => `<button type="button" data-c="${c}">${c}</button>`).join('');
        $$('#cg-keys button').forEach(b => {
          b.onclick = () => {
            b.disabled = true;
            const c = norm(b.dataset.c);
            if (need.has(c)) { got.add(c); b.classList.add('good'); $$('#cg-keys button').forEach(x => { if (norm(x.dataset.c) === c) x.disabled = true; }); }
            else { wrong += 1; b.classList.add('bad'); }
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
      K.box().innerHTML = stage('', `<div class="cg-chain" id="cg-chain"></div><p class="muted cg-chain-hint">المس القطعة التي تبدأ بإجابة السؤال الأخير:</p><div class="cg-tray" id="cg-tray"></div><div id="cg-teams"></div>`);
      bindFull();
      const bar = scoreBar($('#cg-teams'));
      const tray = K.shuffle(tiles);
      const tile = (left, right, cls = '') => `<span class="cg-tile ${cls}"><span class="cg-tile-a"><bdi>${esc(left)}</bdi></span><span class="cg-tile-q"><bdi>${esc(right)}</bdi></span></span>`;
      const draw = () => {
        $('#cg-chain').innerHTML = tile('البداية', qs[0].q, 'start') + tiles.slice(0, at).map(t => tile(t.a, t.q, 'placed')).join('');
        $('#cg-tray').innerHTML = tray.filter(t => t.k >= at).map(t => `<button type="button" class="cg-tile-btn" data-k="${t.k}">${tile(t.a, t.q)}</button>`).join('');
        $('#cg-head').textContent = `الدومينو — ${at} من ${qs.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`;
        $$('#cg-tray [data-k]').forEach(b => {
          b.onclick = () => {
            tries += 1;
            if (Number(b.dataset.k) === at) {
              at += 1; if (bar.teams) bar.give(1);
              draw();
              $('#cg-chain').lastElementChild?.scrollIntoView({block: 'nearest', inline: 'nearest'});
              if (at >= qs.length) setTimeout(() => K.results('اكتملت سلسلة الدومينو', `أحسنتم! ${tries} محاولة`, again), 1100);
            } else {
              b.classList.add('bad'); setTimeout(() => { b.classList.remove('bad'); if (bar.teams) { bar.next(); draw(); } }, 700);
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
      K.box().innerHTML = stage('', `<div class="cg-puzzle"><div class="cg-pic" style="--n:${n}"><img src="${src}" alt=""><div class="cg-covers">${Array.from({length: n * n}, (_, k) => `<span data-c="${k}" style="--tc:var(--${K.TONES[(Math.floor(k / n) + k) % 4]})">${k + 1}</span>`).join('')}</div></div><div class="cg-puzzle-side"><div id="cg-card"></div><div class="ct-end-row"><button type="button" class="btn secondary" id="cg-guess">عرفوا الصورة!</button></div></div></div><div id="cg-teams"></div>`);
      bindFull();
      K.setStop(() => URL.revokeObjectURL(src));
      const bar = scoreBar($('#cg-teams'));
      const reveal = k => { const c = $(`.cg-covers [data-c="${k}"]`); if (c) c.classList.add('off'); };
      const finish = winner => {
        order.forEach(reveal);
        $('#cg-card').innerHTML = `<p class="ct-picked">${label ? `الصورة: <bdi>${esc(label)}</bdi>` : 'كُشفت الصورة'}${winner != null ? `<br><small>3 نقاط لـ«${esc(bar.name(winner))}»</small>` : ''}</p>`;
        $('#cg-guess').textContent = 'لعبة جديدة'; $('#cg-guess').onclick = () => { URL.revokeObjectURL(src); again(); };
      };
      $('#cg-guess').onclick = () => {
        if (!bar.teams) return finish(null);
        $('#cg-card').innerHTML = `<p class="muted">أي فريق عرف الصورة؟</p><div class="ct-quiz-teams" style="--n:${Math.min(bar.teams.length, 4)}">${bar.teams.map((x, k) => `<button type="button" class="ct-qteam" style="--tc:var(--${K.TONES[k % 4]})" data-w="${k}"><bdi>${esc(x.name)}</bdi></button>`).join('')}</div>`;
        $$('[data-w]').forEach(b => { b.onclick = () => { bar.give(3, Number(b.dataset.w)); finish(Number(b.dataset.w)); }; });
      };
      const one = () => {
        if (shown >= order.length) return finish(null);
        if (!pool.length) pool.push(...K.shuffle(all));
        $('#cg-head').textContent = `الأحجية — كُشف ${shown} من ${order.length}${bar.teams ? ` · الدور: ${bar.name()}` : ''}`;
        askCard($('#cg-card'), pool.shift(), right => {
          if (right) { reveal(order[shown]); shown += 1; if (bar.teams) bar.give(1); }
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
  const GAMES = [
    ['bubbles', 'فقاعات الإجابة', 'فقاعات تصعد بالإجابات؛ افقع الفقاعة الصحيحة قبل أن تختفي', () => floating('bubbles', 'فقاعات الإجابة', again(play.bubbles))],
    ['cars', 'سباق السيارات', 'لكل فريق سيارة، وكل إجابة صحيحة تقدّمها خطوة نحو خط النهاية', () => race('cars', 'سباق السيارات', again(play.cars))],
    ['tug', 'شد الحبل', 'فريقان يتناوبان، وكل إجابة صحيحة تسحب الحبل نحو الفريق', () => tug(again(play.tug))],
    ['fish', 'صيد الأسماك', 'أسماك تسبح بالكلمات؛ اصطد السمكة التي تجيب عن السؤال', () => floating('fish', 'صيد الأسماك', again(play.fish))],
    ['climb', 'تسلق الجبل', 'لكل فريق متسلق، وكل إجابة صحيحة ترفعه درجة نحو القمة', () => race('climb', 'تسلق الجبل', again(play.climb))],
    ['millionaire', 'المليونير', 'أسئلة من السهل إلى الصعب بجوائز نقاط، ووسائل مساعدة', () => millionaire(again(play.millionaire))],
    ['word', 'الكلمة السرية', 'كلمة مخفية والتلميح سؤالها؛ المس الحروف لتكشفها', () => secretWord(again(play.word))],
    ['moles', 'ضرب الخلد', 'تطلع الشخصيات من الحفر بالإجابات؛ اضرب صاحبة الإجابة الصحيحة', () => floating('moles', 'ضرب الخلد', again(play.moles))],
    ['domino', 'الدومينو', 'قطع فيها إجابة وسؤال؛ صِلها لتكمل السلسلة', () => domino(again(play.domino))],
    ['puzzle', 'الأحجية', 'صورة مغطاة بقطع، وكل إجابة صحيحة تكشف قطعة', () => puzzle(again(play.puzzle))],
  ];
  const play = {};
  GAMES.forEach(([k, , , fn]) => { play[k] = kit => { K = kit; return fn(); }; });
  window.ClassGames = {play, list: GAMES.map(([k, , hint]) => [k, hint, icon[k]])};
  if (window.ClassTools) GAMES.forEach(([k, name]) => { window.ClassTools.GAMES[k] = name; });
})();
