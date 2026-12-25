// Dictation shared by the tools (معد الأسئلة, عرض بقالب المدرسة): a mic button next to a field writes what the
// teacher says into it, with the browser's own speech recognition (Arabic, ar-SA); the voice never reaches the
// server. A notice at the top of the screen asks for the microphone and says how to allow it on the device in use.
(() => {
  if (window.Dictation) return;
  const esc = s => String(s ?? '').replace(/[&<>"']/g, c => ({'&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'}[c]));
  const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
  let rec = null, recBtn = null;
  function micFor(field) {
    if (!SR) return null;
    const b = document.createElement('button');
    b.type = 'button'; b.className = 'eb-mic'; b.title = 'إملاء بالصوت'; b.setAttribute('aria-label', 'إملاء بالصوت');
    b.setAttribute('aria-pressed', 'false');
    b.innerHTML = '<svg viewBox="0 0 24 24" width="18" height="18" aria-hidden="true"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/></svg>';
    b.onclick = () => toggleMic(b, field);
    return b;
  }
  function stopMic() {
    if (rec) { rec.stopped = true; try { rec.stop(); } catch (_) { /* already stopped */ } }
  }
  // ---------- the notice at the top of the screen: asking for the microphone, and how to allow it ----------
  const UA = navigator.userAgent || '';
  const DEVICE = /iPhone|iPad|iPod/.test(UA) || (/Macintosh/.test(UA) && navigator.maxTouchPoints > 1) ? 'ios'
    : /Android/.test(UA) ? 'android'
    : /Safari/.test(UA) && !/Chrome|Chromium|Edg\//.test(UA) ? 'mac-safari' : 'desktop';
  const HOW = {
    desktop: ['اضغط رمز القفل 🔒 (أو رمز الإعدادات) بجانب عنوان الموقع أعلى المتصفح.',
              'بجانب «الميكروفون» اختر «السماح».', 'حدّث الصفحة، ثم اضغط زر المايك مرة أخرى.'],
    android: ['اضغط رمز الإعدادات بجانب عنوان الموقع أعلى الشاشة.', 'اختر «الأذونات» ثم «الميكروفون» واجعله «السماح».',
              'ارجع للصفحة واضغط زر المايك. وإن بقي مقفلًا: من إعدادات الجوال ← التطبيقات ← Chrome ← الأذونات ← الميكروفون ← السماح.'],
    ios: ['اضغط «aA» (أو رمز الصفحة) بجانب عنوان الموقع.', 'اختر «إعدادات موقع الويب»، واجعل «الميكروفون» على «سماح».',
          'ارجع للصفحة واضغط زر المايك. وإن بقي مقفلًا: الإعدادات ← Safari ← الميكروفون ← سماح.'],
    'mac-safari': ['من شريط القوائم اختر Safari ← «إعدادات لهذا الموقع».', 'اجعل «الميكروفون» على «سماح».',
                   'اضغط زر المايك مرة أخرى.'],
  };
  const notice = document.createElement('div');
  notice.className = 'eb-notice hidden';
  notice.id = 'dict-notice';
  document.body.appendChild(notice);
  let noticeTimer = null;
  function hideNotice() { clearTimeout(noticeTimer); notice.classList.add('hidden'); notice.innerHTML = ''; }
  function showNotice(kind, title, text, steps, retry) {
    clearTimeout(noticeTimer);
    notice.className = `eb-notice ${kind}`;
    notice.setAttribute('role', kind === 'info' ? 'status' : 'alert');
    notice.innerHTML = `<div class="eb-notice-ico" aria-hidden="true"><svg viewBox="0 0 24 24" width="22" height="22"><rect x="9" y="3" width="6" height="11" rx="3"/><path d="M5.5 11a6.5 6.5 0 0 0 13 0M12 17.5V21M8.5 21h7"/></svg></div>
      <div class="eb-notice-body"><b>${esc(title)}</b>${text ? `<p>${esc(text)}</p>` : ''}
      ${steps ? `<ol>${steps.map(x => `<li>${esc(x)}</li>`).join('')}</ol>` : ''}
      <div class="eb-notice-acts">${retry ? '<button type="button" class="btn sm" data-n="retry">حاول مرة أخرى</button>' : ''}<button type="button" class="btn secondary sm" data-n="close">إغلاق</button></div></div>`;
    notice.querySelector('[data-n="close"]').onclick = hideNotice;
    const again = notice.querySelector('[data-n="retry"]');
    if (again) again.onclick = () => { hideNotice(); retry(); };
    if (kind === 'info') noticeTimer = setTimeout(hideNotice, 9000);
  }
  const blocked = retry => showNotice('warn', 'المايك مقفل لهذا الموقع',
    'الإملاء بالصوت يحتاج إذنك باستخدام المايك. افتحه هكذا:', HOW[DEVICE], retry);
  async function micState() {
    try { return (await navigator.permissions.query({name: 'microphone'})).state; } catch (_) { return 'unknown'; }
  }

  async function toggleMic(btn, field) {
    if (rec && recBtn === btn) return stopMic();
    stopMic();
    const again = () => toggleMic(btn, field);
    const state = await micState();
    if (state === 'denied') return blocked(again);
    if (state === 'prompt') {
      showNotice('info', 'اسمح باستخدام المايك', 'سيسألك المتصفح الآن (أعلى الشاشة) عن إذن المايك: اختر «السماح»، ثم تكلّم.');
    }
    const policy = document.permissionsPolicy || document.featurePolicy;
    if (policy && policy.allowsFeature && !policy.allowsFeature('microphone')) {
      return showNotice('warn', 'الإملاء بالصوت غير متاح في هذه الصفحة', 'حدّث الصفحة ثم حاول مرة أخرى؛ وإن تكرر فاكتب السؤال بلوحة المفاتيح.');
    }
    // what was in the field before, plus each finished phrase; the phrase still being heard is shown after it.
    // A key pressed while speaking (Enter for a new line) is kept: the field is read again first.
    // In a list (field.dataset.dictLines, e.g. the names of students) each phrase goes on its own line: a short pause
    // ends a phrase, and so does saying «التالي». Anywhere, saying «سطر جديد» starts a new line.
    const lines = !!field.dataset.dictLines;
    const top = Number(field.maxLength) > 0 ? field.maxLength : 2000;
    const NEXT = lines ? /(?:^|\s)(?:السطر التالي|التالي|سطر جديد)(?=$|[\s.،,؛])[.،,؛]?/g : /(?:^|\s)سطر جديد(?=$|[\s.،,؛])[.،,؛]?/g;
    let prefix = field.value, shown = '', last = field.value, heard = false, quiet = 0;
    const sep = p => !p.trim() ? '' : (lines || p.endsWith('\n')) ? (p.endsWith('\n') ? '' : '\n') : (/\s$/.test(p) ? '' : ' ');
    const add = t => {
      const parts = t.replace(NEXT, '\u2029').split('\u2029');
      parts.forEach((part, k) => {
        part = part.trim();
        if (k > 0 && !lines && prefix.trim() && !prefix.endsWith('\n')) prefix += '\n';
        if (part) prefix += sep(prefix) + part;
      });
    };
    const write = () => {
      field.value = (prefix + shown).slice(0, top);
      last = field.value;
      field.dispatchEvent(new Event('input', {bubbles: true}));
    };
    const finish = () => {
      if (heard && notice.classList.contains('info')) hideNotice();
      btn.classList.remove('on'); btn.setAttribute('aria-pressed', 'false');
      rec = null; recBtn = null;
    };
    // a list listens one phrase at a time and starts again by itself, until the button is pressed or it stays quiet
    function begin() {
      const r = new SR();
      r.lang = 'ar-SA'; r.interimResults = true;
      r.continuous = !lines && DEVICE !== 'ios';  // Safari on iPhone stops writing in continuous mode
      const done = new Set();
      let got = false, failed = '';
      r.onresult = ev => {
        if (!heard) { heard = true; if (notice.classList.contains('info')) hideNotice(); }
        got = true;
        if (field.value !== last) prefix = shown && field.value.endsWith(shown) ? field.value.slice(0, -shown.length) : field.value;
        if (!prefix.trim()) prefix = '';
        let interim = '';
        for (let i = ev.resultIndex; i < ev.results.length; i++) {
          const t = ev.results[i][0].transcript.trim();
          if (ev.results[i].isFinal) { if (!done.has(i) && t) { done.add(i); add(t); } }
          else interim += (interim ? ' ' : '') + t;
        }
        interim = interim.replace(NEXT, '\n').trim();
        shown = interim ? sep(prefix) + interim : '';
        write();
      };
      r.onaudiostart = () => {
        if (!heard) showNotice('info', 'أسمعك الآن… تكلّم', lines
          ? 'كل ما تقوله ثم تسكت قليلًا (أو تقول «التالي») يُكتب في سطر جديد. اضغط زر المايك مرة أخرى للإيقاف.'
          : 'يُكتب كلامك في الخانة وأنت تتكلم، وقل «سطر جديد» لتبدأ سطرًا. اضغط زر المايك مرة أخرى للإيقاف.');
      };
      r.onerror = ev => {
        failed = ev.error;
        if (ev.error === 'aborted' || (ev.error === 'no-speech' && heard)) return;
        if (ev.error === 'not-allowed' || ev.error === 'service-not-allowed') return blocked(again);
        if (ev.error === 'audio-capture') return showNotice('warn', 'لم نجد مايكًا', 'تأكد أن المايك موصول وغير مستخدم في برنامج آخر، ثم حاول مرة أخرى.', null, again);
        if (ev.error === 'no-speech') return showNotice('info', 'لم نسمع صوتًا', 'اضغط زر المايك وتكلّم بوضوح قريبًا منه.');
        if (ev.error === 'network') return showNotice('warn', 'تعذّر الإملاء بالصوت', 'الإملاء يحتاج اتصالًا بالإنترنت، ويعمل في Chrome وEdge وSafari (لا يعمل في Brave وOpera). تحقق من ذلك ثم حاول مرة أخرى.', null, again);
        if (ev.error === 'language-not-supported') return showNotice('warn', 'المتصفح لا يدعم الإملاء بالعربية', 'جرّب Chrome أو Edge أو Safari.');
        showNotice('warn', 'تعذّر الإملاء بالصوت', 'حاول مرة أخرى، أو استخدم زر المايك في لوحة مفاتيح الجوال.', null, again);
      };
      r.onend = () => {
        if (rec !== r) return;
        if (shown) { add(shown.trim()); shown = ''; write(); }  // a phrase the browser never finished is kept
        quiet = got ? 0 : quiet + 1;
        if (lines && heard && !r.stopped && (!failed || failed === 'no-speech') && quiet < 3) return begin();
        if (!heard && !failed && !r.stopped) {
          showNotice('warn', 'لم يُكتب شيء', 'تأكد أن المايك الصحيح مختار في المتصفح وغير مكتوم، وتكلّم قريبًا منه بعد ضغط الزر.', null, again);
        }
        finish();
      };
      rec = r;
      try { r.start(); } catch (_) { finish(); }
    }
    recBtn = btn;
    btn.classList.add('on'); btn.setAttribute('aria-pressed', 'true');
    begin();
    field.focus();
  }
  function withMic(field) {
    const wrap = document.createElement('span');
    wrap.className = 'eb-with-mic';
    field.replaceWith(wrap); wrap.appendChild(field);
    const b = micFor(field);
    if (b) wrap.appendChild(b);
    return wrap;
  }

  window.Dictation = {supported: !!SR, micFor, withMic, stop: stopMic};
})();
