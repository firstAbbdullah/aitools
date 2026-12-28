// Math in a question's text (the same rules as mathtext.py): what is between two «$» is an expression typed on one
// line — a/b a fraction, x^2 a power, x_1 a subscript, √(…) a root, * a times sign — drawn under the field as it is
// written, and as a real equation in the Word and PDF files. A pad of symbols writes at the cursor of the last field.
(() => {
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const ROOTS = {'√': null, '∛': '3', '∜': '4'}, OPS = {'*': '×', '-': '−'};
  const PAIR = /\$([^$\n]{1,400})\$/g;

  function split(text) {
    const out = []; let at = 0; text = String(text || '');
    for (const m of text.matchAll(PAIR)) {
      if (!m[1].trim()) continue;
      if (m.index > at) out.push(['text', text.slice(at, m.index)]);
      out.push(['math', m[1].trim()]);
      at = m.index + m[0].length;
    }
    if (at < text.length) out.push(['text', text.slice(at)]);
    return out;
  }
  const has = text => split(text).some(([k]) => k === 'math');

  // ---------- the parser: nodes are strings or [kind, ...] like mathtext.py ----------
  function parse(expr) {
    const t = expr.match(/\s+|[A-Za-z]+|\d+(?:[.,٫]\d+)?|[٠-٩]+(?:[٫.,][٠-٩]+)?|[\s\S]/g) || [];
    let i = 0;
    const peek = () => t[i], take = () => t[i++];
    const ungroup = n => Array.isArray(n) && n[0] === 'group' ? n[1] : [n];
    function atom() {
      const tok = peek();
      if (tok === undefined) return null;
      if (tok === '(') {
        take(); const inner = seq(')');
        if (peek() === ')') take();
        return ['group', inner];
      }
      if (tok in ROOTS) { take(); const b = atom(); return ['root', ROOTS[tok], b === null ? [''] : ungroup(b)]; }
      take();
      return /^\s+$/.test(tok) ? ' ' : (OPS[tok] || tok);
    }
    function operand() {
      let n = atom();
      if (n === null) return null;
      while (peek() === '^' || peek() === '_') {
        const kind = take() === '^' ? 'sup' : 'sub', e = atom();
        n = [kind, n, e === null ? [''] : ungroup(e)];
      }
      return n;
    }
    function seq(until) {
      const nodes = [];
      while (peek() !== undefined && peek() !== until) {
        if (peek() === ')' && until === undefined) { nodes.push(take()); continue; }
        let n = operand();
        if (n === null) continue;
        while (peek() === '/') { take(); const d = operand(); n = ['frac', ungroup(n), d === null ? [''] : ungroup(d)]; }
        nodes.push(n);
      }
      return nodes;
    }
    return seq();
  }

  const html = nodes => nodes.map(node).join('');
  function node(n) {
    if (typeof n === 'string') return esc(n);
    const [k] = n;
    if (k === 'group') return `(${html(n[1])})`;
    if (k === 'frac') return `<span class="mt-frac"><span>${html(n[1])}</span><span>${html(n[2])}</span></span>`;
    if (k === 'sup') return `${node(n[1])}<sup>${html(n[2])}</sup>`;
    if (k === 'sub') return `${node(n[1])}<sub>${html(n[2])}</sub>`;
    if (k === 'root') return `<span class="mt-root">${n[1] ? `<sup class="mt-deg">${esc(n[1])}</sup>` : ''}√<span class="mt-rad">${html(n[2])}</span></span>`;
    return '';
  }
  // the text as HTML: plain parts escaped, each expression drawn, left to right inside the Arabic line
  const render = text => split(text).map(([k, s]) => k === 'text' ? esc(s) : `<span class="mt" dir="ltr">${html(parse(s))}</span>`).join('');

  // ---------- a field's live preview, and the field the pad writes in ----------
  let last = null;
  function attach(field) {
    if (!field || field.dataset.mt) return;
    field.dataset.mt = '1';
    field.dir = 'auto';  // a choice that is only an equation reads left to right as it is typed
    const view = document.createElement('div');
    view.className = 'mt-preview hidden';
    view.setAttribute('aria-hidden', 'true');
    const holder = field.closest('.eb-with-mic') || field;
    holder.after(view);
    const draw = () => {
      const on = has(field.value);
      view.classList.toggle('hidden', !on);
      if (on) view.innerHTML = render(field.value);
    };
    field.addEventListener('input', draw);
    field.addEventListener('focus', () => { last = field; document.querySelectorAll('.mt-pad').forEach(p => p.classList.add('mt-has-field')); });
    draw();
  }

  // inside an expression already (an odd count of «$» before the cursor)? then no new «$…$» is opened
  const inMath = (v, at) => ((v.slice(0, at).match(/\$/g) || []).length % 2) === 1;
  function write(field, before, after = '', math = true) {
    if (!field || !document.contains(field)) return false;
    const v = field.value, a = field.selectionStart ?? v.length, b = field.selectionEnd ?? a;
    const picked = v.slice(a, b), open = math && !inMath(v, a);
    const head = (open ? '$' : '') + before, tail = after + (open ? '$' : '');
    const max = Number(field.getAttribute('maxlength')) || Infinity;
    if (v.length - picked.length + head.length + picked.length + tail.length > max) return false;
    field.value = v.slice(0, a) + head + picked + tail + v.slice(b);
    const at = a + head.length + picked.length;
    field.focus();
    field.setSelectionRange(at, at);
    field.dispatchEvent(new Event('input', {bubbles: true}));
    return true;
  }

  const SHAPES = [
    ['كسر', '<span class="mt-frac"><span>□</span><span>□</span></span>', '(', ')/()'],
    ['أُس', 'x<sup>□</sup>', '^(', ')'],
    ['جذر', '√□', '√(', ')'],
    ['جذر تكعيبي', '∛□', '∛(', ')'],
    ['دليل سفلي', 'x<sub>□</sub>', '_(', ')'],
    ['أقواس', '(□)', '(', ')'],
  ];
  const SYMBOLS = '² ³ × ÷ ± = ≠ ≈ < > ≤ ≥ π ° ∠ △ ∥ ⊥ ∞ ∈ ∉ ⊂ ∪ ∩ ∅ → ↔ ∴ Δ ∑ ′'.split(' ');

  // a «رياضيات» button and its pad, put in `box`; the pad writes in the last field the teacher was in
  function pad(box) {
    if (!box || box.querySelector('.mt-pad')) return;
    const wrap = document.createElement('div');
    wrap.className = 'mt-pad-wrap';
    wrap.innerHTML = `<button type="button" class="btn secondary sm mt-toggle" aria-expanded="false">∑ رياضيات</button>
      <div class="mt-pad hidden" role="toolbar" aria-label="رموز الرياضيات">
        <div class="mt-row">${SHAPES.map(([label, face], i) => `<button type="button" class="mt-key mt-shape" data-shape="${i}" title="${label}" aria-label="${label}">${face}</button>`).join('')}</div>
        <div class="mt-frac-form hidden" role="group" aria-label="كسر">
          <label>البسط<input type="text" maxlength="60" dir="ltr" data-f="num"></label>
          <span class="mt-bar" aria-hidden="true"></span>
          <label>المقام<input type="text" maxlength="60" dir="ltr" data-f="den"></label>
          <button type="button" class="btn sm" data-f="go">أدرج الكسر</button>
          <button type="button" class="btn ghost sm" data-f="no">إلغاء</button>
        </div>
        <div class="mt-row">${SYMBOLS.map(s => `<button type="button" class="mt-key" data-sym="${esc(s)}" aria-label="${esc(s)}">${esc(s)}</button>`).join('')}</div>
        <p class="mt-hint">اضغط في السؤال أو الخيار ثم اختر الرمز. المعادلة تُكتب بين علامتي <b dir="ltr">$</b>، مثل <b dir="ltr">$(x+1)/2$</b> و <b dir="ltr">$x^2$</b> و <b dir="ltr">$√(9)$</b>، وتظهر كما في الملف تحت الخانة.</p>
        <p class="mt-note hidden" role="status">اضغط أولًا في خانة السؤال أو الخيار.</p>
      </div>`;
    box.appendChild(wrap);
    const panel = wrap.querySelector('.mt-pad'), toggle = wrap.querySelector('.mt-toggle'), note = wrap.querySelector('.mt-note');
    toggle.onclick = () => {
      const open = panel.classList.toggle('hidden') === false;
      toggle.setAttribute('aria-expanded', String(open));
      try { localStorage.setItem('mj-math-pad', open ? '1' : ''); } catch (_) { /* private mode */ }
    };
    try { if (localStorage.getItem('mj-math-pad') === '1') { panel.classList.remove('hidden'); toggle.setAttribute('aria-expanded', 'true'); } } catch (_) { /* private mode */ }
    panel.addEventListener('mousedown', e => { if (e.target.closest('.mt-key') && e.target.closest('.mt-key').dataset.shape !== '0') e.preventDefault(); });  // the field keeps its cursor
    // a fraction has two places to write in: two small fields here, then one insert
    const form = wrap.querySelector('.mt-frac-form'), num = form.querySelector('[data-f="num"]'), den = form.querySelector('[data-f="den"]');
    const part = v => { v = v.trim(); return /^[\w.,٫٠-٩]+$/.test(v) ? v : `(${v})`; };
    const closeForm = () => { form.classList.add('hidden'); num.value = den.value = ''; };
    function insertFrac() {
      if (!num.value.trim() || !den.value.trim()) { (num.value.trim() ? den : num).focus(); return; }
      const ok = write(last, `${part(num.value)}/${part(den.value)}`, '', true);
      note.classList.toggle('hidden', ok);
      if (ok) closeForm();
    }
    form.addEventListener('keydown', e => {
      if (e.key !== 'Enter') return;
      e.preventDefault();
      if (e.target === num && !den.value.trim()) den.focus(); else insertFrac();
    });
    panel.addEventListener('click', e => {
      const f = e.target.closest('[data-f="go"],[data-f="no"]');
      if (f) { if (f.dataset.f === 'go') insertFrac(); else closeForm(); return; }
      const k = e.target.closest('.mt-key'); if (!k) return;
      if (!last || !document.contains(last)) { note.classList.remove('hidden'); return; }
      if (k.dataset.shape === '0') {
        const v = last.value, a = last.selectionStart ?? v.length, b = last.selectionEnd ?? a;
        form.classList.remove('hidden'); num.value = v.slice(a, b); den.value = '';
        (num.value ? den : num).focus();
        note.classList.add('hidden');
        return;
      }
      let ok;
      if (k.dataset.shape !== undefined) { const [, , a, b] = SHAPES[k.dataset.shape]; ok = write(last, a, b, true); }
      else ok = write(last, k.dataset.sym, '', false);
      note.classList.toggle('hidden', ok);
    });
  }

  window.MathText = {split, has, parse, render, attach, pad, write};
})();
