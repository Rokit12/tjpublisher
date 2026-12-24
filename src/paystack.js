const crypto = require('crypto');
const config = require('./config');
class PaystackError extends Error {
  // definite: Paystack answered and refused, so nothing was charged or sent.
  constructor(message, definite, status) { super(message); this.definite = definite; this.status = status; }
}
async function call(method, path, body) {
  let res; let json;
  try {
    res = await fetch(`https://api.paystack.co${path}`, {
      method, signal: AbortSignal.timeout(20000),
      headers: { Authorization: `Bearer ${config.paystackKey}`, 'Content-Type': 'application/json' },
      body: body && JSON.stringify(body),
    });
    json = await res.json();
  } catch { throw new PaystackError('Paystack could not be reached', false); }
  if (!res.ok || !json.status) throw new PaystackError(json.message || 'Paystack refused the request', res.status >= 400 && res.status < 500, res.status);
  return json.data;
}
module.exports = {
  PaystackError,
  initialize: (order) => call('POST', '/transaction/initialize', {
    email: order.email, amount: order.total, currency: 'KES', reference: order.ref,
    callback_url: `${config.baseUrl}/pay/return`,
  }),
  verify: (ref) => call('GET', `/transaction/verify/${encodeURIComponent(ref)}`),
  createRecipient: (name, phone) => call('POST', '/transferrecipient', {
    type: 'mobile_money', name, account_number: phone, bank_code: 'MPESA', currency: 'KES',
  }),
  transfer: (w, recipient) => call('POST', '/transfer', {
    source: 'balance', amount: w.amount, currency: 'KES', recipient, reference: w.ref, reason: 'Author earnings',
  }),
  verifyTransfer: (ref) => call('GET', `/transfer/verify/${encodeURIComponent(ref)}`),
  validSignature(raw, signature) {
    if (!config.paystackKey || !signature) return false;
    const mine = Buffer.from(crypto.createHmac('sha512', config.paystackKey).update(raw).digest('hex'));
    const theirs = Buffer.from(String(signature));
    return mine.length === theirs.length && crypto.timingSafeEqual(mine, theirs);
  },
};
