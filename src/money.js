// Every change to an author's balance goes through this file.
const config = require('./config');
const { get, all, run, tx } = require('./db');
const { random } = require('./auth');
const paystack = require('./paystack');
const { email, alertUser, alertStaff } = require('./mail');
const log = require('./audit');
const kes = (c) => `KES ${(c / 100).toLocaleString('en-KE')}`;
const now = () => new Date().toISOString();

function split(price, total, fee) {
  const base = config.feePaidBy === 'shared' ? price - Math.round((fee * price) / total) : price;
  const author = Math.round((base * (100 - config.publisherPercent)) / 100);
  return { author, publisher: base - author };
}

// One checkout holds one or more order lines. Each line has its own book, author and share.
function createCheckout({ buyerId = null, name, email: to, phone = null, address = null, lines, cartKey = null }) {
  return tx(() => {
    const ref = `co-${random(12)}`; const token = random(); const t = now();
    const items = lines.map((l) => ({ ...l, price: (l.format === 'hard' ? l.book.hard_price : l.book.soft_price) * l.qty }));
    const delivery = items.some((l) => l.format === 'hard') ? config.deliveryFee : 0; // once per checkout
    const total = items.reduce((n, l) => n + l.price, delivery);
    const id = Number(run('INSERT INTO checkouts(ref,token,buyer_id,name,email,phone,address,delivery,total,cart_key,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?)', ref, token, buyerId, name, to, phone, address, delivery, total, cartKey, t).lastInsertRowid);
    let owed = delivery;
    items.forEach((l, i) => {
      const hard = l.format === 'hard'; const fee = hard ? owed : 0; if (hard) owed = 0;
      run('INSERT INTO orders(ref,token,checkout_id,book_id,buyer_id,name,email,phone,address,format,qty,price,delivery,total,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)',
        `${ref}-${i + 1}`, random(), id, l.book.id, buyerId, name, to, hard ? phone : null, hard ? address : null, l.format, l.qty, l.price, fee, l.price + fee, t);
    });
    return get('SELECT * FROM checkouts WHERE id=?', id);
  });
}

// Safe to call repeatedly: only the first confirmed payment credits the authors.
function settleCheckout(ref, payment) {
  return tx(() => {
    const c = get('SELECT * FROM checkouts WHERE ref=?', ref);
    if (!c || c.status !== 'pending' || payment.status !== 'success') return c;
    if (payment.amount !== c.total || payment.currency !== 'KES') {
      console.error(`Payment ${ref} does not match its order; not settled.`);
      return c;
    }
    const t = now(); const fee = payment.fees || 0; let feeLeft = fee;
    run(`UPDATE checkouts SET status='paid', paid_at=?, fee=?, channel=? WHERE id=?`, t, fee, payment.channel || null, c.id);
    const lines = all('SELECT o.*, b.author_id, b.title FROM orders o JOIN books b ON b.id=o.book_id WHERE o.checkout_id=? ORDER BY o.id', c.id);
    const available = new Date(Date.now() + config.holdDays * 864e5).toISOString();
    lines.forEach((o, i) => {
      // The last line takes the remainder, so the parts always add up to the whole fee.
      const part = i === lines.length - 1 ? feeLeft : Math.round((fee * o.total) / c.total); feeLeft -= part;
      const s = split(o.price, o.total, part);
      run(`UPDATE orders SET status='paid', paid_at=?, fee=?, author_share=?, publisher_share=?, channel=?, fulfilment=? WHERE id=?`,
        t, part, s.author, s.publisher, payment.channel || null, o.format === 'hard' ? 'to send' : null, o.id);
      run(`INSERT INTO ledger(author_id,order_id,type,amount,available_at,created_at) VALUES(?,?,'sale',?,?,?)`, o.author_id, o.id, s.author, available, t);
      alertUser(o.author_id, `You sold ${o.qty > 1 ? `${o.qty} hard copies` : o.format === 'soft' ? 'a soft copy' : 'a hard copy'} of "${o.title}". Your share is ${kes(s.author)}.`, '/author', { subject: `You sold a copy of "${o.title}"` });
      if (c.cart_key) run('DELETE FROM cart WHERE owner=? AND book_id=? AND format=?', c.cart_key, o.book_id, o.format);
    });
    const names = lines.map((o) => `"${o.title}"${o.qty > 1 ? ` x${o.qty}` : ''}`).join(', '); const soft = lines.some((o) => o.format === 'soft'); const hard = lines.some((o) => o.format === 'hard');
    log(c.buyer_id, 'order', `Payment of ${kes(c.total)} confirmed for ${names} (${ref})`, `${c.name} (guest)`);
    email(c.email, `Payment received for ${lines.length > 1 ? `${lines.length} books` : `"${lines[0].title}"`}`, `Hello ${c.name}, we received your payment of ${kes(c.total)} for ${names} (order ${ref}).${soft ? ' Your soft copies are ready to download. Keep this link private.' : ''}${hard ? ' We will email you when your printed books are on their way.' : ''}`, `/order/${c.token}`, soft ? 'Download your books' : 'View your order');
    if (hard) alertStaff('orders', `An order with printed books has been paid for and needs to be sent (${ref}).`, 'New hard copy to deliver');
    return get('SELECT * FROM checkouts WHERE id=?', c.id);
  });
}

