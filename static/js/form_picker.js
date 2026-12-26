// «نماذجي» inside a tool: the forms of one kind saved in the profile, to use with one click instead of uploading
// the file again; and, after a new upload, an offer to keep that file in «نماذجي».
//   const picker = FormPicker.mount({kind, tool, box, saveBox, onLoaded(body), onError(msg), onBusy(on)})
//   picker.offer(file)  after a successful upload
(() => {
  if (window.FormPicker) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const signedIn = () => document.body.dataset.signedIn === '1';
  async function call(url, init, step) {
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.'); });
    const body = await res.json().catch(() => null);
    if (!res.ok) throw new Error(body && typeof body.detail === 'string' && body.detail ? body.detail : `تعذّر ${step}؛ أعد المحاولة.`);
    return body;
  }

  function mount(o) {
    let forms = [];
    const box = o.box, saveBox = o.saveBox;
    async function load() {
      if (!box) return;
      if (!signedIn()) {
        box.innerHTML = `<p class="fp-hint">${o.visitorHint || 'سجّل الدخول لتحفظ نماذجك في ملفك الشخصي وتختارها هنا مباشرة في كل مرة.'}</p>`;
        return;
      }
      try { forms = (await call(`/profile/forms?kind=${encodeURIComponent(o.kind)}`, {}, 'قراءة نماذجك')).forms; }
      catch (_) { forms = []; }
      render();
    }
    function render() {
      if (!forms.length) {
        box.innerHTML = `<p class="fp-hint">ارفع الملف مرة واحدة واحفظه في <a href="/profile#forms">«نماذجي»</a>، فتجده هنا في كل مرة.</p>`;
        return;
      }
      box.innerHTML = `<div class="fp"><div class="fp-head"><b>من نماذجي</b><a href="/profile#forms">إدارة نماذجي</a></div>
        <div class="fp-list" role="list">${forms.map(f => `<button type="button" class="fp-item" role="listitem" data-id="${f.id}">
          <span class="fp-name"><bdi>${esc(f.name)}</bdi></span>${f.default ? '<span class="fp-def">الافتراضي</span>' : ''}</button>`).join('')}</div>
        <p class="fp-or">أو ارفع ملفًا جديدًا:</p></div>`;
      box.querySelectorAll('.fp-item').forEach(b => { b.onclick = () => use(Number(b.dataset.id), b); });
    }
    async function use(id, btn) {
      o.onError && o.onError('');
      box.querySelectorAll('.fp-item').forEach(b => { b.disabled = true; });
      btn.classList.add('busy');
      const was = btn.innerHTML;
      btn.innerHTML = `<span class="spinner"></span> <bdi>${esc(forms.find(f => f.id === id)?.name || '')}</bdi>`;
      o.onBusy && o.onBusy(true);
      try {
        const body = await call(`/tools/${o.tool}/process-form/${id}`, {method: 'POST'}, 'فتح النموذج');
        if (saveBox) saveBox.innerHTML = '';
        o.onLoaded(body, forms.find(f => f.id === id));
      } catch (err) { o.onError && o.onError(err.message); }
      finally {
        btn.innerHTML = was; btn.classList.remove('busy');
        box.querySelectorAll('.fp-item').forEach(b => { b.disabled = false; });
        o.onBusy && o.onBusy(false);
      }
    }
    function offer(file) {
      if (!saveBox) return;
      saveBox.innerHTML = '';
      if (!signedIn() || !file) return;
      const stem = file.name.replace(/\.[^.]+$/, '');
      if (forms.some(f => f.file_name === file.name)) return;  // already kept
      saveBox.innerHTML = `<div class="fp-save"><span>تستخدم هذا الملف كثيرًا؟</span>
        <button type="button" class="btn secondary sm">احفظه في «نماذجي»</button></div>`;
      const btn = saveBox.querySelector('button');
      btn.onclick = async () => {
        btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> جارٍ الحفظ…';
        const fd = new FormData(); fd.append('file', file); fd.append('kind', o.kind); fd.append('name', stem);
        try {
          const body = await call('/profile/forms', {method: 'POST', body: fd}, 'حفظ النموذج');
          forms.unshift(body.form);
          saveBox.innerHTML = `<p class="fp-saved" role="status">حُفظ في «نماذجي» باسم «<bdi>${esc(body.form.name)}</bdi>»؛ تجده هنا في المرة القادمة.</p>`;
          render();
        } catch (err) {
          saveBox.innerHTML = `<div class="alert error" role="alert">${esc(err.message)}</div>`;
        }
      };
    }
    const panel = box && box.closest('.tool-panel[data-tool]');
    if (panel) window.onToolOpen(panel.dataset.tool, load); else load();
    return {offer, reload: load};
  }
  window.FormPicker = {mount};
})();
