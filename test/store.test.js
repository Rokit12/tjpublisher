const { test, before, after } = require('node:test'); const assert = require('node:assert/strict');
const crypto = require('crypto'); const fs = require('fs'); const os = require('os'); const path = require('path');
const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'store-'));
Object.assign(process.env, { DATA_DIR: dir, PAYSTACK_SECRET_KEY: 'sk_test_fake_for_tests', PUBLISHER_PERCENT: '30', HOLD_DAYS: '7', MIN_WITHDRAWAL: '100', DELIVERY_FEE: '300', FEE_PAID_BY: 'publisher', NODE_ENV: 'test', SMTP_URL: '' });
const app = require('../src/server'); const { get, run } = require('../src/db'); const { hashPassword } = require('../src/auth'); const money = require('../src/money');
let server; let base; const realFetch = global.fetch; let transferReply; const sent = [];
const reply = (status, body) => new Response(JSON.stringify(body), { status });
global.fetch = async (url, o) => {
  if (!String(url).startsWith('https://api.paystack.co')) return realFetch(url, o);
  if (url.endsWith('/transaction/initialize')) return reply(200, { status: true, data: { authorization_url: 'https://checkout.paystack.com/x' } });
  if (url.endsWith('/transferrecipient')) return reply(201, { status: true, data: { recipient_code: 'RCP_x' } });
  if (url.endsWith('/transfer')) { sent.push(JSON.parse(o.body)); return transferReply(); }
  return reply(404, { status: false, message: 'Not found' });
};
class Client {
  cookie = '';
  async go(url, form, multipart) {
    const opt = { redirect: 'manual', headers: { cookie: this.cookie } };
    if (form) { opt.method = 'POST'; if (multipart) { const d = new FormData(); for (const [k, v] of Object.entries({ _csrf: this.csrf, ...form })) d.append(k, v); opt.body = d; } else opt.body = new URLSearchParams({ _csrf: this.csrf, ...form }); }
    const r = await realFetch(base + url, opt); const c = r.headers.getSetCookie().find((x) => x.startsWith('store_session=')); if (c) this.cookie = c.split(';')[0];
    r.html = await r.text(); const m = /name="_csrf" value="(\w+)"/.exec(r.html); if (m) this.csrf = m[1]; return r;
  }
  async login(email) { await this.go('/login'); const r = await this.go('/login', { email, password: 'test-password' }); await this.go(r.headers.get('location')); return r; }
}
const hook = (body, key = 'sk_test_fake_for_tests') => { const raw = JSON.stringify(body); return realFetch(`${base}/webhooks/paystack`, { method: 'POST', body: raw, headers: { 'content-type': 'application/json', 'x-paystack-signature': crypto.createHmac('sha512', key).update(raw).digest('hex') } }); };
const author = new Client(); const pub = new Client(); const guest = new Client(); let authorId;
const release = () => run('UPDATE ledger SET available_at=? ', new Date(Date.now() - 1000).toISOString());
async function buy(format) {
  await guest.go('/books/1'); await guest.go('/cart', { book: '1', format }); await guest.go('/checkout?guest=1');
  const total = format === 'soft' ? 100000 : 230000; const r = await guest.go('/checkout', { total: String(total), name: 'Test Buyer', email: 'b@example.com', phone: '+254 712 345678', address: 'Test Road' });
  assert.equal(r.headers.get('location'), 'https://checkout.paystack.com/x'); const o = get('SELECT * FROM orders ORDER BY id DESC LIMIT 1');
  return { ...o, ...get('SELECT ref, token FROM checkouts WHERE id=?', o.checkout_id) };
}
const pay = (o, extra) => hook({ event: 'charge.success', data: { reference: o.ref, status: 'success', amount: o.total, currency: 'KES', fees: 1500, channel: 'mobile_money', ...extra } });
before(async () => {
  for (const [n, r] of [['a', 'author'], ['p', 'publisher'], ['a2', 'author']]) run('INSERT INTO users(name,email,pass,role,created_at) VALUES(?,?,?,?,?)', n, `${n}@example.com`, hashPassword('test-password'), r, 'now');
  run('UPDATE users SET is_admin=1 WHERE id=2'); authorId = 1; server = app.listen(0); await new Promise((r) => server.once('listening', r)); base = `http://localhost:${server.address().port}`;
  await author.login('a@example.com'); await pub.login('p@example.com');
});
after(() => { server.close(); server.closeAllConnections(); fs.rmSync(dir, { recursive: true, force: true }); });

