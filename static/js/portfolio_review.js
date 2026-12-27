// The principal's review of one sent portfolio: the notes under each element and the decision.
(function () {
  'use strict';
  const form = document.getElementById('pr-form'), out = document.getElementById('pr-msg');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  form.querySelectorAll('[data-status]').forEach(b => b.addEventListener('click', async () => {
    const notes = {};
    form.querySelectorAll('[data-note]').forEach(t => { if (t.value.trim()) notes[t.name] = t.value.trim(); });
    form.querySelectorAll('[data-status]').forEach(x => { x.disabled = true; });
    out.innerHTML = '';
    try {
      const r = await fetch('/school/api/portfolios/' + form.dataset.teacher, {method: 'PUT', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify({status: b.dataset.status, notes})});
      const d = await r.json().catch(() => ({}));
      if (!r.ok) throw new Error(d.detail || 'تعذّر الحفظ.');
      out.innerHTML = `<div class="alert ok" role="status">حُفظت المراجعة: «${esc(d.review.status_name)}». يراها المعلم في صفحته. <a href="/school/portfolios">العودة للقائمة</a></div>`;
      document.querySelectorAll('.page-head .pr-st').forEach(s => { s.className = 'pr-st pr-' + d.review.status; s.textContent = d.review.status_name; });
    } catch (err) {
      out.innerHTML = `<div class="alert error" role="alert">${esc(err.message)}</div>`;
    } finally { form.querySelectorAll('[data-status]').forEach(x => { x.disabled = false; }); }
  }));
})();
