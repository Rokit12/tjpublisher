const fs = require('fs');
const path = require('path');
const { DatabaseSync } = require('node:sqlite');
const { dataDir } = require('./config');
for (const d of ['files', 'covers', 'tmp']) fs.mkdirSync(path.join(dataDir, d), { recursive: true });
const db = new DatabaseSync(path.join(dataDir, 'store.db'));
// All money is stored as whole cents (KES 1 = 100).
db.exec(`
PRAGMA journal_mode = WAL; PRAGMA foreign_keys = ON; PRAGMA busy_timeout = 5000;
CREATE TABLE IF NOT EXISTS users(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL, email TEXT NOT NULL UNIQUE, pass TEXT NOT NULL,
  role TEXT NOT NULL CHECK(role IN ('buyer','author','publisher')), created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS sessions(
  id TEXT PRIMARY KEY, user_id INTEGER REFERENCES users(id), csrf TEXT NOT NULL, expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS books(
  id INTEGER PRIMARY KEY, author_id INTEGER NOT NULL REFERENCES users(id), title TEXT NOT NULL,
  description TEXT NOT NULL, category TEXT NOT NULL, soft_price INTEGER, hard_price INTEGER,
  file TEXT, cover TEXT, status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','approved','rejected','hidden')),
  created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS orders(
  id INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, token TEXT NOT NULL UNIQUE,
  book_id INTEGER NOT NULL REFERENCES books(id), buyer_id INTEGER REFERENCES users(id),
  name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT, address TEXT,
  format TEXT NOT NULL CHECK(format IN ('soft','hard')),
  price INTEGER NOT NULL, delivery INTEGER NOT NULL, total INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','paid','refunded')),
  fee INTEGER, author_share INTEGER, publisher_share INTEGER, channel TEXT,
  fulfilment TEXT, created_at TEXT NOT NULL, paid_at TEXT);
CREATE TABLE IF NOT EXISTS withdrawals(
  id INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, author_id INTEGER NOT NULL REFERENCES users(id),
  amount INTEGER NOT NULL CHECK(amount > 0), phone TEXT NOT NULL,
  status TEXT NOT NULL DEFAULT 'requested' CHECK(status IN ('requested','processing','paid','declined','failed')),
  note TEXT, decided_by INTEGER REFERENCES users(id), created_at TEXT NOT NULL, updated_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS ledger(
  id INTEGER PRIMARY KEY, author_id INTEGER NOT NULL REFERENCES users(id),
  order_id INTEGER REFERENCES orders(id), withdrawal_id INTEGER REFERENCES withdrawals(id),
  type TEXT NOT NULL CHECK(type IN ('sale','refund','withdrawal','returned')),
  amount INTEGER NOT NULL, available_at TEXT NOT NULL, created_at TEXT NOT NULL,
  UNIQUE(type, order_id), UNIQUE(type, withdrawal_id));
CREATE TABLE IF NOT EXISTS notifications(
  id INTEGER PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), body TEXT NOT NULL, link TEXT NOT NULL,
  read INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS emails(
  id INTEGER PRIMARY KEY, recipient TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, link TEXT NOT NULL, action TEXT NOT NULL,
  status TEXT NOT NULL, attempts INTEGER NOT NULL DEFAULT 0, created_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS checkouts(
  id INTEGER PRIMARY KEY, ref TEXT NOT NULL UNIQUE, token TEXT NOT NULL UNIQUE, buyer_id INTEGER REFERENCES users(id),
  name TEXT NOT NULL, email TEXT NOT NULL, phone TEXT, address TEXT, delivery INTEGER NOT NULL, total INTEGER NOT NULL,
  status TEXT NOT NULL DEFAULT 'pending' CHECK(status IN ('pending','paid')), fee INTEGER, channel TEXT, pay_url TEXT, cart_key TEXT,
  created_at TEXT NOT NULL, paid_at TEXT);
CREATE TABLE IF NOT EXISTS cart(
  owner TEXT NOT NULL, book_id INTEGER NOT NULL REFERENCES books(id), format TEXT NOT NULL CHECK(format IN ('soft','hard')),
  qty INTEGER NOT NULL, added_at TEXT NOT NULL, PRIMARY KEY(owner, book_id, format));
CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY, value TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS categories(
  id INTEGER PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE, position INTEGER NOT NULL, visible INTEGER NOT NULL DEFAULT 1);
CREATE TABLE IF NOT EXISTS resets(id TEXT PRIMARY KEY, user_id INTEGER NOT NULL REFERENCES users(id), expires_at TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS activity(
  id INTEGER PRIMARY KEY, actor_id INTEGER REFERENCES users(id), actor TEXT NOT NULL, kind TEXT NOT NULL, body TEXT NOT NULL, created_at TEXT NOT NULL);
CREATE TRIGGER IF NOT EXISTS activity_no_update BEFORE UPDATE ON activity BEGIN SELECT RAISE(ABORT,'activity is read-only'); END;
CREATE TRIGGER IF NOT EXISTS activity_no_delete BEFORE DELETE ON activity BEGIN SELECT RAISE(ABORT,'activity is read-only'); END;
CREATE INDEX IF NOT EXISTS ledger_author ON ledger(author_id, available_at);
`);
// Upgrades databases made by earlier versions.
function addColumn(table, name, type, then) {
  if (db.prepare(`PRAGMA table_info(${table})`).all().some((c) => c.name === name)) return;
  db.exec(`ALTER TABLE ${table} ADD COLUMN ${name} ${type}`);
  if (then) db.exec(then);
}
addColumn('orders', 'pay_url', 'TEXT');
addColumn('orders', 'qty', 'INTEGER NOT NULL DEFAULT 1');
// Orders used to be paid one by one. Give each old order its own checkout, with the same reference and link.
addColumn('orders', 'checkout_id', 'INTEGER REFERENCES checkouts(id)', `
  INSERT INTO checkouts(ref,token,buyer_id,name,email,phone,address,delivery,total,status,fee,channel,pay_url,created_at,paid_at)
    SELECT ref,token,buyer_id,name,email,phone,address,delivery,total,CASE status WHEN 'pending' THEN 'pending' ELSE 'paid' END,fee,channel,pay_url,created_at,paid_at FROM orders;
  UPDATE orders SET checkout_id=(SELECT c.id FROM checkouts c WHERE c.ref=orders.ref);`);