test('author uploads, publisher approves, book goes on sale', async () => {
  await author.go('/author/books/new'); const f = { title: 'A <b>Book</b>', category: 'Fiction', description: 'Text', soft_price: '1000', hard_price: '2000' };
  const bad = await author.go('/author/books', { ...f, file: new File(['<script>'], 'x.pdf') }, true); assert.equal(bad.status, 400); assert.match(bad.html, /PDF or EPUB/);
  assert.equal((await author.go('/author/books', { ...f, file: new File(['%PDF-1.4 test'], 'x.pdf') }, true)).status, 303);
  assert.equal((await guest.go('/books/1')).status, 404); await pub.go('/admin'); await pub.go('/admin/books/1', { status: 'approved' });
  const page = await guest.go('/books/1'); assert.equal(page.status, 200); assert.ok(!page.html.includes('<b>Book</b>')); assert.equal(fs.readdirSync(path.join(dir, 'tmp')).length, 0);
});
test('download needs a genuine, exact payment; repeats credit once', async () => {
  const o = await buy('soft'); const dl = `/order/${o.token}/download`;
  assert.equal((await guest.go(dl)).status, 403);
  assert.equal((await hook({ event: 'charge.success', data: { reference: o.ref, status: 'success', amount: o.total, currency: 'KES' } }, 'wrong')).status, 401);
  await pay(o, { amount: 100 }); await pay(o, { currency: 'USD' }); assert.equal((await guest.go(dl)).status, 403);
  await pay(o); await pay(o); const d = await guest.go(dl); assert.equal(d.status, 200); assert.match(d.html, /^%PDF/);
  assert.deepEqual(money.balance(authorId), { available: 0, held: 70000, earned: 70000 });
  const p = get('SELECT publisher_share FROM orders WHERE id=?', o.id); assert.equal(p.publisher_share, 30000);
});
test('delivery is charged to the buyer and left out of the split', async () => {
  const o = await buy('hard'); assert.equal(o.total, 230000); await pay(o); assert.equal(get('SELECT author_share s FROM orders WHERE id=?', o.id).s, 140000);
  assert.equal((await guest.go(`/order/${o.token}/download`)).status, 403);
  await pub.go(`/admin/orders/${o.id}`, { action: 'refund' }); await pub.go(`/admin/orders/${o.id}`, { action: 'refund' }); assert.equal(money.balance(authorId).held, 70000);
});
test('held or excess money cannot be withdrawn, and is reserved once requested', async () => {
  assert.throws(() => money.requestWithdrawal(authorId, 20000, '0712345678'), /available balance/); release();
  await author.go('/author'); await author.go('/author/withdraw', { amount: '-500', phone: '0712345678' }); assert.equal(money.balance(authorId).available, 70000);
  await author.go('/author/withdraw', { amount: '500', phone: '0712345678' }); assert.equal(money.balance(authorId).available, 20000);
  await author.go('/author/withdraw', { amount: '500', phone: '0712345678' }); assert.equal(money.balance(authorId).available, 20000);
  await pub.go('/admin/withdrawals/1', { action: 'decline', note: 'Test' }); await pub.go('/admin/withdrawals/1', { action: 'decline', note: 'Test' }); assert.equal(money.balance(authorId).available, 70000);
});
test('double approval sends one transfer; failure returns the money once', async () => {
  const id = money.requestWithdrawal(authorId, 30000, '0712345678'); transferReply = () => reply(200, { status: true, data: { status: 'pending' } });
  await Promise.all([1, 2].map(() => pub.go(`/admin/withdrawals/${id}`, { action: 'approve' }))); assert.equal(sent.length, 1); assert.equal(sent[0].amount, 30000);
  const w = get('SELECT * FROM withdrawals WHERE id=?', id); assert.equal(w.status, 'processing');
  await hook({ event: 'transfer.failed', data: { reference: w.ref } }); await hook({ event: 'transfer.failed', data: { reference: w.ref } }); assert.equal(money.balance(authorId).available, 70000);
});
test('an unclear transfer stays reserved and is not resent', async () => {
  const id = money.requestWithdrawal(authorId, 30000, '0712345678'); transferReply = () => { throw new Error('timeout'); }; const n = sent.length;
  await pub.go(`/admin/withdrawals/${id}`, { action: 'approve' }); await pub.go(`/admin/withdrawals/${id}`, { action: 'approve' }); assert.equal(sent.length, n + 1); assert.equal(money.balance(authorId).available, 40000);
  const w = get('SELECT * FROM withdrawals WHERE id=?', id); await hook({ event: 'transfer.success', data: { reference: w.ref } }); assert.equal(get('SELECT status s FROM withdrawals WHERE id=?', id).s, 'paid');
});
test('roles and form tokens are enforced', async () => {
  assert.equal((await author.go('/admin')).status, 403); assert.equal((await author.go('/admin/withdrawals/1', { action: 'approve' })).status, 403);
  assert.equal((await guest.go('/author')).status, 303); assert.equal((await pub.go('/admin/books/1', { _csrf: 'x', status: 'hidden' })).status, 403);
  await guest.go('/register'); await guest.go('/register', { name: 'x', email: 'x@example.com', password: 'long-enough-1', role: 'publisher', terms: 'on' }); assert.equal(get(`SELECT role r FROM users WHERE email='x@example.com'`).r, 'buyer');
});
test('buyers and authors are told about each step, once', () => {
  const o = get("SELECT c.token FROM checkouts c JOIN orders o ON o.checkout_id=c.id WHERE o.format='soft' ORDER BY c.id LIMIT 1");
  const n = (sql, ...a) => get(sql, ...a).n;
  assert.equal(n('SELECT COUNT(*) n FROM emails WHERE link LIKE ?', `%${o.token}`), 2); // placed, paid
  assert.equal(n("SELECT COUNT(*) n FROM emails WHERE recipient='a@example.com' AND subject LIKE 'You sold%'"), 2);
  assert.equal(n("SELECT COUNT(*) n FROM notifications WHERE user_id=1 AND body LIKE '%started an order%'"), 2);
  assert.equal(n("SELECT COUNT(*) n FROM emails WHERE subject LIKE 'Refund for%'"), 1);
  assert.equal(n("SELECT COUNT(*) n FROM emails WHERE recipient='a@example.com' AND subject='Withdrawal sent'"), 1);
  assert.equal(n("SELECT COUNT(*) n FROM emails WHERE recipient='a@example.com' AND body LIKE '%Test Buyer%'"), 0);
});
test('landing page works', async () => { const r = await guest.go('/'); assert.equal(r.status, 200); assert.match(r.html, /How much could your book earn/);
  assert.match(r.html, /Top sellers/); assert.doesNotMatch(r.html, /Our picks/); await pub.go('/admin/books'); await pub.go('/admin/books/1', { pick: 'on' }); assert.match((await guest.go('/')).html, /Our picks/);
  const n = async (q) => ((await guest.go(`/books?${q}`)).html.match(/class="item"/g) || []).length;
  assert.deepEqual([await n('max=999'), await n('max=1000'), await n('format=hard&max=1000'), await n('format=hard&max=2000'), await n("q=%27%25"), await n('format=x&max=-1')], [0, 1, 0, 1, 0, 1]);
  assert.equal((await guest.go('/authors/1')).status, 200); assert.equal((await guest.go('/authors/2')).status, 404); });
