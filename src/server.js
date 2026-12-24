const fs = require('fs');
const path = require('path');
const express = require('express');
const multer = require('multer');
const config = require('./config');
const { get, all, run } = require('./db');
const auth = require('./auth');
const money = require('./money');
const paystack = require('./paystack');
const mail = require('./mail');
const log = require('./audit');
const admin = require('./admin');
const pages = require('./pages');
const settings = require('./settings');
const cover = require('../public/cover');
const shop = require('../public/shop');
const { UserError } = money;

const app = express();
const COOKIE = 'store_session';
const now = () => new Date().toISOString();
app.set('view engine', 'ejs');
app.set('views', path.join(config.root, 'views'));
app.set('trust proxy', config.trustProxy);
app.disable('x-powered-by');
app.use((req, res, next) => {
  res.set({
    // Chrome applies form-action to the redirect after checkout, so Paystack is listed.
    'Content-Security-Policy': "default-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'; form-action 'self' https://checkout.paystack.com",
    'X-Content-Type-Options': 'nosniff', 'Referrer-Policy': 'same-origin',
  });
  if (config.production) res.set('Strict-Transport-Security', 'max-age=31536000');
  next();
});
app.use('/static', express.static(path.join(config.root, 'public')));
app.use('/covers', express.static(path.join(config.dataDir, 'covers')));

// Needs the untouched body for the signature, so it comes before the form parser.
app.post('/webhooks/paystack', express.raw({ type: '*/*', limit: '1mb' }), (req, res) => {
  if (!Buffer.isBuffer(req.body) || !paystack.validSignature(req.body, req.get('x-paystack-signature'))) return res.sendStatus(401);
  const { event, data } = JSON.parse(req.body);
  if (event === 'charge.success') money.settleCheckout(data.reference, data);
  else if (/^transfer\.(success|failed|reversed)$/.test(event)) money.applyTransfer(data.reference, event.split('.')[1]);
  res.sendStatus(200);
});

app.use(express.urlencoded({ extended: false, limit: '100kb' }));
const setCookie = (res, id) => res.cookie(COOKIE, id, { httpOnly: true, sameSite: 'lax', secure: config.production, maxAge: 14 * 864e5 });
app.use((req, res, next) => {
  const m = /(?:^|;\s*)store_session=([a-f0-9]{64})/.exec(req.headers.cookie || '');
  req.sid = m && m[1];
  let s = auth.readSession(req.sid);
  if (!s) { s = auth.createSession(null); req.sid = s.id; setCookie(res, s.id); }
  req.csrf = s.csrf; req.sessionKey = s.key || s.id; // a new session returns its raw id, a stored one its hash
  req.user = s.user_id ? get('SELECT id,name,email,role,is_admin,perms,payout_phone,bio FROM users WHERE id=? AND status=\'active\'', s.user_id) : null;
  res.set('Cache-Control', 'private, no-cache');
  Object.assign(res.locals, {
    cartCount: get('SELECT COALESCE(SUM(qty),0) n FROM cart WHERE owner=?', cartOwner(req)).n, addForm: (b) => shop.add({ id: b.id, title: b.title, soft: (b.soft_price || 0) / 100, hard: (b.hard_price || 0) / 100 }, s.csrf),
    next: nextOf(req.query.next || (req.body && req.body.next)),
    site: settings.read(), config, cover, can: (p) => admin.can(req.user, p), unread: req.user ? get('SELECT COUNT(*) n FROM notifications WHERE user_id=? AND read=0', req.user.id).n : 0, user: req.user, csrf: s.csrf, path: req.path,
    msg: String(req.query.msg || '').slice(0, 200), error: req.query.err ? String(req.query.err).slice(0, 200) : null,
    kes: (c) => `KES ${(c / 100).toLocaleString('en-KE', { minimumFractionDigits: c % 100 ? 2 : 0, maximumFractionDigits: 2 })}`,
    day: (d) => new Date(d).toLocaleDateString('en-GB', { day: 'numeric', month: 'short', year: 'numeric', timeZone: 'Africa/Nairobi' }),
  });
  next();
});
const checkCsrf = (req) => auth.safeEqual(req.body && req.body._csrf, req.csrf);
app.use((req, res, next) => {
  if (req.method !== 'POST' || req.is('multipart/form-data')) return next(); // uploads check it after parsing
  // An old login or signup page should give a fresh form, not a dead end.
  if (!checkCsrf(req) && ['/login', '/register'].includes(req.path)) return res.redirect(303, `${req.path}?err=${encodeURIComponent('That page had been open for a while. Please try again.')}${nextOf(req.body.next) ? `&next=${encodeURIComponent(req.body.next)}` : ''}`);
  if (!checkCsrf(req)) return oops(res, 403, 'This page expired. Go back, reload it and try again.');
  next();
});
// Where to go after logging in: only ever a path on this site.
const nextOf = (v) => (typeof v === 'string' && v.length < 300 && /^\/(?![/\\])[\w\-/?=&%.+]*$/.test(v) && !/^\/(login|register|logout|reset|forgot)/.test(v) ? v : '');
const toLogin = (req, res) => res.redirect(303, `/login${req.method === 'GET' && nextOf(req.originalUrl) ? `?next=${encodeURIComponent(req.originalUrl)}` : ''}`);
const oops = (res, code, text) => res.status(code).render('message', { title: code === 404 ? 'Not found' : 'Something went wrong', text });
const back = (res, to, msg) => res.redirect(303, `${to}?msg=${encodeURIComponent(msg)}`);
const need = (role) => (req, res, next) => {
  if (!req.user) return toLogin(req, res);
  if (req.user.role !== role) return oops(res, 403, `This page is only for the ${role}.`);
  next();
};
const text = (v, max) => String(v || '').trim().slice(0, max);
const phoneOf = (v) => { const m = /^(?:\+?254|0)([17]\d{8})$/.exec(String(v || '').replace(/[\s-]/g, '')); return m ? `0${m[1]}` : null; };
const priceOf = (v) => {
  if (v === undefined || String(v).trim() === '') return null;
  const n = Number(v);
  if (!Number.isInteger(n) || n < 10 || n > 100000) throw new UserError('Prices must be whole shillings, from KES 10 to KES 100,000.');
  return n * 100;
};

