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
  // Add to cart without leaving the page, so people can keep shopping.
  const toast = (text, ok) => {
    let t = document.querySelector('.toast'); if (!t) { t = document.createElement('div'); t.className = 'toast'; t.setAttribute('role', 'status'); document.body.append(t); }
    t.innerHTML = '<p></p><div><a class="button" href="/cart">View cart</a><button type="button" class="quiet" data-close>Continue shopping</button></div>';
    t.querySelector('p').textContent = text; t.querySelector('a').hidden = !ok; t.hidden = false; clearTimeout(toast.timer); toast.timer = setTimeout(() => { t.hidden = true; }, 7000);
  };
  window.storeToast = toast;
  window.storeCart = (n) => document.querySelectorAll('[data-cart-count]').forEach((c) => { c.textContent = n; c.hidden = !n; });
  document.addEventListener('click', (e) => {
    if (e.target.closest('[data-close]')) e.target.closest('.toast').hidden = true;
    document.querySelectorAll('.add details[open]').forEach((d) => { if (!d.contains(e.target)) d.open = false; });
  });
  document.addEventListener('submit', async (e) => {
    const f = e.target; if (!f.matches('[data-cart]') || e.defaultPrevented || (e.submitter && e.submitter.name === 'buy')) return;
    e.preventDefault(); if (f.dataset.sending) return; f.dataset.sending = '1';
    try {
      const r = await fetch('/cart', { method: 'POST', headers: { Accept: 'application/json' }, body: new URLSearchParams(new FormData(f, e.submitter)) });
      const d = (r.headers.get('content-type') || '').includes('json') ? await r.json() : { text: 'This page has been open for a while. Reload it and try again.' };
      if (r.ok) window.storeCart(d.count); toast(d.text, r.ok);
    } catch { toast('That did not go through. Check your connection and try again.', false); }
    delete f.dataset.sending; const m = f.querySelector('details'); if (m) m.open = false;
  });
  // Shop filters: on a wide screen they apply at once. On a phone the reader picks several, then taps "Show books".
  document.addEventListener('change', (e) => { if (e.target.form && e.target.form.id === 'filters' && (e.target.name === 'sort' || matchMedia('(min-width:801px)').matches)) e.target.form.requestSubmit(); });
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-filters]'); if (b) b.setAttribute('aria-expanded', b.closest('[data-shop]').classList.toggle('open')); });
  document.addEventListener('formdata', (e) => { if (e.target.getAttribute('action') === '/books') [...new Set(e.formData.keys())].forEach((k) => { const v = e.formData.getAll(k).filter(Boolean); e.formData.delete(k); v.forEach((x) => e.formData.append(k, x)); }); });
  // A second tap on a slow connection would send the form twice.
  document.addEventListener('submit', (e) => {
    if (e.defaultPrevented || e.target.method !== 'post') return;
    if (e.target.dataset.busy) e.preventDefault(); else e.target.dataset.busy = '1';
  });
  addEventListener('pageshow', () => document.querySelectorAll('[data-busy]').forEach((f) => { delete f.dataset.busy; }));
})();
