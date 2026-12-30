(() => {
  const TOOL = 'study_timer';
  const K = {state: 'st-state-v1', log: 'st-log-v1', settings: 'st-settings-v1', header: 'st-header-v1', alerted: 'st-alerted'};
  const C = window.StudyCore;
  const $ = id => document.getElementById(id);
  if (!C || !$('st-timer')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SIGNED_IN = $('st-timer').dataset.signedIn === '1';
  const MAX_LOG = 500;
  const read = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k) || 'null'); return v ?? d; } catch (_) { return d; } };
  const write = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (_) { /* storage full or off */ } };

  let settings = C.settings(read(K.settings, {}));
  let prefs = {sound: true, volume: 70, ...(read(K.settings, {})?.prefs || {})};
  let state = C.restore(read(K.state, null), settings);
  let store = normalizeStore(read(K.log, null));  // {items: [...], deleted: [ids]}
  let scope = 'today', logo = null, owner = false;

  function normalizeStore(v) {
    const items = Array.isArray(v?.items) ? v.items : Array.isArray(v) ? v : [];
    return {items: items.filter(e => e && C.KIND[e.kind] && e.id && e.seconds > 0).slice(-MAX_LOG),
      deleted: Array.isArray(v?.deleted) ? v.deleted.slice(-MAX_LOG) : []};
  }
  const saveState = () => write(K.state, state);
  const saveSettings = () => write(K.settings, {...settings, prefs});

  // ===================== sound (Web Audio, no files) =====================
  let ctx = null, scheduled = [], scheduledFor = null;
  function audio() {
    if (!ctx) { const A = window.AudioContext || window.webkitAudioContext; if (!A) return null; ctx = new A(); }
    if (ctx.state === 'suspended') ctx.resume().catch(() => {});
    return ctx;
  }
  // a short chime: rising notes after focus, falling after a break
  function chime(at, phase) {
    if (!ctx || !prefs.sound) return [];
    const notes = phase === 'focus' ? [660, 880, 1100] : [1100, 880, 660];
    const vol = Math.max(0, Math.min(1, prefs.volume / 100)) * 0.35;
    const nodes = [];
    for (let rep = 0; rep < 2; rep++) notes.forEach((f, i) => {
      const t = at + rep * 0.9 + i * 0.2, o = ctx.createOscillator(), g = ctx.createGain();
      o.type = 'sine'; o.frequency.value = f;
      g.gain.setValueAtTime(0.0001, t); g.gain.exponentialRampToValueAtTime(vol || 0.0001, t + 0.02); g.gain.exponentialRampToValueAtTime(0.0001, t + 0.38);
      o.connect(g).connect(ctx.destination); o.start(t); o.stop(t + 0.4);
      nodes.push(o);
    });
    return nodes;
  }
  function cancelSound() { scheduled.forEach(o => { try { o.stop(); } catch (_) { /* already stopped */ } }); scheduled = []; scheduledFor = null; }
  // the chime is queued in the audio clock for the exact end time, so it sounds on time even in a background tab
  function scheduleSound() {
    cancelSound();
    if (!owner || state.status !== 'running' || !ctx || !prefs.sound) return;
    // a context created by this click starts "suspended" and resumes a moment later
    if (ctx.state !== 'running') { const at = state.endAt; ctx.resume().then(() => { if (state.endAt === at && scheduledFor === null) scheduleSound(); }).catch(() => {}); return; }
    scheduled = chime(ctx.currentTime + Math.max(0, (state.endAt - Date.now()) / 1000), state.phase);
    scheduledFor = state.endAt;
  }

  // ===================== timer =====================
  const PHASE_TEXT = C.KIND;
  const NEXT_TEXT = {focus: 'جلسة التركيز', short: 'الاستراحة القصيرة', long: 'الاستراحة الطويلة'};
  const baseTitle = document.title;
  let titleFlash = null;

  function render() {
    const now = Date.now(), rem = C.remaining(state, now);
    const dial = $('st-dial');
    dial.dataset.phase = state.phase; dial.dataset.status = state.status;
    $('st-time').textContent = C.clock(rem);
    $('st-phase-label').textContent = PHASE_TEXT[state.phase];
    $('st-progress').setAttribute('stroke-dashoffset', String(Math.round(1000 * (1 - rem / state.duration))));
    const topic = state.phase === 'focus' ? (state.status === 'idle' ? $('st-topic').value.trim() : state.topic) : '';
    $('st-sub').textContent = state.status === 'running' ? (topic || 'العدّ جارٍ') : state.status === 'paused' ? 'متوقف مؤقتًا' :
      state.startedAt ? 'متوقف' : 'جاهز للبدء';
    $('st-start').classList.toggle('hidden', state.status !== 'idle');
    $('st-pause').classList.toggle('hidden', state.status !== 'running');
    $('st-resume').classList.toggle('hidden', state.status !== 'paused');
    $('st-reset').disabled = state.status === 'idle' && !state.startedAt;
    document.querySelectorAll('[data-st-phase]').forEach(b => {
      const on = b.dataset.stPhase === state.phase;
      b.classList.toggle('active', on); b.setAttribute('aria-selected', on);
      b.disabled = state.status !== 'idle' && !on;
    });
    const done = state.phase === 'long' ? settings.every : state.cycle % settings.every;
    $('st-cycle').innerHTML = Array.from({length: settings.every}, (_, i) =>
      `<span class="${i < done ? 'on' : ''}${state.phase === 'focus' && i === done ? ' cur' : ''}" title="جلسة تركيز ${i + 1}"></span>`).join('') +
      `<em>${state.phase === 'focus' ? `جلسة التركيز ${done + 1} من ${settings.every}` : `أنجزت ${done} من ${settings.every}`}</em>`;
    $('st-on-topic').textContent = state.status === 'idle' ? topic : '';
    if (!titleFlash) document.title = state.status === 'idle' ? baseTitle : `${C.clock(rem)} · ${PHASE_TEXT[state.phase]}${state.status === 'paused' ? ' (متوقف)' : ''}`;
  }

  function commit(next, {schedule = false} = {}) {
    state = next;
    saveState();
    if (schedule) scheduleSound(); else if (state.status !== 'running') cancelSound();
    render();
  }

  function tick() {
    const r = C.tick(state, Date.now(), settings);
    if (!r.ended.length) { render(); return; }
    const playedFor = scheduledFor;
    addEntries(r.entries);
    const wasOwner = owner;
    commit(r.state, {schedule: wasOwner && r.state.status === 'running'});
    const last = r.ended[r.ended.length - 1];
    alertEnd(last, playedFor !== null && r.ended.some(e => e.at === playedFor));
  }

  function alertEnd(ended, soundPlayed) {
    const id = `${ended.phase}${ended.at}`;
    // one chime per ending across tabs: only the first tab to see it plays one if none was queued
    if (!soundPlayed && read(K.alerted, '') !== id && ctx && ctx.state === 'running') { write(K.alerted, id); chime(ctx.currentTime + 0.05, ended.phase); }
    else write(K.alerted, id);
    const nextName = NEXT_TEXT[state.phase];
    $('st-alert-title').textContent = ended.phase === 'focus' ? 'أحسنت! انتهت جلسة التركيز' : 'انتهت الاستراحة';
    $('st-alert-text').textContent = state.status === 'running' ? ` بدأت ${nextName} تلقائيًا.` : ` الجلسة التالية: ${nextName} (${minutesText(Math.round(state.duration / 60000))}).`;
    $('st-alert-go').classList.toggle('hidden', state.status !== 'idle');
    $('st-alert-go').textContent = `ابدأ ${nextName}`;
    $('st-alert').classList.remove('hidden');
    $('st-timer').classList.remove('st-flash'); void $('st-timer').offsetWidth; $('st-timer').classList.add('st-flash');
    $('st-announce').textContent = $('st-alert-title').textContent + '.' + $('st-alert-text').textContent;
    flashTitle(ended.phase === 'focus' ? '⏰ انتهت جلسة التركيز' : '⏰ انتهت الاستراحة');
  }
  const minutesText = n => (n === 1 ? 'دقيقة واحدة' : n === 2 ? 'دقيقتان' : n >= 3 && n <= 10 ? `${n} دقائق` : `${n} دقيقة`);
  function flashTitle(msg) {
    stopFlash();
    let on = false;
    titleFlash = setInterval(() => { on = !on; document.title = on ? msg : baseTitle; }, 1000);
    document.title = msg;
  }
  function stopFlash() { if (titleFlash) { clearInterval(titleFlash); titleFlash = null; } }
  function dismissAlert() { $('st-alert').classList.add('hidden'); $('st-timer').classList.remove('st-flash'); stopFlash(); render(); }
  document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') setTimeout(stopFlash, 4000); tick(); });
  addEventListener('focus', tick);
  setInterval(tick, 250);

  const topicNow = () => $('st-topic').value.trim().slice(0, 80);
  function act(fn) { owner = true; audio(); dismissAlert(); fn(); }
  $('st-start').onclick = () => act(() => commit(C.start(state, Date.now(), topicNow()), {schedule: true}));
  $('st-pause').onclick = () => act(() => commit(C.pause(state, Date.now())));
  $('st-resume').onclick = () => act(() => commit(C.resume(state, Date.now(), topicNow()), {schedule: true}));
  $('st-reset').onclick = () => act(() => commit(C.reset(state, settings)));
  $('st-skip').onclick = () => act(() => {
    const r = C.skip(state, Date.now(), settings);
    addEntries(r.entries);
    commit(r.state);
    $('st-announce').textContent = `انتقلت إلى ${NEXT_TEXT[state.phase]}.`;
  });
  $('st-new-cycle').onclick = () => act(() => { if (state.status === 'idle' || confirm('إيقاف الجلسة الحالية دون تسجيلها وبدء دورة جديدة؟')) commit({...C.create(settings), topic: state.topic}); });
  $('st-alert-go').onclick = () => $('st-start').click();
  $('st-alert-close').onclick = dismissAlert;
  document.querySelectorAll('[data-st-phase]').forEach(b => b.onclick = () => {
    if (state.status !== 'idle' || b.dataset.stPhase === state.phase) return;
    act(() => commit(C.choose(state, b.dataset.stPhase, settings)));
  });
  $('st-topic').addEventListener('input', () => {
    if (state.status !== 'idle' && state.phase === 'focus') { state = {...state, topic: topicNow()}; saveState(); }
    render();
  });

  // ===================== settings =====================
  function syncSettingsUI() {
    ['focus', 'short', 'long', 'every'].forEach(k => {
      const inp = document.querySelector(`[data-st-set="${k}"]`);
      if (document.activeElement !== inp) inp.value = settings[k];
      inp.classList.remove('invalid');
    });
    document.querySelectorAll('[data-st-preset]').forEach(b => b.classList.toggle('active', settings[b.dataset.stPreset] === +b.dataset.min));
    $('st-auto').checked = settings.auto;
    $('st-sound').checked = prefs.sound;
    $('st-volume').value = prefs.volume;
    $('st-volume').disabled = $('st-test-sound').disabled = !prefs.sound;
  }
  function setSettings(patch) {
    settings = C.settings({...settings, ...patch});
    saveSettings();
    if (state.status === 'idle' && state.startedAt === null) commit(C.applySettings(state, settings)); else render();
    syncSettingsUI();
  }
  document.querySelectorAll('[data-st-preset]').forEach(b => b.onclick = () => setSettings({[b.dataset.stPreset]: +b.dataset.min}));
  document.querySelectorAll('[data-st-set]').forEach(inp => {
    inp.addEventListener('input', () => {
      const k = inp.dataset.stSet, [lo, hi] = C.LIMITS[k];
      const raw = inp.value.trim().replace(/[٠-٩]/g, c => '٠١٢٣٤٥٦٧٨٩'.indexOf(c));
      const n = Number(raw);
      const okv = raw !== '' && Number.isInteger(n) && n >= lo && n <= hi;
      inp.classList.toggle('invalid', !okv && raw !== '');
      $('st-set-err').textContent = okv || raw === '' ? '' : `أدخل عددًا صحيحًا بين ${lo} و${hi}.`;
      if (okv) setSettings({[k]: n});
    });
    inp.addEventListener('blur', () => { $('st-set-err').textContent = ''; syncSettingsUI(); });
  });
  $('st-auto').onchange = () => setSettings({auto: $('st-auto').checked});
  $('st-sound').onchange = () => { prefs.sound = $('st-sound').checked; saveSettings(); syncSettingsUI(); if (prefs.sound) { audio(); scheduleSound(); } else cancelSound(); };
  $('st-volume').oninput = () => { prefs.volume = +$('st-volume').value; saveSettings(); };
  $('st-volume').onchange = () => scheduleSound();
  $('st-test-sound').onclick = () => { const c = audio(); if (c) chime(c.currentTime + 0.05, 'focus'); };

  // ===================== log =====================
  const today = () => C.stamp(Date.now()).date;
  const visible = () => store.items.filter(e => scope === 'all' || e.date === today()).sort((a, b) => a.end - b.end);
  function addEntries(list) {
    if (!list.length) return;
    store = normalizeStore(read(K.log, store));  // another tab may have written meanwhile
    const have = new Set(store.items.map(e => e.id)), gone = new Set(store.deleted);
    list.forEach(e => { if (!have.has(e.id) && !gone.has(e.id)) store.items.push(e); });
    store.items = store.items.slice(-MAX_LOG);
    write(K.log, store);
    renderLog();
    pushAccount();
  }
  function removeEntries(ids) {
    const set = new Set(ids);
    store.items = store.items.filter(e => !set.has(e.id));
    store.deleted = [...store.deleted, ...ids].slice(-MAX_LOG);
    write(K.log, store);
    renderLog();
    pushAccount();
  }
  // today's sessions laid on one line by their real times
  function drawLine(list) {
    const wrap = $('st-tl-wrap');
    const items = scope === 'today' ? list.filter(e => e.start && e.end > e.start) : [];
    wrap.classList.toggle('hidden', !items.length);
    if (!items.length) return;
    const a = Math.min(...items.map(e => e.start)), b = Math.max(...items.map(e => e.end));
    const from = Math.floor(a / 3600000) * 3600000, to = Math.max(Math.ceil(b / 3600000) * 3600000, from + 3600000), span = to - from;
    const pc = v => ((v - from) / span * 100).toFixed(3);
    $('st-tl').innerHTML = items.map(e => `<i class="k-${e.kind === 'focus' ? 'focus' : 'break'}${e.status === 'partial' ? ' part' : ''}" style="inset-inline-start:${pc(e.start)}%;width:${((e.end - e.start) / span * 100).toFixed(3)}%" title="${esc(e.start_time)}–${esc(e.end_time)} ${esc(e.topic || C.KIND[e.kind])}">${e.kind === 'focus' && (e.end - e.start) / span > .08 ? esc(e.topic || '') : ''}</i>`).join('');
    const hours = [];
    for (let h = from; h <= to; h += 3600000) hours.push(h);
    const step = Math.ceil(hours.length / 7);
    $('st-tl-axis').innerHTML = hours.filter((_, i) => i % step === 0).map(h => { const d = new Date(h), hh = d.getHours();
      return `<span style="inset-inline-start:${pc(h)}%">${hh % 12 || 12}:00 ${hh < 12 ? 'ص' : 'م'}</span>`; }).join('');
  }
  function renderLog() {
    const list = visible(), s = C.summarize(list);
    $('st-total-min').textContent = String(C.minutes(s.focus_seconds)).replace(/\.0$/, '');
    $('st-total-text').textContent = s.focus_seconds ? C.durationText(s.focus_seconds) : '—';
    $('st-total-focus').textContent = s.focus_sessions;
    $('st-total-done').textContent = s.focus_sessions ? `المكتملة ${s.focus_done}` : '';
    $('st-total-breaks').textContent = s.break_sessions;
    $('st-total-break-time').textContent = s.break_sessions ? C.durationText(s.break_seconds) : '';
    $('st-total-topics').textContent = s.topics.length;
    $('st-top-topic').textContent = s.topics[0] ? `الأكثر: ${s.topics[0].topic}` : '';
    $('st-topic-bars').innerHTML = s.topics.slice(0, 6).map(t => `<div class="st-bar"><span class="st-bar-name">${esc(t.topic)}</span>
      <span class="st-bar-track"><i style="width:${t.share}%"></i></span><span class="st-bar-val">${C.durationText(t.seconds)} · ${t.share}%</span></div>`).join('');
    drawLine(list);
    const showDate = scope === 'all';
    $('st-rows').innerHTML = list.slice().reverse().map(e => `<tr class="${e.kind !== 'focus' ? 'brk' : ''}${e.status === 'partial' ? ' part' : ''}">
      <td class="st-when">${showDate ? `<small>${esc(e.date)}</small> ` : ''}${esc(e.start_time)}–${esc(e.end_time)}</td>
      <td class="st-t">${e.kind === 'focus' ? esc(e.topic || 'بدون موضوع') : '—'}</td>
      <td><span class="st-kind k-${e.kind}">${C.KIND[e.kind]}</span></td>
      <td class="st-dur">${C.durationText(e.seconds)}</td>
      <td>${e.status === 'partial' ? '<span class="muted">مُختصرة</span>' : 'مكتملة'}</td>
      <td><button type="button" class="icon-x" data-del="${esc(e.id)}" aria-label="حذف هذا السجل">×</button></td></tr>`).join('');
    $('st-empty').classList.toggle('hidden', list.length > 0);
    $('st-clear').disabled = !list.length;
    $('st-export-note').textContent = `يُصدَّر السجل المعروض: ${scope === 'all' ? 'كل السجل' : 'جلسات اليوم'} (${list.length} ${list.length === 1 ? 'جلسة' : 'جلسات'}).`;
    const topics = [...new Set(store.items.filter(e => e.topic).sort((a, b) => b.end - a.end).map(e => e.topic))].slice(0, 12);
    $('st-topics').innerHTML = topics.map(t => `<option value="${esc(t)}"></option>`).join('');
  }
  $('st-rows').addEventListener('click', e => {
    const b = e.target.closest('[data-del]');
    if (b) removeEntries([b.dataset.del]);
  });
  $('st-clear').onclick = () => {
    const list = visible();
    if (list.length && confirm(`حذف ${list.length} من سجلات ${scope === 'all' ? 'كل السجل' : 'اليوم'}؟`)) removeEntries(list.map(e => e.id));
  };
  document.querySelectorAll('[data-st-scope]').forEach(b => b.onclick = () => {
    scope = b.dataset.stScope;
    document.querySelectorAll('[data-st-scope]').forEach(x => { const on = x === b; x.classList.toggle('active', on); x.setAttribute('aria-selected', on); });
    renderLog();
  });

  // ===================== account copy of the log (signed-in users) =====================
  let pushTimer = null, accountReady = false;
  function merge(a, b) {
    const deleted = [...new Set([...(a.deleted || []), ...(b.deleted || [])])].slice(-MAX_LOG), gone = new Set(deleted);
    const byId = new Map();
    [...a.items, ...b.items].forEach(e => { if (!gone.has(e.id)) byId.set(e.id, e); });
    return {items: [...byId.values()].sort((x, y) => x.end - y.end).slice(-MAX_LOG), deleted};
  }
  async function loadAccount() {
    if (!SIGNED_IN) return;
    try {
      const res = await fetch(`/profile/tool-data/${TOOL}`);
      if (!res.ok) return;
      const body = await res.json();
      store = merge(store, normalizeStore(body?.data));
      write(K.log, store);
      accountReady = true;
      renderLog();
      $('st-sync').textContent = 'السجل محفوظ في حسابك';
      pushAccount();
    } catch (_) { $('st-sync').textContent = 'تعذر الوصول إلى حسابك؛ السجل محفوظ في هذا المتصفح.'; }
  }
  function pushAccount() {
    if (!SIGNED_IN || !accountReady) return;
    clearTimeout(pushTimer);
    pushTimer = setTimeout(async () => {
      try {
        const res = await fetch(`/profile/tool-data/${TOOL}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({data: store})});
        $('st-sync').textContent = res.ok ? 'حُفظ السجل في حسابك' : 'تعذر حفظ السجل في حسابك؛ هو محفوظ في هذا المتصفح.';
      } catch (_) { $('st-sync').textContent = 'تعذر حفظ السجل في حسابك؛ هو محفوظ في هذا المتصفح.'; }
    }, 600);
  }

  // ===================== other tabs =====================
  addEventListener('storage', e => {
    if (e.key === K.state) { state = C.restore(read(K.state, null), settings); owner = false; cancelSound(); render(); }
    else if (e.key === K.log) { store = normalizeStore(read(K.log, null)); renderLog(); }
    else if (e.key === K.settings) { settings = C.settings(read(K.settings, {})); prefs = {...prefs, ...(read(K.settings, {})?.prefs || {})}; syncSettingsUI(); render(); }
  });

  // ===================== header, logo & export =====================
  const HEADER = ['name', 'organization', 'title', 'note'];
  const savedHeader = read(K.header, {});
  HEADER.forEach(k => {
    const inp = $('st-' + k);
    if (savedHeader[k] && !inp.value) inp.value = savedHeader[k];
    inp.addEventListener('input', () => write(K.header, Object.fromEntries(HEADER.map(x => [x, $('st-' + x).value]))));
  });
  $('st-logo-btn').onclick = () => $('st-logo').click();
  $('st-logo').onchange = () => {
    const f = $('st-logo').files[0];
    if (!f) return;
    if (f.size > 5 * 1048576) return alert('حجم الشعار يجب ألا يتجاوز 5 ميجابايت');
    const r = new FileReader();
    r.onload = () => setLogo(r.result);
    r.readAsDataURL(f);
  };
  $('st-logo-clear').onclick = () => { $('st-logo').value = ''; setLogo(null); };
  function setLogo(v) {
    logo = v;
    if (v) $('st-logo-preview').src = v;
    $('st-logo-preview').classList.toggle('hidden', !v);
    $('st-logo-clear').classList.toggle('hidden', !v);
  }
  document.addEventListener('profile:logo', e => { if (!logo) setLogo(e.detail); });

  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) btn.innerHTML = btn.dataset.html;
  }
  function exportBody() {
    const list = visible();
    if (!list.length) return null;
    const header = Object.fromEntries(HEADER.map(k => [k, $('st-' + k).value.trim()]));
    header.scope = scope === 'all' ? '' : `اليوم ${today()}`;
    return {entries: list, settings, header, logo, title: header.title || header.name || (scope === 'all' ? 'كل السجل' : `اليوم ${today()}`)};
  }
  // quick preview before downloading (workflow.js); the log already saves itself, so no separate draft
  (window.WORK_TOOLS = window.WORK_TOOLS || []).push({id: TOOL, draft: false, formats: ['pdf', 'xlsx'], collect: exportBody});
  document.querySelectorAll('[data-st-export]').forEach(btn => btn.onclick = async () => {
    const fmtName = btn.dataset.stExport;
    $('st-error').innerHTML = '';
    const payload = exportBody();
    if (!payload) { $('st-error').innerHTML = '<div class="alert error">السجل المعروض فارغ: أكمل جلسة واحدة على الأقل قبل التصدير.</div>'; return; }
    busy(btn, true, 'جارٍ التجهيز...');
    try {
      const res = await fetch(`/tools/${TOOL}/export/${fmtName}`, {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(payload)});
      if (!res.ok) throw new Error((await res.json().catch(() => ({}))).detail || 'تعذر تجهيز الملف');
      const blob = await res.blob();
      const name = (res.headers.get('Content-Disposition') || '').match(/filename="([^"]+)"/)?.[1] || `study-log.${fmtName}`;
      const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(blob), download: name});
      document.body.appendChild(a);
      a.click();
      a.remove();
      setTimeout(() => URL.revokeObjectURL(a.href), 4000);
    } catch (err) { $('st-error').innerHTML = `<div class="alert error">${esc(err.message)}</div>`; }
    finally { busy(btn, false); }
  });

  $('st-topic').value = state.topic || '';
  syncSettingsUI();
  tick();
  renderLog();
  window.onToolOpen(TOOL, loadAccount);
})();
