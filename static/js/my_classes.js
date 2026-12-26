// «صفوفي» in the profile: the teacher's grades as cards in the site's four colours; a card opens that grade.
(() => {
  const box = document.getElementById('pf-classes');
  if (!box) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const TONES = ['accent', 'second', 'third', 'fourth'];
  const students = n => !n ? 'لا طلاب بعد' : n === 1 ? 'طالب واحد' : n === 2 ? 'طالبان' : n <= 10 ? `${n} طلاب` : `${n} طالبًا`;
  const subjects = n => !n ? 'لا مواد' : n === 1 ? 'مادة واحدة' : n === 2 ? 'مادتان' : n <= 10 ? `${n} مواد` : `${n} مادة`;
  const qs = n => !n ? 'لا أسئلة' : n === 1 ? 'سؤال واحد' : n === 2 ? 'سؤالان' : n <= 10 ? `${n} أسئلة` : `${n} سؤالًا`;
  fetch('/profile/question-bank').then(r => r.ok ? r.json() : Promise.reject()).then(body => {
    const grades = (body.grades || []).filter(g => !g.archived);
    box.innerHTML = grades.length ? grades.map((g, i) => `<a class="qb-tile" style="--tc:var(--${TONES[i % 4]})" href="/classes#g${g.id}">
        <b><bdi>${esc(g.name)}</bdi></b><small>${esc(students(g.students))}</small>
        <small>${esc(subjects(g.subjects.length))} · ${esc(qs(g.subjects.reduce((n, s) => n + s.counts.questions, 0)))}</small></a>`).join('')
      : '<p class="muted qb-empty">لم تضف صفوفًا بعد. <a class="btn secondary sm" href="/classes">+ أضف أول صف</a></p>';
  }).catch(() => { box.innerHTML = '<p class="muted">تعذّر عرض صفوفك الآن. <a href="/classes">افتح صفوفي</a>.</p>'; });
})();
