// «نماذجي» in the profile: add, rename, make default, download and delete the saved forms.
(() => {
  const $ = id => document.getElementById(id);
  if (!$('fm-add')) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const toast = (t, k) => window.platformToast ? window.platformToast(esc(t), k || 'ok') : null;
  const ask = (t, o) => window.platformConfirm ? window.platformConfirm(t, o) : Promise.resolve(confirm(t));
  const size = b => b >= 1048576 ? `${(b / 1048576).toFixed(1)} ميجابايت` : `${Math.max(1, Math.round(b / 1024))} كيلوبايت`;
  const TOOLS = {slides_template: 'عرض بقالب المدرسة', exam_builder: 'معد الأسئلة'};
  const msg = (text, err) => { $('fm-msg').innerHTML = text ? `<div class="alert ${err ? 'error' : 'ok'}" role="status">${esc(text)}</div>` : ''; };
  async function call(url, init) {
    const res = await fetch(url, init);
    if (res.status === 401) { location.href = '/login?next=' + encodeURIComponent('/profile#forms'); throw new Error('سجّل الدخول من جديد.'); }
    const body = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(body.detail || 'تعذّر إتمام الطلب، أعد المحاولة.');
    return body;
  }
  let kinds = {}, forms = [];

  function setKind() {
    const k = kinds[$('fm-kind').value];
    if (!k) return;
    $('fm-file').accept = k.ext.join(',');
    $('fm-hint').textContent = `${k.hint}، حتى ${k.max_mb} ميجابايت.`;
  }
  $('fm-kind').onchange = setKind;
  $('fm-file').onchange = () => {
    const f = $('fm-file').files[0];
    $('fm-file-name').innerHTML = f ? `<bdi>${esc(f.name)}</bdi>` : 'لم يُختر ملف';
    if (f && !$('fm-name').value.trim()) $('fm-name').placeholder = f.name.replace(/\.[^.]+$/, '');
  };

  async function load() {
    try {
      const body = await call('/profile/forms');
      kinds = body.kinds; forms = body.forms;
      if (!$('fm-kind').options.length) {
        $('fm-kind').innerHTML = Object.entries(kinds).map(([k, v]) => `<option value="${k}">${esc(v.label)}</option>`).join('');
        setKind();
      }
      $('fm-count').textContent = `${body.count} من ${body.max}`;
      render();
    } catch (err) { msg(err.message, true); }
  }

  function render() {
    const box = $('fm-groups');
    if (!forms.length) { box.innerHTML = '<p class="muted fm-empty">لا توجد نماذج محفوظة بعد.</p>'; return; }
    box.innerHTML = Object.entries(kinds).map(([k, v]) => {
      const list = forms.filter(f => f.kind === k);
      if (!list.length) return '';
      return `<div class="fm-group"><h3>${esc(v.label)} <small class="muted">تُستخدم في: ${list[0].tools.map(t => esc(TOOLS[t] || t)).join('، ')}</small></h3>
        <ul class="fm-list">${list.map(f => `<li class="fm-item" data-id="${f.id}">
          <div class="fm-main"><b><bdi>${esc(f.name)}</bdi></b>${f.default ? ' <span class="fm-def">الافتراضي</span>' : ''}
            <span class="muted fm-meta"><bdi>${esc(f.file_name)}</bdi> · ${size(f.size)}</span></div>
          <div class="row fm-acts">
            ${f.default ? '' : '<button type="button" class="btn ghost sm" data-act="default">اجعله الافتراضي</button>'}
            <button type="button" class="btn ghost sm" data-act="rename">إعادة التسمية</button>
            <a class="btn ghost sm" href="/profile/forms/${f.id}/file" download>تنزيل</a>
            <button type="button" class="btn red sm" data-act="delete">حذف</button>
          </div></li>`).join('')}</ul></div>`;
    }).join('');
    box.querySelectorAll('.fm-item').forEach(li => {
      const id = Number(li.dataset.id), f = forms.find(x => x.id === id);
      li.querySelectorAll('[data-act]').forEach(b => { b.onclick = () => act(b.dataset.act, f, b); });
    });
  }

  async function act(what, f, btn) {
    msg('');
    try {
      if (what === 'default') {
        await call(`/profile/forms/${f.id}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({default: true})});
        toast(`«${f.name}» هو النموذج الافتراضي الآن`);
      } else if (what === 'rename') {
        const name = await window.inlineName(btn.parentElement, {value: f.name, label: 'الاسم الجديد للنموذج', max: 80});
        if (!name || name === f.name) return;
        await call(`/profile/forms/${f.id}`, {method: 'PUT', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({name})});
        toast('غُيّر اسم النموذج');
      } else if (what === 'delete') {
        if (!await ask(`حذف «${f.name}» من نماذجي؟ الملفات التي أنشأتها به تبقى كما هي.`, {title: 'حذف النموذج؟', ok: 'حذف', danger: true})) return;
        btn.disabled = true;
        await call(`/profile/forms/${f.id}`, {method: 'DELETE'});
        toast('حُذف النموذج');
      }
      await load();
    } catch (err) { msg(err.message, true); }
  }

  $('fm-add').onsubmit = async e => {
    e.preventDefault();
    msg('');
    const file = $('fm-file').files[0], k = kinds[$('fm-kind').value];
    if (!file) return msg('اختر ملف النموذج أولًا.', true);
    if (!k.ext.some(x => file.name.toLowerCase().endsWith(x))) return msg(`${k.label} يكون ملفًا بصيغة ${k.ext.map(x => x.slice(1)).join(' أو ')}.`, true);
    if (file.size > k.max_mb * 1048576) return msg(`حجم الملف يتجاوز ${k.max_mb} ميجابايت.`, true);
    const fd = new FormData();
    fd.append('file', file); fd.append('kind', $('fm-kind').value);
    fd.append('name', $('fm-name').value.trim()); fd.append('default', $('fm-default').checked ? '1' : '');
    const btn = $('fm-save'), was = btn.innerHTML;
    btn.disabled = true; btn.innerHTML = '<span class="spinner"></span> جارٍ الحفظ…';
    try {
      const body = await call('/profile/forms', {method: 'POST', body: fd});
      $('fm-file').value = ''; $('fm-name').value = ''; $('fm-name').placeholder = 'مثال: قالب مدرسة النور';
      $('fm-file-name').textContent = 'لم يُختر ملف'; $('fm-default').checked = false;
      msg(`حُفظ «${body.form.name}»؛ تجده في أداة ${body.form.tools.map(t => TOOLS[t] || t).join(' و')}.`);
      await load();
    } catch (err) { msg(err.message, true); }
    finally { btn.disabled = false; btn.innerHTML = was; }
  };
  load();
})();
