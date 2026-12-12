// Grade & GPA rules for instant results in the page. Mirrors grade_calc.py exactly
// (the server recomputes everything before exporting). Works in the browser and in Node for tests.
(function (root) {
  const MAX_ROWS = 60, MAX_PARTS = 8, MAX_HOURS = 30;
  const LETTERS = [
    ['A+', 95, 'ممتاز مرتفع', 5.0, 4.0], ['A', 90, 'ممتاز', 4.75, 3.75], ['B+', 85, 'جيد جدًا مرتفع', 4.5, 3.5],
    ['B', 80, 'جيد جدًا', 4.0, 3.0], ['C+', 75, 'جيد مرتفع', 3.5, 2.5], ['C', 70, 'جيد', 3.0, 2.0],
    ['D+', 65, 'مقبول مرتفع', 2.5, 1.5], ['D', 60, 'مقبول', 2.0, 1.0], ['F', 0, 'راسب', 1.0, 0.0],
  ];
  const LETTER = Object.fromEntries(LETTERS.map(([c, m, n, p5, p4]) => [c, {min: m, name: n, 5: p5, 4: p4}]));
  const GPA_STANDING = {
    5: [[4.5, 'ممتاز'], [3.75, 'جيد جدًا'], [2.75, 'جيد'], [2.0, 'مقبول'], [0, 'دون الحد الأدنى']],
    4: [[3.5, 'ممتاز'], [2.75, 'جيد جدًا'], [1.75, 'جيد'], [1.0, 'مقبول'], [0, 'دون الحد الأدنى']],
  };
  const DIGITS = {'٠': 0, '١': 1, '٢': 2, '٣': 3, '٤': 4, '٥': 5, '٦': 6, '٧': 7, '٨': 8, '٩': 9,
    '۰': 0, '۱': 1, '۲': 2, '۳': 3, '۴': 4, '۵': 5, '۶': 6, '۷': 7, '۸': 8, '۹': 9};

  // half-up rounding to 2 decimals on the decimal text, like Python's Decimal(repr(x)).quantize(ROUND_HALF_UP)
  function round2(x) {
    const neg = x < 0, s = String(Math.abs(x));
    if (/e/i.test(s)) return Math.round(x * 100) / 100;
    const [int, frac = ''] = s.split('.');
    let cents = BigInt(int + (frac + '00').slice(0, 2));
    if ((frac[2] || '0') >= '5') cents += 1n;
    const v = Number(cents) / 100;
    return neg ? -v : v;
  }
  function num(value) {
    if (value === null || value === undefined || typeof value === 'boolean') return null;
    if (typeof value === 'number') return Number.isFinite(value) ? value : null;
    const t = String(value).replace(/[٠-٩۰-۹]/g, d => DIGITS[d]).replace(/٫|,/g, '.').trim();
    if (!t || !/^-?(\d+(\.\d+)?|\.\d+)$/.test(t)) return null;
    return parseFloat(t);
  }
  const text = (v, limit = 120) => String(v ?? '').replace(/\s+/g, ' ').trim().slice(0, limit);
  const letterFor = p => LETTERS.find(([, m]) => p >= m)[0];
  function describe(p, pass) {
    if (p < pass) return 'راسب';
    for (const [floor, label] of [[90, 'ممتاز'], [80, 'جيد جدًا'], [70, 'جيد']]) if (p >= floor) return label;
    return 'مقبول';
  }
  const gpaStanding = (g, scale) => GPA_STANDING[scale].find(([f]) => g >= f)[1];

  function calcGrades(data) {
    data = data && typeof data === 'object' ? data : {};
    let pass = num(data.pass_mark);
    pass = pass === null ? 50 : Math.min(100, Math.max(0, pass));
    const subjects = Array.isArray(data.subjects) ? data.subjects : [];
    const out = [], problems = [];
    let totalE = 0, totalM = 0;
    subjects.slice(0, MAX_ROWS).forEach((s, i) => {
      s = s && typeof s === 'object' ? s : {};
      const name = text(s.name) || `المادة ${i + 1}`;
      const partsIn = Array.isArray(s.parts) ? s.parts : [];
      const parts = [], errors = [];
      let earned = 0, maximum = 0, complete = true;
      partsIn.slice(0, MAX_PARTS).forEach((p, j) => {
        p = p && typeof p === 'object' ? p : {};
        const e = num(p.earned), m = num(p.max);
        let err = '';
        if (m !== null && m <= 0) err = 'الدرجة العظمى يجب أن تكون أكبر من صفر';
        else if (e !== null && e < 0) err = 'الدرجة لا تكون سالبة';
        else if (e !== null && m !== null && e > m) err = 'الدرجة المكتسبة أكبر من العظمى';
        if (err) errors.push({part: j, message: err});
        if (e === null || m === null || err) complete = false;
        else { earned += e; maximum += m; }
        parts.push({label: text(p.label, 60), earned: e, max: m});
      });
      const row = {name, parts, errors, complete: complete && maximum > 0, earned: round2(earned), max: round2(maximum)};
      if (row.complete) {
        const pct = round2(earned / maximum * 100);
        Object.assign(row, {percent: pct, grade: describe(pct, pass), letter: letterFor(pct), passed: pct >= pass});
        totalE += earned; totalM += maximum;
      } else Object.assign(row, {percent: null, grade: '', letter: '', passed: null});
      if (errors.length) problems.push(`${name}: ${errors[0].message}`);
      out.push(row);
    });
    const done = out.filter(r => r.complete);
    const summary = {count: done.length, rows: out.length, earned: round2(totalE), max: round2(totalM), percent: null,
      grade: '', letter: '', passed: done.filter(r => r.passed).length, failed: done.filter(r => !r.passed).length,
      best: '', weakest: '', pass_mark: pass};
    if (totalM > 0) {
      const pct = round2(totalE / totalM * 100);
      Object.assign(summary, {percent: pct, grade: describe(pct, pass), letter: letterFor(pct)});
      const best = done.reduce((a, b) => (b.percent > a.percent ? b : a));
      const worst = done.reduce((a, b) => (b.percent < a.percent ? b : a));
      summary.best = best.name;
      summary.weakest = done.length > 1 ? worst.name : '';
    }
    return {subjects: out, summary, problems};
  }

  function calcGpa(data) {
    data = data && typeof data === 'object' ? data : {};
    const scale = String(data.scale) === '4' ? 4 : 5;
    const courses = Array.isArray(data.courses) ? data.courses : [];
    const out = [], problems = [];
    let hours = 0, earnedHours = 0, qp = 0;
    courses.slice(0, MAX_ROWS).forEach((c, i) => {
      c = c && typeof c === 'object' ? c : {};
      const name = text(c.name) || `المقرر ${i + 1}`;
      const h = num(c.hours), pct = num(c.percent);
      let code = String(c.letter || '').trim().toUpperCase(), err = '';
      if (h !== null && !(h >= 0 && h <= MAX_HOURS)) err = `عدد الساعات بين 0 و${MAX_HOURS}`;
      else if (pct !== null && !(pct >= 0 && pct <= 100)) err = 'الدرجة بين 0 و100';
      if (pct !== null && !err) code = letterFor(pct);
      if (!LETTER[code]) code = '';
      const counted = Boolean(h && code && !err);
      const row = {name, hours: h, percent: pct, letter: code, error: err, counted,
        grade: code ? LETTER[code].name : '', points: code ? LETTER[code][scale] : null, quality: null};
      if (counted) {
        row.quality = round2(h * row.points);
        hours += h; qp += h * row.points;
        if (code !== 'F') earnedHours += h;
      }
      if (err) problems.push(`${name}: ${err}`);
      out.push(row);
    });
    const prevGpa = num(data.prev_gpa), prevHours = num(data.prev_hours);
    let prevOk = false;
    if (prevGpa !== null || prevHours !== null) {
      if (prevGpa === null || prevHours === null) problems.push('أدخل المعدل التراكمي السابق وعدد ساعاته معًا لحساب المعدل التراكمي الجديد');
      else if (!(prevGpa >= 0 && prevGpa <= scale)) problems.push(`المعدل التراكمي السابق يجب أن يكون بين 0 و${scale}`);
      else if (!(prevHours >= 0 && prevHours <= 400)) problems.push('عدد الساعات السابقة غير صحيح');
      else prevOk = prevHours > 0;
    }
    const semester = hours ? round2(qp / hours) : null;
    const totalHours = hours + (prevOk ? prevHours : 0);
    let cumulative = null;
    if (prevOk && totalHours) cumulative = round2((prevGpa * prevHours + qp) / totalHours);
    else if (semester !== null) cumulative = semester;
    const summary = {scale, courses: out.filter(r => r.counted).length, hours: round2(hours), earned_hours: round2(earnedHours),
      quality_points: round2(qp), semester_gpa: semester, semester_standing: semester !== null ? gpaStanding(semester, scale) : '',
      prev_gpa: prevOk ? prevGpa : null, prev_hours: prevOk ? prevHours : null, cumulative_gpa: cumulative,
      cumulative_standing: cumulative !== null ? gpaStanding(cumulative, scale) : '', total_hours: round2(totalHours),
      total_earned_hours: round2(earnedHours + (prevOk ? prevHours : 0))};
    return {courses: out, summary, problems};
  }

  const api = {LETTERS, LETTER, round2, num, letterFor, describe, gpaStanding, calcGrades, calcGpa};
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else root.GradeCore = api;
})(this);
