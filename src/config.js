const path = require('path');
const root = path.join(__dirname, '..');
try { process.loadEnvFile(path.join(root, '.env')); } catch { /* .env is optional */ }
const e = process.env;
const num = (k, d) => {
  const n = e[k] === undefined || e[k] === '' ? d : Number(e[k]);
  if (!Number.isFinite(n) || n < 0) throw new Error(`${k} must be a positive number`);
  return n;
};
const c = {
  root,
  production: e.NODE_ENV === 'production',
  storeName: e.STORE_NAME || 'TJ Publisher Ltd',
  port: num('PORT', 3000),
  baseUrl: (e.BASE_URL || 'http://localhost:3000').replace(/\/$/, ''),
  dataDir: path.resolve(root, e.DATA_DIR || 'data'),
  paystackKey: e.PAYSTACK_SECRET_KEY || '',
  publisherPercent: num('PUBLISHER_PERCENT', 30),
  minWithdrawal: Math.round(num('MIN_WITHDRAWAL', 1000) * 100),
  holdDays: num('HOLD_DAYS', 7),
  deliveryFee: Math.round(num('DELIVERY_FEE', 300) * 100),
  feePaidBy: e.FEE_PAID_BY || 'publisher',
  company: { reg: e.COMPANY_REG || '', address: e.COMPANY_ADDRESS || '', phone: e.CONTACT_PHONE || '', email: e.CONTACT_EMAIL || '' },
  policiesApproved: e.POLICIES_APPROVED === 'true',
  smtpUrl: e.SMTP_URL || '',
  mailFrom: e.MAIL_FROM || '',
  trustProxy: num('TRUST_PROXY', 0),
};
c.simulated = !c.paystackKey;
if (c.publisherPercent > 100) throw new Error('PUBLISHER_PERCENT cannot exceed 100');
if (!['publisher', 'shared'].includes(c.feePaidBy)) throw new Error('FEE_PAID_BY must be publisher or shared');
if (c.production && c.simulated) throw new Error('PAYSTACK_SECRET_KEY is required in production: simulated payments give books away.');
if (c.smtpUrl && !c.mailFrom) throw new Error('Set MAIL_FROM to the address emails come from.');
if (c.production && !c.policiesApproved) console.warn('Policies are still marked as drafts. Set POLICIES_APPROVED=true once they are reviewed.');
if (c.production && !c.smtpUrl) console.warn('SMTP_URL is not set: no emails will be sent.');
if (c.production && !c.baseUrl.startsWith('https://')) throw new Error('BASE_URL must start with https:// in production. Without it, browsers drop the login cookie.');
if (c.paystackKey && !/^sk_(test|live)_/.test(c.paystackKey)) throw new Error('PAYSTACK_SECRET_KEY must be the secret key: it starts with sk_test_ or sk_live_.');
if (c.paystackKey.startsWith('sk_live_') && !c.production) throw new Error('This is a live Paystack key. Use your sk_test_ key here, or set NODE_ENV=production on the real server.');
module.exports = c;
