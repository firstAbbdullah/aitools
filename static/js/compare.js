// Side-by-side comparison of an original and its result ("الأصل" / "النتيجة").
// Wide screens: both panes next to each other, scrolling together. Phones: one pane at a time with a clear switch.
// Markup comes from PlatformCompare.html(...) or is written by hand with the same classes; behaviour is delegated,
// so panes added later need no extra wiring (call PlatformCompare.init(root) once they are in the page).
(() => {
  const NARROW = window.matchMedia('(max-width: 760px)');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));

  function setView(cmp, view, byUser) {
    if (view === 'split' && NARROW.matches) view = cmp.dataset.lead || 'b';
    cmp.dataset.view = view;
    if (byUser) delete cmp.dataset.auto;
    cmp.querySelectorAll('[data-cmp-view]').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.cmpView === view)));
    cmp.dispatchEvent(new CustomEvent('cmp:view', {bubbles: true, detail: {view}}));
  }
  // the first look: side by side where there is room, the result first on a phone
  function init(root) {
    (root || document).querySelectorAll('[data-cmp]').forEach(cmp => {
      if (cmp.dataset.ready) return;
      cmp.dataset.ready = '1';
      if (cmp.classList.contains('no-source')) return setView(cmp, 'b');
      setView(cmp, NARROW.matches ? (cmp.dataset.lead || 'b') : (cmp.dataset.view || 'split'));
    });
  }
  NARROW.addEventListener?.('change', () => document.querySelectorAll('[data-cmp][data-ready]').forEach(cmp => {
    if (NARROW.matches && cmp.dataset.view === 'split') setView(cmp, cmp.dataset.lead || 'b');
    else if (!NARROW.matches && cmp.dataset.auto) setView(cmp, 'split');
  }));
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-cmp-view]');
    const cmp = b?.closest('[data-cmp]');
    if (cmp) setView(cmp, b.dataset.cmpView, true);
  });
  // scrolling one pane scrolls the other to the same point (by proportion), while both are shown
  let syncing = null;
  document.addEventListener('scroll', e => {
    const body = e.target.closest?.('.cmp-body');
    const cmp = body?.closest('[data-cmp]');
    if (!cmp || cmp.dataset.view !== 'split' || cmp.dataset.sync !== 'on' || syncing === body) return;
    const other = [...cmp.querySelectorAll(':scope > .cmp-panes > .cmp-pane > .cmp-body')].find(x => x !== body);
    if (!other) return;
    const ratio = body.scrollTop / Math.max(1, body.scrollHeight - body.clientHeight);
    syncing = other;
    other.scrollTop = ratio * Math.max(0, other.scrollHeight - other.clientHeight);
    requestAnimationFrame(() => { syncing = null; });
  }, true);

  function html({a, b, label = 'طريقة العرض', aName = 'الأصل', bName = 'النتيجة', lead = 'b', sync = true, cls = ''}) {
    const btn = (v, text) => `<button type="button" class="cmp-btn" data-cmp-view="${v}" aria-pressed="false">${text}</button>`;
    const pane = (k, p) => `<section class="cmp-pane" data-pane="${k}"><h4 class="cmp-title">${p.title}</h4>
      <div class="cmp-body" tabindex="0" role="region" aria-label="${esc(p.label || (k === 'a' ? aName : bName))}">${p.body}</div></section>`;
    return `<div class="cmp ${cls}" data-cmp data-view="split" data-auto="1" data-lead="${lead}" data-sync="${sync ? 'on' : 'off'}">
      <div class="cmp-bar" role="group" aria-label="${esc(label)}">${btn('split', '<span class="cmp-split-ico" aria-hidden="true"></span>جنبًا إلى جنب')}${btn('a', esc(aName))}${btn('b', esc(bName))}</div>
      <div class="cmp-panes">${pane('a', a)}${pane('b', b)}</div></div>`;
  }

  window.PlatformCompare = {html, init, setView};
  document.addEventListener('DOMContentLoaded', () => init());
})();
