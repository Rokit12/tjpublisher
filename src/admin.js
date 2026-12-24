// The admin area. Full admins can do everything; staff only what they have been given.
const path = require('path');
const express = require('express');
const config = require('./config');
const { get, all, run, tx } = require('./db');
const auth = require('./auth');
const money = require('./money');
const mail = require('./mail');
const log = require('./audit');
const settings = require('./settings');
const { UserError } = money;

const PERMS = { books: 'Books: review, approve and hide', storefront: 'Storefront: categories and landing page', orders: 'Orders: deliveries, refunds and emails', withdrawals: 'Withdrawals: start, authorize and decline', finance: 'Finance: view and export figures', people: 'People: view and suspend accounts', activity: 'Activity: view the full log' };
const can = (u, p) => Boolean(u && u.role === 'publisher' && (u.is_admin || (p !== 'permissions' && u.perms.split(',').includes(p))));

module.exports = ({ oops, back, text, toLogin }) => {
  const r = express.Router();
  const need = (p) => (req, res, next) => (can(req.user, p) ? next() : oops(res, 403, 'Your account does not have permission for this. Ask an admin.'));
  const id = (req) => Number(req.params.id) || 0;
  const count = (sql) => get(sql).n;
  const kes = (c) => `KES ${(c / 100).toLocaleString('en-KE')}`;
  r.use((req, res, next) => {
    if (!req.user) return toLogin(req, res);
    if (req.user.role !== 'publisher') return oops(res, 403, 'This page is only for the store team.');
    res.set('Cache-Control', 'no-store');
    return next();
  });

  r.get('/', (req, res) => res.render('admin/overview', {
    title: 'Overview', tab: '',
    todo: [
      can(req.user, 'withdrawals') && ['Withdrawals to authorize', count(`SELECT COUNT(*) n FROM withdrawals WHERE status='requested'`), '/admin/withdrawals'],
      can(req.user, 'books') && ['Books to review', count(`SELECT COUNT(*) n FROM books WHERE status='pending'`), '/admin/books'],
      can(req.user, 'orders') && ['Hard copies to send', count(`SELECT COUNT(*) n FROM orders WHERE status='paid' AND fulfilment='to send'`), '/admin/orders'],
    ].filter(Boolean),
    people: can(req.user, 'people') ? { authors: count(`SELECT COUNT(*) n FROM users WHERE role='author'`), buyers: count(`SELECT COUNT(DISTINCT lower(email)) n FROM orders WHERE status!='pending'`) } : null,
    f: can(req.user, 'finance') ? totals() : null,
    recent: can(req.user, 'activity') ? all('SELECT * FROM activity ORDER BY id DESC LIMIT 12') : null,
  }));

  // ---------- Books ----------
  r.get('/books', need('books'), (req, res) => res.render('admin/books', { title: 'Books', tab: 'books', cats: cats().map((c) => c.name), books: all(`SELECT b.*, u.name author, u.status ustatus FROM books b JOIN users u ON u.id=b.author_id ORDER BY b.status='pending' DESC, b.id DESC`) }));
  r.get('/books/:id/file', need('books'), (req, res) => {
    const b = get('SELECT * FROM books WHERE id=?', id(req));
    if (!b || !b.file) return oops(res, 404, 'There is no file for that book.');
    log(req.user.id, 'book', `Opened the file of "${b.title}" for review`);
    return res.download(path.join(config.dataDir, 'files', b.file));
  });
  r.post('/books/:id', need('books'), (req, res) => {
    if (req.body.category !== undefined) {
      const b = get('SELECT * FROM books WHERE id=?', id(req)); const to = get('SELECT name FROM categories WHERE name=?', text(req.body.category, 40));
      if (!b || !to) throw new UserError('Choose a category from the list.');
      run('UPDATE books SET category=? WHERE id=?', to.name, b.id);
      log(req.user.id, 'book', `Moved "${b.title}" from ${b.category} to ${to.name}`);
      return back(res, '/admin/books', `"${b.title}" is now in ${to.name}.`);
    }
    if (['on', 'off'].includes(req.body.pick)) {
      const p = get('SELECT * FROM books WHERE id=?', id(req)); const on = req.body.pick === 'on';
      if (!p) throw new UserError('That book does not exist.');
      run('UPDATE books SET featured=? WHERE id=?', on ? 1 : 0, p.id);
      log(req.user.id, 'book', `${on ? 'Added' : 'Removed'} "${p.title}" ${on ? 'to' : 'from'} Our picks`);
      return back(res, '/admin/books', on ? 'Added to Our picks on the landing page.' : 'Removed from Our picks.');
    }
    const { status } = req.body;
    if (!['approved', 'rejected', 'hidden'].includes(status)) throw new UserError('Choose what to do with the book.');
    const b = get('SELECT * FROM books WHERE id=?', id(req));
    if (b && b.status !== status) {
      run('UPDATE books SET status=? WHERE id=?', status, b.id);
      mail.alertUser(b.author_id, `Your book "${b.title}" ${{ approved: 'is now on sale', rejected: 'was not approved', hidden: 'has been taken off sale' }[status]}.`, '/author');
      log(req.user.id, 'book', `Marked "${b.title}" as ${status}`);
    }
    return back(res, '/admin/books', `Book ${status}.`);
  });

  // ---------- Storefront ----------
  const cats = () => all('SELECT c.*, (SELECT COUNT(*) FROM books b WHERE b.category=c.name) n FROM categories c ORDER BY c.position, c.id');
  r.get('/storefront', need('storefront'), (req, res) => res.render('admin/storefront', { title: 'Storefront', tab: 'storefront', cats: cats(), sections: settings.sections }));
  r.post('/storefront', need('storefront'), (req, res) => {
    tx(() => {
      settings.save('headline', text(req.body.headline, 90) || settings.defaults.headline);
      settings.save('intro', text(req.body.intro, 200) || settings.defaults.intro);
      settings.save('notice', text(req.body.notice, 140));
      Object.keys(settings.sections).forEach((k) => settings.save(k, req.body[k] === 'on' ? 'on' : 'off'));
      log(req.user.id, 'book', 'Changed the landing page');
    });
    back(res, '/admin/storefront', 'Landing page saved.');
  });
  const nameOf = (req, exceptId) => {
    const name = text(req.body.name, 40).replace(/\s+/g, ' ');
    if (!name) throw new UserError('Enter a category name.');
    if (get('SELECT 1 FROM categories WHERE name=? AND id!=?', name, exceptId)) throw new UserError(`There is already a category called ${name}.`);
    return name;
  };
  r.post('/storefront/categories', need('storefront'), (req, res) => {
    const name = nameOf(req, 0);
    run('INSERT INTO categories(name,position) VALUES(?,(SELECT COALESCE(MAX(position),0)+1 FROM categories))', name);
    log(req.user.id, 'book', `Added the category ${name}`);
    back(res, '/admin/storefront', `${name} added. It appears in the store once it has a book on sale.`);
  });
  r.post('/storefront/categories/:id', need('storefront'), (req, res) => {
    const c = get('SELECT * FROM categories WHERE id=?', id(req)); const { action } = req.body;
    if (!c) throw new UserError('That category does not exist.');
    let done;
    if (action === 'rename') {
      const name = nameOf(req, c.id);
      tx(() => { run('UPDATE categories SET name=? WHERE id=?', name, c.id); run('UPDATE books SET category=? WHERE category=?', name, c.name); });
      done = `Renamed ${c.name} to ${name}`;
    } else if (action === 'up' || action === 'down') {
      tx(() => {
        const order = cats().map((x) => x.id); const i = order.indexOf(c.id); const j = i + (action === 'up' ? -1 : 1);
        if (j >= 0 && j < order.length) [order[i], order[j]] = [order[j], order[i]];
        order.forEach((x, n) => run('UPDATE categories SET position=? WHERE id=?', n + 1, x));
      });
      done = `Moved ${c.name} ${action}`;
    } else if (action === 'show' || action === 'hide') {
      run('UPDATE categories SET visible=? WHERE id=?', action === 'show' ? 1 : 0, c.id);
      done = `${action === 'show' ? 'Showing' : 'Hid'} ${c.name}`;
    } else if (action === 'delete') {
      if (get('SELECT 1 FROM books WHERE category=?', c.name)) throw new UserError(`${c.name} still has books. Move them to another category first, under Books.`);
      if (get('SELECT COUNT(*) n FROM categories').n < 2) throw new UserError('Keep at least one category, so authors can add books.');
      run('DELETE FROM categories WHERE id=?', c.id); done = `Deleted ${c.name}`;
    } else throw new UserError('Choose what to do with the category.');
    log(req.user.id, 'book', `${done} (category)`);
    return back(res, '/admin/storefront', `${done}.`);
  });

  // ---------- Orders ----------
  r.get('/orders', need('orders'), (req, res) => res.render('admin/orders', { title: 'Orders', tab: 'orders', orders: all(`SELECT o.*, b.title FROM orders o JOIN books b ON b.id=o.book_id ORDER BY (o.status='paid' AND COALESCE(o.fulfilment,'')='to send') DESC, o.id DESC LIMIT 200`) }));
  r.post('/orders/:id', need('orders'), (req, res) => {
    const { action } = req.body;
    if (action === 'refund') {
      if (!money.recordRefund(id(req), req.user.id)) throw new UserError('That order cannot be refunded.');
      return back(res, '/admin/orders', 'Refund recorded.');
    }
    if (!['sent', 'delivered'].includes(action)) throw new UserError('Choose a delivery status.');
    const from = action === 'sent' ? 'to send' : 'sent';
    if (!run(`UPDATE orders SET fulfilment=? WHERE id=? AND status='paid' AND format='hard' AND fulfilment=?`, action, id(req), from).changes) throw new UserError('That order has already been updated.');
    const o = get('SELECT o.*, b.title, c.token link FROM orders o JOIN books b ON b.id=o.book_id JOIN checkouts c ON c.id=o.checkout_id WHERE o.id=?', id(req));
    mail.email(o.email, `Your book ${action === 'sent' ? 'is on its way' : 'was delivered'}`, `Hello ${o.name}, "${o.title}" (order ${o.ref}) ${action === 'sent' ? `is on its way to ${o.address}` : 'has been marked as delivered. Enjoy your book'}.`, `/order/${o.link}`, 'View your order');
    log(req.user.id, 'order', `Marked order ${o.ref} as ${action}`);
    return back(res, '/admin/orders', `Order marked as ${action}.`);
  });
  r.get('/emails', need('orders'), (req, res) => res.render('admin/emails', { title: 'Emails', tab: 'emails', emails: all('SELECT * FROM emails ORDER BY id DESC LIMIT 100') }));

  // ---------- Withdrawals ----------
  r.get('/withdrawals', need('withdrawals'), (req, res) => res.render('admin/withdrawals', {
    title: 'Withdrawals', tab: 'withdrawals',
    authors: all(`SELECT id,name,payout_phone FROM users WHERE role='author' ORDER BY name`).map((a) => ({ ...a, available: money.balance(a.id).available })).filter((a) => a.available >= config.minWithdrawal && a.available > 0),
    withdrawals: all(`SELECT w.*, u.name, s.name starter, d.name decider FROM withdrawals w JOIN users u ON u.id=w.author_id LEFT JOIN users s ON s.id=w.requested_by LEFT JOIN users d ON d.id=w.decided_by ORDER BY CASE w.status WHEN 'requested' THEN 0 WHEN 'processing' THEN 1 ELSE 2 END, w.id DESC LIMIT 200`),
  }));
  r.post('/withdrawals', need('withdrawals'), (req, res) => {
    const a = get(`SELECT * FROM users WHERE id=? AND role='author'`, Number(req.body.author) || 0);
    const amount = Number(req.body.amount);
    if (!a) throw new UserError('Choose an author.');
    // Only the author can set this number, so staff cannot redirect a payout.
    if (!a.payout_phone) throw new UserError(`${a.name} has not saved an M-Pesa number yet. They can add it on their dashboard.`);
    if (!Number.isInteger(amount)) throw new UserError('Enter the amount in whole shillings.');
    money.requestWithdrawal(a.id, amount * 100, a.payout_phone, req.user.id);
    back(res, '/admin/withdrawals', `Withdrawal started for ${a.name}. Authorize it to send the money.`);
  });
  r.post('/withdrawals/:id', need('withdrawals'), async (req, res) => {
    const { action } = req.body;
    if (action === 'approve') { await money.approve(id(req), req.user.id); return back(res, '/admin/withdrawals', 'Withdrawal authorized.'); }
    if (action === 'check') { await money.checkTransfer(id(req)); return back(res, '/admin/withdrawals', 'Status checked.'); }
    const note = text(req.body.note, 200);
    if (action !== 'decline') throw new UserError('Choose what to do with the request.');
    if (!note) throw new UserError('Give the author a reason for declining.');
    if (!money.decline(id(req), note, req.user.id)) throw new UserError('That request has already been handled.');
    return back(res, '/admin/withdrawals', 'Withdrawal declined. The money is back on the author\'s balance.');
  });

  // ---------- Finance ----------
  function totals() {
    const o = get(`SELECT COUNT(*) n, COALESCE(SUM(price),0) sales, COALESCE(SUM(delivery),0) delivery, COALESCE(SUM(total),0) received, COALESCE(SUM(fee),0) fees, COALESCE(SUM(author_share),0) authors FROM orders WHERE status='paid'`);
    const paid = count(`SELECT COALESCE(SUM(amount),0) n FROM withdrawals WHERE status='paid'`);
    const refunded = count(`SELECT COALESCE(SUM(total),0) n FROM orders WHERE status='refunded'`);
    return { ...o, kept: o.received - o.fees - o.authors, paid, refunded, owed: count('SELECT COALESCE(SUM(amount),0) n FROM ledger') + count(`SELECT COALESCE(SUM(amount),0) n FROM withdrawals WHERE status IN ('requested','processing')`) };
  }
  r.get('/finance', need('finance'), (req, res) => res.render('admin/finance', {
    title: 'Finance', tab: 'finance', f: totals(),
    months: all(`SELECT strftime('%Y-%m', paid_at, '+3 hours') m, COUNT(*) n, SUM(total) received, SUM(fee) fees, SUM(author_share) authors, SUM(total-fee-author_share) kept FROM orders WHERE status='paid' GROUP BY m ORDER BY m DESC LIMIT 24`),
    authors: all(`SELECT u.id, u.name, COALESCE(SUM(CASE WHEN l.type IN ('sale','refund') THEN l.amount END),0) earned, COALESCE(SUM(l.amount),0) balance FROM users u LEFT JOIN ledger l ON l.author_id=u.id WHERE u.role='author' GROUP BY u.id ORDER BY earned DESC`),
  }));
  r.get('/finance.csv', need('finance'), (req, res) => {
    // A leading quote stops spreadsheet apps from running text as a formula.
    const cell = (v) => { const s = String(v ?? ''); return `"${(typeof v === 'string' && /^[=+\-@\t\r]/.test(s) ? `'${s}` : s).replace(/"/g, '""')}"`; };
    const rows = all(`SELECT o.*, b.title, u.name author FROM orders o JOIN books b ON b.id=o.book_id JOIN users u ON u.id=b.author_id WHERE o.status!='pending' ORDER BY o.id`);
    log(req.user.id, 'finance', 'Exported the sales file');
    res.attachment('sales.csv').send(`\uFEFF${[['Paid at (UTC)', 'Reference', 'Status', 'Book', 'Author', 'Format', 'Book price KES', 'Delivery KES', 'Total KES', 'Payment fee KES', 'Author share KES', 'Publisher keeps KES'],
      ...rows.map((o) => [o.paid_at, o.ref, o.status, o.title, o.author, o.format, o.price / 100, o.delivery / 100, o.total / 100, o.fee / 100, o.author_share / 100, (o.total - o.fee - o.author_share) / 100])].map((x) => x.map(cell).join(',')).join('\r\n')}`);
  });

  // ---------- People ----------
  r.get('/people', need('people'), (req, res) => {
    const q = text(req.query.q, 80); const role = ['author', 'buyer', 'publisher'].includes(req.query.role) ? req.query.role : '';
    res.render('admin/people', {
      title: 'People', tab: 'people', q, role,
      users: all(`SELECT u.*, (SELECT COUNT(*) FROM orders o WHERE o.buyer_id=u.id AND o.status='paid') bought, (SELECT COUNT(*) FROM orders o JOIN books b ON b.id=o.book_id WHERE b.author_id=u.id AND o.status='paid') sold FROM users u WHERE (?='' OR role=?) AND (?='' OR instr(lower(name||' '||email),lower(?))>0) ORDER BY id DESC LIMIT 200`, role, role, q, q),
      guests: role && role !== 'buyer' ? [] : all(`SELECT email, MAX(name) name, COUNT(*) n, SUM(total) spent, MAX(paid_at) last FROM orders WHERE buyer_id IS NULL AND status='paid' AND (?='' OR instr(lower(name||' '||email),lower(?))>0) GROUP BY email ORDER BY last DESC LIMIT 200`, q, q),
    });
  });
  const canSuspend = (me, u) => u.id !== me.id && (u.role !== 'publisher' || me.is_admin);
  r.get('/people/:id', need('people'), (req, res) => {
    const u = get('SELECT * FROM users WHERE id=?', id(req));
    if (!u) return oops(res, 404, 'That account does not exist.');
    return res.render('admin/person', {
      title: u.name, tab: 'people', u, canSuspend: canSuspend(req.user, u),
      bal: u.role === 'author' ? money.balance(u.id) : null,
      books: all('SELECT * FROM books WHERE author_id=? ORDER BY id DESC', u.id),
      orders: all('SELECT o.*, b.title FROM orders o JOIN books b ON b.id=o.book_id WHERE o.buyer_id=? ORDER BY o.id DESC LIMIT 50', u.id),
      acts: all('SELECT * FROM activity WHERE actor_id=? ORDER BY id DESC LIMIT 50', u.id),
    });
  });
  r.post('/people/:id', need('people'), (req, res) => {
    const u = get('SELECT * FROM users WHERE id=?', id(req)); const { status } = req.body;
    if (!u || !['active', 'suspended'].includes(status)) throw new UserError('That account cannot be changed.');
    if (!canSuspend(req.user, u)) throw new UserError('You cannot change that account.');
    tx(() => {
      run('UPDATE users SET status=? WHERE id=?', status, u.id);
      if (status === 'suspended') run('DELETE FROM sessions WHERE user_id=?', u.id);
      log(req.user.id, 'access', `${status === 'suspended' ? 'Suspended' : 'Reactivated'} the account of ${u.name} (${u.email})`);
    });
    back(res, `/admin/people/${u.id}`, `Account ${status}.`);
  });

  // ---------- Permissions (full admins only) ----------
  const chosen = (body) => Object.keys(PERMS).filter((p) => body[p] === 'on').join(',');
  const access = (admin, perms) => (admin ? 'full admin' : perms.replace(/,/g, ', ') || 'nothing');
  r.get('/permissions', need('permissions'), (req, res) => res.render('admin/permissions', { title: 'Permissions', tab: 'permissions', PERMS, staff: all(`SELECT * FROM users WHERE role='publisher' ORDER BY is_admin DESC, name`) }));
  r.post('/permissions', need('permissions'), (req, res) => {
    const name = text(req.body.name, 80); const email = text(req.body.email, 120).toLowerCase();
    if (!name || !/^\S+@\S+\.\S+$/.test(email)) throw new UserError('Enter a name and a valid email address.');
    if (get('SELECT 1 FROM users WHERE email=?', email)) throw new UserError('That email already has an account. Use a different one for staff.');
    const perms = chosen(req.body);
    const uid = Number(run(`INSERT INTO users(name,email,pass,role,perms,created_at) VALUES(?,?,?,'publisher',?,?)`, name, email, auth.hashPassword(auth.random()), perms, new Date().toISOString()).lastInsertRowid);
    mail.email(email, `Your ${config.storeName} staff account`, `Hello ${name}, you have been added to the ${config.storeName} team. Set your password within 3 days to log in.`, `/reset/${auth.createReset(uid, 72)}`, mail.PASSWORD_ACTION);
    log(req.user.id, 'access', `Added ${name} (${email}) to staff with access to: ${access(0, perms)}`);
    back(res, '/admin/permissions', `${name} was added. They will get an email to set a password.`);
  });
  r.post('/permissions/:id', need('permissions'), (req, res) => {
    const u = get(`SELECT * FROM users WHERE id=? AND role='publisher'`, id(req));
    if (!u) throw new UserError('That staff account does not exist.');
    // Nobody can change their own access, so there is always one full admin left.
    if (u.id === req.user.id) throw new UserError('You cannot change your own access. Ask another admin.');
    const admin = req.body.is_admin === 'on' ? 1 : 0; const perms = chosen(req.body);
    run('UPDATE users SET is_admin=?, perms=? WHERE id=?', admin, perms, u.id);
    log(req.user.id, 'access', `Changed access for ${u.name} from ${access(u.is_admin, u.perms)} to ${access(admin, perms)}`);
    back(res, '/admin/permissions', `Access updated for ${u.name}.`);
  });

  // ---------- Activity ----------
  r.get('/activity', need('activity'), (req, res) => {
    const kinds = ['account', 'book', 'order', 'finance', 'access']; const kind = kinds.includes(req.query.kind) ? req.query.kind : ''; const q = text(req.query.q, 80);
    const before = Number(req.query.before) || Number.MAX_SAFE_INTEGER;
    const items = all(`SELECT * FROM activity WHERE id<? AND (?='' OR kind=?) AND (?='' OR instr(lower(actor||' '||body),lower(?))>0) ORDER BY id DESC LIMIT 101`, before, kind, kind, q, q);
    res.render('admin/activity', { title: 'Activity', tab: 'activity', kinds, kind, q, more: items.length > 100, items: items.slice(0, 100) });
  });
  return r;
};
module.exports.can = can;
