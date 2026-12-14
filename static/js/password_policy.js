// The strong-password rules in the browser, for live feedback while typing. They mirror passwords.py and
// read its data (rules, messages, common words) from #pw-policy; the server still decides on submit.
(() => {
  const data = document.getElementById('pw-policy');
  if (!data) return;
  const P = JSON.parse(data.textContent);
  const COMMON = new Set(P.common);
  const SEQS = P.runs.flatMap(r => [r, [...r].reverse().join('')]);
  const RULE_TEXT = Object.fromEntries(P.rules);
  const chars = s => [...(s || '')];
  const isSymbol = ch => !/[\p{L}\p{N}\s]/u.test(ch) && !/\p{C}/u.test(ch);

  function longestRun(text) {
    let best = 0;
    for (let i = 0; i < text.length; i++) {
      let j = i + 1;
      while (j <= text.length && SEQS.some(s => s.includes(text.slice(i, j)))) j++;
      best = Math.max(best, j - 1 - i);
    }
    return best;
  }

  function check(pw, username) {
    pw = pw || '';
    const list = chars(pw);
    const met = {
      length: list.length >= P.min,
      upper: /[A-Z]/.test(pw),
      lower: /[a-z]/.test(pw),
      digit: /\p{Nd}/u.test(pw),
      symbol: list.some(isSymbol),
    };
    const missing = P.rules.map(r => r[0]).filter(k => !met[k]);
    const tooLong = list.length > P.max;
    let weak = '';
    if (!missing.length && !tooLong) {
      const low = pw.toLowerCase();
      const plain = low.replace(/[^a-z]/g, '');
      const base = low.replace(/@/g, 'a').replace(/\$/g, 's').replace(/^[^a-z]+|[^a-z]+$/g, '');  // drop number/symbol tails
      const letters = base.replace(/0/g, 'o').replace(/1/g, 'l').replace(/[^a-z]/g, '');
      const core = low.replace(/[^a-z0-9]/g, '');
      const run = longestRun(core);
      const name = (username || '').trim().toLowerCase();
      if (pw.trim() !== pw) weak = P.weak.space;
      else if (/(.)\1{3,}/u.test(pw)) weak = P.weak.repeat;
      else if (new Set(list).size < P.unique) weak = P.weak.unique;
      else if (COMMON.has(plain) || COMMON.has(letters)) weak = P.weak.common;
      else if (run >= 4 && run >= 0.6 * core.length) weak = P.weak.run;
      else if (name.length >= 3 && low.includes(name)) weak = P.weak.username;
    }
    return {met, missing, weak, tooLong, ok: !missing.length && !weak && !tooLong};
  }

  // the message shown on submit: the same wording as the server
  function problem(pw, username, label = 'كلمة المرور') {
    const r = check(pw, username);
    if (r.tooLong) return `طول ${label} أكبر من المسموح (${P.max} خانة كحد أقصى).`;
    if (r.missing.length) {
      const needs = r.missing.map(k => RULE_TEXT[k]);
      const joined = needs.length === 1 ? needs[0] : needs.slice(0, -1).join('، ') + ' و' + needs[needs.length - 1];
      return `لم تُستوفَ شروط ${label}؛ المطلوب إضافة: ${joined}.`;
    }
    return r.weak || null;
  }

  let seq = 0;
  // A live checklist under a password field: the five rules turn green as they are met, plus a strength bar
  // and the reason when an otherwise complete password is still easy to guess.
  function attach(input, box, getUsername = () => '') {
    if (!input || !box || box.dataset.ready) return null;
    box.dataset.ready = '1';
    box.id = box.id || `pw-rules-${++seq}`;
    box.classList.add('pw-rules');
    box.innerHTML = `
      <div class="pw-meter" aria-hidden="true"><span></span></div>
      <p class="pw-level" aria-live="polite"></p>
      <ul class="pw-list">${P.rules.map(([k, t]) => `<li data-rule="${k}"><span class="pw-ico" aria-hidden="true"></span><span>${t}</span><span class="sr-only pw-state"></span></li>`).join('')}</ul>
      <p class="pw-weak" role="status"></p>`;
    input.setAttribute('aria-describedby', [input.getAttribute('aria-describedby'), box.id].filter(Boolean).join(' '));
    input.maxLength = P.max;
    const update = () => {
      const r = check(input.value, getUsername());
      const typed = input.value.length > 0;
      box.classList.toggle('typed', typed);
      box.querySelectorAll('li').forEach(li => {
        const on = r.met[li.dataset.rule];
        li.classList.toggle('met', on);
        li.querySelector('.pw-state').textContent = on ? ' (مستوفى)' : ' (غير مستوفى)';
      });
      const score = Object.values(r.met).filter(Boolean).length;
      const level = !typed ? '' : r.ok ? 'strong' : score >= 4 ? 'medium' : 'weak';
      box.dataset.level = level;
      box.querySelector('.pw-meter span').style.width = typed ? `${r.ok ? 100 : Math.min(80, score * 16)}%` : '0';
      box.querySelector('.pw-level').textContent = !typed ? '' : r.ok ? 'كلمة مرور قوية' :
        `كلمة مرور ${level === 'medium' ? 'متوسطة' : 'ضعيفة'} — ${r.missing.length ? `ينقصها ${r.missing.length} من 5 شروط` : 'سهلة التخمين'}`;
      box.querySelector('.pw-weak').textContent = typed && !r.missing.length ? (r.tooLong ? problem(input.value) : r.weak) : '';
      input.setAttribute('aria-invalid', typed && !r.ok ? 'true' : 'false');
      return r;
    };
    input.addEventListener('input', update);
    update();
    return {update, ok: () => check(input.value, getUsername()).ok, reset: () => { input.value = ''; update(); }};
  }

  window.PasswordPolicy = {check, problem, attach, policy: P};
})();
