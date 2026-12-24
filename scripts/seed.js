// Demo data for a local copy only. Invented people and books.
const fs = require('fs'); const path = require('path');
const config = require('../src/config'); const { get, run } = require('../src/db'); const { hashPassword, random } = require('../src/auth');
if (config.production) { console.error('Demo data is not allowed in production.'); process.exit(1); }
if (get('SELECT 1 FROM users')) { console.log('There is already data here, so nothing was added.'); process.exit(0); }
const t = new Date().toISOString(); const pass = hashPassword('demo-only-password');
const user = (name, email, role) => Number(run('INSERT INTO users(name,email,pass,role,created_at) VALUES(?,?,?,?,?)', name, email, pass, role, t).lastInsertRowid);
run('UPDATE users SET is_admin=1 WHERE id=?', user('Demo Admin', 'admin@example.com', 'publisher'));
run(`UPDATE users SET perms='books,orders' WHERE id=?`, user('Demo Staff', 'staff@example.com', 'publisher'));
const a = user('Achieng Demo', 'author@example.com', 'author'); const b = user('Kiptoo Demo', 'author2@example.com', 'author'); const c = user('Naliaka Demo', 'author3@example.com', 'author');
[[a, 'I write about people who live beside water, and the things they carry across it. The Ferry at Dusk took me six years and one very patient ferry crew.'], [b, 'I ran a small shop for nine years before I wrote a word about it. I like books you can use the same day.'], [c, 'I collect recipes, love letters and bus stories, and I turn them into books.']].forEach(([id, bio]) => run('UPDATE users SET bio=? WHERE id=?', bio, id));
user('Demo Buyer', 'buyer@example.com', 'buyer');
function pdf(title) {
  const s = `BT /F1 24 Tf 60 700 Td (${title}) Tj 0 -40 Td /F1 12 Tf (Demo file. Replace with a real book.) Tj ET`;
  const objs = ['<</Type/Catalog/Pages 2 0 R>>', '<</Type/Pages/Kids[3 0 R]/Count 1>>', '<</Type/Page/Parent 2 0 R/MediaBox[0 0 595 842]/Contents 4 0 R/Resources<</Font<</F1 5 0 R>>>>>>', `<</Length ${s.length}>>stream\n${s}\nendstream`, '<</Type/Font/Subtype/Type1/BaseFont/Helvetica>>'];
  let out = '%PDF-1.4\n'; const at = objs.map((o, i) => { const p = out.length; out += `${i + 1} 0 obj${o}endobj\n`; return p; });
  const x = out.length;
  return `${out}xref\n0 6\n0000000000 65535 f \n${at.map((p) => `${String(p).padStart(10, '0')} 00000 n \n`).join('')}trailer<</Size 6/Root 1 0 R>>\nstartxref\n${x}\n%%EOF`;
}
[[a, 'The Ferry at Dusk', 'Fiction', 'A ferry captain finds a letter addressed to a passenger who vanished twenty years ago.', 65000, 145000, 'approved'],
  [b, 'Small Shop, Big Ledger', 'Business', 'Plain bookkeeping for people who run a shop, a stall or a salon.', 50000, null, 'approved'],
  [a, 'Rain on Iron Roofs', 'Short stories', 'Eleven stories about neighbours, debts and unexpected kindness.', 40000, 95000, 'approved'],
  [b, 'The Goat Who Kept Time', 'Children', 'A goat eats the school bell, and the whole village is late.', 30000, 80000, 'approved'],
  [b, 'Second Season', 'Farming', 'What to plant, and when, after the first rains fail.', 45000, null, 'pending'],
  [c, 'Love on Route 44', 'Romance', 'Two strangers share the same matatu seat every morning for a year.', 45000, 99000, 'approved'],
  [c, 'My Grandmother’s Sufuria', 'Food', 'Forty family recipes, with the arguments that came with them.', 80000, 180000, 'approved'],
  [a, 'The Quiet Governor', 'Fiction', 'A county official stops talking, and everyone starts telling the truth.', 70000, 150000, 'approved'],
  [b, 'First Pay, First Plan', 'Business', 'What to do with a first salary, one payday at a time.', 35000, null, 'approved'],
  [c, 'Wanjala and the Paper Kite', 'Children', 'A boy builds a kite from old exam papers.', 25000, 70000, 'approved'],
  [b, 'Letters to a Young Farmer', 'Farming', 'Honest advice about soil, loans and getting up early.', 60000, 120000, 'approved']].forEach(([au, title, cat, d, soft, hard, status]) => {
  const file = `${random(16)}.pdf`; fs.writeFileSync(path.join(config.dataDir, 'files', file), pdf(title));
  run('INSERT INTO books(author_id,title,description,category,soft_price,hard_price,file,status,created_at) VALUES(?,?,?,?,?,?,?,?,?)', au, title, d, cat, soft, hard, file, status, t);
});
run('UPDATE books SET featured=1 WHERE id IN (1,6,7,4)');
const money = require('../src/money');
[1, 1, 1, 1, 6, 6, 6, 2, 2, 9, 9, 7].forEach((id) => {
  const book = get('SELECT * FROM books WHERE id=?', id);
  const c = money.createCheckout({ name: 'Demo Buyer', email: 'buyer@example.com', lines: [{ book, format: 'soft', qty: 1 }] });
  money.settleCheckout(c.ref, { status: 'success', amount: c.total, currency: 'KES', fees: Math.round(c.total * 0.015), channel: 'mobile_money' });
});
run('DELETE FROM emails'); run('DELETE FROM notifications'); // demo sales should not email anyone
console.log('Demo data added. The demo logins are in README.md.');