db.exec('CREATE INDEX IF NOT EXISTS orders_checkout ON orders(checkout_id)');
addColumn('users', 'is_admin', 'INTEGER NOT NULL DEFAULT 0', `UPDATE users SET is_admin=1 WHERE role='publisher'`);
addColumn('users', 'perms', `TEXT NOT NULL DEFAULT ''`);
addColumn('users', 'status', `TEXT NOT NULL DEFAULT 'active'`);
addColumn('users', 'payout_phone', 'TEXT');
addColumn('users', 'bio', `TEXT NOT NULL DEFAULT ''`);
addColumn('users', 'terms_at', 'TEXT');
addColumn('books', 'featured', 'INTEGER NOT NULL DEFAULT 0');
addColumn('withdrawals', 'requested_by', 'INTEGER');
if (!db.prepare('SELECT 1 FROM categories').get()) {
  // Start from the categories books already use, or a short starter list in a new store.
  const used = db.prepare('SELECT DISTINCT category c FROM books ORDER BY category').all().map((r) => r.c);
  const add = db.prepare('INSERT OR IGNORE INTO categories(name,position) VALUES(?,?)');
  (used.length ? used : ['Fiction', 'Short stories', 'Romance', 'Business', 'Biography', 'Children', 'Faith', 'Farming', 'Food', 'School']).forEach((n, i) => add.run(n, i + 1));
}
const cache = new Map();
const q = (sql) => { if (!cache.has(sql)) cache.set(sql, db.prepare(sql)); return cache.get(sql); };
module.exports = {
  db,
  get: (sql, ...a) => q(sql).get(...a),
  all: (sql, ...a) => q(sql).all(...a),
  run: (sql, ...a) => q(sql).run(...a),
  tx(fn) {
    db.exec('BEGIN IMMEDIATE');
    try { const r = fn(); db.exec('COMMIT'); return r; } catch (err) { db.exec('ROLLBACK'); throw err; }
  },
};