// ---------- Store ----------
const ON_SALE = `FROM books b JOIN users u ON u.id=b.author_id WHERE b.status='approved' AND u.status='active'`;
// Visible categories that have at least one book on sale, in the admin's order.
const shownCategories = () => all(`SELECT c.name, COUNT(*) n FROM categories c JOIN books b ON b.category=c.name JOIN users u ON u.id=b.author_id WHERE c.visible=1 AND b.status='approved' AND u.status='active' GROUP BY c.id ORDER BY c.position, c.id`);
const categoryNames = () => all('SELECT name FROM categories ORDER BY position, id').map((c) => c.name);
// Three columns of covers for the top of the page, repeating the books if there are only a few.
const wallOf = (books) => { const list = books.length ? books : [1, 2, 3, 4, 5, 6].map((id) => ({ id, title: '', author: '' })); return [0, 1, 2].map((c) => [0, 1, 2, 3].map((r) => list[(r * 3 + c) % list.length])); };
app.get('/', (req, res) => {
  const books = all(`SELECT b.*, u.name author, (SELECT COALESCE(SUM(o.qty),0) FROM orders o WHERE o.book_id=b.id AND o.status='paid') sold ${ON_SALE} ORDER BY b.id DESC LIMIT 60`);
  // Every shelf comes from real data. A shelf with nothing on it is left out.
  const top = all(`SELECT b.*, u.name author, SUM(o.qty) sold FROM books b JOIN users u ON u.id=b.author_id JOIN orders o ON o.book_id=b.id AND o.status='paid' WHERE b.status='approved' AND u.status='active' GROUP BY b.id ORDER BY sold DESC, b.id LIMIT 5`);
  const picks = all(`SELECT b.*, u.name author ${ON_SALE} AND b.featured=1 ORDER BY b.id DESC LIMIT 5`);
  const shelves = [['Our picks', picks], ['Top sellers', top], ['Just added', books.slice(0, 5)]].filter(([, list]) => list.length);
  // The spotlight moves to the next author with a profile each week.
  const authors = all(`SELECT DISTINCT u.id, u.name, u.bio ${ON_SALE} AND u.bio!='' ORDER BY u.id`);
  const star = authors[Math.floor(Date.now() / 6048e5) % authors.length];
  res.render('landing', {
    title: 'Find your next book', plain: true, books, shelves, star, wall: wallOf(books),
    starBooks: star ? books.filter((b) => b.author_id === star.id).slice(0, 3) : [],
    cats: shownCategories(),
  });
});
app.get('/authors/:id', (req, res) => {
  const person = get(`SELECT id,name,bio FROM users WHERE id=? AND role='author' AND status='active'`, Number(req.params.id) || 0);
  const books = person ? all(`SELECT b.*, u.name author ${ON_SALE} AND u.id=? ORDER BY b.id DESC`, person.id) : [];
  return books.length ? res.render('author-page', { title: person.name, person, books }) : oops(res, 404, 'That author has no books in the store.');
});
const picture = (b) => (b.cover ? `<img class="cover" src="/covers/${b.cover}" alt="">` : cover(b));
app.get('/books', (req, res) => {
  const books = all(`SELECT b.id, b.title, b.category, b.cover, COALESCE(b.soft_price,0)/100 soft, COALESCE(b.hard_price,0)/100 hard, u.name author, (SELECT COALESCE(SUM(o.qty),0) FROM orders o WHERE o.book_id=b.id AND o.status='paid') sold ${ON_SALE}`);
  const query = new URLSearchParams(req.originalUrl.split('?')[1] || '');
  res.render('home', { title: 'Books', html: shop(books, query, { cats: shownCategories().map((c) => c.name), picture, add: (b) => shop.add(b, req.csrf) }) });
});
app.get('/authors', (req, res) => res.render('authors', { title: 'Authors', authors: all(`SELECT u.id, u.name, u.bio, COUNT(*) n ${ON_SALE} GROUP BY u.id ORDER BY u.name`) }));
for (const [slug, page] of Object.entries(pages)) app.get(`/${slug}`, (req, res) => res.render('page', { title: page.title, page }));
app.get('/find-order', (req, res) => res.render('find-order', { title: 'Find my order', sent: false }));
app.post('/find-order', (req, res) => {
  const email = text(req.body.email, 120).toLowerCase();
  // Links only ever go to the email on the order, and the page never says whether one exists.
  if (!limited(`find|${req.ip}`, 20) && !limited(`find|${email}`, 3)) {
    all(`SELECT * FROM checkouts c WHERE email=? AND EXISTS(SELECT 1 FROM orders o WHERE o.checkout_id=c.id AND o.status='paid') ORDER BY id DESC LIMIT 5`, email)
      .forEach((c) => mail.email(email, `Your order link: ${c.ref}`, `Hello ${c.name}, here is the link you asked for, for ${itemsOf(c.id).map((o) => `"${o.title}"`).join(', ')}.`, `/order/${c.token}`, 'Open your order'));
  }
  res.render('find-order', { title: 'Find my order', sent: true });
});
const bookFor = (id) => get(`SELECT b.*, u.name author FROM books b JOIN users u ON u.id=b.author_id WHERE b.id=? AND b.status='approved' AND u.status='active'`, Number(id) || 0);
const bookPage = (res, book, extra = {}) => res.render('book', { title: book.title, book, form: {}, ...extra });
app.get('/books/:id', (req, res) => {
  const book = bookFor(req.params.id);
  return book ? bookPage(res, book) : oops(res, 404, 'That book is not in the store.');
});

