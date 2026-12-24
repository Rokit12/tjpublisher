# TJ Publisher Ltd bookstore

Sells soft and hard copies, splits each sale between publisher and author, and lets authors request withdrawals that the publisher authorizes.

## Try it

You need Node.js 22.13 or newer.

    npm install
    npm run seed
    npm start

Open http://localhost:3000. Without a Paystack key, payments are simulated.

Demo logins, for local use only. All use the password `demo-only-password`:

| Role | Email |
|---|---|
| Admin | admin@example.com |
| Staff (books and orders only) | staff@example.com |
| Author | author@example.com |
| Buyer | buyer@example.com |

New sales are held for 7 days. To try a withdrawal straight away, set `HOLD_DAYS=0` in `.env` before making a sale.

## Settings

Copy `.env.example` to `.env`. It holds the store name, publisher percentage, minimum withdrawal, hold period, delivery fee and who pays the payment fee.

## Connect Paystack

All purchases go through one Paystack payment, however many books are in the cart. The money is then split per book between its author and the publisher.

The secret key lives only in `.env`, which Git ignores. If a key is ever shared, generate a new one in the Paystack dashboard straight away.

1. Put the **test** secret key (`sk_test_...`) in `.env` as `PAYSTACK_SECRET_KEY`.
2. Put the site on a public HTTPS address and set `BASE_URL` to it.
3. In the Paystack dashboard, set the webhook URL to `BASE_URL/webhooks/paystack`.
4. Leave the callback URL empty, because the store sends its own. The public key is not needed.
5. Test a purchase, a failed payment, a withdrawal and a refund before using the live key. A live key only works with `NODE_ENV=production`.

If Paystack asks for a one-time code on a transfer, finish that transfer in the Paystack dashboard. The withdrawal updates itself afterwards.

## Admin area

A full admin sees everything at `/admin`. Staff see only the sections an admin has given them under Permissions.

| Section | What it does |
|---|---|
| Books | Review, approve, reject, hide, choose Our picks for the landing page |
| Storefront | Add, rename, reorder, hide or delete categories; edit the landing page headline, announcement and sections |
| Orders | Track deliveries, record refunds |
| Withdrawals | Start a payout for an author, authorize, decline |
| Finance | Totals, monthly figures, author balances, CSV export |
| People | Authors, buyers, guests and staff; suspend or reactivate accounts |
| Permissions | Add staff and choose their access (full admins only) |
| Activity | Read-only log of who did what |

Payouts started by staff go only to the M-Pesa number the author saved. New staff set their password from an emailed link, so connect email before adding real staff.

## Landing page

It fills itself from the store: picks chosen by an admin, top sellers by paid orders, and the newest books. The author spotlight changes weekly between authors who have filled in their profile.

## Policies

The policy pages are in `src/pages.js`. They are drafts: yellow blanks need your details, and a Kenyan lawyer should review them. Fill in the company details in `.env`, replace the remaining blanks, then set `POLICIES_APPROVED=true` to remove the draft notice.

## Turn on emails

Get SMTP details from your email provider, then set `SMTP_URL` and `MAIL_FROM` in `.env`. Until then, emails are saved and shown under Admin > Emails, but not sent. Failed emails are retried up to 8 times.

| Who | Is told about |
|---|---|
| Buyer (email) | Order placed, payment received with the download link, book sent, delivered, refunded |
| Author (dashboard and email) | Copy sold, refund, book approved or rejected, withdrawal sent or declined |
| Author (dashboard only) | A buyer has started an order but not paid yet |
| Staff with the matching permission (dashboard and email) | New book to review, hard copy to send, withdrawal request |

## Go live

- Start with an empty `data/` folder, not the demo data.
- Set `NODE_ENV=production`, and `TRUST_PROXY=1` if the site is behind one proxy.
- Create the first admin login: `ADMIN_EMAIL=... ADMIN_PASSWORD=... npm run create-admin`
- Run a single copy of the app on a server with a permanent disk.
- Back up the whole `data/` folder daily. It holds the database, the books and all balances.

## Not built yet

- PayPal
- Editing a book after it is submitted
- Automatic refunds: refund in Paystack first, then use "Record refund"

## Tests

    npm test
