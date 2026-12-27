// «أضف شاهدًا»: a photo or a file straight into one element of the school portfolio (saved in the account).
(function () {
  'use strict';
  const $ = id => document.getElementById(id);
  const csrf = () => (document.querySelector('meta[name=csrf-token]') || {}).content || '';
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const form = $('pa-form');
  let file = null, url = null;
  const ready = () => { $('pa-save').disabled = !(file && form.key.value); };
  function choose(f) {
    if (url) URL.revokeObjectURL(url);
    file = f || null; url = null;
    $('pa-chosen').hidden = !file;
    if (file) {
      $('pa-name').textContent = file.name;
      const img = /^image\//.test(file.type);
      $('pa-thumb').hidden = !img;
      if (img) { url = URL.createObjectURL(file); $('pa-thumb').src = url; }
      if (!form.title.value) form.title.placeholder = file.name.replace(/\.[^.]+$/, '');
    }
    ready();
  }
  ['pa-camera', 'pa-file'].forEach(id => $(id).addEventListener('change', e => { choose(e.target.files[0]); e.target.value = ''; }));
  $('pa-clear').onclick = () => choose(null);
  form.addEventListener('change', e => { if (e.target.name === 'key') ready(); });
  form.addEventListener('submit', async e => {
    e.preventDefault();
    if (!file || !form.key.value) return;
    const fd = new FormData();
    fd.append('file', file); fd.append('key', form.key.value); fd.append('title', form.title.value.trim());
    $('pa-save').disabled = true; $('pa-save').textContent = 'جارٍ الحفظ…'; $('pa-msg').innerHTML = '';
    try {
      const r = await fetch('/portfolio/api/evidence', {method: 'POST', body: fd, headers: {'X-CSRF-Token': csrf()}, credentials: 'same-origin'});
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || (r.status === 413 ? 'حجم الملف أكبر من المسموح.' : 'تعذّر الحفظ، حاول مرة أخرى.'));
      const c = form.querySelector(`[data-count="${form.key.value}"]`); if (c) c.textContent = d.count;
      $('pa-msg').innerHTML = `<div class="alert ok" role="status">حُفظ الشاهد في «${esc(d.title)}». أضف شاهدًا آخر أو افتح ملف الإنجاز.</div>`;
      choose(null); form.title.value = ''; form.title.placeholder = 'مثال: درس تطبيقي — استراتيجية التعلم التعاوني';
    } catch (err) {
      $('pa-msg').innerHTML = `<div class="alert error" role="alert">${esc(err.message)}</div>`;
    } finally { $('pa-save').textContent = 'حفظ الشاهد'; ready(); }
  });
})();
