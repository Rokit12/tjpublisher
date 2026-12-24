// The activity log. Database triggers stop entries from being changed or deleted.
const { run } = require('./db');
module.exports = (actorId, kind, text, fallback = 'System') => run(
  `INSERT INTO activity(actor_id,actor,kind,body,created_at) VALUES(?,COALESCE((SELECT name FROM users WHERE id=?),?),?,?,?)`,
  actorId ?? null, actorId ?? null, fallback, kind, text, new Date().toISOString());
