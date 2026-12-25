// Opens Paystack's test checkout in the demo. A public test key can only start test payments: no real money moves.
// The demo has no server, so it trusts the pop-up's answer. The real store always checks with Paystack itself.
(() => {
  const KEY = 'pk_test_1a50e390262f317d6d44d27ddf20d95aeafe91e4';
  let loading;
  const load = () => (loading ||= new Promise((ok, no) => {
    if (window.PaystackPop) { ok(); return; }
    const s = document.createElement('script'); const fail = () => { loading = null; s.remove(); no(new Error('Paystack did not load')); };
    s.src = 'https://js.paystack.co/v2/inline.js'; s.onload = () => (window.PaystackPop ? ok() : fail()); s.onerror = fail;
    setTimeout(() => { if (!window.PaystackPop) fail(); }, 15000); document.head.append(s);
  }));
  window.payDemo = async ({ email, total, paid, cancelled, failed }) => {
    try {
      await load();
      let over = false; const once = (f) => (x) => { if (!over) { over = true; f(x); } };
      new window.PaystackPop().newTransaction({
        key: KEY, email, amount: Math.round(total * 100), currency: 'KES', reference: `demo-${Date.now()}-${Math.random().toString(36).slice(2, 8)}`,
        onSuccess: once(paid), onCancel: once(cancelled), onError: once((e) => failed(e && e.message)),
      });
    } catch (e) { failed(e.message); }
  };
})();
