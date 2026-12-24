// Emails and dashboard alerts. Both are saved first, so a mail failure never affects an order.
const nodemailer = require('nodemailer');
const config = require('./config');
const { get, all, run } = require('./db');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const now = () => new Date().toISOString();
const smtp = config.smtpUrl ? nodemailer.createTransport(config.smtpUrl) : null;

function email(to, subject, text, path, action) {
  run(`INSERT INTO emails(recipient,subject,body,link,action,status,created_at) VALUES(?,?,?,?,?,?,?)`,
    to, subject, text, config.baseUrl + path, action, smtp ? 'queued' : 'not sent', now());
  if (smtp) setTimeout(flush, 50).unref();
}
function alertUser(userId, text, path, { subject, mail = true } = {}) {
  run('INSERT INTO notifications(user_id,body,link,created_at) VALUES(?,?,?,?)', userId, text, path, now());
  if (mail) email(get('SELECT email FROM users WHERE id=?', userId).email, subject || text, text, path, 'Open your dashboard');
}
const PASSWORD_ACTION = 'Set your password';
const alertStaff = (perm, text, subject) => all(`SELECT id FROM users WHERE role='publisher' AND status='active' AND (is_admin=1 OR instr(','||perms||',', ?)>0)`, `,${perm},`).forEach((u) => alertUser(u.id, text, `/admin/${perm}`, { subject }));

let busy = false;
async function flush() {
  if (!smtp || busy) return;
  busy = true;
  try {
    for (const m of all(`SELECT * FROM emails WHERE status='queued' AND attempts<8 ORDER BY attempts, id LIMIT 50`)) {
      try {
        await smtp.sendMail({
          from: config.mailFrom, to: { name: '', address: m.recipient }, subject: m.subject,
          text: `${m.body}\n\n${m.action}: ${m.link}\n\n${config.storeName}`,
          html: `<div style="font:16px/1.5 Arial,sans-serif;color:#1d1a26;max-width:520px"><p style="font-size:20px;font-weight:bold">${esc(config.storeName)}</p><p>${esc(m.body)}</p><p><a href="${esc(m.link)}" style="background:#c4122f;color:#fff;padding:12px 18px;border-radius:6px;text-decoration:none;display:inline-block">${esc(m.action)}</a></p></div>`,
        });
        run(`UPDATE emails SET status='sent', link=CASE WHEN action=? THEN '' ELSE link END WHERE id=?`, PASSWORD_ACTION, m.id);
      } catch (err) {
        console.error(`Email ${m.id} failed:`, err.message);
        run(`UPDATE emails SET attempts=attempts+1, status=CASE WHEN attempts>=7 THEN 'failed' ELSE 'queued' END WHERE id=?`, m.id);
      }
    }
  } finally { busy = false; }
}
if (smtp) setInterval(flush, 60000).unref();
module.exports = { email, alertUser, alertStaff, PASSWORD_ACTION, flush };