test('staff can only use what they are given, and changes apply at once', async () => {
  await pub.go('/admin/permissions'); await pub.go('/admin/permissions', { name: 'Staff', email: 's@example.com', books: 'on' });
  const link = get("SELECT link l FROM emails WHERE recipient='s@example.com'").l.replace(/^https?:\/\/[^/]+/, '');
  const s = new Client(); await s.go(link); await s.go(link, { password: 'test-password' }); assert.equal((await s.go(link)).status, 404);
  await s.login('s@example.com'); const id = get("SELECT id FROM users WHERE email='s@example.com'").id;
  assert.equal((await s.go('/admin/books')).status, 200);
  for (const p of ['orders', 'withdrawals', 'finance', 'finance.csv', 'people', 'permissions', 'activity', 'emails']) assert.equal((await s.go(`/admin/${p}`)).status, 403, p);
  assert.equal((await s.go('/admin/withdrawals', { author: '1', amount: '100' })).status, 403); assert.equal((await s.go(`/admin/permissions/${id}`, { is_admin: 'on' })).status, 403);
  await pub.go(`/admin/permissions/${id}`, { people: 'on' }); assert.equal((await s.go('/admin/books')).status, 403); assert.equal((await s.go('/admin/people')).status, 200);
  await s.go('/admin/people/2', { status: 'suspended' }); assert.equal(get('SELECT status s FROM users WHERE id=2').s, 'active');
  await pub.go('/admin/permissions/2', {}); assert.equal(get('SELECT is_admin a FROM users WHERE id=2').a, 1);
  await pub.go(`/admin/people/${id}`, { status: 'suspended' }); assert.equal((await s.go('/admin/people')).status, 303);
});
test('admin can start a payout, only to the number the author saved', async () => {
  const before = money.balance(authorId).available; assert.equal(before, 40000);
  await pub.go('/admin/withdrawals', { author: '3', amount: '100' }); await pub.go('/admin/withdrawals', { author: '1', amount: '200', phone: '0799999999' });
  const w = get('SELECT * FROM withdrawals ORDER BY id DESC LIMIT 1'); assert.deepEqual([w.author_id, w.amount, w.phone, w.requested_by, w.status], [1, 20000, '0712345678', 2, 'requested']);
  assert.equal(money.balance(authorId).available, 20000); assert.ok(get("SELECT 1 FROM emails WHERE recipient='a@example.com' AND subject='A withdrawal was started for you'"));
});
test('admin pages load, and the activity log cannot be edited', async () => {
  for (const p of ['', '/books', '/orders', '/withdrawals', '/finance', '/finance.csv', '/people', '/people/1', '/permissions', '/activity', '/emails']) assert.equal((await pub.go(`/admin${p}`)).status, 200, p);
  assert.throws(() => run('DELETE FROM activity'), /read-only/); assert.throws(() => run("UPDATE activity SET body='x'"), /read-only/);
});
test('policy and help pages load, terms are required, order links go only to the buyer', async () => {
  for (const p of ['about', 'contact', 'sell', 'terms', 'privacy', 'delivery', 'returns', 'author-terms', 'authors', 'find-order', 'books?sort=top']) assert.equal((await guest.go(`/${p}`)).status, 200, p);
  assert.match((await guest.go('/terms')).html, /Draft/);
  await guest.go('/register'); assert.equal((await guest.go('/register', { name: 'y', email: 'y@example.com', password: 'long-enough-1' })).status, 400);
  const n = () => get("SELECT COUNT(*) n FROM emails WHERE subject LIKE 'Your order link%'").n;
  await guest.go('/find-order'); await guest.go('/find-order', { email: 'nobody@example.com' }); assert.equal(n(), 0);
  await guest.go('/find-order', { email: 'b@example.com' }); assert.equal(n(), 1);
});
test('admin controls categories and the landing page', async () => {
  const cat = (n) => get('SELECT * FROM categories WHERE name=?', n); const act = (n, body) => pub.go(`/admin/storefront/categories/${cat(n).id}`, body);
  const home = async () => (await guest.go('/')).html;
  await pub.go('/admin/storefront'); await pub.go('/admin/storefront/categories', { name: ' New  Voices ' }); await pub.go('/admin/storefront/categories', { name: 'new voices' });
  assert.equal(get("SELECT COUNT(*) n FROM categories WHERE name='New Voices'").n, 1); assert.doesNotMatch(await home(), /New Voices/);
  await pub.go('/admin/books/1', { category: 'New Voices' }); assert.match(await home(), /New Voices/);
  await act('New Voices', { action: 'delete' }); assert.ok(cat('New Voices'));
  await act('New Voices', { action: 'rename', name: 'Fresh <Voices>' }); assert.equal(get('SELECT category c FROM books WHERE id=1').c, 'Fresh <Voices>'); assert.match(await home(), /Fresh &lt;Voices&gt;/);
  await act('Fresh <Voices>', { action: 'up' }); assert.equal(cat('Fresh <Voices>').position, 10);
  await act('Fresh <Voices>', { action: 'hide' }); assert.doesNotMatch(await home(), /category=Fresh/); assert.equal((await guest.go('/books/1')).status, 200);
  await act('Farming', { action: 'delete' }); assert.equal(cat('Farming'), undefined);
  await pub.go('/admin/storefront', { headline: 'Hello readers', notice: 'Closed on Friday', shelves: 'on' });
  const h = await home(); assert.match(h, /Hello readers/); assert.match(h, /Closed on Friday/); assert.match(h, /Our picks/); assert.doesNotMatch(h, /How much could your book earn/); assert.doesNotMatch(h, /Not sure what to read/);
  await author.login('a@example.com'); assert.equal((await author.go('/admin/storefront')).status, 403);
  await author.go('/author/books/new'); assert.equal((await author.go('/author/books', { title: 'T', category: 'Made up', description: 'd', hard_price: '100' }, true)).status, 400);
});
test('shop filters combine, count and escape', () => {
  const shop = require('../public/shop'); const b = (id, category, soft, hard, author, sold = 0) => ({ id, title: `Book ${id}`, category, soft, hard, author, sold });
  const list = [b(1, 'Fiction', 400, 900, 'Ann', 5), b(2, 'Fiction', 0, 1500, 'Ben'), b(3, 'Food', 700, 0, 'Ann', 1), ...Array.from({ length: 30 }, (_, i) => b(10 + i, 'School', 3000, 0, 'Cy'))];
  const ids = (q) => [...shop(list, new URLSearchParams(q), { cats: ['Fiction', 'Food', 'School'], picture: () => '' }).matchAll(/class="item" href="\/books\/(\d+)"/g)].map((m) => Number(m[1]));
  assert.deepEqual(ids('category=Fiction&category=Food&sort=low'), [1, 3, 2]); assert.deepEqual(ids('category=Fiction&format=soft'), [1]);
  assert.deepEqual(ids('price=500-1000&sort=title'), [1, 3]); assert.deepEqual(ids('price=500-1000&format=soft'), [3]); assert.deepEqual(ids('author=Ann&sort=top'), [1, 3]);
  assert.equal(ids('').length, 24); assert.equal(ids('page=2').length, 9); assert.equal(ids('page=99').length, 9); assert.deepEqual(ids('q=ann+food'), [3]);
  const html = shop(list, new URLSearchParams('q="><script>&category=<img>'), { cats: [], picture: () => '' }); assert.ok(!html.includes('<script>') && !html.includes('<img>'));
});
test('login and signup: return to the page, stale forms, safe redirects', async () => {
  const c = new Client(); assert.equal((await c.go('/author')).headers.get('location'), '/login?next=%2Fauthor');
  await c.go('/login'); const r = await c.go('/login', { email: ' A@Example.com ', password: 'test-password', next: '/books/1' }); assert.equal(r.headers.get('location'), '/books/1');
  assert.equal((await c.go('/login')).status, 303);
  for (const bad of ['//evil.example', '/\\evil.example', 'https://evil.example', 'javascript:alert(1)']) { const d = new Client(); await d.go('/login'); assert.equal((await d.go('/login', { email: 'a@example.com', password: 'test-password', next: bad })).headers.get('location'), '/author', bad); }
  const e = new Client(); await e.go('/login'); assert.match((await e.go('/login', { _csrf: 'old', email: 'a@example.com', password: 'test-password' })).headers.get('location'), /^\/login\?err=/);
  await e.go('/login'); assert.equal((await e.go('/login', { email: 'a@example.com', password: 'wrong' })).status, 401);
  await e.go('/register'); const s = await e.go('/register', { name: 'New Author', email: 'New@Example.com', password: 'a-good-password', role: 'author', terms: 'on' }); assert.equal(s.headers.get('location'), '/author'); assert.equal((await e.go('/author')).status, 200);
  const f = new Client(); await f.go('/register'); assert.match((await f.go('/register', { name: 'x', email: 'new@example.com', password: 'a-good-password', terms: 'on' })).html, /already has an account/);
});
test('cart: keeps shopping, moves in at login, one payment pays every author', async () => {
  const add = (id, author, soft, hard) => run("INSERT INTO books(id,author_id,title,description,category,soft_price,hard_price,file,status,created_at) VALUES(?,?,?,'d','Fiction',?,?,'none.pdf','approved','now')", id, author, `Cart ${id}`, soft, hard);
  add(101, 3, 33300, 77700); add(102, 1, 50000, null);
  const c = new Client(); await c.go('/'); assert.equal((await c.go('/checkout')).status, 303);
  await c.go('/cart', { book: '101', format: 'hard', qty: '2' }); await c.go('/cart', { book: '102', format: 'soft' }); await c.go('/cart', { book: '102', format: 'soft' }); assert.equal((await c.go('/cart', { book: '102', format: 'hard' })).status, 404);
  assert.match((await c.go('/checkout')).html, /Continue as a guest/);
  await c.go('/register?next=/checkout'); const r = await c.go('/register', { name: 'Cart Buyer', email: 'cart@example.com', password: 'a-good-password', terms: 'on', next: '/checkout' }); assert.equal(r.headers.get('location'), '/checkout');
  const page = await c.go('/checkout'); assert.match(page.html, /Cart 101/); assert.match(page.html, /Cart 102/); const total = 2 * 77700 + 50000 + 30000;
  const f = { name: 'Cart Buyer', email: 'cart@example.com', phone: '0712345678', address: 'Road' };
  assert.equal((await c.go('/checkout', { ...f, total: '1' })).status, 400); assert.equal((await c.go('/checkout', { ...f, total: String(total), phone: 'x' })).status, 400);
  await c.go('/checkout', { ...f, total: String(total) }); const co = get('SELECT * FROM checkouts ORDER BY id DESC LIMIT 1'); assert.equal(co.total, total);
  const n = () => get('SELECT COUNT(*) n FROM cart WHERE owner=?', `u:${co.buyer_id}`).n; assert.equal(n(), 2);
  await hook({ event: 'charge.success', data: { reference: co.ref, status: 'success', amount: total, currency: 'KES', fees: 3531 } }); await hook({ event: 'charge.success', data: { reference: co.ref, status: 'success', amount: total, currency: 'KES', fees: 3531 } }); assert.equal(n(), 0);
  const lines = get('SELECT SUM(total) t, SUM(fee) f, SUM(author_share) a, SUM(publisher_share) p, SUM(delivery) d FROM orders WHERE checkout_id=?', co.id); assert.deepEqual({ ...lines }, { t: total, f: 3531, a: 108780 + 35000, p: 46620 + 15000, d: 30000 });
  assert.equal(money.balance(3).earned, 108780); assert.equal(get("SELECT COUNT(*) n FROM emails WHERE recipient='cart@example.com' AND subject LIKE 'Payment received%'").n, 1);
  assert.match((await c.go(`/order/${co.token}`)).html, /Cart 101/); assert.equal((await c.go('/library')).status, 200);
});
test('quantities, quick add and other people\'s carts', async () => {
  const c = new Client(); const d = new Client(); await c.go('/'); await d.go('/');
  const j = await realFetch(`${base}/cart`, { method: 'POST', headers: { cookie: c.cookie, accept: 'application/json' }, body: new URLSearchParams({ _csrf: c.csrf, book: '101', format: 'hard', qty: '999' }) }); assert.equal((await j.json()).count, 20);
  await c.go('/cart'); await c.go('/cart/update', { book: '101', format: 'hard', qty: '3' }); assert.match((await c.go('/cart')).html, /KES 2,631/); assert.match((await d.go('/cart')).html, /cart is empty/i);
  await c.go('/cart/update', { book: '101', format: 'hard', remove: '1' }); assert.match((await c.go('/cart')).html, /cart is empty/i);
});
