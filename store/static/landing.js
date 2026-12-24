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
  // Photos behind the headline. Later ones load only when they are about to show, to save data.
  let timer;
  const carousel = (box) => {
    const slides = () => [...box.querySelectorAll('[data-slide]')]; const hold = box.querySelector('[data-hold]');
    const all = slides(); let at = 0; let playing = !matchMedia('(prefers-reduced-motion: reduce)').matches && !(navigator.connection && navigator.connection.saveData);
    const load = (img) => { if (img.dataset.src) { img.srcset = img.dataset.srcset; img.src = img.dataset.src; delete img.dataset.src; } };
    const usable = () => all.map((s, i) => i).filter((i) => !all[i].dataset.failed);
    const show = (n) => {
      at = n; load(all[n]);
      all.forEach((s, i) => s.classList.toggle('on', i === n));
      box.querySelectorAll('[data-to]').forEach((b, i) => { b.hidden = Boolean(all[i].dataset.failed); if (i === n) b.setAttribute('aria-current', 'true'); else b.removeAttribute('aria-current'); });
      box.querySelectorAll('[data-credit]').forEach((c, i) => { c.hidden = i !== n; });
      const ok = usable(); if (ok.length && playing) load(all[ok[(ok.indexOf(n) + 1) % ok.length]]);
    };
    const next = () => { const ok = usable(); if (ok.length > 1) show(ok[(ok.indexOf(at) + 1) % ok.length]); };
    const play = () => { clearInterval(timer); if (playing) timer = setInterval(() => { if (!document.hidden && box.isConnected) next(); }, 6000); hold.textContent = playing ? 'Pause' : 'Play'; };
    const failed = (i) => {
      all[i].dataset.failed = '1'; const ok = usable();
      // No photos at all, for example offline: go back to the wall of book covers.
      if (!ok.length) { clearInterval(timer); box.classList.remove('photo'); } else if (i === at) show(ok[0]);
    };
    all.forEach((s, i) => { s.addEventListener('error', () => failed(i)); if (i === 0 && s.complete && !s.naturalWidth && s.getAttribute('src')) failed(0); });
    box.addEventListener('click', (e) => { const b = e.target.closest('[data-to]'); if (b) { show(Number(b.dataset.to)); play(); } if (e.target.closest('[data-hold]')) { playing = !playing; play(); } });
    if (box.classList.contains('photo')) { show(at); play(); }
  };
  const start = () => { clearInterval(timer); document.querySelectorAll('[data-carousel]').forEach(carousel); document.querySelectorAll('[data-tabs]').forEach((b) => tabs(b, '0')); document.querySelectorAll('[data-finder]').forEach(find); document.querySelectorAll('[data-earn]').forEach(earn); };
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-show]'); if (b) tabs(b.closest('[data-tabs]'), b.dataset.show); });
  document.addEventListener('input', (e) => { const f = e.target.closest('[data-finder]'); const c = e.target.closest('[data-earn]'); if (f) find(f); if (c) earn(c); });
  window.startLanding = start; start();
})();