// ---------- Cart and checkout ----------
const cartOwner = (req) => (req.user ? `u:${req.user.id}` : `s:${req.sessionKey}`);
function cartOf(req) {
  const lines = all(`SELECT c.format, c.qty, b.*, u.name author FROM cart c JOIN books b ON b.id=c.book_id JOIN users u ON u.id=b.author_id WHERE c.owner=? AND b.status='approved' AND u.status='active' ORDER BY c.added_at, b.id`, cartOwner(req))
    .map((l) => ({ ...l, unit: l.format === 'hard' ? l.hard_price : l.soft_price })).filter((l) => l.unit).map((l) => ({ ...l, price: l.unit * l.qty }));
  const hard = lines.some((l) => l.format === 'hard'); const books = lines.reduce((n, l) => n + l.price, 0); const delivery = hard ? config.deliveryFee : 0;
  return { lines, hard, books, delivery, total: books + delivery, count: lines.reduce((n, l) => n + l.qty, 0) };
}
app.get('/cart', (req, res) => res.render('cart', { title: 'Your cart', cart: cartOf(req) }));
app.post('/cart', (req, res) => {
  const wantsJson = req.accepts(['html', 'json']) === 'json';
  const book = bookFor(req.body.book); const format = req.body.format === 'hard' ? 'hard' : 'soft';
  if (!book || !(format === 'hard' ? book.hard_price : book.soft_price)) return wantsJson ? res.status(404).json({ text: 'That book is not available in this format.' }) : oops(res, 404, 'That book is not available in this format.');
  const owner = cartOwner(req); const add = Math.min(20, Math.max(1, Math.floor(Number(req.body.qty)) || 1));
  const had = get('SELECT qty FROM cart WHERE owner=? AND book_id=? AND format=?', owner, book.id, format);
  if (!had && get('SELECT COUNT(*) n FROM cart WHERE owner=?', owner).n >= 50) return wantsJson ? res.status(400).json({ text: 'Your cart is full. Check out first.' }) : back(res, '/cart', 'Your cart is full. Check out first.');
  // One soft copy is enough. Printed copies can go up to 20.
  const qty = format === 'soft' || req.body.buy ? 1 : Math.min(20, (had ? had.qty : 0) + add);
  run('INSERT INTO cart(owner,book_id,format,qty,added_at) VALUES(?,?,?,?,?) ON CONFLICT(owner,book_id,format) DO UPDATE SET qty=MAX(qty,excluded.qty)', owner, book.id, format, qty, now());
  if (req.body.buy) return res.redirect(303, '/checkout');
  const message = had && format === 'soft' ? `"${book.title}" is already in your cart` : `"${book.title}" added to your cart`;
  return wantsJson ? res.json({ text: message, count: cartOf(req).count }) : back(res, '/cart', message);
});
app.post('/cart/update', (req, res) => {
  const qty = req.body.remove ? 0 : Math.min(20, Math.max(0, Math.floor(Number(req.body.qty)) || 0)); const key = [cartOwner(req), Number(req.body.book) || 0, req.body.format === 'hard' ? 'hard' : 'soft'];
  if (qty) run('UPDATE cart SET qty=? WHERE owner=? AND book_id=? AND format=?', key[2] === 'soft' ? 1 : qty, ...key); else run('DELETE FROM cart WHERE owner=? AND book_id=? AND format=?', ...key);
  back(res, '/cart', qty ? 'Cart updated.' : 'Removed from your cart.');
});
const checkoutPage = (req, res, extra = {}) => {
  const last = req.user ? get('SELECT phone,address FROM checkouts WHERE buyer_id=? AND phone IS NOT NULL ORDER BY id DESC', req.user.id) : null;
  res.render('checkout', { title: 'Checkout', cart: cartOf(req), form: { ...(req.user || {}), phone: '', ...(last || {}) }, ...extra });
};
app.get('/checkout', (req, res) => {
  if (!cartOf(req).lines.length) return back(res, '/cart', 'Your cart is empty.');
  return req.user || req.query.guest ? checkoutPage(req, res) : res.render('checkout-account', { title: 'Checkout', cart: cartOf(req) });
});
app.post('/checkout', async (req, res) => {
  const cart = cartOf(req);
  if (!cart.lines.length) return back(res, '/cart', 'Your cart is empty.');
  if (limited(`buy|${req.ip}`, 100)) return oops(res, 429, 'Too many orders from this connection. Wait 15 minutes and try again.');
  const f = { name: text(req.body.name, 80), email: text(req.body.email, 120).toLowerCase(), phone: text(req.body.phone, 20), address: text(req.body.address, 300) };
  let bad = null;
  if (Number(req.body.total) !== cart.total) bad = 'A price or your cart changed. Check the new total, then continue.';
  else if (!f.name || !/^\S+@\S+\.\S+$/.test(f.email)) bad = 'Enter your name and a valid email address.';
  else if (cart.hard && (!phoneOf(f.phone) || !f.address)) bad = 'For printed copies, enter a Kenyan phone number and a delivery address.';
  if (bad) { res.status(400); return checkoutPage(req, res, { error: bad, form: f }); }
  const c = money.createCheckout({ buyerId: req.user ? req.user.id : null, name: f.name, email: f.email, phone: cart.hard ? phoneOf(f.phone) : null, address: cart.hard ? f.address : null, cartKey: cartOwner(req), lines: cart.lines.map((l) => ({ book: l, format: l.format, qty: l.qty })) });
  let url = `/pay/simulate/${c.ref}`;
  if (!config.simulated) {
    try { url = (await paystack.initialize(c)).authorization_url; } catch (err) {
      console.error('Paystack initialize:', err.message);
      res.status(502); return checkoutPage(req, res, { error: 'We could not start the payment, and you have not been charged. Please try again.', form: f });
    }
  }
  run('UPDATE checkouts SET pay_url=? WHERE id=?', url, c.id);
  const names = cart.lines.map((l) => `"${l.title}"${l.qty > 1 ? ` x${l.qty}` : ''}`).join(', ');
  log(c.buyer_id, 'order', `Started an order for ${names} (${c.ref})`, `${f.name} (guest)`);
  mail.email(f.email, `Order placed: ${cart.lines.length > 1 ? `${cart.lines.length} books` : names}`, `Hello ${f.name}, we have your order for ${names} (${res.locals.kes(c.total)}). It is confirmed once you pay. If you did not place it, you can ignore this email.`, `/order/${c.token}`, 'View your order');
  // Dashboard only: many started orders are never paid. Authors are emailed when the payment is confirmed.
  cart.lines.forEach((l) => mail.alertUser(l.author_id, `A buyer has started an order for "${l.title}". It is waiting for payment.`, '/author', { mail: false }));
  return res.redirect(303, url);
});
const itemsOf = (id) => all('SELECT o.*, b.title, b.file FROM orders o JOIN books b ON b.id=o.book_id WHERE o.checkout_id=? ORDER BY o.id', id);
if (config.simulated) {
  const pending = (ref) => get(`SELECT * FROM checkouts WHERE ref=? AND status='pending'`, ref);
  app.get('/pay/simulate/:ref', (req, res) => {
    const order = pending(req.params.ref);
    return order ? res.render('simulate', { title: 'Test payment', order, items: itemsOf(order.id) }) : oops(res, 404, 'That payment is finished or does not exist.');
  });
  app.post('/pay/simulate/:ref', (req, res) => {
    const c = pending(req.params.ref);
    if (!c) return oops(res, 404, 'That payment is finished or does not exist.');
    const card = req.body.channel === 'card';
    money.settleCheckout(c.ref, { status: 'success', amount: c.total, currency: 'KES', fees: Math.round(c.total * (card ? 0.029 : 0.015)), channel: card ? 'card' : 'mobile_money' });
    return res.redirect(303, `/order/${c.token}`);
  });
}
app.get('/pay/return', async (req, res) => {
  const c = get('SELECT * FROM checkouts WHERE ref=?', text(req.query.reference, 60));
  if (!c) return oops(res, 404, 'We could not find that payment.');
  if (c.status === 'pending' && !config.simulated) {
    try { money.settleCheckout(c.ref, await paystack.verify(c.ref)); } catch (err) { console.error('Paystack verify:', err.message); }
  }
  return res.redirect(303, `/order/${c.token}`);
});
const checkoutBy = (token) => get('SELECT * FROM checkouts WHERE token=?', token);
app.get('/order/:token', (req, res) => {
  const order = checkoutBy(req.params.token);
  if (!order) return oops(res, 404, 'We could not find that order.');
  res.set('Cache-Control', 'no-store'); return res.render('order', { title: 'Your order', order, items: itemsOf(order.id) });
});
app.get('/order/:token/download{/:id}', (req, res) => {
  const c = checkoutBy(req.params.token); const items = c ? itemsOf(c.id) : [];
  // Links from before the cart have no item number, and their orders hold one book.
  const o = req.params.id ? items.find((x) => x.id === Number(req.params.id)) : items.length === 1 ? items[0] : null;
  if (!o || o.status !== 'paid' || o.format !== 'soft' || !o.file) return oops(res, 403, 'This download is only available after payment.');
  log(o.buyer_id, 'order', `Downloaded "${o.title}" (${c.ref})`, `${o.name} (guest)`);
  res.set('Cache-Control', 'private, no-store');
  return res.download(path.join(config.dataDir, 'files', o.file), `${o.title.replace(/[^\p{L}\p{N} _-]/gu, '').trim() || 'book'}${path.extname(o.file)}`);
});
app.get('/library', (req, res) => {
  if (!req.user) return toLogin(req, res);
  res.render('library', { title: 'My books', orders: all(`SELECT o.*, b.title, c.token link FROM orders o JOIN books b ON b.id=o.book_id JOIN checkouts c ON c.id=o.checkout_id WHERE o.buyer_id=? AND o.status!='pending' ORDER BY o.id DESC`, req.user.id) });
});

