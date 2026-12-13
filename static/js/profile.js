// Pre-fills every tool from the signed-in user's profile (window.PROFILE). Fields stay editable.
(() => {
  const P = window.PROFILE;
  if (!P) return;
  document.querySelectorAll('[data-profile]').forEach(el => {
    const value = P[el.dataset.profile];
    if (!value || el.value.trim()) return;  // never overwrite what the user (or a saved draft) already typed
    el.value = value;
    el.dispatchEvent(new Event('input', {bubbles: true}));
    el.dispatchEvent(new Event('change', {bubbles: true}));
  });
  if (!P.logo_url) return;
  fetch(P.logo_url, {credentials: 'same-origin'})
    .then(r => (r.ok ? r.blob() : Promise.reject()))
    .then(blob => new Promise(resolve => { const fr = new FileReader(); fr.onload = () => resolve(fr.result); fr.readAsDataURL(blob); }))
    .then(dataUrl => { window.PROFILE_LOGO_DATA = dataUrl; document.dispatchEvent(new CustomEvent('profile:logo', {detail: dataUrl})); })
    .catch(() => {});
})();
