// The words of the page for the account's kind (terms.py): in an institute المدرب، المتدرب، البرنامج; in a school the
// school's words only. Applied to the text of the page as it is drawn (and redrawn), never to what the user typed
// (inputs, textareas), to names (<bdi>) or to anything marked data-noterms.
(() => {
  const el = document.getElementById('mj-terms');
  if (!el) return;
  const cfg = JSON.parse(el.textContent);
  const kind = cfg.kind, R = cfg.rules;
  if (!kind || !R[kind]) { window.MJTerms = {kind: '', t: s => s}; return; }
  const AR = R.ar, esc = s => s.replace(/[.*+?^${}()|[\]\\]/g, '\\$&');
  const rx = (a, flags = 'g') => new RegExp(`(?<![${AR}])${esc(a)}(?![${AR}])`, flags);
  const rules = R[kind].phrases.map(([a, b]) => [rx(a), b]);
  let words = null;
  if (R[kind].construct) {
    for (const [a, b] of Object.entries(R[kind].construct)) rules.push([new RegExp(`(?<![${AR}])([وف]?[بلك]?)${a}(?= ال)`, 'g'), `$1${b}`]);
    rules.push([new RegExp(`(?<![${AR}])([وف]?)الطلاب(?= [يت][${AR}]*ون(?![${AR}]))`, 'g'), '$1المتدربون']);
  }
  if (R[kind].words) {
    const W = R[kind].words;
    const list = Object.keys(W).sort((a, b) => b.length - a.length).map(esc).join('|');
    words = [new RegExp(`(?<![${AR}])(${R.pre})(${list})(?![${AR}])`, 'g'), (m, pre, w) => pre + W[w]];
  }
  const hint = kind === 'institute' ? /طال|طلا|صف|معل|مدرس|مدارس|دراس|ولي|أولياء|مرشد|موجّه|موجه/ : /أو |والمدرب|مدرب/;
  const t = s => {
    if (!s || !hint.test(s)) return s;
    for (const [r, b] of rules) s = s.replace(r, b);
    if (words) s = s.replace(words[0], words[1]);
    return s;
  };
  window.MJTerms = {kind, t};
  const SKIP = 'script,style,textarea,input,select option[data-noterms],bdi,[data-noterms],[contenteditable],code,pre';
  const ATTRS = ['placeholder', 'title', 'aria-label'];
  const fixEl = e => { for (const a of ATTRS) { const v = e.getAttribute && e.getAttribute(a); if (v) { const n = t(v); if (n !== v) e.setAttribute(a, n); } } };
  function walk(root) {
    if (root.nodeType === 3) {
      const p = root.parentElement;
      if (p && !p.closest(SKIP)) { const n = t(root.data); if (n !== root.data) root.data = n; }
      return;
    }
    if (root.nodeType !== 1 || root.closest(SKIP)) return;
    fixEl(root);
    const it = document.createTreeWalker(root, NodeFilter.SHOW_ELEMENT | NodeFilter.SHOW_TEXT, {
      acceptNode: n => (n.nodeType === 1 && n.matches(SKIP)) ? NodeFilter.FILTER_REJECT : NodeFilter.FILTER_ACCEPT});
    for (let n = it.nextNode(); n; n = it.nextNode()) {
      if (n.nodeType === 3) { const v = t(n.data); if (v !== n.data) n.data = v; } else fixEl(n);
    }
  }
  const start = () => {
    document.title = t(document.title);
    walk(document.body);
    new MutationObserver(list => {
      for (const m of list) {
        if (m.type === 'characterData') walk(m.target);
        else if (m.type === 'attributes') fixEl(m.target);
        else m.addedNodes.forEach(walk);
      }
    }).observe(document.body, {childList: true, subtree: true, characterData: true, attributes: true, attributeFilter: ATTRS});
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
})();
