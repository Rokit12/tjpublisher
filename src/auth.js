const crypto = require('crypto');
const { get, run } = require('./db');
const hash = (s) => crypto.createHash('sha256').update(s).digest('hex');
const random = (n = 24) => crypto.randomBytes(n).toString('hex');
function hashPassword(p) {
  const salt = crypto.randomBytes(16);
  return `${salt.toString('hex')}:${crypto.scryptSync(p, salt, 64).toString('hex')}`;
}
function checkPassword(p, stored) {
  const [salt, key] = stored.split(':');
  return crypto.timingSafeEqual(crypto.scryptSync(p, Buffer.from(salt, 'hex'), 64), Buffer.from(key, 'hex'));
}
const safeEqual = (a, b) => {
  const x = Buffer.from(String(a || '')); const y = Buffer.from(String(b || ''));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
};
function createSession(userId) {
  const id = random(32); const csrf = random(16);
  const expires = new Date(Date.now() + 14 * 864e5).toISOString();
  run('DELETE FROM sessions WHERE expires_at < ?', new Date().toISOString());
  run('INSERT INTO sessions VALUES(?,?,?,?)', hash(id), userId, csrf, expires);
  run(`DELETE FROM cart WHERE owner LIKE 's:%' AND added_at < ?`, new Date(Date.now() - 14 * 864e5).toISOString());
  return { id, csrf, key: hash(id) };
}
const readSession = (id) => id && get('SELECT * FROM sessions WHERE id=? AND expires_at>?', hash(id), new Date().toISOString());
const endSession = (id) => id && run('DELETE FROM sessions WHERE id=?', hash(id));
function createReset(userId, hours) {
  const token = random(32);
  run('DELETE FROM resets WHERE user_id=?', userId);
  run('INSERT INTO resets VALUES(?,?,?)', hash(token), userId, new Date(Date.now() + hours * 36e5).toISOString());
  return token;
}
const readReset = (token) => get(`SELECT u.* FROM resets r JOIN users u ON u.id=r.user_id WHERE r.id=? AND r.expires_at>? AND u.status='active'`, hash(String(token)), new Date().toISOString());
module.exports = { createReset, readReset, hashPassword, checkPassword, createSession, readSession, endSession, random, safeEqual };
