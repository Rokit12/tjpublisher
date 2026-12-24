// Draws patterned covers and category tiles. Used by the server and the preview.
(function (root) {
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  // background, two pattern colours, and whether the text on it is dark
  const looks = [['#0f4c5c', '#ffb81c', '#ffffff'], ['#c4122f', '#ffd9d2', '#ffb81c'], ['#1d1a26', '#ffb81c', '#ff6b4a'], ['#1b6e4b', '#ffd45c', '#ffffff'], ['#ffffff', '#c4122f', '#1d1a26', 1], ['#2340a8', '#ffd45c', '#ff9fb0'], ['#ffc9d2', '#c4122f', '#2340a8', 1], ['#ff7a50', '#1d1a26', '#ffe08a', 1]];
  const rows = (w, h, f) => { let s = ''; for (let y = 0; y < 5; y += 1) for (let x = 0; x < 200 / w; x += 1) s += f(x * w, 110 + y * h, (x + y) % 2); return s; };
  const art = [
    (a, b) => rows(50, 38, (x, y, o) => `<circle cx="${x + 25}" cy="${y + 38}" r="24" fill="${o ? a : b}"/><circle cx="${x + 25}" cy="${y + 38}" r="13" fill="${o ? b : a}"/>`),
    (a, b) => rows(40, 38, (x, y, o) => `<path d="M${x + 20} ${y}l18 19-18 19-18-19z" fill="${o ? a : b}"/>`),
    (a, b) => rows(50, 38, (x, y, o) => `<path d="M${x} ${y + 38}l25-32 25 32z" fill="${o ? a : b}"/>`),
    (a, b) => rows(40, 38, (x, y, o) => `<path d="M${x + 4} ${y + 34}v-14a16 16 0 0 1 32 0v14z" fill="${o ? a : b}"/>`),
    (a, b) => rows(40, 38, (x, y, o) => `<path d="M${x + 4} ${y + 34}q0-30 32-30q0 30-32 30z" fill="${o ? a : b}"/>`),
    (a, b) => { let s = ''; for (let i = 0; i < 16; i += 1) { const t = (n) => { const r = (n * Math.PI) / 16; return `${(100 - 240 * Math.cos(r)).toFixed(1)} ${(300 - 240 * Math.sin(r)).toFixed(1)}`; }; if (i % 2) s += `<path d="M100 300L${t(i)}L${t(i + 1)}z" fill="${a}"/>`; } return `<svg x="0" y="112" width="200" height="188" viewBox="0 112 200 188">${s}<circle cx="100" cy="300" r="62" fill="${b}"/></svg>`; },
    (a, b) => rows(50, 38, (x, y, o) => `<path d="M${x} ${y + 4}h50a50 34 0 0 1-50 34z" fill="${o ? a : b}"/>`),
  ];
  const picture = (n, box = '0 0 200 300') => { const [bg, a, b] = looks[n % looks.length]; return `<svg viewBox="${box}" preserveAspectRatio="xMidYMid slice" aria-hidden="true"><path fill="${bg}" d="M0 0h200v300H0z"/>${art[(n * 3 + 1) % art.length](a, b)}`; };
  function cover(b) {
    return `<div class="cover made ${looks[b.id % looks.length][3] ? 'pale' : ''}" aria-hidden="true">${picture(b.id)}<path fill="#000" opacity=".18" d="M0 0h7v300H0z"/></svg><strong>${esc(b.title)}</strong><span>${esc(b.author)}</span></div>`;
  }
  // A category tile: n picks its colours, so neighbours always differ.
  cover.tile = (name, count, n) => `<a class="tile ${looks[n % looks.length][3] ? 'pale' : ''}" href="/books?category=${encodeURIComponent(name)}">${picture(n, '0 38 200 155')}</svg><strong>${esc(name)}</strong><span>${count} ${count === 1 ? 'book' : 'books'}</span></a>`;
  cover.esc = esc;
  if (typeof module !== 'undefined') module.exports = cover; else root.bookCover = cover;
}(this));
