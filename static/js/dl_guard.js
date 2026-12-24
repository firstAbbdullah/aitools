// One download per click: after a download button or link is pressed, it stays locked for a second (and for as
// long as its own handler keeps it disabled), so quick repeated presses do not fetch the same file again.
(() => {
  const LOCK_MS = 1000;
  const WORD = /(^|\s)(تنزيل|تحميل)(\s|$)/;
  const isDownload = el => el.hasAttribute('download') || el.classList.contains('dl') || WORD.test((el.textContent || '').trim());
  document.addEventListener('click', event => {
    const el = event.target.closest && event.target.closest('button, a');
    if (!el || !isDownload(el)) return;
    if (el.dataset.dlLock) {  // still locked from the press before: ignore this one
      event.preventDefault();
      event.stopImmediatePropagation();
      return;
    }
    el.dataset.dlLock = '1';
    el.classList.add('dl-locked');
    el.setAttribute('aria-busy', 'true');
    setTimeout(() => {
      delete el.dataset.dlLock;
      el.classList.remove('dl-locked');
      el.removeAttribute('aria-busy');
    }, LOCK_MS);
  }, true);  // capture: runs before the button's own handler, which then never sees the extra presses
})();
