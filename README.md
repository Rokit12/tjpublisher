# TJ Publisher Ltd bookstore

A Django store for soft and printed books by independent authors. Buyers pay through Paystack, each sale is split between author and publisher, and authors request withdrawals that the publisher authorizes.

## Try it

You need Python 3.10 or newer.

    python3 -m venv .venv
    source .venv/bin/activate        # Windows: .venv\Scripts\activate
    pip install -r requirements.txt
    cp .env.example .env
    python manage.py migrate
    python manage.py seed_demo
    python manage.py runserver

Open http://localhost:8000. Without a Paystack key, payments are simulated.

Demo logins, for local use only. All use the password `demo-only-password`:

| Role | Email |
|---|---|
| Admin | admin@example.com |
| Staff (books and orders only) | staff@example.com |
| Author | author@example.com |
| Buyer | buyer@example.com |

New sales are held for 7 days. To try a withdrawal straight away, set `HOLD_DAYS=0` in `.env` before running `seed_demo`.

## Where things are

| Path | What it does |
|---|---|
| `store/money.py` | Payments, the split, refunds, balances and withdrawals. Nothing else changes a balance |
| `store/paystack.py` | Calls to Paystack and webhook signature checks |
| `store/twostep.py` | Two-step login codes |
| `store/mail.py` | Emails and dashboard alerts |
| `store/models.py` | The database |
| `store/views/` | `public`, `cart`, `accounts`, `author` and `staff` (the admin area) |
| `store/templates/pages/` | About, help and policy pages |
| `tests/` | Run with `python manage.py test` |

The store has its own admin area at `/admin`. Django's built-in admin is left out on purpose, because editing orders or balances there would skip the money rules.

## Connect Paystack

All purchases go through one Paystack payment, however many books are in the cart. The secret key lives only in `.env`, which Git ignores. If a key is ever shared, generate a new one in the Paystack dashboard straight away.

1. Put the **test** secret key (`sk_test_...`) in `.env` as `PAYSTACK_SECRET_KEY` and restart. The public key is not needed.
2. On your computer you can already test a purchase: the store checks the payment when Paystack sends you back.
3. On the live site, set the webhook URL in Paystack to `BASE_URL/webhooks/paystack`. Leave the callback URL empty.
4. Test a purchase, a failed payment, a withdrawal and a refund before using the live key. A live key only works with `DJANGO_ENV=production`.

If Paystack asks for a one-time code on a transfer, finish it in the Paystack dashboard. The withdrawal updates itself afterwards.

## Go live

1. Use hosting that runs Python and has a **permanent disk**. Uploaded books are stored in `DATA_DIR`.
2. In `.env`, set `DJANGO_ENV=production`, `SECRET_KEY`, an `https://` `BASE_URL`, `TRUST_PROXY` and `PAYSTACK_SECRET_KEY`. Postgres (`DATABASE_URL`) is recommended.
3. Run:

        pip install -r requirements.txt
        python manage.py migrate
        python manage.py collectstatic --noinput
        python manage.py createsuperuser
        gunicorn config.wsgi --bind 0.0.0.0:8000 --workers 2 --threads 4 --timeout 120

   `createsuperuser` makes the first full admin. Start with an empty database, not the demo data.
4. Run `python manage.py send_emails` every 5 minutes from cron. Emails go out straight away, and this retries any that failed.
5. Back up the database and `DATA_DIR` every day.

## Security

What protects the money:

- **Payments** count only after the store asks Paystack directly and the amount and currency match. A webhook alone is never trusted.
- **Two-step login** with an authenticator app is required for staff on the live server, and offered to everyone. Withdrawals, refunds, suspensions and permission changes need a code from the last 10 minutes.
- **Payout numbers** can only be changed by the author, with their password. A change emails the author and pauses withdrawals for 24 hours.
- **Payout limits:** `DAILY_PAYOUT_LIMIT` caps what can leave in 24 hours. Set `TWO_PERSON_PAYOUTS=true` once two people handle money.
- **Guessing and spam** are limited per person, address and account, across all server processes.

Your part:

1. Keep `SECRET_KEY` and `PAYSTACK_SECRET_KEY` only on the server. Changing `SECRET_KEY` turns off everyone's two-step login, so staff must set it up again.
2. In Paystack, turn on two-factor login, and add your server's IP address to the IP whitelist if your hosting gives you a fixed one.
3. Run `python manage.py check_money` every day from cron. It emails the admins if orders, balances and withdrawals ever disagree.
4. Update monthly: `pip install -U -r requirements.txt`, run the tests, then restart. `pip-audit -r requirements.txt` lists known holes.
5. Uploaded books are checked for file type and PDF scripts, but not scanned for viruses. Open new ones on a computer with antivirus.

If staff lose their phone, they can use a recovery code, or another admin can reset it under Permissions. If the only admin is locked out: `python manage.py reset_two_step their@email`.

## Landing page photos

The photos behind the headline come from Unsplash and are listed in `store/photos.py`, with their photographers. If they can't load, the page shows book covers instead.

## Email

Set `EMAIL_HOST` and the other email settings in `.env`. Until then, emails are saved and shown under Admin > Emails, but not sent.

## Policies

The policy pages are drafts. Fill in the company details in `.env`, replace the remaining yellow blanks in `store/templates/pages/`, and have a Kenyan lawyer review them. Then set `POLICIES_APPROVED=true` to remove the draft notice.

## Not built yet

- PayPal
- Editing a book after it is submitted
- Automatic refunds: refund in Paystack first, then use "Record refund"