app.get('/notifications', (req, res) => {
  if (!req.user) return toLogin(req, res);
  const items = all('SELECT * FROM notifications WHERE user_id=? ORDER BY id DESC LIMIT 100', req.user.id);
  run('UPDATE notifications SET read=1 WHERE user_id=?', req.user.id);
  res.render('notifications', { title: 'Notifications', items });
});

// ---------- Accounts ----------
const home = (u) => ({ author: '/author', publisher: '/admin', buyer: '/books' })[u.role];
const attempts = new Map();
const limited = (key, max = 10) => {
  const t = Date.now();
  if (attempts.size > 5000) for (const [k, v] of attempts) if (v.until < t) attempts.delete(k);
  const a = attempts.get(key);
  if (!a || a.until < t) { attempts.set(key, { n: 1, until: t + 9e5 }); return false; }
  a.n += 1; return a.n > max;
};
const dummy = auth.hashPassword('not-a-real-account');
function signIn(req, res, user) {
  // Books added before logging in move into the account's cart.
  run('INSERT INTO cart SELECT ?,book_id,format,qty,added_at FROM cart WHERE owner=? ON CONFLICT(owner,book_id,format) DO UPDATE SET qty=MAX(qty,excluded.qty)', `u:${user.id}`, `s:${req.sessionKey}`);
  run('DELETE FROM cart WHERE owner=?', `s:${req.sessionKey}`);
  auth.endSession(req.sid); setCookie(res, auth.createSession(user.id).id); res.redirect(303, nextOf(req.body.next) || home(user));
}
app.get('/login', (req, res) => (req.user ? res.redirect(303, nextOf(req.query.next) || home(req.user)) : res.render('login', { title: 'Log in', email: '' })));
app.post('/login', (req, res) => {
  const email = text(req.body.email, 120).toLowerCase();
  const fail = (code, error) => res.status(code).render('login', { title: 'Log in', email, error });
  if (limited(`${req.ip}|${email}`)) return fail(429, 'Too many attempts. Wait 15 minutes and try again.');
  const u = get('SELECT * FROM users WHERE email=?', email);
  const ok = auth.checkPassword(String(req.body.password || '').slice(0, 200), u ? u.pass : dummy);
  if (!u || !ok) return fail(401, 'That email and password do not match.');
  if (u.status !== 'active') return fail(403, 'This account is suspended. Contact the store.');
  attempts.delete(`${req.ip}|${email}`); log(u.id, 'account', 'Logged in'); signIn(req, res, u);
});
app.get('/register', (req, res) => (req.user ? res.redirect(303, home(req.user)) : res.render('register', { title: 'Create an account', form: { role: req.query.role === 'author' ? 'author' : 'buyer' } })));
app.post('/register', (req, res) => {
  const f = { name: text(req.body.name, 80), email: text(req.body.email, 120).toLowerCase(), role: req.body.role === 'author' ? 'author' : 'buyer' };
  const pass = String(req.body.password || '');
  const fail = (error) => res.status(400).render('register', { title: 'Create an account', form: f, error });
  if (limited(`reg|${req.ip}`, 40)) return fail('Too many attempts. Wait 15 minutes and try again.');
  if (!f.name || !/^\S+@\S+\.\S+$/.test(f.email)) return fail('Enter your name and a valid email address.');
  if (pass.length < 10 || pass.length > 200) return fail('Use a password of at least 10 characters.');
  if (req.body.terms !== 'on') return fail('Tick the box to accept the terms.');
  if (get('SELECT 1 FROM users WHERE email=?', f.email)) return fail('That email already has an account. Log in instead.');
  const id = run('INSERT INTO users(name,email,pass,role,created_at,terms_at) VALUES(?,?,?,?,?,?)', f.name, f.email, auth.hashPassword(pass), f.role, now(), now()).lastInsertRowid;
  log(Number(id), 'account', `Created ${f.role === 'author' ? 'an author' : 'a buyer'} account`);
  signIn(req, res, { id: Number(id), role: f.role });
});
app.get('/forgot', (req, res) => res.render('forgot', { title: 'Reset your password', sent: false }));
app.post('/forgot', (req, res) => {
  const email = text(req.body.email, 120).toLowerCase();
  const u = get(`SELECT * FROM users WHERE email=? AND status='active'`, email);
  if (u && !limited(`forgot|${email}`, 3) && !limited(`forgot|${req.ip}`, 20)) {
    mail.email(u.email, 'Reset your password', `Hello ${u.name}, use this link within 1 hour to set a new password. If you did not ask for it, ignore this email.`, `/reset/${auth.createReset(u.id, 1)}`, mail.PASSWORD_ACTION);
    log(u.id, 'account', 'Asked for a password reset');
  }
  res.render('forgot', { title: 'Reset your password', sent: true }); // same answer either way, so it does not reveal who has an account
});
const badLink = 'This link has expired or was already used. Ask for a new one from the login page.';
app.get('/reset/:token', (req, res) => {
  res.set({ 'Referrer-Policy': 'no-referrer', 'Cache-Control': 'no-store' });
  return auth.readReset(req.params.token) ? res.render('reset', { title: 'Set your password' }) : oops(res, 404, badLink);
});
app.post('/reset/:token', (req, res) => {
  const u = auth.readReset(req.params.token); const pass = String(req.body.password || '');
  if (!u) return oops(res, 404, badLink);
  if (pass.length < 10 || pass.length > 200) return res.status(400).render('reset', { title: 'Set your password', error: 'Use a password of at least 10 characters.' });
  run('UPDATE users SET pass=? WHERE id=?', auth.hashPassword(pass), u.id);
  run('DELETE FROM resets WHERE user_id=?', u.id); run('DELETE FROM sessions WHERE user_id=?', u.id);
  log(u.id, 'account', 'Set a new password');
  back(res, '/login', 'Password saved. You can log in now.');
});
app.post('/logout', (req, res) => { auth.endSession(req.sid); res.clearCookie(COOKIE); res.redirect(303, '/'); });

