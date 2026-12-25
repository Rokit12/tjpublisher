// Small helpers for every page: phone menu, tables that stack on phones, show password, no double submits.
(() => {
  document.documentElement.classList.add('js');
  const label = () => document.querySelectorAll('.scroll td:not([data-l])').forEach((td) => {
    const th = td.closest('table').rows[0].cells[td.cellIndex]; td.dataset.l = th && th.tagName === 'TH' ? th.textContent : '';
  });
  const start = () => { label(); const tab = document.querySelector('.side [aria-current]'); if (tab) tab.parentElement.scrollLeft = tab.offsetLeft - tab.parentElement.offsetLeft - 60; new MutationObserver(label).observe(document.body, { childList: true, subtree: true }); };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start();
  document.addEventListener('click', (e) => {
    const menu = e.target.closest('[data-menu]'); const eye = e.target.closest('[data-eye]');
    if (menu) menu.setAttribute('aria-expanded', document.body.classList.toggle('menu-open'));
    if (eye) { const i = eye.parentElement.querySelector('input'); const show = i.type === 'password'; i.type = show ? 'text' : 'password'; eye.textContent = show ? 'Hide' : 'Show'; eye.setAttribute('aria-label', `${show ? 'Hide' : 'Show'} password`); }
  });
  window.storeCart = (n) => document.querySelectorAll('[data-cart-count]').forEach((c) => { c.textContent = n; c.hidden = !n; });
  document.addEventListener('click', (e) => {
    document.querySelectorAll('.add details[open]').forEach((d) => { if (!d.contains(e.target)) d.open = false; });
  });
  // A second tap on a slow connection would send the form twice.
  document.addEventListener('submit', (e) => {
    if (e.defaultPrevented || e.target.method !== 'post') return;
    if (e.target.dataset.busy) e.preventDefault(); else e.target.dataset.busy = '1';
  });
  addEventListener('pageshow', () => document.querySelectorAll('[data-busy]').forEach((f) => { delete f.dataset.busy; }));
})();
