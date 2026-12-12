/* Study timer core: a small state machine with the clock passed in (`now`, ms since epoch).
 * The countdown is driven by an absolute end time (endAt), never by counting ticks, so a throttled
 * background tab, a sleeping laptop or a reload all show the right time on the next tick. When the tab
 * comes back after several phases have ended (with auto-start on), tick() replays each ending in order,
 * at the moment it really happened. Shared by the page and the Node tests. */
(function (root) {
  const MIN = 60000;
  const LIMITS = {focus: [1, 180], short: [1, 60], long: [1, 90], every: [2, 12]};
  const DEFAULTS = {focus: 25, short: 5, long: 15, every: 4, auto: false};
  const KIND = {focus: 'تركيز', short: 'استراحة قصيرة', long: 'استراحة طويلة'};
  const MIN_LOGGED = 60;  // a skipped session shorter than this (seconds) is not logged

  function clamp(v, [lo, hi], d) {
    const n = Math.round(Number(String(v ?? '').replace(/[٠-٩]/g, c => '٠١٢٣٤٥٦٧٨٩'.indexOf(c))));
    return Number.isFinite(n) && String(v ?? '').trim() !== '' ? Math.min(hi, Math.max(lo, n)) : d;
  }
  function settings(s) {
    s = s && typeof s === 'object' ? s : {};
    return {focus: clamp(s.focus, LIMITS.focus, DEFAULTS.focus), short: clamp(s.short, LIMITS.short, DEFAULTS.short),
      long: clamp(s.long, LIMITS.long, DEFAULTS.long), every: clamp(s.every, LIMITS.every, DEFAULTS.every), auto: !!s.auto};
  }
  const durationOf = (phase, st) => st[phase] * MIN;

  function create(st, phase = 'focus', cycle = 0) {
    const d = durationOf(phase, st);
    return {v: 1, phase, status: 'idle', duration: d, remaining: d, endAt: null, startedAt: null, cycle, topic: ''};
  }
  // which phase follows, and the focus count in the current cycle
  function next(phase, cycle, st) {
    if (phase !== 'focus') return {phase: 'focus', cycle: phase === 'long' ? 0 : cycle};
    const c = cycle + 1;
    return {phase: c % st.every === 0 ? 'long' : 'short', cycle: c};
  }
  const remaining = (s, now) => (s.status === 'running' ? Math.max(0, s.endAt - now) : s.remaining);
  const elapsed = (s, now) => Math.max(0, s.duration - remaining(s, now));

  function start(s, now, topic) {
    if (s.status === 'running') return s;
    return {...s, status: 'running', endAt: now + s.remaining, startedAt: s.startedAt ?? now, topic: topic ?? s.topic};
  }
  const resume = start;
  function pause(s, now) {
    if (s.status !== 'running') return s;
    return {...s, status: 'paused', remaining: Math.max(0, s.endAt - now), endAt: null};
  }
  // back to the start of the current phase; nothing is logged
  function reset(s, st) { return {...create(st, s.phase, s.cycle), topic: s.topic}; }
  function choose(s, phase, st) { return {...create(st, phase, s.cycle), topic: s.topic}; }
  // new durations apply at once to a phase that has not started yet, otherwise from the next phase
  function applySettings(s, st) {
    if (s.status !== 'idle' || s.startedAt !== null) return s;
    const d = durationOf(s.phase, st);
    return {...s, duration: d, remaining: d};
  }

  const pad = n => String(n).padStart(2, '0');
  function stamp(ms) {
    const d = new Date(ms);
    return {date: `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}`, time: `${pad(d.getHours())}:${pad(d.getMinutes())}`};
  }
  function entry(s, seconds, end, status) {
    const a = stamp(s.startedAt ?? end - seconds * 1000), b = stamp(end);
    return {id: `${s.phase[0]}${Math.round(s.startedAt ?? end)}`, kind: s.phase, topic: s.phase === 'focus' ? String(s.topic || '').trim().slice(0, 80) : '',
      planned: Math.round(s.duration / 1000), seconds: Math.round(seconds), start: s.startedAt ?? end - seconds * 1000, end,
      status, date: b.date, start_time: a.time, end_time: b.time};
  }
  function advance(s, at, st, autoStart) {
    const n = next(s.phase, s.cycle, st);
    const fresh = {...create(st, n.phase, n.cycle), topic: s.topic};
    return autoStart ? {...fresh, status: 'running', startedAt: at, endAt: at + fresh.duration} : fresh;
  }
  // end the current phase early; logged as "partial" when at least a minute was spent in it
  function skip(s, now, st) {
    const secs = elapsed(s, now) / 1000;
    const logged = s.startedAt !== null && secs >= MIN_LOGGED ? [entry(s, secs, now, 'partial')] : [];
    return {state: advance(s, now, st, false), entries: logged, ended: []};
  }
  // finish every phase whose end time has passed
  function tick(s, now, st) {
    const entries = [], ended = [];
    let guard = 0;
    while (s.status === 'running' && s.endAt <= now && guard++ < 200) {
      const at = s.endAt;
      entries.push(entry(s, s.duration / 1000, at, 'done'));
      ended.push({phase: s.phase, at});
      s = advance(s, at, st, st.auto);
    }
    return {state: s, entries, ended};
  }
  // a stored state from localStorage or another tab; anything odd falls back to a fresh timer
  function restore(raw, st) {
    const s = raw && typeof raw === 'object' ? raw : null;
    if (!s || !KIND[s.phase] || !['idle', 'running', 'paused'].includes(s.status)) return create(st);
    const num = (x, d) => (Number.isFinite(+x) && x !== null ? +x : d);
    const duration = Math.min(Math.max(num(s.duration, durationOf(s.phase, st)), 1000), 180 * MIN);
    const out = {v: 1, phase: s.phase, status: s.status, duration, remaining: Math.min(Math.max(num(s.remaining, duration), 0), duration),
      endAt: s.status === 'running' ? num(s.endAt, null) : null, startedAt: num(s.startedAt, null),
      cycle: Math.max(0, Math.min(50, Math.round(num(s.cycle, 0)))), topic: String(s.topic || '').slice(0, 80)};
    if (out.status === 'running' && out.endAt === null) return create(st, s.phase, out.cycle);
    return out;
  }

  function clock(ms) {
    const t = Math.max(0, Math.ceil(ms / 1000)), h = Math.floor(t / 3600), m = Math.floor((t % 3600) / 60), sec = t % 60;
    return h ? `${h}:${pad(m)}:${pad(sec)}` : `${pad(m)}:${pad(sec)}`;
  }
  function durationText(seconds) {
    seconds = Math.round(seconds || 0);
    if (seconds < 60) return `${seconds} ث`;
    const m = Math.round(seconds / 60), h = Math.floor(m / 60);
    return h ? `${h} س ${pad(m % 60)} د` : `${m} د`;
  }
  const minutes = sec => Math.floor(sec * 10 / 60 + 0.5) / 10;
  function summarize(log) {
    const focus = log.filter(e => e.kind === 'focus'), breaks = log.filter(e => e.kind !== 'focus');
    const focusS = focus.reduce((a, e) => a + e.seconds, 0);
    const topics = {};
    focus.forEach(e => { const k = e.topic || 'بدون موضوع'; (topics[k] ||= {topic: k, sessions: 0, seconds: 0}); topics[k].sessions++; topics[k].seconds += e.seconds; });
    const byTopic = Object.values(topics).sort((a, b) => b.seconds - a.seconds || a.topic.localeCompare(b.topic));
    byTopic.forEach(t => { t.share = focusS ? Math.round(t.seconds * 100 / focusS) : 0; });
    return {focus_sessions: focus.length, focus_done: focus.filter(e => e.status === 'done').length, focus_seconds: focusS,
      break_sessions: breaks.length, break_seconds: breaks.reduce((a, e) => a + e.seconds, 0), topics: byTopic};
  }

  const api = {LIMITS, DEFAULTS, KIND, MIN_LOGGED, settings, create, next, remaining, elapsed, start, resume, pause, reset, choose,
    applySettings, skip, tick, restore, stamp, clock, durationText, minutes, summarize};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.StudyCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
