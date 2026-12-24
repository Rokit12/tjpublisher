// What the admin can change about the public pages without touching code.
const { all, run } = require('./db');
const defaults = { headline: 'Find your next book, and meet who wrote it', intro: 'Pay with M-Pesa or card. Download it now, or have a printed copy delivered.', notice: '', shelves: 'on', finder: 'on', spotlight: 'on', earn: 'on', questions: 'on' };
const sections = { shelves: 'Book shelves: Our picks, Top sellers, Just added', finder: 'Book finder: "Not sure what to read?"', spotlight: 'Author spotlight', earn: 'Earnings calculator for authors', questions: 'Common questions' };
const read = () => ({ ...defaults, ...Object.fromEntries(all('SELECT key,value FROM settings').map((r) => [r.key, r.value])) });
const save = (key, value) => run('INSERT INTO settings(key,value) VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value', key, value);
module.exports = { read, save, sections, defaults };
