// A name typed in its place on the page, in place of the browser's own prompt box at the top of the screen.
// inlineName(anchor, {value, label, ok, place}) puts a line with a field and «حفظ»/«إلغاء» after the anchor
// (place 'before': before it) and resolves to the trimmed name, or null when cancelled or left empty.
(() => {
  let open = null;  // one at a time: opening another closes the first
  window.inlineName = (anchor, opts = {}) => new Promise(resolve => {
    if (open) open.cancel();
    const form = document.createElement('form');
    form.className = 'inline-name';
    form.setAttribute('role', 'group');
    const label = opts.label || 'الاسم';
    form.innerHTML = `<label class="sr-only" for="inline-name-field"></label>
      <input type="text" id="inline-name-field" autocomplete="off" enterkeyhint="done">
      <button type="submit" class="btn sm"></button>
      <button type="button" class="btn ghost sm" data-cancel>إلغاء</button>`;
    form.querySelector('label').textContent = label;
    const field = form.querySelector('input');
    field.placeholder = label;
    field.maxLength = opts.max || 80;
    field.value = opts.value || '';
    form.querySelector('[type="submit"]').textContent = opts.ok || 'حفظ';
    const back = document.activeElement;
    let done = false;
    const end = v => {
      if (done) return;
      done = true; open = null; form.remove();
      if (back && back.isConnected) back.focus({preventScroll: true});
      resolve(v);
    };
    form.onsubmit = e => { e.preventDefault(); end(field.value.trim().slice(0, field.maxLength) || null); };
    form.querySelector('[data-cancel]').onclick = () => end(null);
    field.onkeydown = e => { if (e.key === 'Escape') { e.preventDefault(); end(null); } };
    open = {cancel: () => end(null)};
    if (opts.place === 'before') anchor.before(form); else anchor.after(form);
    field.focus(); field.select();
    form.scrollIntoView({block: 'nearest'});
  });
})();