function recordRefund(orderId, actorId) {
  return tx(() => {
    const sale = get(`SELECT * FROM ledger WHERE type='sale' AND order_id=?`, orderId);
    if (!sale || !run(`UPDATE orders SET status='refunded' WHERE id=? AND status='paid'`, orderId).changes) return false;
    const o = get('SELECT o.*, b.title, c.token link FROM orders o JOIN books b ON b.id=o.book_id JOIN checkouts c ON c.id=o.checkout_id WHERE o.id=?', orderId);
    log(actorId, 'finance', `Recorded a refund of ${kes(o.total)} for order ${o.ref}`);
    email(o.email, `Refund for "${o.title}"`, `Hello ${o.name}, your order ${o.ref} for "${o.title}" has been refunded.`, `/order/${o.link}`, 'View your order');
    alertUser(sale.author_id, `A sale of "${o.title}" was refunded. ${kes(sale.amount)} was taken off your balance.`, '/author', { subject: 'A sale was refunded' });
    // Same release date as the sale, so held money is cancelled by held money.
    run(`INSERT INTO ledger(author_id,order_id,type,amount,available_at,created_at) VALUES(?,?,'refund',?,?,?)`,
      sale.author_id, orderId, -sale.amount, sale.available_at, now());
    return true;
  });
}

function balance(authorId) {
  const r = get(`SELECT COALESCE(SUM(CASE WHEN available_at<=? THEN amount END),0) available,
    COALESCE(SUM(CASE WHEN available_at>? THEN amount END),0) held,
    COALESCE(SUM(CASE WHEN type IN ('sale','refund') THEN amount END),0) earned FROM ledger WHERE author_id=?`, now(), now(), authorId);
  return { ...r };
}

function requestWithdrawal(authorId, amount, phone, actorId = authorId) {
  return tx(() => {
    if (!Number.isSafeInteger(amount) || amount < config.minWithdrawal || amount <= 0) throw new UserError(`The minimum withdrawal is KES ${config.minWithdrawal / 100}.`);
    if (amount > balance(authorId).available) throw new UserError('That is more than your available balance.');
    if (amount > 15000000) throw new UserError('The most you can withdraw to M-Pesa at once is KES 150,000.');
    const t = now();
    const id = run('INSERT INTO withdrawals(ref,author_id,amount,phone,requested_by,created_at,updated_at) VALUES(?,?,?,?,?,?,?)',
      `wd-${random(12)}`, authorId, amount, phone, actorId, t, t).lastInsertRowid;
    // Reserved immediately, so the same money cannot be requested twice.
    run(`INSERT INTO ledger(author_id,withdrawal_id,type,amount,available_at,created_at) VALUES(?,?,'withdrawal',?,?,?)`, authorId, id, -amount, t, t);
    const author = get('SELECT name FROM users WHERE id=?', authorId).name;
    if (actorId === authorId) {
      run('UPDATE users SET payout_phone=? WHERE id=?', phone, authorId);
      log(authorId, 'finance', `Requested a withdrawal of ${kes(amount)} to ${phone}`);
      alertStaff('withdrawals', `${author} has asked to withdraw ${kes(amount)}.`, 'New withdrawal request');
    } else {
      log(actorId, 'finance', `Started a withdrawal of ${kes(amount)} to ${phone} for ${author}`);
      alertUser(authorId, `We started a withdrawal of ${kes(amount)} to your M-Pesa number ${phone}. Contact us if you did not expect this.`, '/author', { subject: 'A withdrawal was started for you' });
    }
    return Number(id);
  });
}

