// The browse page: side filters, sorting and results. Used by the server and the preview.
(function (root) {
  const esc = (s) => String(s ?? '').replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
  const kes = (n) => `KES ${n.toLocaleString('en-KE')}`;
  const SORTS = { new: 'Newest', top: 'Top sellers', low: 'Price: low to high', high: 'Price: high to low', title: 'Title: A to Z' };
  const FORMATS = { soft: 'Soft copy', hard: 'Printed copy' };
  const PER_PAGE = 24;
  const priceName = (r) => { const [a, b] = r.split('-').map(Number); return !b ? `Over ${kes(a)}` : a ? `${kes(a)} to ${b.toLocaleString('en-KE')}` : `Up to ${kes(b)}`; };

  // One format adds straight away. Two formats ask which one first.
  shop.add = (b, csrf) => {
    const form = (inner) => `<form class="add" method="post" action="/cart" data-cart><input type="hidden" name="_csrf" value="${esc(csrf || '')}"><input type="hidden" name="book" value="${b.id}">${inner}</form>`;
    if (b.soft && b.hard) return form(`<details><summary class="button quiet" aria-label="Add ${esc(b.title)} to cart">Add to cart</summary><div><button name="format" value="soft"><span>Soft copy</span> ${kes(b.soft)}</button><button name="format" value="hard"><span>Printed</span> ${kes(b.hard)}</button></div></details>`);
    return form(`<button class="quiet" name="format" value="${b.soft ? 'soft' : 'hard'}" aria-label="Add ${esc(b.title)} to cart">Add to cart</button>`);
  };

  // books: { id, title, author, category, soft, hard, sold }, prices in KES (0 = not sold in that format)
  function shop(books, query, { cats, picture, add }) {
    const all = (k) => [...new Set(query.getAll(k).map((v) => v.trim().slice(0, 80)).filter(Boolean))].slice(0, 20); const one = (k) => all(k)[0] || '';
    const f = { q: one('q'), category: all('category'), author: all('author'), format: FORMATS[one('format')] ? one('format') : '', sort: SORTS[one('sort')] ? one('sort') : 'new', price: /^\d{1,6}-\d{0,6}$/.test(one('price')) ? one('price') : '' };
    if (!f.price && /^[1-9]\d{0,5}$/.test(one('max'))) f.price = `0-${one('max')}`;
    const prices = (b) => (f.format ? [b[f.format]] : [b.soft, b.hard]).filter(Boolean);
    const low = (b) => Math.min(...prices(b));
    const [min, max] = f.price ? f.price.split('-').map(Number) : [0, 0]; const words = f.q.toLowerCase().split(/\s+/);
    const tests = {
      q: (b) => { const t = `${b.title} ${b.author} ${b.category}`.toLowerCase(); return words.every((w) => t.includes(w)); },
      category: (b) => !f.category.length || f.category.includes(b.category),
      author: (b) => !f.author.length || f.author.includes(b.author),
      format: (b) => prices(b).length > 0,
      price: (b) => !f.price || prices(b).some((p) => p >= min && (!max || p <= max)),
    };
    // Each count answers "how many would I get if I picked this?", so it ignores its own group.
    const match = (skip) => books.filter((b) => Object.entries(tests).every(([k, t]) => k === skip || t(b)));
    const tally = (list, key) => list.reduce((m, b) => m.set(b[key], (m.get(b[key]) || 0) + 1), new Map());
    const found = match().sort((a, b) => ({ new: 0, top: b.sold - a.sold, low: low(a) - low(b), high: low(b) - low(a), title: a.title.localeCompare(b.title) }[f.sort]) || b.id - a.id);
    const link = (changes) => {
      const p = new URLSearchParams();
      Object.entries({ ...f, ...changes }).forEach(([k, v]) => [].concat(v).forEach((x) => { if (x && !(k === 'sort' && x === 'new') && !(k === 'page' && x < 2)) p.append(k, x); }));
      const s = p.toString(); return esc(`/books${s ? `?${s}` : ''}`);
    };
    const pages = Math.max(1, Math.ceil(found.length / PER_PAGE)); const page = Math.min(pages, Math.max(1, parseInt(one('page'), 10) || 1));
    const start = (page - 1) * PER_PAGE;
    const byCat = tally(match('category'), 'category'); const byAuthor = tally(match('author'), 'author'); const inFormat = match('format');
    const names = [...new Set([...cats, ...f.category])]; const authors = [...new Set(books.map((b) => b.author))].sort((a, b) => a.localeCompare(b));
    const ranges = [...new Set(['0-500', '500-1000', '1000-2000', '2000-', ...(f.price ? [f.price] : [])])];
    const row = (type, name, value, label, on, n) => `<label class="pick ${n === 0 && !on ? 'none' : ''}"><input type="${type}" name="${name}" value="${esc(value)}" ${on ? 'checked' : ''}><span>${esc(label)}</span>${n === undefined ? '' : `<i>${n}</i>`}</label>`;
    const group = (title, body) => `<details open><summary>${title}</summary>${body}</details>`;
    const chips = [f.q && [`"${f.q}"`, { q: '' }], ...f.category.map((c) => [c, { category: f.category.filter((x) => x !== c) }]), f.format && [FORMATS[f.format], { format: '' }], f.price && [priceName(f.price), { price: '' }], ...f.author.map((a) => [a, { author: f.author.filter((x) => x !== a) }])].filter(Boolean);
    const title = f.category.length === 1 ? f.category[0] : f.q ? `Results for "${f.q}"` : f.sort === 'top' ? 'Top sellers' : 'All books';
    const card = (b) => `<div class="unit"><a class="item" href="/books/${b.id}">${picture(b)}<strong>${esc(b.title)}</strong><span class="muted">${esc(b.author)}</span><b class="cost">${prices(b).length > 1 ? 'From ' : ''}${kes(low(b))}</b><span class="kinds">${b.soft ? '<i>Soft copy</i>' : ''}${b.hard ? '<i>Printed</i>' : ''}</span></a>${add ? add(b) : ''}</div>`;
    return `<div class="shop" data-shop><div class="shop-top"><h1>${esc(title)}</h1><form class="find" action="/books"><input name="q" value="${esc(f.q)}" placeholder="Title, author or subject" aria-label="Search books"><button>Search</button></form></div>
<button type="button" class="quiet show-filters" data-filters aria-expanded="false">Filters${chips.length ? ` (${chips.length})` : ''}</button>
<form class="filters" id="filters" action="/books" aria-label="Filter books">${f.q ? `<input type="hidden" name="q" value="${esc(f.q)}">` : ''}
${group('Category', names.map((c) => row('checkbox', 'category', c, c, f.category.includes(c), byCat.get(c) || 0)).join(''))}
${group('Format', row('radio', 'format', '', 'Any format', !f.format) + Object.entries(FORMATS).map(([k, t]) => row('radio', 'format', k, t, f.format === k, inFormat.filter((b) => b[k]).length)).join(''))}
${group('Price', row('radio', 'price', '', 'Any price', !f.price) + ranges.map((r) => row('radio', 'price', r, priceName(r), f.price === r)).join(''))}
${group('Author', `<div class="long">${authors.map((a) => row('checkbox', 'author', a, a, f.author.includes(a), byAuthor.get(a) || 0)).join('')}</div>`)}
<button class="apply">Show books</button></form>
<section class="results"><div class="bar-top"><p aria-live="polite">${found.length ? `Showing <b>${start + 1} to ${Math.min(start + PER_PAGE, found.length)}</b> of <b>${found.length}</b>` : 'No books match'}</p><label>Sort by <select name="sort" form="filters">${Object.entries(SORTS).map(([k, t]) => `<option value="${k}" ${k === f.sort ? 'selected' : ''}>${t}</option>`).join('')}</select></label></div>
${chips.length ? `<p class="active">${chips.map(([t, c]) => `<a href="${link(c)}" aria-label="Remove filter ${esc(t)}">${esc(t)} <span aria-hidden="true">×</span></a>`).join('')}<a class="clear-all" href="/books">Clear all</a></p>` : ''}
${found.length ? `<div class="shelf">${found.slice(start, start + PER_PAGE).map(card).join('')}</div>` : '<p class="empty">Try removing a filter, or <a href="/books">see all books</a>.</p>'}
${pages > 1 ? `<nav class="pages" aria-label="Pages">${page > 1 ? `<a class="button quiet" href="${link({ page: page - 1 })}">Previous</a>` : ''}<span>Page ${page} of ${pages}</span>${page < pages ? `<a class="button quiet" href="${link({ page: page + 1 })}">Next</a>` : ''}</nav>` : ''}</section></div>`;
  }
  if (typeof module !== 'undefined') { module.exports = shop; return; }
  root.bookShop = shop;
  // On a wide screen filters apply at once. On a phone the reader picks several, then taps "Show books".
  document.documentElement.classList.add('js');
  document.addEventListener('change', (e) => { if (e.target.form && e.target.form.id === 'filters' && (e.target.name === 'sort' || matchMedia('(min-width:801px)').matches)) e.target.form.requestSubmit(); });
  document.addEventListener('click', (e) => { const b = e.target.closest('[data-filters]'); if (b) b.setAttribute('aria-expanded', b.closest('[data-shop]').classList.toggle('open')); });
  document.addEventListener('formdata', (e) => { if (e.target.getAttribute('action') === '/books') [...new Set(e.formData.keys())].forEach((k) => { const v = e.formData.getAll(k).filter(Boolean); e.formData.delete(k); v.forEach((x) => e.formData.append(k, x)); }); });
}(this));
