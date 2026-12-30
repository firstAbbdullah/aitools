// عرض بقالب المدرسة: the school's PowerPoint template, its slides shown as pictures to pick the cover, content and
// closing slides from; then the slides written or dictated, and the presentation built in the template.
// The slides are kept in this browser (localStorage); pictures too when there is room.
(() => {
  const $ = id => document.getElementById(`sl-${id}`);
  if (!$('drop') || window.__slidesTemplateReady) return;
  window.__slidesTemplateReady = true;
  const TOOL = 'slides_template', DRAFT = 'slides_template_draft', TPL = 'slides_template_tpl';
  const CFG = JSON.parse($('config').textContent);
  const L = CFG.limits;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const showError = (box, msg) => { $(box).innerHTML = msg ? `<div class="alert error" role="alert">${esc(msg)}</div>` : ''; };
  const slidesWord = n => n === 1 ? 'شريحة واحدة' : n === 2 ? 'شريحتان' : n >= 3 && n <= 10 ? `${n} شرائح` : `${n} شريحة`;
  const D = window.Dictation;

  async function post(url, body, step) {
    const init = body instanceof FormData ? {method: 'POST', body}
      : {method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify(body)};
    const res = await fetch(url, init).catch(() => { throw new Error('تعذّر الاتصال بالخادم؛ تحقق من اتصال الإنترنت ثم أعد المحاولة.'); });
    if (!res.ok) {
      const b = await res.json().catch(() => null);
      if (b && typeof b.detail === 'string' && b.detail) throw new Error(b.detail);
      if (res.status === 413) throw new Error('حجم الملف أو الصور أكبر من المسموح.');
      if (res.status === 429) throw new Error('طلبات كثيرة خلال وقت قصير؛ انتظر قليلًا ثم أعد المحاولة.');
      throw new Error(`تعذّر ${step}؛ أعد المحاولة.`);
    }
    return res;
  }
  function busy(btn, on, text) {
    btn.disabled = on;
    if (on) { btn.dataset.html = btn.innerHTML; btn.innerHTML = `<span class="spinner"></span> ${text}`; }
    else if (btn.dataset.html) { btn.innerHTML = btn.dataset.html; delete btn.dataset.html; }
  }

  // ---------- state ----------
  const blank = kind => ({kind, title: '', points: '', notes: '', image: null});
  let S = {title: '', subtitle: '', cover: true, slides: []};
  let tpl = null;  // {token, name, source, count, choices, choice}
  let built = null, view = null, role = 'cover';
  try { const d = JSON.parse(localStorage.getItem(DRAFT) || 'null'); if (d && Array.isArray(d.slides)) S = Object.assign(S, d); } catch (_) { /* dropped */ }
  try { tpl = JSON.parse(sessionStorage.getItem(TPL) || 'null'); } catch (_) { tpl = null; }
  let saveTimer = null;
  function save() {
    clearTimeout(saveTimer);
    saveTimer = setTimeout(() => {
      try { localStorage.setItem(DRAFT, JSON.stringify(S)); $('saved').textContent = 'حُفظت الشرائح في هذا المتصفح'; }
      catch (_) {
        try {  // no room for the pictures: keep the text
          localStorage.setItem(DRAFT, JSON.stringify({...S, slides: S.slides.map(s => ({...s, image: null}))}));
          $('saved').textContent = 'حُفظ النص في هذا المتصفح (الصور لا تُحفظ لكبر حجمها)';
        } catch (_) { $('saved').textContent = ''; }
      }
    }, 400);
    total();
  }
  function total() {
    const n = S.slides.filter(s => s.title.trim() || s.points.trim() || s.image).length + (S.cover ? 1 : 0);
    $('total').textContent = n ? slidesWord(n) : '';
  }

  // ---------- step 1: the template ----------
  const drop = $('drop'), input = $('file'), maxMb = Number(drop.dataset.maxMb) || 40;
  drop.addEventListener('click', () => input.click());
  drop.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); input.click(); } });
  ['dragenter', 'dragover'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.add('over'); }));
  ['dragleave', 'drop'].forEach(e => drop.addEventListener(e, ev => { ev.preventDefault(); drop.classList.remove('over'); }));
  drop.addEventListener('drop', ev => upload(ev.dataTransfer.files[0]));
  input.addEventListener('change', () => { upload(input.files[0]); input.value = ''; });

  async function upload(file) {
    showError('tpl-error', '');
    if (!file) return;
    const low = file.name.toLowerCase();
    if (/\.(ppt|pot)$/.test(low)) return showError('tpl-error', 'القالب بصيغة PowerPoint القديمة؛ افتحه في PowerPoint واحفظه بصيغة pptx ثم ارفعه.');
    if (!/\.(pptx|potx|ppsx)$/.test(low)) return showError('tpl-error', `صيغة «${file.name}» غير مدعومة؛ القالب ملف PowerPoint بصيغة pptx أو potx.`);
    if (file.size > maxMb * 1048576) return showError('tpl-error', `حجم الملف يتجاوز ${maxMb} ميجابايت.`);
    if (!file.size) return showError('tpl-error', 'الملف فارغ.');
    const fd = new FormData(); fd.append('files', file);
    drop.classList.add('busy');
    const label = drop.querySelector('b'), was = label.textContent;
    label.textContent = 'جارٍ قراءة القالب وعرض شرائحه…';
    try {
      loaded(await (await post(`/tools/${TOOL}/process`, fd, 'رفع القالب')).json());
      picker && picker.offer(file);
    } catch (err) { showError('tpl-error', err.message); }
    finally { drop.classList.remove('busy'); label.textContent = was; }
  }
  function loaded(body, saved) {
    tpl = body;
    if (saved) tpl.name = saved.name;
    try { sessionStorage.setItem(TPL, JSON.stringify(tpl)); } catch (_) { /* pictures too big to keep: fine */ }
    showTemplate();
    if (!S.slides.length) { S.slides.push(blank('content')); save(); render(); }
  }
  // a template kept in «نماذجي» (signed-in users)
  const picker = window.FormPicker && window.FormPicker.mount({
    kind: 'slides', tool: TOOL, box: $('forms'), saveBox: $('tpl-save'), onLoaded: loaded,
    onError: m => showError('tpl-error', m),
    onBusy: on => drop.classList.toggle('busy', on)});

  function showTemplate() {
    const has = !!tpl;
    $('drop-wrap').classList.toggle('hidden', has);
    $('tpl-done').classList.toggle('hidden', !has);
    $('editor').classList.toggle('hidden', !has);
    if (!has) return;
    $('tpl-name').innerHTML = `<bdi>${esc(tpl.name)}</bdi>`;
    $('tpl-info').textContent = tpl.source === 'slides'
      ? `${slidesWord(tpl.count)} في القالب؛ تُنسخ الشرائح التي تختارها لكل دور.`
      : 'القالب بلا شرائح؛ تُستخدم تخطيطاته (Layouts). اختر تخطيط الغلاف وتخطيط المحتوى.';
    document.querySelector('.sl-roles [data-role="closing"]').classList.toggle('hidden', tpl.source !== 'slides');
    $('tpl-notes').innerHTML = (tpl.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
    renderThumbs();
  }
  function renderThumbs() {
    const box = $('thumbs');
    box.innerHTML = '';
    tpl.choices.forEach((c, k) => {
      const b = document.createElement('button');
      b.type = 'button'; b.className = 'sl-thumb'; b.setAttribute('role', 'listitem');
      const tags = Object.entries(CFG.roles).filter(([r]) => tpl.choice[r] === c.index).map(([, l]) => `<span class="sl-tag">${esc(l)}</span>`).join('');
      const label = tpl.source === 'slides' ? `الشريحة ${k + 1}` : (c.name || `تخطيط ${k + 1}`);
      b.innerHTML = `${c.thumb ? `<img src="${c.thumb}" alt="">` : '<span class="sl-nothumb">بلا معاينة</span>'}
        <span class="sl-thumb-label"><bdi>${esc(label)}</bdi>${!c.title || !c.body ? ' <small>(بلا مكان واضح للنص)</small>' : ''}</span>
        <span class="sl-tags">${tags}</span>`;
      b.setAttribute('aria-label', `${label}${tags ? ' — ' + Object.entries(CFG.roles).filter(([r]) => tpl.choice[r] === c.index).map(([, l]) => l).join('، ') : ''}`);
      b.classList.toggle('on', tpl.choice[role] === c.index);
      b.onclick = () => { tpl.choice[role] = c.index; keepTpl(); renderThumbs(); };
      box.appendChild(b);
    });
    $('no-closing').classList.toggle('hidden', role !== 'closing');
    $('pick-tip').textContent = role === 'closing' ? 'اختر شريحة تُضاف في آخر العرض كما هي (مثل «شكرًا لكم»)، أو اختر «بدون شريحة ختام».'
      : role === 'cover' ? 'اختر الشريحة التي يوضع فيها عنوان العرض، وتُستخدم أيضًا لشرائح «عنوان قسم».'
      : 'اختر الشريحة التي تتكرر لكل شريحة محتوى: عنوان ونقاط.';
  }
  function keepTpl() { try { sessionStorage.setItem(TPL, JSON.stringify(tpl)); } catch (_) { /* fine */ } }
  document.querySelectorAll('.sl-roles [data-role]').forEach(b => {
    b.onclick = () => {
      role = b.dataset.role;
      document.querySelectorAll('.sl-roles [data-role]').forEach(x => {
        x.classList.toggle('active', x === b); x.setAttribute('aria-checked', x === b ? 'true' : 'false');
      });
      renderThumbs();
    };
  });
  $('no-closing').onclick = () => { tpl.choice.closing = null; keepTpl(); renderThumbs(); };
  $('tpl-change').onclick = () => { $('tpl-save').innerHTML = ''; tpl = null; sessionStorage.removeItem(TPL); showTemplate(); };

  // ---------- voice ----------
  $(D && D.supported ? 'voice-tip' : 'voice-off').classList.remove('hidden');
  const addMic = field => { const b = D && D.micFor(field); if (b) field.parentElement.appendChild(b); };

  // ---------- pictures: made smaller in the browser before they are sent ----------
  function shrink(file) {
    return new Promise((resolve, reject) => {
      if (!/^image\/(png|jpeg|webp)$/.test(file.type)) return reject(new Error('اختر صورة PNG أو JPG.'));
      if (file.size > 25 * 1048576) return reject(new Error('الصورة كبيرة جدًا.'));
      const url = URL.createObjectURL(file), img = new Image();
      img.onload = () => {
        const max = 1600, k = Math.min(1, max / Math.max(img.width, img.height));
        const c = document.createElement('canvas');
        c.width = Math.max(1, Math.round(img.width * k)); c.height = Math.max(1, Math.round(img.height * k));
        c.getContext('2d').drawImage(img, 0, 0, c.width, c.height);
        URL.revokeObjectURL(url);
        resolve(file.type === 'image/png' ? c.toDataURL('image/png') : c.toDataURL('image/jpeg', 0.86));
      };
      img.onerror = () => { URL.revokeObjectURL(url); reject(new Error('تعذّرت قراءة الصورة.')); };
      img.src = url;
    });
  }

  // ---------- step 2: the slides ----------
  const box = $('slides'), tplNode = $('slide-tpl');
  function add(kind, at) {
    if (S.slides.length >= L.slides) return showError('error', `الحد ${L.slides} شريحة في العرض.`);
    const s = blank(kind);
    if (at === undefined) S.slides.push(s); else S.slides.splice(at, 0, s);
    save(); render();
    const i = at === undefined ? S.slides.length - 1 : at;
    const node = box.children[i];
    if (node) { node.scrollIntoView({behavior: 'smooth', block: 'center'}); node.querySelector('[data-f="title"]').focus(); }
  }
  document.querySelectorAll('[data-sl-add]').forEach(b => { b.onclick = () => add(b.dataset.slAdd); });

  function render() {
    D && D.stop();
    box.innerHTML = '';
    S.slides.forEach((s, i) => {
      const node = tplNode.content.firstElementChild.cloneNode(true);
      const n = i + 1 + (S.cover ? 1 : 0);
      node.querySelector('.eb-part-title').textContent = `الشريحة ${n}`;
      node.id = `sl-s${i}`;
      node.classList.toggle('sl-section', s.kind === 'section');
      const f = name => node.querySelector(`[data-f="${name}"]`);
      f('kind').value = s.kind;
      f('kind').onchange = () => { s.kind = f('kind').value; save(); render(); };
      for (const k of ['title', 'points', 'notes']) {
        const el = f(k);
        el.value = s[k] || '';
        el.oninput = () => { s[k] = el.value; save(); if (k !== 'notes') drawStrip(); };
        addMic(el);
      }
      if (s.kind === 'section') {
        node.querySelector('.sl-points').firstChild.textContent = 'سطر تحت العنوان (اختياري)';
        f('points').rows = 1;
      }
      const thumb = node.querySelector('.sl-image-thumb'), noImg = node.querySelector('[data-act="no-image"]');
      if (s.image) { thumb.src = s.image; thumb.classList.remove('hidden'); noImg.classList.remove('hidden'); }
      f('image').onchange = async () => {
        const file = f('image').files[0];
        f('image').value = '';
        if (!file) return;
        try {
          if (S.slides.filter(x => x.image).length >= L.images && !s.image) throw new Error(`الحد ${L.images} صورة في العرض.`);
          s.image = await shrink(file); save(); render();
        } catch (err) { showError('error', err.message); }
      };
      noImg.onclick = () => { s.image = null; save(); render(); };
      if (s.kind === 'section') node.querySelector('.sl-image').classList.add('hidden');
      if (s.notes) node.querySelector('details').open = true;
      const act = a => node.querySelector(`[data-act="${a}"]`);
      act('up').disabled = i === 0; act('down').disabled = i === S.slides.length - 1;
      act('up').onclick = () => { [S.slides[i - 1], S.slides[i]] = [S.slides[i], S.slides[i - 1]]; save(); render(); };
      act('down').onclick = () => { [S.slides[i + 1], S.slides[i]] = [S.slides[i], S.slides[i + 1]]; save(); render(); };
      act('copy').onclick = () => {
        if (S.slides.length >= L.slides) return showError('error', `الحد ${L.slides} شريحة في العرض.`);
        S.slides.splice(i + 1, 0, {...s}); save(); render();
      };
      act('remove').onclick = () => {
        if ((s.title.trim() || s.points.trim()) && !confirm(`حذف الشريحة ${n}؟`)) return;
        S.slides.splice(i, 1); save(); render();
      };
      box.appendChild(node);
    });
    $('empty').classList.toggle('hidden', S.slides.length > 0);
    total();
    drawStrip();
  }
  // the small slides on the side: each one's title and a line per point; a click goes to it
  function drawStrip() {
    const strip = document.getElementById('sl-strip');
    if (!strip) return;
    const cover = S.cover ? `<button type="button" class="sl-mini cv" data-go="cover"><b>${esc(S.title || 'الغلاف')}</b><span class="sl-mini-n">1</span></button>` : '';
    strip.innerHTML = cover + S.slides.map((s, i) => {
      const lines = (s.points || '').split('\n').filter(x => x.trim()).slice(0, 3);
      return `<button type="button" class="sl-mini${s.kind === 'section' ? ' sec' : ''}${s.image ? ' img' : ''}" data-go="${i}"><b>${esc(s.title || '—')}</b>${s.kind === 'section' ? '' : lines.map(l => `<i style="width:${Math.min(90, 30 + l.length * 2)}%"></i>`).join('')}<span class="sl-mini-n">${i + 1 + (S.cover ? 1 : 0)}</span></button>`;
    }).join('') + '<button type="button" class="sl-mini add" data-go="add" aria-label="إضافة شريحة محتوى">+</button>';
  }
  document.getElementById('sl-strip')?.addEventListener('click', e => {
    const b = e.target.closest('[data-go]'); if (!b) return;
    if (b.dataset.go === 'add') return add('content');
    const node = b.dataset.go === 'cover' ? document.querySelector('#sl-editor .sl-cover') : box.children[+b.dataset.go];
    if (node) { node.scrollIntoView({behavior: 'smooth', block: 'start'}); node.querySelector('input[type=text]')?.focus({preventScroll: true}); }
  });

  // the deck's own fields
  $('title').value = S.title || ''; $('subtitle').value = S.subtitle || ''; $('has-cover').checked = S.cover !== false;
  $('title').oninput = () => { S.title = $('title').value; save(); drawStrip(); };
  $('subtitle').oninput = () => { S.subtitle = $('subtitle').value; save(); };
  $('has-cover').onchange = () => { S.cover = $('has-cover').checked; save(); render(); };
  for (const id of ['title', 'subtitle']) {
    const el = $(id), wrap = document.createElement('span');
    wrap.className = 'eb-with-mic'; el.replaceWith(wrap); wrap.appendChild(el); addMic(el);
  }
  $('subtitle').dataset.dictLines = '1';
  $('clear').onclick = () => {
    if (!S.slides.length || !confirm('مسح كل الشرائح؟ لا يمكن التراجع.')) return;
    S.slides = []; save(); render();
  };

  // pasting ready content: a title line, its points, an empty line between slides
  const BULLET = /^\s*(?:[•●▪■◦○◆♦\-–—*]|\(?[0-9٠-٩]{1,3}[)\-.]|[أ-ي][)\-])\s*/;
  function parsePaste(text) {
    const out = [];
    let cur = null;
    for (const raw of String(text).replace(/\r/g, '').split('\n')) {
      const line = raw.trim();
      if (!line) { cur = null; continue; }
      if (/^#+\s*/.test(line)) { cur = {...blank('content'), title: line.replace(/^#+\s*/, '')}; out.push(cur); continue; }
      if (!cur) { cur = {...blank('content'), title: line.replace(BULLET, '')}; out.push(cur); continue; }
      cur.points += (cur.points ? '\n' : '') + line.replace(BULLET, '');
    }
    return out;
  }
  $('paste-open').onclick = () => {
    const open = $('paste').classList.toggle('hidden') === false;
    $('paste-open').setAttribute('aria-expanded', String(open));
    if (open) $('paste-text').focus();
  };
  $('paste-cancel').onclick = () => { $('paste').classList.add('hidden'); $('paste-open').setAttribute('aria-expanded', 'false'); };
  $('paste-add').onclick = () => {
    const made = parsePaste($('paste-text').value);
    if (!made.length) return showError('error', 'لم نجد محتوى في النص الملصق.');
    const room = L.slides - S.slides.length;
    if (room <= 0) return showError('error', `الحد ${L.slides} شريحة في العرض.`);
    const empty = S.slides.length === 1 && !S.slides[0].title && !S.slides[0].points && !S.slides[0].image;
    if (empty) S.slides = [];
    S.slides.push(...made.slice(0, room));
    if (made.length > room) showError('error', `أُضيفت ${room} شريحة فقط؛ الحد ${L.slides} شريحة.`);
    else showError('error', '');
    $('paste-text').value = ''; $('paste').classList.add('hidden'); $('paste-open').setAttribute('aria-expanded', 'false');
    save(); render();
  };

  // ---------- step 3: build, preview, download ----------
  $('build').onclick = async () => {
    showError('error', '');
    D && D.stop();
    if (!tpl) return showError('error', 'ارفع قالب العرض أولًا.');
    const filled = S.slides.filter(s => s.title.trim() || s.points.trim() || s.image);
    if (!filled.length && !(S.cover && S.title.trim())) return showError('error', 'اكتب شريحة واحدة على الأقل.');
    const long = filled.find(s => s.points.split('\n').filter(x => x.trim()).length > L.points);
    if (long) return showError('error', `الشريحة «${long.title.slice(0, 40)}» فيها أكثر من ${L.points} نقطة؛ وزّعها على شريحتين.`);
    const body = {token: tpl.token, title: S.title, subtitle: S.subtitle, cover: S.cover, choice: tpl.choice,
      slides: filled.map(s => ({kind: s.kind, title: s.title, points: s.points.split('\n'), notes: s.notes, image: s.image || undefined}))};
    busy($('build'), true, 'جارٍ تجهيز العرض…');
    try {
      let out;
      try { out = await (await post(`/tools/${TOOL}/action/build`, body, 'تجهيز العرض')).json(); }
      catch (err) {
        if (/انتهت صلاحية/.test(err.message)) { tpl = null; sessionStorage.removeItem(TPL); showTemplate(); }
        throw err;
      }
      built = out.token;
      $('out-name').innerHTML = `<bdi>${esc(out.name)}</bdi>`;
      $('out-info').textContent = `بقالب «${tpl.name}»`;
      $('facts').innerHTML = out.facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v)}</dd></div>`).join('');
      $('notes').innerHTML = (out.warnings || []).map(w => `<div class="alert">${esc(w)}</div>`).join('');
      $('editor').classList.add('hidden'); $('tpl-card').classList.add('hidden'); $('result').classList.remove('hidden');
      showError('result-error', '');
      $('result').scrollIntoView({behavior: 'smooth', block: 'start'});
      $('wait').classList.remove('hidden');
      try {
        const res = await post(`/tools/${TOOL}/preview`, {token: built}, 'عرض المعاينة');
        if (view) URL.revokeObjectURL(view);
        view = URL.createObjectURL(await res.blob());
        $('frame').src = view;
      } catch (err) { showError('result-error', `${err.message} يمكنك تنزيل ملف PowerPoint.`); }
      finally { $('wait').classList.add('hidden'); }
    } catch (err) { showError('error', err.message); }
    finally { busy($('build'), false); }
  };
  document.querySelectorAll('#sl-result [data-fmt]').forEach(btn => {
    btn.onclick = async () => {
      showError('result-error', '');
      busy(btn, true, 'جارٍ التنزيل…');
      try {
        const res = await post(`/tools/${TOOL}/export/${btn.dataset.fmt}`, {token: built}, 'تنزيل الملف');
        const cd = res.headers.get('Content-Disposition') || '';
        const star = cd.match(/filename\*=UTF-8''([^;]+)/i);
        let name = `عرض.${btn.dataset.fmt}`;
        try { if (star) name = decodeURIComponent(star[1]); } catch (_) { /* keep */ }
        const a = Object.assign(document.createElement('a'), {href: URL.createObjectURL(await res.blob()), download: name});
        document.body.appendChild(a); a.click(); a.remove();
        setTimeout(() => URL.revokeObjectURL(a.href), 4000);
      } catch (err) { showError('result-error', err.message); }
      finally { busy(btn, false); }
    };
  });
  $('edit').onclick = () => { $('result').classList.add('hidden'); $('tpl-card').classList.remove('hidden'); $('editor').classList.remove('hidden'); };

  showTemplate();
  render();
})();
