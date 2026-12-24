// Makes the landing page interactive. Without it, every shelf shows and the forms still search the store.
(() => {
  const kes = (n) => `KES ${n.toLocaleString('en-KE')}`;
  const tabs = (box, show) => {
    box.classList.add('live');
    box.querySelectorAll('[data-rack]').forEach((r) => { r.hidden = r.dataset.rack !== show; });
    box.querySelectorAll('[data-show]').forEach((b) => b.setAttribute('aria-pressed', b.dataset.show === show));
  };
  const find = (form) => {
    const f = Object.fromEntries(new FormData(form)); let n = 0;
    form.querySelectorAll('.match').forEach((m) => {
      const d = m.querySelector('.item').dataset;
      const prices = (f.format ? [d[f.format]] : [d.soft, d.hard]).map(Number).filter(Boolean);
      const ok = (!f.category || d.category === f.category) && prices.length && (!f.max || Math.min(...prices) <= Number(f.max));
      if (ok) n += 1;
      m.hidden = !ok || n > 3;
    });
    form.querySelector('[data-none]').hidden = n > 0;
    form.querySelector('[data-count]').textContent = n === 1 ? 'See the 1 match' : n ? `See all ${n} matches` : 'Browse the store';
  };
  const earn = (box) => {
    const v = (k) => Number(box.querySelector(`[data-in=${k}]`).value); const set = (k, t) => { box.querySelector(`[data-out=${k}]`).textContent = t; };
    const total = v('price') * v('copies'); const mine = Math.round((total * box.dataset.earn) / 100);
    set('price', kes(v('price'))); set('copies', v('copies').toLocaleString('en-KE')); set('author', kes(mine)); set('publisher', kes(total - mine));
  };
  const start = () => { document.querySelectorAll('[data-tabs]').forEach((b) => tabs(b, '0')); document.querySelectorAll('[data-finder]').forEach(find); document.querySelectorAll('[data-earn]').forEach(earn); };
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-show]'); if (b) tabs(b.closest('[data-tabs]'), b.dataset.show); });
  document.addEventListener('input', (e) => { const f = e.target.closest('[data-finder]'); const c = e.target.closest('[data-earn]'); if (f) find(f); if (c) earn(c); });
  window.startLanding = start; start();
})();
