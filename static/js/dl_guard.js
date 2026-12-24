// One download per press: after a download button or link is pressed it stays locked for a second, so quick
// repeated presses do not fetch the same file again. Only presses by the user count (the page's own clicks on
// the links it makes to save a file are never held), and any other press or typing releases the lock at once:
// a retry after an error or a change of settings is never blocked.
(() => {
  const LOCK_MS = 1000;
  const WORD = /(^|\s)(تنزيل|تحميل)(\s|$)/;
  const locked = new Set();
  const isDownload = el => el.hasAttribute('download') || el.classList.contains('dl') || WORD.test((el.textContent || '').trim());
  function release(el) {
    locked.delete(el);
    delete el.dataset.dlLock;
    el.classList.remove('dl-locked');
    el.removeAttribute('aria-busy');
  }
  const releaseAll = except => [...locked].forEach(el => { if (el !== except) release(el); });
  document.addEventListener('click', event => {
    if (!event.isTrusted) return;
    const el = event.target.closest && event.target.closest('button, a');
    releaseAll(el);
    if (!el || !isDownload(el)) return;
    if (el.dataset.dlLock) {  // still locked from the press before: ignore this one
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    el.dataset.dlLock = '1';
    el.classList.add('dl-locked');
    el.setAttribute('aria-busy', 'true');
    locked.add(el);
    setTimeout(() => release(el), LOCK_MS);
  }, true);  // capture: runs before the button's own handler, which then never sees the extra presses
  document.addEventListener('input', () => releaseAll(null), true);
})();
