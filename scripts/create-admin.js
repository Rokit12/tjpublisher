// Usage: ADMIN_EMAIL=... ADMIN_PASSWORD=... npm run create-admin
const { run } = require('../src/db'); const { hashPassword } = require('../src/auth');
const { ADMIN_EMAIL: email, ADMIN_PASSWORD: pass, ADMIN_NAME: name = 'Admin' } = process.env;
if (!email || !pass || pass.length < 12) { console.error('Set ADMIN_EMAIL and ADMIN_PASSWORD (12 characters or more).'); process.exit(1); }
run(`INSERT INTO users(name,email,pass,role,is_admin,created_at) VALUES(?,?,?,'publisher',1,?)`, name, email.trim().toLowerCase(), hashPassword(pass), new Date().toISOString());
console.log('Admin account created.');