// ---------- Author ----------
const author = need('author');
const upload = multer({ dest: path.join(config.dataDir, 'tmp'), limits: { fileSize: 60 * 1024 * 1024, files: 2, fields: 10 } }).fields([{ name: 'file', maxCount: 1 }, { name: 'cover', maxCount: 1 }]);
function kindOf(file) {
  const b = Buffer.alloc(64); const fd = fs.openSync(file, 'r'); fs.readSync(fd, b, 0, 64, 0); fs.closeSync(fd);
  if (b.subarray(0, 5).toString() === '%PDF-') return '.pdf';
  if (b.subarray(0, 2).toString() === 'PK' && b.includes('mimetypeapplication/epub')) return '.epub';
  if (b.subarray(0, 4).toString('hex') === '89504e47') return '.png';
  if (b.subarray(0, 3).toString('hex') === 'ffd8ff') return '.jpg';
  return null;
}
app.get('/author', author, (req, res) => res.render('author', {
  title: 'Author dashboard', bal: money.balance(req.user.id),
  books: all(`SELECT b.*, (SELECT COALESCE(SUM(o.qty),0) FROM orders o WHERE o.book_id=b.id AND o.status='paid') sold FROM books b WHERE author_id=? ORDER BY id DESC`, req.user.id),
  sales: all(`SELECT o.paid_at,o.format,o.price,o.author_share,o.status,b.title,l.available_at FROM orders o JOIN books b ON b.id=o.book_id JOIN ledger l ON l.order_id=o.id AND l.type='sale' WHERE b.author_id=? ORDER BY o.paid_at DESC LIMIT 50`, req.user.id),
  withdrawals: all('SELECT * FROM withdrawals WHERE author_id=? ORDER BY id DESC LIMIT 50', req.user.id),
}));
app.get('/author/books/new', author, (req, res) => res.render('book-form', { title: 'Add a book', form: {}, cats: categoryNames() }));
app.post('/author/books', author, (req, res) => upload(req, res, (err) => {
  const files = Object.values(req.files || {}).flat(); const f = req.body || {};
  const moved = [];
  const move = (item, dir, kinds, message) => {
    if (!item) return null;
    const ext = kindOf(item.path);
    if (!kinds.includes(ext)) throw new UserError(message);
    const name = auth.random(16) + ext; const to = path.join(config.dataDir, dir, name);
    fs.renameSync(item.path, to); moved.push(to); return name;
  };
  try {
    if (err) throw new UserError(err.code === 'LIMIT_FILE_SIZE' ? 'Files can be up to 60 MB.' : 'The upload did not work. Please try again.');
    if (!checkCsrf(req)) throw new UserError('This page expired. Reload it and try again.');
    const soft = priceOf(f.soft_price); const hard = priceOf(f.hard_price);
    const [title, description, category] = [text(f.title, 150), text(f.description, 3000), text(f.category, 40)];
    if (!title || !description || !category) throw new UserError('Enter a title, category and description.');
    if (!categoryNames().includes(category)) throw new UserError('Choose a category from the list.');
    if (!soft && !hard) throw new UserError('Set a price for at least one format.');
    const doc = req.files && req.files.file && req.files.file[0];
    if (soft && !doc) throw new UserError('Upload the book file to sell a soft copy.');
    const file = move(doc, 'files', ['.pdf', '.epub'], 'The book must be a PDF or EPUB file.');
    const cover = move(req.files && req.files.cover && req.files.cover[0], 'covers', ['.png', '.jpg'], 'The cover must be a PNG or JPG image.');
    run('INSERT INTO books(author_id,title,description,category,soft_price,hard_price,file,cover,created_at) VALUES(?,?,?,?,?,?,?,?,?)', req.user.id, title, description, category, soft, hard, file, cover, now());
    log(req.user.id, 'book', `Submitted "${title}" for approval`);
    mail.alertStaff('books', `"${title}" by ${req.user.name} is waiting for approval.`, 'New book to review');
    back(res, '/author', 'Book submitted. It goes on sale when the publisher approves it.');
  } catch (e2) {
    moved.forEach((p) => fs.rmSync(p, { force: true }));
    if (!(e2 instanceof UserError)) throw e2;
    res.status(400).render('book-form', { title: 'Add a book', form: f, cats: categoryNames(), error: e2.message });
  } finally { files.forEach((x) => fs.rmSync(x.path, { force: true })); }
}));
app.post('/author/bio', author, (req, res) => {
  run('UPDATE users SET bio=? WHERE id=?', text(req.body.bio, 600), req.user.id);
  log(req.user.id, 'account', 'Updated the author profile');
  back(res, '/author', 'Profile saved.');
});
app.post('/author/phone', author, (req, res) => {
  const phone = phoneOf(req.body.phone);
  if (!phone) throw new UserError('Enter a Kenyan M-Pesa number, such as 0712 345 678.');
  run('UPDATE users SET payout_phone=? WHERE id=?', phone, req.user.id);
  log(req.user.id, 'account', `Changed the payout number to ${phone}`);
  mail.alertUser(req.user.id, `Your payout number was changed to ${phone}. If this wasn't you, reset your password and contact us.`, '/author', { subject: 'Payout number changed' });
  back(res, '/author', 'M-Pesa number saved.');
});
app.post('/author/withdraw', author, (req, res) => {
  const phone = phoneOf(req.body.phone); const amount = Number(req.body.amount);
  if (!phone) throw new UserError('Enter a Kenyan M-Pesa number, such as 0712 345 678.');
  if (!Number.isInteger(amount)) throw new UserError('Enter the amount in whole shillings.');
  money.requestWithdrawal(req.user.id, amount * 100, phone);
  back(res, '/author', 'Withdrawal requested. The publisher will review it.');
});

// ---------- Admin ----------
app.use('/admin', admin({ oops, back, text, toLogin }));

app.use((req, res) => oops(res, 404, 'That page does not exist.'));
app.use((err, req, res, next) => {
  if (res.headersSent) return next(err);
  if (err instanceof UserError && req.user) {
    let to = home(req.user);
    try { const u = new URL(req.get('referer')); if (u.host === req.get('host')) to = u.pathname; } catch { /* no usable page to return to */ }
    return res.redirect(303, `${to}?err=${encodeURIComponent(err.message)}`);
  }
  if (!(err instanceof UserError)) console.error(err);
  if (!res.locals.kes) return res.sendStatus(err.status || 500);
  return oops(res, err.status || 500, 'Please go back and try again.');
});
if (require.main === module) app.listen(config.port, () => console.log(`${config.storeName}: http://localhost:${config.port} (${config.simulated ? 'simulated payments' : 'Paystack'})`));
module.exports = app;