function returnMoney(id, from, to, note, actorId) {
  return tx(() => {
    const w = get('SELECT * FROM withdrawals WHERE id=?', id);
    if (!w || !from.includes(w.status)) return false;
    const t = now();
    run('UPDATE withdrawals SET status=?, note=?, updated_at=? WHERE id=?', to, note, t, id);
    run(`INSERT INTO ledger(author_id,withdrawal_id,type,amount,available_at,created_at) VALUES(?,?,'returned',?,?,?)`, w.author_id, id, w.amount, t, t);
    if (actorId) run('UPDATE withdrawals SET decided_by=? WHERE id=?', actorId, id);
    log(actorId, 'finance', `Withdrawal of ${kes(w.amount)} ${to}: ${note}`, 'Paystack');
    alertUser(w.author_id, `Your withdrawal of ${kes(w.amount)} was ${to === 'declined' ? `declined: ${note}` : 'not completed'}. The money is back on your balance.`, '/author', { subject: `Withdrawal ${to}` });
    return true;
  });
}
const decline = (id, note, actorId) => returnMoney(id, ['requested'], 'declined', note, actorId);
function mark(id, status, note) {
  const { changes } = run(`UPDATE withdrawals SET status=?, note=?, updated_at=? WHERE id=? AND status='processing'`, status, note, now(), id);
  if (!changes || status !== 'paid') return;
  const w = get('SELECT * FROM withdrawals WHERE id=?', id);
  log(null, 'finance', `Withdrawal of ${kes(w.amount)} sent to ${w.phone}`, config.simulated ? 'Test mode' : 'Paystack');
  alertUser(w.author_id, `Your withdrawal of ${kes(w.amount)} was sent to ${w.phone}.`, '/author', { subject: 'Withdrawal sent' });
}

function applyTransfer(ref, status) {
  const w = get('SELECT * FROM withdrawals WHERE ref=?', ref);
  if (!w) return;
  if (status === 'success') mark(w.id, 'paid', null);
  else if (['failed', 'reversed', 'abandoned', 'rejected', 'blocked'].includes(status)) returnMoney(w.id, ['processing', 'paid'], 'failed', `Paystack: ${status}`);
  else if (status === 'otp') mark(w.id, 'processing', 'Paystack needs a one-time code: finish this transfer in the Paystack dashboard.');
}

async function approve(id, adminId) {
  // Claim the request first, so a double click cannot pay twice.
  if (!run(`UPDATE withdrawals SET status='processing', note=NULL, decided_by=?, updated_at=? WHERE id=? AND status='requested'`, adminId, now(), id).changes) throw new UserError('That request has already been handled.');
  const w = get('SELECT w.*, u.name FROM withdrawals w JOIN users u ON u.id=w.author_id WHERE w.id=?', id);
  log(adminId, 'finance', `Authorized a withdrawal of ${kes(w.amount)} to ${w.phone} for ${w.name}`);
  if (config.simulated) { mark(id, 'paid', 'Simulated: no money was sent'); return; }
  let recipient;
  try { recipient = await paystack.createRecipient(w.name, w.phone); } catch (err) {
    mark(id, 'requested', err.message); // nothing sent yet, so it can be tried again
    throw new UserError(`Nothing was sent. ${err.message}.`);
  }
  try { applyTransfer(w.ref, (await paystack.transfer(w, recipient.recipient_code)).status); } catch (err) {
    if (err.definite) { returnMoney(id, ['processing'], 'failed', err.message); throw new UserError(`Paystack refused the transfer: ${err.message}. The money is back on the author's balance.`); }
    // Unknown outcome: never resend. Wait for the webhook or a status check.
    mark(id, 'processing', 'No clear answer from Paystack. Check the status before doing anything else.');
    throw new UserError('Paystack did not give a clear answer. Use "Check status" on this request.');
  }
}
async function checkTransfer(id) {
  const w = get(`SELECT * FROM withdrawals WHERE id=? AND status='processing'`, id);
  if (!w || config.simulated) return;
  try { applyTransfer(w.ref, (await paystack.verifyTransfer(w.ref)).status); } catch (err) { throw new UserError(`Could not check the transfer: ${err.message}. Look it up in the Paystack dashboard.`); }
}
class UserError extends Error {}
module.exports = { split, createCheckout, settleCheckout, recordRefund, balance, requestWithdrawal, decline, approve, checkTransfer, applyTransfer, UserError };
