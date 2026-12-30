// Shared interface behaviour: appearance preferences, the quick-jump palette (Ctrl/Cmd+K),
// switching between tools without reloading, and small touches on the home page.
(() => {
  const $ = id => document.getElementById(id);
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const root = document.documentElement;
  let NAV = {tools: [], signed_in: false, admin: false, page: 'home'};
  try { NAV = Object.assign(NAV, JSON.parse($('nav-data').textContent)); } catch (e) { /* keep defaults */ }

  // ---------- appearance preferences ----------
  const OPTIONS = {
    theme: {label: 'وضع الألوان', items: [['light', 'نهاري'], ['dark', 'ليلي']]},
    accent: {label: 'لون التمييز', items: [['green', 'أخضر الحبر'], ['teal', 'بترولي'], ['ink', 'أزرق الحبر'], ['clay', 'طيني']]},
    density: {label: 'كثافة العرض', items: [['comfortable', 'مريح'], ['compact', 'مدمج']]},
    size: {label: 'حجم الخط', items: [['s', 'صغير'], ['m', 'متوسط'], ['l', 'كبير']]},
  };
  const current = () => ({theme: root.dataset.theme, accent: root.dataset.accent, density: root.dataset.density, size: root.dataset.size});
  let saveTimer = null;
  function setPref(key, value) {
    root.dataset[key] = value;
    const prefs = current();
    try { localStorage.setItem('ui-prefs', JSON.stringify(prefs)); } catch (e) { /* private mode */ }
    renderPrefs();
    syncTheme();
    if (NAV.signed_in) {
      clearTimeout(saveTimer);
      saveTimer = setTimeout(() => fetch('/profile/prefs', {method: 'POST', headers: {'Content-Type': 'application/json'},
        body: JSON.stringify(prefs)}).then(r => { if (r.ok) flash('حُفظ المظهر في حسابك'); }).catch(() => {}), 350);
    }
  }
  function flash(text) {
    document.querySelectorAll('.prefs-saved').forEach(el => { el.textContent = text; el.classList.add('on'); setTimeout(() => el.classList.remove('on'), 1600); });
  }
  function renderPrefs() {
    const cur = current();
    document.querySelectorAll('[data-prefs-panel]').forEach(panel => {
      panel.innerHTML = Object.entries(OPTIONS).map(([key, o]) => `
        <fieldset class="pref-group pref-${key}">
          <legend>${o.label}</legend>
          <div class="pref-options" role="radiogroup" aria-label="${o.label}">
            ${o.items.map(([v, l]) => `<button type="button" role="radio" class="pref-opt" data-pref="${key}" data-value="${v}"
              aria-checked="${cur[key] === v}"${key === 'accent' ? ` aria-label="${l}"` : ''}>${key === 'accent' ? `<span class="swatch sw-${v}" aria-hidden="true"></span>` : ''}${key === 'size' ? `<span class="size-glyph size-${v}" aria-hidden="true">أ</span>` : ''}${key === 'accent' ? '' : `<span>${l}</span>`}</button>`).join('')}
          </div>
        </fieldset>`).join('') + '<p class="prefs-saved" aria-live="polite"></p>';
    });
  }
  document.addEventListener('click', e => {
    const b = e.target.closest('[data-pref]');
    if (b) setPref(b.dataset.pref, b.dataset.value);
  });
  // keyboard: arrows move inside a radio group
  document.addEventListener('keydown', e => {
    const b = e.target.closest && e.target.closest('[data-pref]');
    if (!b || !['ArrowLeft', 'ArrowRight', 'ArrowUp', 'ArrowDown'].includes(e.key)) return;
    e.preventDefault();
    const opts = [...b.parentElement.querySelectorAll('[data-pref]')];
    const step = (e.key === 'ArrowLeft' || e.key === 'ArrowDown') ? 1 : -1;
    const next = opts[(opts.indexOf(b) + step + opts.length) % opts.length];
    setPref(next.dataset.pref, next.dataset.value);
    document.querySelector(`[data-pref="${next.dataset.pref}"][data-value="${next.dataset.value}"]`)?.focus();
  });
  // day / night switch in the top bar
  const themeBtn = $('theme-toggle');
  function syncTheme() {
    const dark = root.dataset.theme === 'dark';
    if (themeBtn) {
      themeBtn.setAttribute('aria-pressed', String(dark));
      themeBtn.title = dark ? 'التبديل إلى الوضع النهاري' : 'التبديل إلى الوضع الليلي';
    }
    const meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.content = dark ? '#161513' : '#F7F5F0';
  }
  function toggleTheme() {
    root.classList.add('theme-swap');
    setPref('theme', root.dataset.theme === 'dark' ? 'light' : 'dark');
    setTimeout(() => root.classList.remove('theme-swap'), 320);
  }
  themeBtn?.addEventListener('click', toggleTheme);
  syncTheme();
  renderPrefs();

  const pop = $('prefs-pop'), popBtn = $('prefs-toggle');
  function togglePrefs(open) {
    if (!pop) return;
    const on = open ?? pop.classList.contains('hidden');
    pop.classList.toggle('hidden', !on);
    popBtn?.setAttribute('aria-expanded', on);
    if (on) pop.querySelector('[aria-checked="true"]')?.focus();
  }
  popBtn?.addEventListener('click', e => { e.stopPropagation(); togglePrefs(); });
  $('prefs-close')?.addEventListener('click', () => { togglePrefs(false); popBtn?.focus(); });
  // composedPath() is taken at dispatch time, so a re-rendered option still counts as inside the panel
  document.addEventListener('click', e => { const path = e.composedPath(); if (pop && !pop.classList.contains('hidden') && !path.includes(pop) && !path.includes(popBtn)) togglePrefs(false); });

  // ---------- tools: open / switch without reloading ----------
  const ws = $('workspace');
  function openTool(id, opts = {}) {
    const panel = $('panel-' + id);
    if (!ws || !panel) return false;
    ws.classList.remove('hidden');
    document.querySelectorAll('.tool-panel').forEach(p => p.classList.toggle('hidden', p !== panel));
    document.querySelectorAll('.tool-card[data-tool]').forEach(c => c.classList.toggle('active', c.dataset.tool === id));
    document.querySelectorAll('[data-tool-tab]').forEach(t => {
      const on = t.dataset.toolTab === id;
      t.classList.toggle('active', on);
      t.setAttribute('aria-selected', on);
      t.tabIndex = on ? 0 : -1;
      if (on) t.scrollIntoView({block: 'nearest', inline: 'nearest'});
    });
    if (opts.push !== false && location.hash !== '#' + id) history.pushState({tool: id}, '', '#' + id);
    if (opts.scroll !== false) ws.scrollIntoView({behavior: matchMedia('(prefers-reduced-motion: reduce)').matches ? 'auto' : 'smooth', block: 'start'});
    const name = NAV.tools.find(t => t.id === id)?.name;
    if (name) document.title = `${name} — منجزي`;
    remember(id);
    return true;
  }
  // ---------- «آخر ما استخدمت»: the last four tools, on this device ----------
  const RECENT = 'mj-recent';
  const recentList = () => { try { const v = JSON.parse(localStorage.getItem(RECENT) || '[]'); return Array.isArray(v) ? v : []; } catch { return []; } };
  function remember(id) {
    try { localStorage.setItem(RECENT, JSON.stringify([id, ...recentList().filter(x => x !== id)].slice(0, 4))); } catch { /* */ }
    drawRecent();
  }
  function drawRecent() {
    const box = $('recent'), list = $('recent-list'); if (!box) return;
    const items = recentList().map(id => id === 'portfolio' ? {id, name: 'ملف الإنجاز', href: '/portfolio'}
      : (NAV.tools.find(t => t.id === id) && document.querySelector(`.tool-card[data-tool="${id}"]`) ? {id, name: NAV.tools.find(t => t.id === id).name} : null)).filter(Boolean);
    box.classList.toggle('hidden', !items.length);
    const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
    list.innerHTML = items.map(t => t.href ? `<a class="recent-it" href="${t.href}">${esc(t.name)}</a>` : `<button type="button" class="recent-it" data-recent-open="${t.id}">${esc(t.name)}</button>`).join('');
  }
  $('recent-list')?.addEventListener('click', e => { const b = e.target.closest('[data-recent-open]'); if (b) openTool(b.dataset.recentOpen); });
  document.querySelector('[data-recent="portfolio"]')?.addEventListener('click', () => { try { localStorage.setItem(RECENT, JSON.stringify(['portfolio', ...recentList().filter(x => x !== 'portfolio')].slice(0, 4))); } catch { /* */ } });
  drawRecent();
  function closeTool(opts = {}) {
    if (!ws) return;
    ws.classList.add('hidden');
    document.querySelectorAll('.tool-card[data-tool]').forEach(c => c.classList.remove('active'));
    document.title = 'منجزي';
    if (opts.push !== false && location.hash) history.pushState({}, '', location.pathname);
    if (opts.scroll !== false) document.querySelector('.tool-index')?.scrollIntoView({behavior: 'smooth', block: 'start'});
  }
  window.openTool = openTool;

  // ---------- tools by kind of use (chosen at sign-up or in the profile): that kind's tools show, the rest wait
  // behind «عرض كل الأدوات» ----------
  const audMore = $('aud-more');
  if (audMore) {
    const AUD = {teacher: 'معلم أو مدرب', student: 'طالب', staff: 'موظف أو إداري'};
    const toolsWord = n => n === 1 ? 'أداة واحدة' : n === 2 ? 'أداتان' : n >= 3 && n <= 10 ? `${n} أدوات` : `${n} أداة`;
    const cards = [...document.querySelectorAll('#toolList > .tc')];
    const syncAud = () => {
      const aud = root.dataset.aud, all = 'showAll' in root.dataset;
      const filtering = aud in AUD;
      const byAud = cards.filter(c => !filtering || all || (c.dataset.aud || '').split(' ').includes(aud));
      const shown = byAud.filter(c => !cat || (c.dataset.cat || '').split(' ').includes(cat));
      cards.forEach(c => { c.hidden = !shown.includes(c); });
      // number and width follow the cards shown (the colour is the card's job), so the rows stay even: wide+narrow, narrow+wide…
      shown.forEach((c, i) => {
        const idx = c.querySelector('.idx'); if (idx) idx.textContent = String(i + 1).padStart(2, '0');
        const pos = i + 1, n = shown.length;
        c.classList.remove('g-wide', 'g-narrow', 'g-full');
        c.classList.add(pos === n && n % 2 ? 'g-full' : pos % 4 < 2 ? 'g-wide' : 'g-narrow');
      });
      const hidden = cards.length - byAud.length;
      $('tools-note').textContent = filtering ? `${toolsWord(shown.length)} لـ«${AUD[aud]}» · اختر واحدة لتبدأ` : `${toolsWord(shown.length)} · اختر واحدة لتبدأ`;
      audMore.classList.toggle('hidden', !filtering || (!hidden && !all));
      $('aud-show-all').textContent = all ? `أدوات «${AUD[aud]}» فقط` : `عرض كل الأدوات (${toolsWord(hidden)} أخرى)`;
    };
    // the category chips narrow the cards shown (within the kind of use)
    let cat = '';
    document.querySelectorAll('#tool-cats .tcat').forEach(b => b.addEventListener('click', () => {
      cat = b.dataset.cat;
      document.querySelectorAll('#tool-cats .tcat').forEach(x => { x.classList.toggle('active', x === b); x.setAttribute('aria-pressed', x === b); });
      syncAud();
    }));
    $('aud-show-all').addEventListener('click', () => {
      if ('showAll' in root.dataset) delete root.dataset.showAll; else root.dataset.showAll = '';
      syncAud();
    });
    syncAud();
  }
  document.querySelectorAll('.tool-card[data-tool]').forEach(card => card.addEventListener('click', () => openTool(card.dataset.tool)));
  document.querySelectorAll('[data-tool-tab]').forEach(tab => tab.addEventListener('click', () => openTool(tab.dataset.toolTab, {scroll: false})));
  // home: the things on the teacher's desk open their tools
  document.querySelectorAll('[data-desk-tool]').forEach(b => b.addEventListener('click', () => openTool(b.dataset.deskTool)));
  $('ws-close')?.addEventListener('click', () => closeTool());
  document.querySelectorAll('[data-tool-close]').forEach(b => b.addEventListener('click', () => closeTool()));
  // a tool page's steps: the first until the person works in the tool, the second while they do, the last once a result
  // shows or they download (a step reached stays lit)
  document.querySelectorAll('.tool-panel').forEach(panel => {
    const steps = [...panel.querySelectorAll('.tp-step')], main = panel.querySelector('.tp-main');
    if (!steps.length || !main) return;
    let at = 1, t = 0;
    const show = n => { at = Math.max(at, n); steps.forEach(s => { const k = +s.dataset.step; s.classList.toggle('on', k === at); s.classList.toggle('done', k < at); }); };
    const results = () => [...main.querySelectorAll('[id$="-result"], [id$="result"]')].some(el => !el.closest('.hidden') && el.offsetParent !== null);
    ['input', 'change', 'drop'].forEach(ev => main.addEventListener(ev, e => { if (e.isTrusted) show(2); }));
    main.addEventListener('click', e => { if (e.target.closest('.dl, [id$="-download"], [id$="download"]')) show(3); });
    new MutationObserver(() => { clearTimeout(t); t = setTimeout(() => { if (results()) show(3); }, 150); })
      .observe(main, {subtree: true, attributes: true, attributeFilter: ['class', 'hidden']});
  });
  document.querySelector('.ws-tabs')?.addEventListener('keydown', e => {
    if (!['ArrowLeft', 'ArrowRight'].includes(e.key)) return;
    const tabs = [...document.querySelectorAll('[data-tool-tab]')];
    const i = tabs.findIndex(t => t.classList.contains('active'));
    const next = tabs[(i + (e.key === 'ArrowLeft' ? 1 : -1) + tabs.length) % tabs.length];  // RTL: left moves forward
    openTool(next.dataset.toolTab, {scroll: false});
    next.focus();
  });
  const fromHash = () => {
    const id = decodeURIComponent(location.hash.slice(1));
    if (id && $('panel-' + id)) openTool(id, {push: false, scroll: true});
    else if (ws && !ws.classList.contains('hidden')) closeTool({push: false, scroll: false});
  };
  window.addEventListener('popstate', fromHash);
  if (ws) {
    if (location.hash && $('panel-' + decodeURIComponent(location.hash.slice(1)))) fromHash();
    else if (document.querySelectorAll('.tool-card[data-tool]').length === 1) openTool(document.querySelector('.tool-card[data-tool]').dataset.tool, {push: false, scroll: false});
  }

  // ---------- quick-jump palette ----------
  const pal = $('palette'), input = $('palette-input'), list = $('palette-list');
  const ICON = {
    tool: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><rect x="4" y="4" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="4" width="6.5" height="6.5" rx="1"/><rect x="4" y="13.5" width="6.5" height="6.5" rx="1"/><rect x="13.5" y="13.5" width="6.5" height="6.5" rx="1"/></svg>',
    page: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M7 3.5h7l4 4v13H7z"/><path d="M14 3.5v4h4"/></svg>',
    action: '<svg viewBox="0 0 24 24" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" aria-hidden="true"><path d="M4 7h9M17 7h3M4 17h3M11 17h9"/><circle cx="15" cy="7" r="2"/><circle cx="9" cy="17" r="2"/></svg>',
  };
  const go = url => { location.href = url; };
  function commands() {
    const onHome = !!ws;
    const cmds = NAV.tools.map(t => ({group: 'الأدوات', kind: 'tool', title: t.name, hint: t.description,
      run: () => (onHome ? openTool(t.id) : go('/#' + t.id))}));
    cmds.push({group: 'صفحات', kind: 'page', title: 'الصفحة الرئيسية', hint: 'قائمة الأدوات وحالة الحساب', run: () => (onHome ? closeTool() : go('/'))});
    cmds.push({group: 'صفحات', kind: 'page', title: 'ملف الإنجاز', hint: 'خطوات متتالية: المؤهل والسيرة والشهادات، ثم الجدول والمنهج والدرس والأنشطة، وعروض الدروس وأسئلة الاختبارات، وحالات الضعف وعلاجها، وملف PDF أو Word واحد', run: () => go('/portfolio')});
    if (NAV.signed_in) {
      cmds.push({group: 'صفحات', kind: 'page', title: 'الملف', hint: 'الاسم والجهة والشعار', run: () => go('/profile#identity')});
      cmds.push({group: 'صفحات', kind: 'page', title: 'ملفاتي وتنزيلاتي', hint: 'الملفات المحفوظة، الضغط والدمج', run: () => go('/profile#my-files')});
      cmds.push({group: 'صفحات', kind: 'page', title: 'مسارات العمل', hint: 'ربط الأدوات في خطوات متتالية وتشغيلها بضغطة', run: () => go('/pipelines')});
    }
    if (NAV.admin) cmds.push({group: 'صفحات', kind: 'page', title: 'لوحة التحكم', hint: 'المستخدمون والأدوات والإحصائيات', run: () => go('/admin')});
    cmds.push({group: 'إجراءات', kind: 'action', title: 'تخصيص مظهر الواجهة', hint: 'اللون والكثافة وحجم الخط', run: () => setTimeout(() => togglePrefs(true), 0)});
    if (!NAV.signed_in) cmds.push({group: 'إجراءات', kind: 'action', title: 'تسجيل الدخول أو إنشاء حساب', hint: 'لحفظ ملفاتك وهويتك', run: () => document.querySelector('[data-open-login="user"]')?.click()});
    cmds.push({group: 'إجراءات', kind: 'action', title: root.dataset.theme === 'dark' ? 'الوضع النهاري' : 'الوضع الليلي', hint: 'وضع الألوان', run: toggleTheme, keep: true});
    Object.entries(OPTIONS.accent.items).forEach(([, [v, l]]) => cmds.push({group: 'إجراءات', kind: 'action', title: `لون التمييز: ${l}`, hint: '', run: () => setPref('accent', v), keep: true}));
    cmds.push({group: 'إجراءات', kind: 'action', title: root.dataset.density === 'compact' ? 'عرض مريح' : 'عرض مدمج', hint: 'كثافة العرض',
      run: () => setPref('density', root.dataset.density === 'compact' ? 'comfortable' : 'compact')});
    // drafts, the open tool's actions and shortcuts come from workflow.js
    let extra = [];
    try { extra = window.PALETTE_EXTRA?.() || []; } catch (_) { extra = []; }
    const acts = extra.filter(c => c.group === 'إجراءات');
    return [...extra.filter(c => c.group !== 'إجراءات'), ...cmds, ...acts];
  }
  // forgiving Arabic matching: ignore diacritics, unify alef/yaa/taa marbuta
  const norm = s => String(s || '').toLowerCase().replace(/[ً-ٰٟـ]/g, '')
    .replace(/[أإآٱ]/g, 'ا').replace(/ى/g, 'ي').replace(/ة/g, 'ه').replace(/ؤ/g, 'و').replace(/ئ/g, 'ي');
  let shown = [], active = 0;
  function renderPalette() {
    const q = norm(input.value.trim());
    const words = q.split(/\s+/).filter(Boolean);
    shown = commands().map(c => {
      const hay = norm(c.title + ' ' + c.hint);
      if (!words.every(w => hay.includes(w))) return null;
      const title = norm(c.title);
      const starts = w => title.split(' ').some(t => t.startsWith(w));
      const score = !words.length ? 0 : title.startsWith(words[0]) ? 0 : words.every(starts) ? 1 : words.every(w => title.includes(w)) ? 2 : 3;
      return {...c, score};
    }).filter(Boolean).sort((a, b) => a.score - b.score);
    active = Math.min(active, Math.max(shown.length - 1, 0));
    let last = '';
    list.innerHTML = shown.map((c, i) => {
      const head = c.group !== last ? `<li class="palette-group" role="presentation">${esc(c.group)}</li>` : '';
      last = c.group;
      return `${head}<li role="option" id="pal-${i}" class="palette-item ${i === active ? 'active' : ''}" aria-selected="${i === active}" data-i="${i}">
        <span class="pi-ico">${ICON[c.kind]}</span><span class="pi-text"><strong>${esc(c.title)}</strong>${c.hint ? `<span>${esc(c.hint)}</span>` : ''}</span>
        <span class="pi-enter" aria-hidden="true">↵</span></li>`;
    }).join('') || '<li class="palette-empty">لا توجد نتيجة مطابقة. جرّب كلمة أخرى مثل «جدول» أو «أنشطة».</li>';
    input.setAttribute('aria-activedescendant', shown.length ? 'pal-' + active : '');
  }
  function openPalette() {
    if (!pal) return;
    if (pal.open) return closePalette();
    document.querySelectorAll('dialog[open]').forEach(d => d !== pal && d.close());
    togglePrefs(false);
    input.value = ''; active = 0;
    renderPalette();
    pal.showModal();
    input.focus();
  }
  function closePalette() { if (pal?.open) pal.close(); }
  function runActive(i = active) {
    const c = shown[i];
    if (!c) return;
    if (!c.keep) closePalette();
    c.run();
    if (c.keep) renderPalette();
  }
  if (pal) {
    input.addEventListener('input', () => { active = 0; renderPalette(); });
    input.addEventListener('keydown', e => {
      if (e.key === 'ArrowDown' || e.key === 'ArrowUp') {
        e.preventDefault();
        if (!shown.length) return;
        active = (active + (e.key === 'ArrowDown' ? 1 : -1) + shown.length) % shown.length;
        renderPalette();
        $('pal-' + active)?.scrollIntoView({block: 'nearest'});
      } else if (e.key === 'Enter') { e.preventDefault(); runActive(); }
    });
    list.addEventListener('mousemove', e => {
      const li = e.target.closest('.palette-item');
      if (li && +li.dataset.i !== active) { active = +li.dataset.i; list.querySelectorAll('.palette-item').forEach(x => { const on = +x.dataset.i === active; x.classList.toggle('active', on); x.setAttribute('aria-selected', on); }); }
    });
    list.addEventListener('click', e => { const li = e.target.closest('.palette-item'); if (li) runActive(+li.dataset.i); });
    pal.addEventListener('click', e => { if (e.target === pal) closePalette(); });
  }
  document.addEventListener('keydown', e => {
    if ((e.ctrlKey || e.metaKey) && !e.altKey && (e.key === 'k' || e.key === 'K' || e.code === 'KeyK')) { e.preventDefault(); openPalette(); }
    else if (e.key === 'Escape' && pop && !pop.classList.contains('hidden')) togglePrefs(false);
  });
  document.querySelectorAll('[data-open-palette]').forEach(b => b.addEventListener('click', openPalette));
  if (/Mac|iPhone|iPad/.test(navigator.platform || '')) document.querySelectorAll('.st-keys kbd:first-child, .colophon-keys kbd:first-child').forEach(k => { k.textContent = '⌘'; });

  // ---------- home: date line and recent files ----------
  const today = $('today-line');
  if (today) {
    const d = new Date();
    const fmt = (cal, opts) => { try { return new Intl.DateTimeFormat('ar-SA-u-ca-' + cal + '-nu-latn', opts).format(d); } catch (e) { return ''; } };
    const parts = [fmt('gregory', {weekday: 'long'}), fmt('islamic-umalqura', {day: 'numeric', month: 'long', year: 'numeric'}),
      fmt('gregory', {day: 'numeric', month: 'long', year: 'numeric'})].filter(Boolean);
    if (parts.length) today.textContent = parts.join(' · ');
  }
  const recent = $('recent-files');
  if (recent) {
    const LABEL = {pdf: 'PDF', xlsx: 'Excel', pptx: 'PowerPoint', csv: 'CSV'};
    fetch('/profile/files').then(r => (r.ok ? r.json() : null)).then(d => {
      const files = (d && d.files || []).slice(0, 4);
      if (!files.length) return;
      $('recent-list').innerHTML = files.map(f => `<li><a href="/profile/files/${f.id}" download>
        <span class="mf-fmt ${f.fmt}">${LABEL[f.fmt] || f.fmt}</span><span class="rl-name"><bdi>${esc(f.name)}</bdi></span>
        <span class="rl-meta">${esc(new Date(f.created_at).toLocaleDateString('ar', {day: 'numeric', month: 'short'}))}</span></a></li>`).join('');
      recent.classList.remove('hidden');
    }).catch(() => {});
  }

  // ---------- in-page section nav: highlight the section in view ----------
  const navLinks = [...document.querySelectorAll('.page-nav a[href^="#"]')];
  if (navLinks.length && 'IntersectionObserver' in window) {
    const io = new IntersectionObserver(entries => entries.forEach(en => {
      if (en.isIntersecting) navLinks.forEach(a => a.classList.toggle('current', a.getAttribute('href') === '#' + en.target.id));
    }), {rootMargin: '-30% 0px -60% 0px'});
    navLinks.forEach(a => { const t = document.querySelector(a.getAttribute('href')); if (t) io.observe(t); });
  }
})();
