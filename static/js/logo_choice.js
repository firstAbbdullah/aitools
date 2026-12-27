// The choice before a logo is saved: as it is, or without its background (removed on the server).
// MJLogo.choose(file) resolves to the file to upload (the original or a PNG without background), or null.
(function () {
  'use strict';
  let dlg = null;
  const csrf = () => (document.querySelector('meta[name=csrf-token]') || {}).content || '';
  function build() {
    dlg = document.createElement('dialog');
    dlg.className = 'logo-dlg';
    dlg.setAttribute('aria-labelledby', 'logo-dlg-h');
    dlg.innerHTML = `<form method="dialog">
      <h2 id="logo-dlg-h">كيف تريد الشعار؟</h2>
      <p class="muted">اختر الشكل الذي يظهر في ملفاتك. يمكنك تغييره لاحقًا برفع الشعار من جديد.</p>
      <div class="logo-opts" role="radiogroup">
        <label class="logo-opt"><input type="radio" name="logo-mode" value="clear">
          <span class="logo-prev checker" data-prev="clear"><span class="muted">جارٍ إزالة الخلفية...</span></span>
          <b>بدون خلفية</b><small class="muted" data-note="clear">يزيل الموقع لون الخلفية حول الشعار.</small></label>
        <label class="logo-opt"><input type="radio" name="logo-mode" value="keep">
          <span class="logo-prev checker" data-prev="keep"></span>
          <b>كما هو</b><small class="muted">يُرفع الشعار بخلفيته.</small></label>
      </div>
      <div class="row logo-acts"><button class="btn" value="ok" id="logo-dlg-ok">متابعة</button><button class="btn ghost" value="cancel" formnovalidate>إلغاء</button></div>
    </form>`;
    document.body.appendChild(dlg);
  }
  async function clear(file) {
    const fd = new FormData();
    fd.append('file', file);
    const r = await fetch('/api/logo/remove-background', {method: 'POST', body: fd, headers: {'X-CSRF-Token': csrf()}, credentials: 'same-origin'});
    if (!r.ok) {
      let m = 'تعذّرت إزالة الخلفية.';
      try { m = (await r.json()).detail || m; } catch (e) { /* not JSON */ }
      throw new Error(m);
    }
    return r.blob();
  }
  function choose(file) {
    if (!file) return Promise.resolve(null);
    if (!dlg) build();
    const urls = [], img = (blob, alt) => { const u = URL.createObjectURL(blob); urls.push(u); return `<img src="${u}" alt="${alt}">`; };
    const q = s => dlg.querySelector(s);
    q('[data-prev=keep]').innerHTML = img(file, 'الشعار كما هو');
    q('[data-prev=clear]').innerHTML = '<span class="muted">جارٍ إزالة الخلفية...</span>';
    q('[data-note=clear]').textContent = 'يزيل الموقع لون الخلفية حول الشعار.';
    const clearIn = q('[value=clear]'), keepIn = q('[value=keep]');
    clearIn.disabled = true; clearIn.closest('.logo-opt').classList.remove('off');
    keepIn.checked = true;
    let cleared = null;
    const job = clear(file).then(blob => {
      cleared = blob;
      q('[data-prev=clear]').innerHTML = img(blob, 'الشعار بدون خلفية');
      clearIn.disabled = false; clearIn.checked = true;
    }).catch(err => {
      q('[data-prev=clear]').innerHTML = '<span class="muted">—</span>';
      q('[data-note=clear]').textContent = err.message;
      clearIn.closest('.logo-opt').classList.add('off');
    });
    dlg.returnValue = '';
    dlg.showModal();
    return new Promise(resolve => {
      dlg.addEventListener('close', async () => {
        if (dlg.returnValue !== 'ok') { urls.forEach(URL.revokeObjectURL); return resolve(null); }
        if (q('[value=clear]').checked) await job;
        urls.forEach(URL.revokeObjectURL);
        if (q('[value=clear]').checked && cleared) {
          const stem = (file.name || 'logo').replace(/\.[^.]+$/, '');
          return resolve(new File([cleared], stem + '.png', {type: 'image/png'}));
        }
        resolve(file);
      }, {once: true});
    });
  }
  window.MJLogo = {choose};
})();
