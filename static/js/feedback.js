// Ratings under each tool, the «اقترح فكرة» dialog, the first-visit tour, and the invite code from a link (?ref=).
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const csrf = () => document.querySelector('meta[name=csrf-token]')?.content || '';
  const send = async (url, opts = {}) => {
    const r = await fetch(url, {...opts, headers: {'Content-Type': 'application/json', 'X-CSRF-Token': csrf(), ...(opts.headers || {})}});
    const d = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(d.detail || 'تعذر إتمام الطلب.');
    return d;
  };
  const toast = (t, k) => window.platformToast ? window.platformToast(esc(t), k || 'ok') : null;
  const signedIn = (() => { try { return JSON.parse($('nav-data')?.textContent || '{}').signed_in; } catch (_) { return false; } })();

  // ---------- an invite link: kept until the visitor signs up (account.js sends it) ----------
  const ref = new URLSearchParams(location.search).get('ref');
  if (ref && /^[a-z0-9]{4,16}$/i.test(ref)) {
    try { localStorage.setItem('mj-ref', ref.toLowerCase()); } catch (_) {}
    const u = new URL(location.href); u.searchParams.delete('ref'); history.replaceState(null, '', u.pathname + u.search + u.hash);
  }

  // ---------- ratings: stars and a comment under each tool ----------
  function starsHtml(n) {
    return [1, 2, 3, 4, 5].map(i => `<button type="button" class="rate-star${i <= n ? ' on' : ''}" data-stars="${i}" aria-label="${i} من 5" aria-pressed="${i <= n}">★</button>`).join('');
  }
  function drawBox(box, mine, sum) {
    const n = mine?.stars || 0;
    box.innerHTML = `<div class="rate-row"><span class="rate-q">${n ? 'تقييمك للأداة' : 'ما رأيك في هذه الأداة؟'}</span>
        <span class="rate-stars" role="group" aria-label="التقييم">${starsHtml(n)}</span>
        ${sum ? `<span class="rate-sum muted">★ ${sum.avg} من ${sum.n} تقييم</span>` : ''}</div>
      <form class="rate-more"><input type="text" name="comment" maxlength="400" placeholder="تعليق قصير (اختياري): ما الذي أعجبك أو ما الذي ينقصها؟" value="${esc(mine?.comment || '')}">
        <button class="btn secondary sm" type="submit"${n ? '' : ' disabled'}>حفظ التقييم</button></form>`;
    box.dataset.stars = n;
  }
  async function save(box, stars, comment) {
    if (!signedIn) { document.querySelector('[data-open-login]')?.click(); toast('سجّل الدخول لتقييم الأداة.', 'warn'); return; }
    try {
      const d = await send('/api/ratings/' + box.dataset.rate, {method: 'POST', body: JSON.stringify({stars, comment})});
      drawBox(box, d.mine, d.summary); box.classList.remove('ask');
      toast('شكرًا، حُفظ تقييمك.');
    } catch (err) { toast(err.message, 'warn'); }
  }
  document.querySelectorAll('[data-rate]').forEach(box => {
    const pre = +box.dataset.mine || 0;
    drawBox(box, pre ? {stars: pre} : null, box.dataset.sum ? JSON.parse(box.dataset.sum) : null);
    if ('fetch' in box.dataset) send('/api/ratings/' + box.dataset.rate).then(d => { drawBox(box, d.mine, d.summary); box.dataset.loaded = '1'; }).catch(() => {});
    box.addEventListener('click', e => {  // a star only picks; «حفظ التقييم» saves the stars and the comment together
      const b = e.target.closest('[data-stars]'); if (!b) return;
      const n = +b.dataset.stars;
      box.dataset.stars = n;
      box.querySelectorAll('[data-stars]').forEach(x => { const on = +x.dataset.stars <= n; x.classList.toggle('on', on); x.setAttribute('aria-pressed', on); });
      box.querySelector('.rate-more [type=submit]').disabled = false;
      box.querySelector('[name=comment]').focus();
    });
    box.addEventListener('submit', e => {
      e.preventDefault();
      if (!+box.dataset.stars) return toast('اختر عدد النجوم أولًا.', 'warn');
      save(box, +box.dataset.stars, e.target.comment.value);
    });
    box.addEventListener('focusin', async () => {  // the saved comment, fetched once
      if (box.dataset.loaded || !signedIn || !+box.dataset.stars) return;
      box.dataset.loaded = '1';
      try { const d = await send('/api/ratings/' + box.dataset.rate); if (d.mine) box.querySelector('[name=comment]').value = d.mine.comment || ''; } catch (_) {}
    }, {once: true});
  });
  // after a first download from a tool, its rating box asks once
  document.addEventListener('click', e => {
    const el = e.target.closest('a[download], .dl, button');
    if (!el || !/(تنزيل|تحميل)/.test(el.textContent || '') && !el.hasAttribute('download')) return;
    const box = el.closest('.tool-panel, main')?.querySelector('[data-rate]');
    if (!box || +box.dataset.stars) return;
    let asked = {}; try { asked = JSON.parse(localStorage.getItem('mj-rate-asked') || '{}'); } catch (_) {}
    if (asked[box.dataset.rate]) return;
    asked[box.dataset.rate] = 1; try { localStorage.setItem('mj-rate-asked', JSON.stringify(asked)); } catch (_) {}
    setTimeout(() => { box.classList.add('ask'); box.scrollIntoView({block: 'nearest', behavior: 'smooth'}); }, 900);
  });

  // ---------- «اقترح فكرة» ----------
  const dlg = $('suggest-dlg');
  document.addEventListener('click', e => {
    if (!e.target.closest('[data-suggest]') || !dlg) return;
    e.preventDefault();
    $('suggest-msg').innerHTML = ''; dlg.showModal(); dlg.querySelector('textarea').focus();
  });
  $('suggest-form')?.addEventListener('submit', async e => {
    e.preventDefault();
    const f = e.target, btn = f.querySelector('[type=submit]');
    if (e.submitter?.value === 'cancel') return dlg.close();
    btn.disabled = true;
    try {
      await send('/api/suggestions', {method: 'POST', body: JSON.stringify({text: f.text.value, page: location.pathname})});
      f.reset(); dlg.close(); toast('وصل اقتراحك، شكرًا لك.');
    } catch (err) { $('suggest-msg').innerHTML = `<div class="alert error" role="status">${esc(err.message)}</div>`; }
    finally { btn.disabled = false; }
  });

  // ---------- the tour: a few steps on the home page, once per account (or from the menu) ----------
  const wantTour = window.MJ_TOUR || new URLSearchParams(location.search).get('tour') === '1';
  if (!wantTour || !$('toolList')) return;
  const visible = el => el && el.offsetParent !== null && el.getBoundingClientRect().width > 0;
  const pick = (...sels) => sels.map(s => document.querySelector(s)).find(visible);
  const STEPS = [
    {el: () => pick('.quick-search', '.search-trigger'), t: 'ابحث وانتقل', d: 'اكتب اسم أي أداة أو صفحة وانتقل إليها مباشرة. ومن أي صفحة اضغط Ctrl + K.'},
    {el: () => pick('#tool-cats'), t: 'تصنيف الأدوات', d: 'اعرض الأدوات حسب نوع عملك: الملفات، أو التدريس والصفوف، أو التخطيط.'},
    {el: () => pick('#toolList'), t: 'الأدوات', d: 'اختر أداة لتبدأ: ارفع ملفك، راجع النتيجة، ثم نزّلها PDF أو Excel أو Word. وأولها ملف الإنجاز.'},
    {el: () => pick('.mainnav a[href="/my-files"]', '.id-actions a[href="/my-files"]'), t: 'ملفاتي', d: 'كل ملف تصدّره يُحفظ هنا تلقائيًا، فترتّبه وتدمجه وتشاركه برابط.'},
    {el: () => pick('#account-toggle'), t: 'حسابك', d: 'من هنا ملفك الشخصي واشتراكك ودعوة زملائك، وتعيد هذه الجولة متى شئت.'},
    {el: () => pick('.colophon [data-suggest]'), t: 'اقترح فكرة', d: 'عندك فكرة أو ملاحظة؟ أرسلها من أسفل أي صفحة، ونقرأ كل اقتراح.'},
  ].filter(s => s.el());
  if (!STEPS.length) return;
  let at = 0;
  const shade = document.createElement('div'); shade.className = 'tour-spot';
  const card = document.createElement('div'); card.className = 'tour-card'; card.setAttribute('role', 'dialog'); card.setAttribute('aria-live', 'polite');
  document.body.append(shade, card);
  function finish() {
    shade.remove(); card.remove(); removeEventListener('resize', place); document.removeEventListener('keydown', keys);
    if (signedIn) send('/profile/tour-done', {method: 'POST', body: '{}'}).catch(() => {});
    const u = new URL(location.href); if (u.searchParams.has('tour')) { u.searchParams.delete('tour'); history.replaceState(null, '', u.pathname + u.search + u.hash); }
  }
  function place() {
    const el = STEPS[at].el(); if (!el) return;
    const r = el.getBoundingClientRect(), pad = 6;
    const top0 = Math.max(r.top, 4), h = Math.min(r.bottom, innerHeight * .62) - top0;  // a tall block: only its visible top part
    Object.assign(shade.style, {top: top0 - pad + 'px', left: r.left - pad + 'px', width: r.width + pad * 2 + 'px', height: Math.max(h, 24) + pad * 2 + 'px'});
    const cw = Math.min(340, innerWidth - 24), ch = card.offsetHeight || 180;
    let top = top0 + h + pad + 12;
    if (top + ch > innerHeight - 12) top = top0 - ch - pad - 12;          // no room below: above it
    top = Math.min(Math.max(12, top), innerHeight - ch - 12);              // and always on the screen
    Object.assign(card.style, {top: top + 'px', width: cw + 'px', left: Math.min(Math.max(12, r.left + r.width / 2 - cw / 2), innerWidth - cw - 12) + 'px'});
  }
  function show(i) {
    at = i;
    const s = STEPS[at], el = s.el();
    el.scrollIntoView({block: el.offsetHeight > innerHeight * .5 ? 'start' : 'center'});
    if (el.offsetHeight > innerHeight * .5) scrollBy(0, -90);
    card.innerHTML = `<p class="tour-n">${at + 1} من ${STEPS.length}</p><h3>${s.t}</h3><p>${s.d}</p>
      <div class="tour-acts"><button type="button" class="btn sm" data-tour="next">${at === STEPS.length - 1 ? 'انتهينا' : 'التالي'}</button>
      ${at ? '<button type="button" class="btn secondary sm" data-tour="back">السابق</button>' : ''}
      <button type="button" class="linkish" data-tour="skip">تخطي الجولة</button></div>`;
    requestAnimationFrame(place);
    card.querySelector('[data-tour=next]').focus();
  }
  card.addEventListener('click', e => {
    const a = e.target.closest('[data-tour]')?.dataset.tour; if (!a) return;
    if (a === 'next') at === STEPS.length - 1 ? finish() : show(at + 1);
    else if (a === 'back') show(at - 1);
    else finish();
  });
  const keys = e => { if (e.key === 'Escape') finish(); };
  document.addEventListener('keydown', keys);
  addEventListener('resize', place);
  addEventListener('scroll', place, {passive: true});
  setTimeout(() => show(0), 500);
})();
