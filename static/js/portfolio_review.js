// The principal's review of one sent portfolio: the notes under each element and the decision.
(function () {
  'use strict';
  const form = document.getElementById('pr-form'), out = document.getElementById('pr-msg');
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const sum = document.getElementById('pr-sum'), none = document.getElementById('pr-sum-none');
  function drawSum() {
    const items = [...form.querySelectorAll('.pp-part [data-note]')].filter(t => t.value.trim()).map(t => {
      const part = t.closest('.pp-part'), n = part.querySelector('.pp-n')?.textContent.trim() || '';
      const title = (part.querySelector('h2')?.textContent || '').replace(n, '').trim();
      return `<li><a href="#${esc(part.id)}" data-to="${esc(t.name)}"><b>${esc(n)}. ${esc(title)}:</b> ${esc(t.value.trim())}</a></li>`;
    });
    sum.innerHTML = items.join('');
    none.hidden = !!items.length;
  }
  form.addEventListener('input', e => { if (e.target.closest('.pp-part')) drawSum(); });
  sum.addEventListener('click', e => {
    const a = e.target.closest('[data-to]'); if (!a) return;
    e.preventDefault();
    const t = form.querySelector(`.pp-part [name="${a.dataset.to}"]`);
    t.scrollIntoView({behavior: 'smooth', block: 'center'}); t.focus({preventScroll: true});
  });
  drawSum();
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
