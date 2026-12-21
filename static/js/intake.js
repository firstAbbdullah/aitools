// Files dropped anywhere on the home page: checked here (type, real contents, size) and matched with the tools that take them.
// Also: a "choose a file and we suggest the tool" button, and "try with a sample file" buttons in the tools.
(() => {
  const ws = document.getElementById('workspace');
  if (!ws || !window.PlatformWork) return;
  const $ = id => document.getElementById(id);
  const esc = s => String(s).replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (html, kind) => window.platformToast?.(html, kind);
  let nav = {tools: []};
  try { nav = JSON.parse($('nav-data').textContent); } catch (_) { /* no tools listed */ }
  const TOOLS = (nav.tools || []).filter(t => PlatformWork.inputOf?.(t.id));
  const maxMb = typeof MAX_MB === 'number' ? MAX_MB : 20;
  const maxImgMb = typeof MAX_IMAGE_MB === 'number' ? MAX_IMAGE_MB : maxMb;

  // ------------------------------------------------------------ what a file is (by its name and by its first bytes)
  const KIND = {
    '.pdf': 'pdf', '.xlsx': 'excel', '.xls': 'excel', '.csv': 'csv',
    '.png': 'image', '.jpg': 'image', '.jpeg': 'image', '.webp': 'image',
  };
  const KIND_LABEL = {pdf: 'PDF', excel: 'Excel', csv: 'CSV', image: 'صورة'};
  const extOf = name => { const m = /\.[^.]+$/.exec(name || ''); return m ? m[0].toLowerCase() : ''; };
  const starts = (b, sig, at = 0) => sig.every((v, i) => b[at + i] === v);
  const bytes = s => [...s].map(c => c.charCodeAt(0));
  function signatureOk(ext, b) {   // the same checks the server makes
    switch (ext) {
      case '.pdf': {
        const head = String.fromCharCode(...b.slice(0, 1024));
        return head.includes('%PDF-');
      }
      case '.xlsx': return starts(b, [0x50, 0x4B, 0x03, 0x04]);
      case '.xls': return starts(b, [0xD0, 0xCF, 0x11, 0xE0, 0xA1, 0xB1, 0x1A, 0xE1]);
      case '.png': return starts(b, [0x89, 0x50, 0x4E, 0x47, 0x0D, 0x0A, 0x1A, 0x0A]);
      case '.jpg': case '.jpeg': return starts(b, [0xFF, 0xD8, 0xFF]);
      case '.webp': return starts(b, bytes('RIFF')) && starts(b, bytes('WEBP'), 8);
      case '.csv': {
        const utf16 = starts(b, [0xFF, 0xFE]) || starts(b, [0xFE, 0xFF]);
        return utf16 || !b.slice(0, 1024).includes(0);
      }
      default: return false;
    }
  }
  const size = n => n >= 1048576 ? `${(n / 1048576).toFixed(1)} م.ب` : `${Math.max(1, Math.round(n / 1024))} ك.ب`;

  async function inspect(file) {
    const ext = extOf(file.name), kind = KIND[ext];
    const out = {file, ext, kind, name: file.name, size: file.size};
    if (!kind) return {...out, error: `الصيغة ${ext ? `«${esc(ext)}»` : 'غير المعروفة'} لا تعمل في أي أداة. الصيغ المقبولة: PDF وExcel وCSV والصور (PNG/JPG/WEBP).`};
    if (!file.size) return {...out, error: 'الملف فارغ.'};
    // a tool may take larger files (the PDF splitter): the largest limit among the tools for this format
    const limit = kind === 'image' ? maxImgMb : Math.max(maxMb, ...TOOLS.filter(t => (t.accept || []).includes(ext)).map(t => t.max_mb || maxMb));
    if (file.size > limit * 1048576) return {...out, error: `حجمه ${size(file.size)} وهو أكبر من الحد المسموح (${limit} م.ب).`};
    let head;
    try { head = new Uint8Array(await file.slice(0, 1024).arrayBuffer()); } catch (_) { return {...out, error: 'تعذّرت قراءة الملف.'}; }
    if (!signatureOk(ext, head)) return {...out, error: `محتواه لا يطابق صيغة ${KIND_LABEL[kind]}؛ ربما غُيّر امتداده أو أنه تالف.`};
    return out;
  }

  // ------------------------------------------------------------ which tools fit, and why
  const WHY = {
    trainer_schedule: {excel: 'يحوّل جدول المدربين إلى جدول أسبوعي منظم بالأيام والأوقات.', pdf: 'يقرأ جدول المدربين من PDF ويرتّبه أسبوعيًا.', image: 'يقرأ جدول المدربين من صورته.'},
    lesson_builder: {pdf: 'يصنع من نص الدرس بنك أسئلة وعرضًا تقديميًا.'},
    class_activities: {pdf: 'يولّد أنشطة صفية وأوراق عمل من محتوى الدرس.'},
    curriculum_planner: {pdf: 'يستخرج الوحدات والدروس من الفهرس ويوزعها على أسابيع الفصل.'},
    data_cleaner: {excel: 'يزيل التكرار والصفوف الفارغة ويوحّد الأرقام والمسافات.', csv: 'يزيل التكرار والصفوف الفارغة ويوحّد الأرقام والمسافات.'},
    pdf_ocr: {pdf: 'يستخرج النص من الصفحات الممسوحة ضوئيًا ويقارنه بأصلها.', image: 'يقرأ النص المكتوب في الصورة.'},
    pdf_splitter: {pdf: 'يقسّم الملف أو يدمج صفحاته أو يعيد ترتيبها.'},
  };
  const HINTS = [
    [/جدول|مدرب|schedule|timetable/i, 'trainer_schedule'],
    [/فهرس|محتويات|منهج|خطة|contents|syllabus/i, 'curriculum_planner'],
    [/درس|lesson/i, 'lesson_builder'],
    [/نشاط|أنشطة|activit/i, 'class_activities'],
    [/مسح|سكانر|scan/i, 'pdf_ocr'],
    [/بيانات|طلاب|أسماء|كشف|data|list/i, 'data_cleaner'],
  ];
  const openNow = () => ws.querySelector('.tool-panel:not(.hidden)')?.id?.replace(/^panel-/, '') || document.querySelector('[data-tool-tab][aria-selected=true]')?.dataset.toolTab;
  function suggest(items) {
    const multiple = id => PlatformWork.inputOf(id)?.multiple;
    const fits = TOOLS.filter(t => items.every(i => (t.accept || []).includes(i.ext)
        && (i.kind === 'image' || i.size <= (t.max_mb || maxMb) * 1048576))  // too large for this tool: not offered
      && (items.length === 1 || (multiple(t.id) && items.length <= (t.max_files > 1 ? t.max_files : 10))));  // one file per request: the tool runs them as a batch
    const names = items.map(i => i.name).join(' ');
    const current = openNow();
    const score = t => (HINTS.some(([re, id]) => id === t.id && re.test(names)) ? 2 : 0) + (t.id === current ? 1 : 0)
      + (items.length > 1 && multiple(t.id) ? 1 : 0);
    return fits.map((t, i) => ({t, s: score(t), i})).sort((a, b) => b.s - a.s || a.i - b.i).map(x => x.t);
  }

  // ------------------------------------------------------------ the dialog that lists the files and the tools
  const dlg = document.createElement('dialog');
  dlg.id = 'drop-dialog';
  dlg.className = 'drop-dialog';
  dlg.setAttribute('aria-labelledby', 'drop-title');
  dlg.innerHTML = `<div class="dialog-head"><h3 id="drop-title">اختر الأداة المناسبة</h3><button type="button" class="x" data-close aria-label="إغلاق">✕</button></div>
    <div class="dialog-body"><ul class="drop-files" id="drop-files"></ul><div id="drop-bad"></div>
    <p class="drop-lead" id="drop-lead"></p><div class="drop-tools" id="drop-tools"></div></div>`;
  document.body.appendChild(dlg);
  dlg.addEventListener('click', e => { if (e.target === dlg || e.target.closest('[data-close]')) dlg.close(); });

  let pending = [];
  async function intake(fileList) {
    const items = await Promise.all([...fileList].slice(0, 30).map(inspect));
    const good = items.filter(i => !i.error), bad = items.filter(i => i.error);
    pending = good.map(i => i.file);
    $('drop-files').innerHTML = good.map(i => `<li><span class="drop-kind k-${i.kind}">${KIND_LABEL[i.kind]}</span><bdi>${esc(i.name)}</bdi><small>${size(i.size)}</small></li>`).join('');
    $('drop-bad').innerHTML = bad.length ? `<div class="drop-bad" role="alert"><strong>${bad.length > 1 ? `لن تُستخدم ${bad.length} ملفات:` : 'لن يُستخدم هذا الملف:'}</strong><ul>${
      bad.map(i => `<li><bdi>${esc(i.name)}</bdi> — ${i.error}</li>`).join('')}</ul></div>` : '';
    const picks = good.length ? suggest(good) : [];
    const lead = $('drop-lead'), list = $('drop-tools');
    if (!good.length) { lead.textContent = ''; list.innerHTML = ''; }
    else if (!picks.length) {
      lead.textContent = good.length > 1 ? 'لا توجد أداة تأخذ هذه الملفات معًا. أفلت ملفًا واحدًا أو ملفات من الصيغة نفسها.' : 'لا توجد أداة مفعّلة تقبل هذا الملف حاليًا.';
      list.innerHTML = '';
    } else {
      lead.textContent = good.length > 1 ? `الأدوات التي تقبل هذه الملفات الـ${good.length} معًا:` : 'الأدوات التي تقبل هذا الملف:';
      const kind = good[0].kind;
      list.innerHTML = picks.map((t, n) => `<button type="button" class="drop-tool${n ? '' : ' best'}" data-drop-tool="${esc(t.id)}">
        <strong>${esc(t.name)}${n ? '' : ' <span class="drop-best">الأنسب</span>'}</strong>
        <span>${esc(WHY[t.id]?.[kind] || t.description || '')}</span></button>`).join('');
    }
    $('drop-title').textContent = good.length ? 'اختر الأداة المناسبة' : 'تعذّر استخدام الملف';
    if (!dlg.open) dlg.showModal();
    (list.querySelector('button') || dlg.querySelector('[data-close]')).focus();
  }
  $('drop-tools').addEventListener('click', e => {
    const b = e.target.closest('[data-drop-tool]');
    if (!b || !pending.length) return;
    const id = b.dataset.dropTool, files = pending;
    dlg.close();
    pending = [];
    PlatformWork.sendFile(id, PlatformWork.inputOf(id)?.multiple ? files : files[0]);
  });

  // ------------------------------------------------------------ dragging files over the page
  const layer = document.createElement('div');
  layer.id = 'drop-layer';
  layer.className = 'drop-layer no-print';
  layer.setAttribute('aria-hidden', 'true');
  layer.innerHTML = '<div class="drop-layer-card"><strong>أفلت الملف هنا</strong><span>سنتحقق منه ونقترح الأداة المناسبة له</span></div>';
  document.body.appendChild(layer);
  const hasFiles = e => [...(e.dataTransfer?.types || [])].includes('Files');
  const inZone = e => e.target?.closest?.('.dropzone, dialog');
  let hideTimer = 0;
  const show = on => { layer.classList.toggle('on', on); clearTimeout(hideTimer); if (on) hideTimer = setTimeout(() => show(false), 1500); };
  document.addEventListener('dragover', e => {
    if (!hasFiles(e)) return;
    if (inZone(e)) { show(false); return; }   // a tool's own box takes it as before
    e.preventDefault();
    e.dataTransfer.dropEffect = 'copy';
    show(true);
  });
  document.addEventListener('dragleave', e => { if (!e.relatedTarget) show(false); });
  document.addEventListener('drop', e => {
    show(false);
    if (!hasFiles(e) || inZone(e)) return;
    e.preventDefault();   // never let the browser open the file in place of the page
    if (e.dataTransfer.files.length) intake(e.dataTransfer.files);
  });

  // ------------------------------------------------------------ choosing a file (phones, keyboard): the same checks and suggestions
  const mast = document.querySelector('.mast-main .quick-search');
  if (mast) {
    const pick = document.createElement('input');
    pick.type = 'file';
    pick.multiple = true;
    pick.hidden = true;
    pick.id = 'intake-input';
    pick.accept = Object.keys(KIND).join(',');
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'intake-btn';
    btn.id = 'intake-btn';
    btn.innerHTML = '<span class="intake-ico" aria-hidden="true">⇪</span><span>اختر ملفًا وسنقترح الأداة المناسبة له</span><small>أو أفلته في أي مكان من الصفحة</small>';
    btn.onclick = () => pick.click();
    pick.onchange = () => { if (pick.files.length) intake(pick.files); pick.value = ''; };
    mast.after(btn, pick);
  }

  // ------------------------------------------------------------ "try with a sample file"
  function nameFrom(res, fallback) {
    const cd = res.headers.get('Content-Disposition') || '';
    const star = /filename\*=UTF-8''([^;]+)/i.exec(cd);
    if (star) try { return decodeURIComponent(star[1]); } catch (_) { /* fall through */ }
    const plain = /filename="?([^";]+)"?/i.exec(cd);
    return plain ? plain[1] : fallback;
  }
  TOOLS.filter(t => t.sample).forEach(t => {
    const zone = PlatformWork.inputOf(t.id)?.closest('.dropzone') || document.querySelector(`#panel-${t.id} .dropzone`);
    if (!zone || zone.parentElement.querySelector('.sample-row')) return;
    const row = document.createElement('div');
    row.className = 'sample-row no-print';
    row.innerHTML = `<button type="button" class="btn secondary sm sample-btn" data-sample="${esc(t.id)}"><span aria-hidden="true">✦</span> جرّب بملف تجريبي</button>
      <span class="sample-note">${esc(t.sample.about)} — بيانات مُختلَقة للتجربة فقط.</span>`;
    zone.after(row);
  });
  document.addEventListener('click', async e => {
    const b = e.target.closest('[data-sample]');
    if (!b || b.disabled) return;
    const id = b.dataset.sample;
    b.disabled = true;
    b.setAttribute('aria-busy', 'true');
    try {
      const res = await fetch(`/tools/${encodeURIComponent(id)}/sample`, {credentials: 'same-origin'});
      if (!res.ok) throw new Error('تعذّر تجهيز الملف التجريبي الآن.');
      const blob = await res.blob();
      const file = new File([blob], nameFrom(res, 'ملف تجريبي'), {type: blob.type});
      const input = PlatformWork.inputOf(id);
      if (!PlatformWork.sendFile(id, input?.multiple ? [file] : file, {quiet: true})) return;
      // a sample is for seeing the tool work: run its main step straight away where it has one
      const run = document.getElementById(input.id.replace(/-files?$/, '-run'));
      if (run && !run.disabled) setTimeout(() => { if (!run.disabled) run.click(); }, 0);
      toast(`فُتح الملف التجريبي «<bdi>${esc(file.name)}</bdi>». بياناته مُختلَقة بالكامل؛ جرّب الأداة ثم ارفع ملفك متى شئت.`);
    } catch (err) {
      toast(esc(err.message || 'تعذّر تجهيز الملف التجريبي.'), 'warn');
    } finally {
      b.disabled = false;
      b.removeAttribute('aria-busy');
    }
  });

  window.PlatformIntake = {intake, inspect, suggest};
})();
