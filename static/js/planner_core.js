/* Exams & study tasks: the same ordering and countdown rules as study_planner.py, for instant display.
 * Dates are plain "YYYY-MM-DD" strings compared as calendar days (no time zone shifts). */
(function (root) {
  const PRIORITY = {high: 'عاجل', medium: 'متوسط', normal: 'عادي'};
  const RANK = {high: 0, medium: 1, normal: 2};
  const DAYS = ['الأحد', 'الاثنين', 'الثلاثاء', 'الأربعاء', 'الخميس', 'الجمعة', 'السبت'];  // getUTCDay() order
  const SOON = 2, NEAR = 7;

  const pad = n => String(n).padStart(2, '0');
  function dayNum(s) {
    const m = /^(\d{4})-(\d{2})-(\d{2})$/.exec(String(s || ''));
    if (!m) return null;
    const t = Date.UTC(+m[1], +m[2] - 1, +m[3]), d = new Date(t);
    if (d.getUTCFullYear() !== +m[1] || d.getUTCMonth() !== +m[2] - 1 || +m[1] < 2000 || +m[1] > 2100) return null;
    return t / 86400000;
  }
  const valid = s => dayNum(s) !== null;
  const weekday = s => (valid(s) ? DAYS[new Date(dayNum(s) * 86400000).getUTCDay()] : '');
  const localToday = (now = new Date()) => `${now.getFullYear()}-${pad(now.getMonth() + 1)}-${pad(now.getDate())}`;
  const diff = (today, s) => (valid(s) ? dayNum(s) - dayNum(today) : null);
  function hijri(s) {
    if (!valid(s)) return '';
    try {
      const p = Object.fromEntries(new Intl.DateTimeFormat('en-u-ca-islamic-umalqura-nu-latn', {day: '2-digit', month: '2-digit', year: 'numeric', timeZone: 'UTC'})
        .formatToParts(new Date(dayNum(s) * 86400000)).map(x => [x.type, x.value]));
      return `${p.day}/${p.month}/${String(p.year).replace(/\D/g, '')}هـ`;
    } catch (_) { return ''; }
  }
  const daysText = n => (n === 1 ? 'يوم' : n === 2 ? 'يومان' : n >= 3 && n <= 10 ? `${n} أيام` : `${n} يومًا`);
  function relText(days, done = false, kind = 'exam') {
    if (done) return 'أُنجزت';
    if (days === null || days === undefined) return '—';
    if (days < 0) {
      if (kind === 'exam') return 'انتهى';
      const n = -days;
      return n === 1 ? 'متأخرة يومًا' : n === 2 ? 'متأخرة يومين' : `متأخرة ${daysText(n)}`;
    }
    return days === 0 ? 'اليوم' : days === 1 ? 'غدًا' : days === 2 ? 'بعد يومين' : `بعد ${daysText(days)}`;
  }
  const examState = d => (d < 0 ? 'past' : d <= SOON ? 'soon' : d <= NEAR ? 'near' : 'later');
  const cmp = (a, b) => (a < b ? -1 : a > b ? 1 : 0);
  const cmpKeys = (a, b) => { for (let i = 0; i < a.length; i++) { const c = cmp(a[i], b[i]); if (c) return c; } return 0; };

  function orderExams(exams, today) {
    const out = exams.filter(e => valid(e.date)).map(e => {
      const days = diff(today, e.date);
      return {...e, day: weekday(e.date), days, rel: relText(days), state: examState(days)};
    });
    const up = out.filter(e => e.days >= 0).sort((a, b) => cmpKeys([a.date, a.time || '99:99', RANK[a.priority] ?? 2, a.subject || '', a.title || ''],
      [b.date, b.time || '99:99', RANK[b.priority] ?? 2, b.subject || '', b.title || '']));
    const past = out.filter(e => e.days < 0).sort((a, b) => -cmpKeys([a.date, a.time || '99:99'], [b.date, b.time || '99:99']));
    return up.concat(past);
  }
  function orderTasks(tasks, today, by = 'due') {
    const FAR = 1e6;
    return tasks.map(t => {
      const days = valid(t.due) ? diff(today, t.due) : null;
      return {...t, day: weekday(t.due), days, overdue: !t.done && days !== null && days < 0, rel: relText(days, !!t.done, 'task')};
    }).sort((a, b) => {
      const ka = [a.done ? 1 : 0, RANK[a.priority] ?? 2, a.days ?? FAR, a.title], kb = [b.done ? 1 : 0, RANK[b.priority] ?? 2, b.days ?? FAR, b.title];
      if (by !== 'priority') { [ka[1], ka[2]] = [ka[2], ka[1]]; [kb[1], kb[2]] = [kb[2], kb[1]]; }
      return cmpKeys(ka, kb);
    });
  }
  function summarize(exams, tasks) {
    const up = exams.filter(e => e.days >= 0), open = tasks.filter(t => !t.done);
    return {exams: exams.length, exams_upcoming: up.length, exams_week: up.filter(e => e.days <= NEAR).length, next_exam: up[0] || null,
      tasks: tasks.length, tasks_open: open.length, tasks_done: tasks.length - open.length, tasks_overdue: tasks.filter(t => t.overdue).length,
      tasks_week: open.filter(t => t.days !== null && t.days >= 0 && t.days <= NEAR).length};
  }
  // the next `span` days that have an exam or an open task due, for the agenda strip
  function agenda(exams, tasks, today, span = 14) {
    const byDay = new Map();
    const add = (date, item) => { if (!byDay.has(date)) byDay.set(date, []); byDay.get(date).push(item); };
    exams.filter(e => e.days >= 0 && e.days < span).forEach(e => add(e.date, {type: 'exam', ...e}));
    tasks.filter(t => !t.done && t.days !== null && t.days >= 0 && t.days < span).forEach(t => add(t.due, {type: 'task', ...t}));
    return [...byDay.entries()].sort((a, b) => cmp(a[0], b[0])).map(([date, items]) => ({date, day: weekday(date), days: diff(today, date), items}));
  }

  const api = {PRIORITY, RANK, DAYS, SOON, NEAR, valid, weekday, localToday, diff, hijri, relText, examState, orderExams, orderTasks, summarize, agenda};
  if (typeof module !== 'undefined' && module.exports) module.exports = api; else root.PlannerCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
