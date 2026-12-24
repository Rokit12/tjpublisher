// Information and policy pages. Policies are drafts until POLICIES_APPROVED=true is set in .env.
const config = require('./config');
const esc = (s) => String(s).replace(/[&<>"']/g, (c) => `&#${c.charCodeAt(0)};`);
const kes = (c) => `KES ${(c / 100).toLocaleString('en-KE')}`;
const blank = (t) => `<mark>[${t}]</mark>`;
const or = (v, t) => (v ? esc(v) : blank(t));
const name = esc(config.storeName); const share = 100 - config.publisherPercent; const c = config.company;
const p = (...t) => t.map((x) => `<p>${x}</p>`).join('');
const ul = (...t) => `<ul>${t.map((x) => `<li>${x}</li>`).join('')}</ul>`;
const h = (t) => `<h2>${t}</h2>`;
const contact = ul(`Phone or WhatsApp: ${or(c.phone, 'phone number to add')}`, `Email: ${or(c.email, 'email address to add')}`, `Address: ${or(c.address, 'physical address to add')}`);

module.exports = {
  about: { title: 'About us', body:
    p(`${name} publishes and sells books by independent authors. We review each book, sell it as a soft copy, a printed copy or both, and deliver the printed ones.`,
      `Authors set their own prices and keep ${share}% of the book price.`, `Company registration number: ${or(c.reg, 'registration number to add')}`) + '<p><a class="button" href="/books">Browse books</a></p>' },
  contact: { title: 'Help and contact', body:
    p('Have your order reference ready if you are writing about an order. It is in your email.') + contact
    + h('Quick answers') + ul('<a href="/find-order">Find my order or download link</a>', '<a href="/delivery">Delivery costs and updates</a>', '<a href="/returns">Returns and refunds</a>', '<a href="/forgot">Reset my password</a>', '<a href="/sell">Sell my book</a>') },
  sell: { title: 'Sell your book', body:
    p(`Keep ${share}% of the book price on every copy sold.`)
    + `<ol><li><b>Create an author account.</b> It is free.</li><li><b>Add your book.</b> Upload a PDF or EPUB, write a description and set your price. Choose soft copies, printed copies or both.</li><li><b>We review it.</b> You are told when it goes on sale.</li><li><b>Watch your sales.</b> You get an alert and an email for each one.</li><li><b>Withdraw to M-Pesa.</b> Your share is available ${config.holdDays} days after a sale. The minimum withdrawal is ${kes(config.minWithdrawal)}.</li></ol>`
    + '<p><a class="button" href="/register?role=author">Create an author account</a></p><p>Read the <a href="/author-terms">author terms</a> first.</p>' },
  terms: { policy: true, title: 'Terms and conditions', body:
    p(`These terms apply when you use this website or buy from ${name} ("we", "us"). Authors also accept the <a href="/author-terms">author terms</a>.`)
    + h('Who we are') + p(`${name}, company registration number ${or(c.reg, 'registration number to add')}.`) + contact
    + h('Your account') + p('Give correct details and keep your password private. Tell us if you think someone else has used your account. If you are under 18, get permission from a parent or guardian before you buy.', 'We may suspend an account used for fraud, abuse or breaking these terms.')
    + h('Orders and prices') + p(`Prices are in Kenyan shillings. Delivery of a printed copy costs ${kes(config.deliveryFee)}, and you see the total before you pay.`, 'Your order is confirmed when we receive your payment. We then email you a confirmation. If we cannot supply a book you have paid for, we refund you in full.')
    + h('Payment') + p('Payments by M-Pesa and card are handled by Paystack. We never see your M-Pesa PIN or full card number.')
    + h('Using a soft copy') + p('You may download the book and read it on your own devices. You may not sell it, share the file or download link, upload it elsewhere, or print copies for others. The author keeps the copyright.')
    + h('Returns and refunds') + p('See <a href="/returns">returns and refunds</a>.')
    + h('Books and opinions') + p('The views in a book belong to its author. If you think a book breaks the law or copies your work, contact us with the title and your reasons.')
    + h('Our responsibility') + p('We are responsible for supplying what you paid for with reasonable care. Nothing in these terms takes away rights you have under Kenyan law, including the Consumer Protection Act.')
    + h('Changes and disputes') + p('If we change these terms, the version that applied when you ordered still covers that order. Kenyan law applies. Please contact us first so we can try to put things right.') },
  privacy: { policy: true, title: 'Privacy policy', body:
    p(`This explains what ${name} does with your personal data, as the Data Protection Act, 2019 requires.`)
    + h('What we collect') + ul('<b>Buyers:</b> name, email and orders. For printed copies, also your phone number and delivery address.', '<b>Account holders:</b> your password, stored in a scrambled form that we cannot read.', '<b>Authors:</b> your profile, books, sales, withdrawals and M-Pesa number.', '<b>Everyone:</b> a record of important actions, such as logins, orders and downloads, to prevent fraud and settle disputes.')
    + h('Why we use it') + ul('To take payment, supply your books and email you about your orders', 'To pay authors', 'To keep the store secure and meet legal and tax duties') + p('We do not sell your data. We do not send marketing emails from this store.')
    + h('Who receives it') + ul('Paystack, to process payments and withdrawals', `Our email provider: ${blank('provider to add')}`, `Our hosting provider: ${blank('provider and country to add')}`, `The courier delivering your order: ${blank('courier to add')}`, 'Authorities, when the law requires it') + p('Authors see that a copy was sold. They do not see your name, contact details or address.')
    + h('Cookies') + p('We use one cookie. It keeps you logged in and protects forms. We do not use advertising or tracking cookies.')
    + h('How long we keep it') + p(`We keep order and payment records for ${blank('period to confirm with your accountant')}. We delete other account data when you ask us to, unless the law says we must keep it.`)
    + h('Your rights') + p('You can ask to see your data, correct it, delete it, or object to how we use it. Contact us using the details below. You can also complain to the Office of the Data Protection Commissioner at odpc.go.ke.') + contact },
  delivery: { policy: true, title: 'Delivery policy', body:
    h('Soft copies') + p('Your download link appears as soon as your payment is confirmed, and we email it to you. Lost it? <a href="/find-order">Get your order links again</a>.')
    + h('Printed copies') + ul(`Delivery costs ${kes(config.deliveryFee)} for each order.`, `Where we deliver: ${blank('areas to confirm')}`, `How long it takes: ${blank('delivery times to confirm')}`, 'We email you when the book is sent and when it is delivered.')
    + h('If something goes wrong') + p('Check your address and phone number before you pay. If you spot a mistake, contact us before the book is sent. If your book does not arrive, contact us and we will trace it, send another copy or refund you.') + contact },
  returns: { policy: true, title: 'Returns and refunds', body:
    h('Soft copies') + p('A file cannot be handed back once it is downloaded, so we do not usually refund a change of mind after download. We will fix the problem or refund you if:') + ul('the file will not open or has pages missing', 'you received the wrong book', 'you were charged twice, or charged without getting your book')
    + h('Printed copies') + p('Contact us within 7 days of delivery if your book is damaged, misprinted or not what you ordered. We will replace it or refund you, including the delivery fee, and pay for the return.')
    + h('How to ask') + p('Send us your order reference and a short description. Add a photo if a printed copy is damaged.') + contact
    + h('How refunds are paid') + p(`We refund the payment method you used within ${blank('number of days to confirm')} of agreeing the refund. You get an email when it is recorded.`, 'This policy adds to your legal rights, including any right to cancel under the Consumer Protection Act. It does not replace them.') },
  'author-terms': { policy: true, title: 'Author terms', body:
    p(`These terms are between ${name} and authors who sell through the store. The general <a href="/terms">terms and conditions</a> also apply.`)
    + h('Your rights in your book') + p('You keep your copyright. You give us permission to store, display, sell and deliver your book in the formats you choose. This is not exclusive: you may sell it elsewhere too.')
    + h('What you promise') + ul('You wrote the book, or have written permission to sell it.', 'It does not copy others, defame anyone or break the law.', 'Your account and M-Pesa details are correct.')
    + h('Review') + p('We review each book before it goes on sale. We may decline a book, or take one off sale if there is a legal or quality problem, and we will tell you.')
    + h('What you earn') + ul(`You set the price and earn ${share}% of the book price. We keep ${config.publisherPercent}%.`, config.feePaidBy === 'publisher' ? 'We pay the payment processing fee from our share.' : 'The payment processing fee is taken off before the split.', 'Delivery fees are not part of the split.', `Who pays for printing copies: ${blank('to agree')}`)
    + h('Getting paid') + ul(`Your share becomes available ${config.holdDays} days after each sale.`, `The minimum withdrawal is ${kes(config.minWithdrawal)}, paid to the M-Pesa number on your account.`, 'We review each request before paying it, and give a reason if we decline.', 'If a sale is refunded, your share of it is taken off your balance.', 'You are responsible for your own taxes. We may deduct tax where the law requires it.')
    + h('Leaving') + p(`Ask us to take a book off sale at any time. Buyers who already paid keep their download. We pay out what you have earned, less any refunds, within ${blank('number of days to confirm')} of closing your account.`) },
};
