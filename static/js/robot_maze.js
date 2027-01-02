// روبوت المتاهة: the grade's levels, the code editor, and the maze drawn from what the student's Python did.
// The code runs in robot_worker.js (Pyodide); it sends back the events (lines with their variables, moves, turns,
// prints, paints) and this page plays them, all at once or a line at a time.
(() => {
  const root = document.getElementById('rb');
  if (!root) return;
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const KEY = {grade: 'robot-grade-v1', done: 'robot-done-v1', code: 'robot-code-v1'};
  const load = (k, d) => { try { return JSON.parse(localStorage.getItem(k)) ?? d; } catch (_) { return d; } };
  const keep = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* private mode */ } };
  const reduce = matchMedia('(prefers-reduced-motion: reduce)').matches;
  const CELL = 56;
  const COLORS = {red: '#D9534F', yellow: '#F2C14E', green: '#3BA55C', blue: '#3B7DD8', orange: '#EE8A3A', purple: '#8E5CC6',
    white: '#FFFFFF', black: '#222222', pink: '#E78AB4', brown: '#8B5A2B', gray: '#9A9A9A'};
  // a short description of each command, for the chips under the code
  const CMD = {move: 'move()', turn_right: 'turn_right()', turn_left: 'turn_left()', wall_ahead: 'wall_ahead()', wall_right: 'wall_right()',
    wall_left: 'wall_left()', at_flag: 'at_flag()', where: 'where()', pen_down: 'pen_down()', pen_up: 'pen_up()',
    paint: 'paint(r, c, "yellow")', on_key: 'on_key("Up", move)'};

  let data = null, grade = null, level = null, worker = null, ready = false, waiting = null;
  let done = new Set(load(KEY.done, [])), codes = load(KEY.code, {});
  let play = null;  // the run being shown: {runs, k (run), i (event), state, timer, stepping}

  // ---------------------------------------------------------------- the levels of a grade
  async function start() {
    try { data = await (await fetch(root.dataset.levels)).json(); } catch (_) { $('rb-path').textContent = 'تعذّر تحميل المراحل. حدّث الصفحة.'; return; }
    route();
    addEventListener('hashchange', route);
  }
  // #robot-m2 opens a grade, #robot-m2-7 its seventh level (a link the teacher can send)
  function route() {
    const want = location.hash.match(/^#robot-(m[123])(?:-(\d+))?$/);
    if (want && level && location.hash === `#robot-${grade.id}-${grade.levels.indexOf(level) + 1}`) return;
    grade = data.grades.find(g => g.id === (want ? want[1] : load(KEY.grade, 'm1'))) || data.grades[0];
    const lv = want && want[2] && grade.levels[Number(want[2]) - 1];
    if (lv) openLevel(lv);
    else { stop(); level = null; $('rb-level').classList.add('hidden'); $('rb-home').classList.remove('hidden'); drawHome(); }
  }
  function drawHome() {
    $('rb-tabs').innerHTML = data.grades.map(g => `<button type="button" role="tab" class="rb-tab${g === grade ? ' on' : ''}" aria-selected="${g === grade}" data-g="${g.id}">${esc(g.name)}</button>`).join('');
    $('rb-unit').textContent = `${grade.unit}: ${grade.levels.length} مراحل، كل مرحلة على درس من الكتاب.`;
    $('rb-path').innerHTML = grade.levels.map((lv, i) => `<button type="button" class="rb-lv${done.has(lv.id) ? ' done' : ''}" data-lv="${i}">
        <span class="rb-n">المرحلة ${i + 1}${done.has(lv.id) ? ' <b class="rb-ok">✓ خلّصتها</b>' : ''}</span>
        <b>${esc(lv.title)}</b><code dir="ltr">${esc(lv.concept)}</code><small>${esc(lv.lesson)}</small></button>`).join('');
    const n = grade.levels.filter(lv => done.has(lv.id)).length;
    $('rb-note').textContent = n ? `خلّصت ${n} من ${grade.levels.length}. التقدم محفوظ في هذا المتصفح.` : 'التقدم ينحفظ في هذا المتصفح.';
    root.querySelectorAll('[data-g]').forEach(b => { b.onclick = () => { grade = data.grades.find(g => g.id === b.dataset.g); keep(KEY.grade, grade.id); drawHome(); }; });
    root.querySelectorAll('[data-lv]').forEach(b => { b.onclick = () => openLevel(grade.levels[Number(b.dataset.lv)]); });
  }

  // ---------------------------------------------------------------- a level
  const rich = s => esc(s).replace(/`([^`]+)`/g, '<code dir="ltr">$1</code>').replace(/\*\*([^*]+)\*\*/g, '<b>$1</b>');
  function openLevel(lv) {
    stop();
    level = lv;
    const i = grade.levels.indexOf(lv);
    history.replaceState(null, '', `#robot-${grade.id}-${i + 1}`);
    $('rb-home').classList.add('hidden'); $('rb-level').classList.remove('hidden');
    $('rb-title').textContent = `${grade.name} · المرحلة ${i + 1}: ${lv.title}`;
    $('rb-lesson').textContent = lv.lesson;
    $('rb-task').innerHTML = rich(lv.task);
    $('rb-hint').innerHTML = rich(lv.hint); $('rb-hint').classList.add('hidden');
    $('rb-mazes').textContent = lv.mazes.length > 1 ? `الكود بيتجرب في ${lv.mazes.length} متاهات، وهذي الأولى.` : '';
    const cmds = lv.commands.map(c => CMD[c]).concat(['print()'], lv.inputs ? ['input()'] : []);
    $('rb-cmds').innerHTML = cmds.map(c => `<button type="button" data-ins="${esc(c)}">${esc(c)}</button>`).join('');
    root.querySelectorAll('[data-ins]').forEach(b => { b.onclick = () => insert(b.dataset.ins); });
    $('rb-in-f').classList.toggle('hidden', !lv.inputs);
    $('rb-in').value = (lv.inputs || []).join('، ');
    $('rb-keys').classList.toggle('hidden', lv.goal !== 'keys');
    setCode(codes[lv.id] ?? lv.starter);
    resetBoard();
    bootWorker();
    window.scrollTo({top: root.getBoundingClientRect().top + scrollY - 80, behavior: reduce ? 'auto' : 'smooth'});
  }
  $('rb-back').onclick = () => { stop(); level = null; history.replaceState(null, '', '#robot'); $('rb-level').classList.add('hidden'); $('rb-home').classList.remove('hidden'); drawHome(); };
  $('rb-hint-b').onclick = () => $('rb-hint').classList.toggle('hidden');
  $('rb-orig').onclick = () => { setCode(level.starter); save(); resetBoard(); };
  $('rb-reset').onclick = () => { stop(); resetBoard(); };

  // ---------------------------------------------------------------- the editor: a textarea over its coloured copy
  const src = $('rb-src');
  const KW = /\b(for|in|while|if|elif|else|def|return|break|continue|and|or|not|import|from|True|False|None|pass)\b/;
  function colour(text) {
    return text.split('\n').map(line => {
      let out = '', rest = line;
      const re = /(#.*$)|("(?:[^"\\]|\\.)*"?|'(?:[^'\\]|\\.)*'?)|(\b\d+(?:\.\d+)?\b)|(\b[A-Za-z_]\w*\b)/;
      while (rest) {
        const m = rest.match(re);
        if (!m) { out += esc(rest); break; }
        out += esc(rest.slice(0, m.index));
        const w = m[0];
        if (m[1]) out += `<span class="c">${esc(w)}</span>`;
        else if (m[2]) out += `<span class="s">${esc(w)}</span>`;
        else if (m[3]) out += `<span class="n">${esc(w)}</span>`;
        else if (KW.test(w) && w.match(KW)[0] === w) out += `<span class="k">${esc(w)}</span>`;
        else if (CMD[w] || ['print', 'input', 'range', 'len', 'int', 'str', 'round'].includes(w)) out += `<span class="f">${esc(w)}</span>`;
        else out += esc(w);
        rest = rest.slice(m.index + w.length);
      }
      return `<span class="ln">${out}</span>`;
    }).join('\n') + '\n';
  }
  function paintCode() {
    $('rb-hl').innerHTML = colour(src.value);
    const n = src.value.split('\n').length;
    $('rb-code').style.setProperty('--lines', n);
    $('rb-hl').style.setProperty('--gut', String(n).length);
  }
  function setCode(t) { src.value = t; paintCode(); }
  const save = () => { codes[level.id] = src.value; keep(KEY.code, codes); };
  src.addEventListener('input', () => { paintCode(); save(); if (play) { stop(); resetBoard(); } });
  src.addEventListener('scroll', () => { $('rb-hl').scrollTop = src.scrollTop; $('rb-hl').scrollLeft = src.scrollLeft; placeCur(); });
  src.addEventListener('keydown', e => {
    const {selectionStart: a, selectionEnd: b, value: v} = src;
    if (e.key === 'Tab' && !e.shiftKey) { e.preventDefault(); src.setRangeText('    ', a, b, 'end'); src.dispatchEvent(new Event('input')); }
    else if (e.key === 'Enter') {  // keep the line's indent, and one more after «:»
      const line = v.slice(v.lastIndexOf('\n', a - 1) + 1, a);
      let pad = line.match(/^ */)[0];
      if (/:\s*(#.*)?$/.test(line)) pad += '    ';
      e.preventDefault(); src.setRangeText('\n' + pad, a, b, 'end'); src.dispatchEvent(new Event('input'));
    } else if (e.key === 'Backspace' && a === b && a > 0) {  // a whole indent at once
      const line = v.slice(v.lastIndexOf('\n', a - 1) + 1, a);
      if (line.length && /^ +$/.test(line) && line.length % 4 === 0) { e.preventDefault(); src.setRangeText('', a - 4, a, 'end'); src.dispatchEvent(new Event('input')); }
    }
  });
  function insert(t) {
    const {selectionStart: a, selectionEnd: b, value: v} = src;
    const lineStart = v.lastIndexOf('\n', a - 1) + 1;
    const before = v.slice(lineStart, a);
    const pre = before.trim() ? '\n' + before.match(/^ */)[0] : '';
    src.focus(); src.setRangeText(pre + t, a, b, 'end'); src.dispatchEvent(new Event('input'));
  }
  // the line being run, or the one with the mistake
  let curLine = 0, curBad = false;
  function placeCur() {
    const bar = $('rb-cur');
    if (!curLine) { bar.classList.add('hidden'); $('rb-pos').textContent = ''; return; }
    const lh = parseFloat(getComputedStyle(src).lineHeight), top = parseFloat(getComputedStyle(src).paddingTop);
    bar.style.top = `${top + (curLine - 1) * lh - src.scrollTop}px`; bar.style.height = `${lh}px`;
    bar.classList.toggle('bad', curBad); bar.classList.remove('hidden');
    $('rb-pos').textContent = `السطر ${curLine} من ${src.value.split('\n').length}`;
  }
  function mark(n, bad = false) { curLine = n; curBad = bad; placeCur(); }

  // ---------------------------------------------------------------- the maze
  function sceneOf(rows) {  // a level's maze before any code ran (the same reading as robot_world.parse)
    const grid = [], flags = [], marks = []; let r0 = 0, c0 = 0;
    rows.forEach((row, r) => { grid.push([...row].map((ch, c) => { if (ch === 'S') { r0 = r; c0 = c; } if (ch === 'F') flags.push([r, c]); if (ch === 'o') marks.push([r, c]); return ch === '#' ? 1 : 0; })); });
    return {grid, r: r0, c: c0, d: {N: 0, E: 1, S: 2, W: 3}[level.dir || 'E'] ?? 1, flags, marks};
  }
  function fresh(scene) {
    return {grid: scene.grid.map(r => [...r]), r: scene.r, c: scene.c, d: scene.d, flags: scene.flags, marks: scene.marks,
      trail: new Set(), painted: {}, crash: null, vars: {}, out: []};
  }
  let view = null;
  function draw(st) {
    const H = st.grid.length, W = st.grid[0].length;
    const cells = [];
    st.grid.forEach((row, r) => row.forEach((v, c) => {
      const k = `${r},${c}`;
      const fill = st.painted[k] ? COLORS[st.painted[k]] : v ? 'var(--rb-wall)' : 'var(--rb-floor)';
      cells.push(`<rect x="${c * CELL + 2}" y="${r * CELL + 2}" width="${CELL - 4}" height="${CELL - 4}" rx="9" fill="${fill}"${st.trail.has(k) ? ' class="tr"' : ''}/>`);
    }));
    const targets = (level.goal === 'paint' ? (level.paint || []).map(p => [p[0], p[1], COLORS[p[2]]]) : st.marks.map(m => [m[0], m[1], '#F2C14E']))
      .map(([r, c, col]) => `<rect x="${c * CELL + 7}" y="${r * CELL + 7}" width="${CELL - 14}" height="${CELL - 14}" rx="6" fill="none" stroke="${col}" stroke-width="3" stroke-dasharray="6 5" opacity=".9"/>`);
    const flags = st.flags.map(([r, c]) => `<g transform="translate(${c * CELL + 14},${r * CELL + 8})"><path d="M8 4v40" stroke="#fff" stroke-width="4" stroke-linecap="round"/><path d="M10 6h22l-6 8 6 8H10z" fill="#F2C14E"/></g>`);
    const crash = st.crash ? `<g transform="translate(${st.crash[1] * CELL + CELL / 2},${st.crash[0] * CELL + CELL / 2})"><circle r="18" fill="#D9534F" opacity=".85"/><path d="M-7-7l14 14M7-7l-14 14" stroke="#fff" stroke-width="4" stroke-linecap="round"/></g>` : '';
    const coords = level.maze_var || level.goal === 'paint' || level.flag_var
      ? st.grid[0].map((_, c) => `<text x="${c * CELL + CELL / 2}" y="-6" class="rb-ax">${c}</text>`).join('') + st.grid.map((_, r) => `<text x="-10" y="${r * CELL + CELL / 2 + 5}" class="rb-ax">${r}</text>`).join('')
      : '';
    const pad = coords ? 22 : 0, key = `${W}x${H}:${pad}`;
    let svg = $('rb-board').querySelector('svg');
    if (!svg || svg.dataset.k !== key) {  // the robot stays the same element, so its moves and turns slide
      $('rb-board').innerHTML = `<svg data-k="${key}" viewBox="${-pad} ${-pad} ${W * CELL + pad} ${H * CELL + pad}" style="aspect-ratio:${W * CELL + pad}/${H * CELL + pad}" role="img">
        <g class="rb-st"></g><g class="rb-bot"><rect x="-19" y="-15" width="38" height="32" rx="9" fill="#F6F4EF"/><rect x="-10" y="-24" width="20" height="11" rx="4" fill="#F6F4EF"/>
        <circle cx="-7" cy="0" r="4.5" fill="#1F3A32"/><circle cx="7" cy="0" r="4.5" fill="#1F3A32"/><path d="M-6 9h12" stroke="#1F3A32" stroke-width="3" stroke-linecap="round"/>
        <path d="M0-34l-7 8h14z" fill="#F2C14E"/></g></svg>`;
      svg = $('rb-board').querySelector('svg');
      lastRot = null;
    }
    svg.querySelector('.rb-st').innerHTML = coords + cells.join('') + targets.join('') + flags.join('') + crash;
    svg.setAttribute('aria-label', `المتاهة: الروبوت في الصف ${st.r} والعمود ${st.c}`);
    let rot = st.d * 90;
    if (lastRot !== null) { while (rot - lastRot > 180) rot -= 360; while (lastRot - rot > 180) rot += 360; }
    lastRot = rot;
    svg.querySelector('.rb-bot').style.transform = `translate(${st.c * CELL + CELL / 2}px,${st.r * CELL + CELL / 2}px) rotate(${rot}deg)`;
  }
  function resetBoard() {
    curLine = 0; placeCur(); lastRot = null;
    view = fresh(sceneOf(level.mazes[0]));
    draw(view);
    $('rb-vlist').textContent = 'تطلع هنا وأنت تمشي خطوة خطوة'; $('rb-vlist').className = 'muted';
    $('rb-out').classList.add('hidden'); $('rb-outp').textContent = '';
    msg('');
    $('rb-step').textContent = 'خطوة خطوة';
  }
  function showVars(v) {
    const e = Object.entries(v || {});
    $('rb-vlist').className = '';
    $('rb-vlist').innerHTML = e.length ? e.map(([k, x]) => `<code dir="ltr">${esc(k)} = ${esc(x)}</code>`).join(' ') : '<span class="muted">ما فيه متغيرات للحين</span>';
  }
  function apply(st, ev) {
    if (ev.t === 'move') { st.r = ev.r; st.c = ev.c; }
    else if (ev.t === 'turn') st.d = ev.d;
    else if (ev.t === 'draw') st.trail.add(`${ev.r},${ev.c}`);
    else if (ev.t === 'paint') st.painted[`${ev.r},${ev.c}`] = ev.color;
    else if (ev.t === 'crash') st.crash = [ev.r, ev.c];
    else if (ev.t === 'print') { st.out.push(ev.s); $('rb-out').classList.remove('hidden'); $('rb-outp').textContent = st.out.join('\n'); }
    else if (ev.t === 'maze') { st.grid = ev.grid.map(r => [...r]); st.flags = ev.flags; }
    else if (ev.t === 'line') { st.vars = ev.vars; mark(ev.n); showVars(ev.vars); }
  }
  let lastRot = null;  // a turn takes the short way round (270° to 0° would spin back the long way)
  const drawSmooth = draw;

  function msg(text, kind = '') {
    const m = $('rb-msg');
    m.className = `rb-msg ${kind}${text ? '' : ' hidden'}`;
    m.innerHTML = text;
  }

  // ---------------------------------------------------------------- running
  function bootWorker() {
    if (worker) return;
    try { worker = new Worker(root.dataset.worker, {type: 'module'}); }
    catch (_) { msg('هذا المتصفح ما يقدر يشغّل بايثون. جرّب متصفح أحدث.', 'bad'); return; }
    worker.onmessage = ({data: m}) => {
      if (m.type === 'ready') { ready = true; if (waiting) { const w = waiting; waiting = null; w(); } else msg(''); }
      else if (m.type === 'fail') msg('تعذّر تجهيز بايثون في هذا المتصفح. حدّث الصفحة وجرّب مرة ثانية.', 'bad');
      else if (m.type === 'result' && pending && m.id === pending.id) { clearTimeout(pending.timer); const p = pending; pending = null; p.resolve(m.res); }
      else if (m.type === 'key' && pending && m.id === pending.id) { clearTimeout(pending.timer); const p = pending; pending = null; p.resolve(m.res); }
    };
    worker.onerror = () => msg('تعذّر تجهيز بايثون في هذا المتصفح. حدّث الصفحة وجرّب مرة ثانية.', 'bad');
  }
  let pending = null, seq = 0;
  function ask(body) {
    return new Promise(resolve => {
      const send = () => {
        const id = ++seq;
        pending = {id, resolve, timer: setTimeout(() => {  // a loop Python could not stop on its own
          pending = null; worker.terminate(); worker = null; ready = false; bootWorker();
          resolve({ok: false, runs: [], msg: 'البرنامج طوّل كثير ووقّفناه. يمكن فيه حلقة ما تنتهي؟'});
        }, 12000)};
        worker.postMessage({...body, id});
      };
      if (ready) send();
      else { msg('<span class="spinner"></span> نجهّز بايثون في المتصفح… أول مرة بس، وتاخذ ثواني.'); waiting = send; }
    });
  }
  const inputs = () => $('rb-in').value.split(/[،,]/).map(s => s.trim()).filter(Boolean);

  async function runCode(stepping) {
    stop();
    save();
    const btn = stepping ? $('rb-step') : $('rb-run');
    btn.disabled = true;
    msg('');
    const res = await ask({type: 'run', code: src.value, level, inputs: inputs()});
    btn.disabled = false;
    msg('');
    if (!res.runs || !res.runs.length) { msg(esc(res.msg || 'صار خطأ.'), 'bad'); return; }
    play = {res, runs: res.runs, k: 0, i: 0, stepping, timer: null};
    startRun(0);
    const last = res.runs[res.runs.length - 1];
    if (last.status === 'long') {  // a loop that never ends: no point playing its thousands of lines, show where it got to
      play.k = res.runs.length - 1; view = fresh(last.scene);
      for (const ev of last.events) if (ev.t !== 'print' || view.out.length < 50) apply(view, ev);
      draw(view); verdict(); return;
    }
    if (stepping) { $('rb-step').textContent = 'الخطوة التالية'; stepOnce(); } else tick();
  }
  function startRun(k) {
    play.k = k; play.i = 0;
    const run = play.runs[k];
    view = fresh(run.scene); lastRot = null;
    $('rb-out').classList.add('hidden'); $('rb-outp').textContent = '';
    draw(view);
    $('rb-mazes').textContent = level.mazes.length > 1 ? `المتاهة ${k + 1} من ${level.mazes.length}` : '';
  }
  // the next line run, with what the robot did before it
  function stepOnce() {
    const run = play.runs[play.k];
    while (play.i < run.events.length) {
      const ev = run.events[play.i++];
      apply(view, ev);
      if (ev.t === 'line') { drawSmooth(view); return true; }
    }
    drawSmooth(view);
    return finishRun();
  }
  function tick() {
    if (!play) return;
    const more = stepOnce();
    const many = play && play.runs[play.k].events.length > 300;  // a long program plays faster
    if (more && play) play.timer = setTimeout(tick, reduce ? 60 : many ? 70 : 280);
  }
  // the end of one maze: the next maze, or the verdict
  function finishRun() {
    const run = play.runs[play.k];
    if (run.ok && play.k + 1 < play.runs.length) {
      msg(`✓ المتاهة ${play.k + 1} نجحت. نجرب المتاهة ${play.k + 2}…`, 'ok');
      const k = play.k + 1;
      if (play.stepping) { startRun(k); return true; }
      play.timer = setTimeout(() => { if (play) { startRun(k); tick(); } }, reduce ? 200 : 900);
      return false;
    }
    verdict();
    return false;
  }
  function verdict() {
    const res = play.res, run = play.runs[play.k];
    $('rb-step').textContent = 'خطوة خطوة';
    if (res.ok) {
      mark(0);
      win();
    } else if (run.status === 'keys') {
      mark(0);
      msg('الكود جاهز. الحين حرك الروبوت بالأسهم في لوحة المفاتيح، أو بالأزرار تحت المتاهة.', 'ok');
      $('rb-board').focus();
      play.keys = true;
    } else {
      const where = run.line ? ` <span class="rb-line">(السطر ${run.line})</span>` : '';
      mark(run.line || 0, true);
      msg(`${esc(run.msg)}${where}${res.msg && play.runs.length > 1 ? `<br><small>${esc(res.msg)}</small>` : ''}`, 'bad');
      play = null;
    }
  }
  function win() {
    done.add(level.id); keep(KEY.done, [...done]);
    const i = grade.levels.indexOf(level), next = grade.levels[i + 1];
    msg(`أحسنت! وصلت 🎉${level.mazes.length > 1 ? ` ونجح الكود في كل المتاهات (${level.mazes.length}).` : ''}
      ${next ? ' <button type="button" class="btn sm" id="rb-next">المرحلة التالية</button>' : ' <b>خلّصت كل مراحل الصف!</b>'}`, 'ok');
    const b = $('rb-next');
    if (b) b.onclick = () => openLevel(next);
    play = null;
  }
  function stop() {
    if (play && play.timer) clearTimeout(play.timer);
    play = null;
  }
  $('rb-run').onclick = () => runCode(false);
  $('rb-step').onclick = () => {
    if (play && play.stepping && !play.keys) { stepOnce(); return; }
    runCode(true);
  };

  // the keys the student's on_key() set
  async function press(k) {
    if (!play || !play.keys || pending) return;
    const res = await ask({type: 'key', key: k});
    for (const ev of res.events || []) apply(view, ev);
    drawSmooth(view);
    if (res.status === 'error') { msg(esc(res.msg), 'bad'); play = null; return; }
    if (res.ok) win();
  }
  document.addEventListener('keydown', e => {
    if (!level || level.goal !== 'keys' || !play || !play.keys || e.target === src) return;
    const k = {ArrowUp: 'Up', ArrowDown: 'Down', ArrowLeft: 'Left', ArrowRight: 'Right', ' ': 'space'}[e.key];
    if (k) { e.preventDefault(); press(k); }
  });
  root.querySelectorAll('[data-key]').forEach(b => { b.onclick = () => press(b.dataset.key); });

  start();
})();
