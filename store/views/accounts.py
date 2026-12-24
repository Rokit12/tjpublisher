import time
from urllib.parse import urlsplit

from django.conf import settings
from django.contrib.auth import login, logout
from django.contrib.auth.password_validation import validate_password
from django.core import signing
from django.core.exceptions import ValidationError
from django.db import IntegrityError, transaction
from django.shortcuts import redirect, render
from django.utils import timezone
from django.utils.crypto import constant_time_compare, salted_hmac
from django.utils.http import urlencode
from django.utils.safestring import mark_safe
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from store import cart, twostep
from store.audit import log
from store.mail import PASSWORD_ACTION, alert_user, email
from store.models import Order, User
from store.utils import clean_name, client_ip, forget_limit, go, is_email, limited, next_of, problem, text

LIFETIMES = {"reset": 3600, "invite": 3 * 24 * 3600}


def to_login(request):
    return redirect("/login" + (f"?{urlencode({'next': request.get_full_path()})}" if request.method == "GET" and next_of(request.get_full_path()) else ""))


def csrf_failure(request, reason=""):
    # An old login or signup page should give a fresh form, not a dead end.
    if request.path in ("/login", "/register"):
        after = next_of(request.POST.get("next"))
        return go(request, request.path + (f"?{urlencode({'next': after})}" if after else ""), error="That page had been open for a while. Please try again.")
    return problem(request, 403, "This page expired. Go back, reload it and try again.")


def _enter(request, user, after="", with_code=False):
    guest = "" if request.user.is_authenticated else cart.owner(request)
    login(request, user, backend="django.contrib.auth.backends.ModelBackend")
    cart.merge(guest, user)
    if with_code:
        request.session["code_at"] = int(time.time())
    ip = client_ip(request)
    if user.role == User.STAFF:
        request.session.set_expiry(settings.STAFF_SESSION_AGE)
        if ip != user.last_ip:
            alert_user(user, f"Someone logged in to your staff account from a new place ({ip}). If this wasn't you, reset your password and tell another admin now.", "/security", "New login to your staff account")
    User.objects.filter(pk=user.pk).update(last_ip=ip[:60])
    return go(request, after or user.home)


@sensitive_post_parameters("password")
@require_http_methods(["GET", "HEAD", "POST"])
def log_in(request):
    after = next_of(request.POST.get("next") or request.GET.get("next"))
    if request.method != "POST":
        return redirect(after or request.user.home) if request.user.is_authenticated else render(request, "login.html", {"title": "Log in", "next": after})
    address = text(request.POST.get("email"), 120).lower()

    def fail(code, error):
        return render(request, "login.html", {"title": "Log in", "email": address, "error": error, "next": after}, status=code)

    key = f"login|{client_ip(request)}|{address}"
    # Three limits: one person guessing, one address guessing many accounts, and many addresses guessing one account.
    if limited(key) or limited(f"login-ip|{client_ip(request)}", 200) or limited(f"login-email|{address}", 50, 3600):
        return fail(429, "Too many attempts. Wait 15 minutes and try again.")
    user = User.objects.filter(email=address).first()
    password = request.POST.get("password", "")[:200]
    if not user:
        User().set_password(password)  # takes as long as a real check, so timing does not reveal who has an account
    if not user or not user.check_password(password):
        if user and user.role == User.STAFF:
            log(None, "access", f"Wrong password for the staff account {user.email} from {client_ip(request)}", "Unknown")
        return fail(401, "That email and password do not match.")
    if not user.is_active:
        return fail(403, "This account is suspended. Contact the store.")
    forget_limit(key)
    if user.totp_secret:
        request.session["pending"] = {"user": user.pk, "stamp": _stamp(user), "next": after, "at": int(time.time())}
        return redirect("/login/code")
    log(user, "account", "Logged in")
    return _enter(request, user, after)


@require_http_methods(["GET", "HEAD", "POST"])
def login_code(request):
    """The second step. The password was right, but nobody is logged in until the code is too."""
    pending = request.session.get("pending") or {}
    user = User.objects.filter(pk=pending.get("user"), is_active=True).first() if time.time() - pending.get("at", 0) < 600 else None
    if not user or not constant_time_compare(pending["stamp"], _stamp(user)):
        request.session.pop("pending", None)
        return go(request, "/login", error="Please log in again.")
    error = None
    if request.method == "POST":
        if limited(f"code|{user.pk}", 8):
            error = "Too many attempts. Wait 15 minutes and try again."
        elif twostep.check(user, request.POST.get("code")):
            forget_limit(f"code|{user.pk}")
            del request.session["pending"]
            log(user, "account", "Logged in with a code")
            return _enter(request, user, next_of(pending["next"]), with_code=True)
        else:
            error = "That code is not right. Use the newest one in your app."
    return render(request, "code.html", {"title": "Enter your code", "error": error}, status=400 if error else 200)


@require_POST
def log_out(request):
    logout(request)
    return go(request, "/")


def _password_problem(password, user=None):
    try:
        validate_password(password[:200], user)
    except ValidationError as error:
        return " ".join(error.messages)
    return "" if len(password) <= 200 else "That password is too long."


@sensitive_post_parameters("password")
@require_http_methods(["GET", "HEAD", "POST"])
def register(request):
    after = next_of(request.POST.get("next") or request.GET.get("next"))
    if request.method != "POST":
        if request.user.is_authenticated:
            return redirect(request.user.home)
        return render(request, "register.html", {"title": "Create an account", "next": after, "form": {"role": "author" if request.GET.get("role") == "author" else "buyer"}})
    form = {"name": clean_name(request.POST.get("name")), "email": text(request.POST.get("email"), 120).lower(), "role": User.AUTHOR if request.POST.get("role") == "author" else User.BUYER}
    password = request.POST.get("password", "")

    def fail(error, code=400):
        return render(request, "register.html", {"title": "Create an account", "form": form, "error": error, "next": after}, status=code)

    if limited(f"register|{client_ip(request)}", 40):
        return fail("Too many attempts. Wait 15 minutes and try again.", 429)
    if not form["name"] or not is_email(form["email"]):
        return fail("Enter your name, without links or symbols, and a valid email address.")
    if error := _password_problem(password, User(email=form["email"], name=form["name"])):
        return fail(error)
    if request.POST.get("terms") != "on":
        return fail("Tick the box to accept the terms.")
    try:
        with transaction.atomic():
            user = User.objects.create_user(password=password, terms_at=timezone.now(), **form)
    except IntegrityError:
        return fail("That email already has an account. Log in instead.")
    log(user, "account", f"Created {'an author' if user.role == User.AUTHOR else 'a buyer'} account")
    return _enter(request, user, after)


# ---------- Password links ----------
def _stamp(user):
    # Changes with the password, so a link works only once.
    return salted_hmac("store.password-link", f"{user.pk}{user.password}").hexdigest()[:32]


def password_link(user, kind="reset"):
    return "/reset/" + signing.dumps({"u": user.pk, "k": kind, "s": _stamp(user)}, salt="store.password-link")


def _user_from(token):
    try:
        data = signing.loads(token, salt="store.password-link", max_age=LIFETIMES["invite"])
        signing.loads(token, salt="store.password-link", max_age=LIFETIMES[data["k"]])
    except (signing.BadSignature, KeyError, TypeError):
        return None
    user = User.objects.filter(pk=data["u"], is_active=True).first()
    return user if user and constant_time_compare(data["s"], _stamp(user)) else None


@require_http_methods(["GET", "HEAD", "POST"])
def forgot(request):
    if request.method == "POST":
        address = text(request.POST.get("email"), 120).lower()
        user = User.objects.filter(email=address, is_active=True).first()
        if user and not limited(f"forgot|{address}", 3) and not limited(f"forgot|{client_ip(request)}", 20):
            email(user.email, "Reset your password", f"Hello {user.name}, use this link within 1 hour to set a new password. If you did not ask for it, ignore this email.", password_link(user), PASSWORD_ACTION)
            log(user, "account", "Asked for a password reset")
    # The same answer either way, so it does not reveal who has an account.
    return render(request, "forgot.html", {"title": "Reset your password", "sent": request.method == "POST"})


@sensitive_post_parameters("password")
@require_http_methods(["GET", "HEAD", "POST"])
def reset(request, token):
    user = _user_from(token)
    if not user:
        response = problem(request, 404, "This link has expired or was already used. Ask for a new one from the login page.")
    elif request.method == "POST":
        password = request.POST.get("password", "")
        error = _password_problem(password, user)
        if not error:
            user.set_password(password)  # this also logs out every other device
            user.save()
            log(user, "account", "Set a new password")
            return go(request, "/login", "Password saved. You can log in now.")
        response = render(request, "reset.html", {"title": "Set your password", "error": error}, status=400)
    else:
        response = render(request, "reset.html", {"title": "Set your password"})
    response["Referrer-Policy"] = "same-origin"
    response["Cache-Control"] = "no-store"
    return response


@require_GET
def library(request):
    if not request.user.is_authenticated:
        return to_login(request)
    orders = Order.objects.filter(checkout__buyer=request.user).exclude(status="pending").select_related("book", "checkout").order_by("-id")
    return render(request, "library.html", {"title": "My books", "orders": orders})


@require_GET
def notifications(request):
    if not request.user.is_authenticated:
        return to_login(request)
    items = list(request.user.notifications.order_by("-id")[:100])
    request.user.notifications.filter(read=False).update(read=True)
    return render(request, "notifications.html", {"title": "Notifications", "items": items})


# ---------- Two-step login ----------
def needs_code(request):
    """For sensitive actions: send people with two-step login to confirm a code, unless they just did."""
    if not request.user.totp_secret or time.time() - request.session.get("code_at", 0) < twostep.RECENT:
        return None
    back = urlsplit(request.META.get("HTTP_REFERER", "")).path
    return go(request, f"/security/confirm?{urlencode({'next': next_of(back) or request.user.home})}")


@require_http_methods(["GET", "HEAD", "POST"])
def confirm(request):
    if not request.user.is_authenticated:
        return to_login(request)
    after, error = next_of(request.POST.get("next") or request.GET.get("next")) or request.user.home, None
    if request.method == "POST":
        if limited(f"code|{request.user.pk}", 8):
            error = "Too many attempts. Wait 15 minutes and try again."
        elif twostep.check(request.user, request.POST.get("code")):
            forget_limit(f"code|{request.user.pk}")
            request.session["code_at"] = int(time.time())
            return go(request, after, "Confirmed for 10 minutes. Please do that again.")
        else:
            error = "That code is not right. Use the newest one in your app."
    return render(request, "code.html", {"title": "Confirm it's you", "confirm": True, "next": after, "error": error}, status=400 if error else 200)


@sensitive_post_parameters("password")
@require_http_methods(["GET", "HEAD", "POST"])
def security(request):
    user = request.user
    if not user.is_authenticated:
        return to_login(request)

    def show(error=None, codes=None, code=200):
        context = {"title": "Account security", "error": error, "codes": codes, "is_on": bool(codes or user.totp_secret), "required": two_step_required(user)}
        if not context["is_on"]:
            secret = request.session.setdefault("new_totp", twostep.new_secret())
            context |= {"secret": " ".join(secret[i:i + 4] for i in range(0, 32, 4)), "qr": mark_safe(twostep.qr(user, secret))}
        response = render(request, "security.html", context, status=code)
        response["Cache-Control"] = "no-store"
        return response

    if request.method != "POST":
        return show()
    if limited(f"security|{user.pk}", 10):
        return show("Too many attempts. Wait 15 minutes and try again.", code=429)
    if not user.check_password(request.POST.get("password", "")[:200]):
        return show("That password is not right.", code=400)
    if user.totp_secret:
        if two_step_required(user):
            return show("Staff accounts must keep two-step login on.", code=400)
        if not twostep.check(user, request.POST.get("code")):
            return show("That code is not right. Use the newest one in your app.", code=400)
        twostep.turn_off(user)
        done = "off"
    else:
        secret = request.session.get("new_totp")
        if not secret or twostep.matching_step(secret, "".join(request.POST.get("code", "").split())) is None:
            return show("That code is not right. Check your phone's clock, then try the newest code.", code=400)
        codes, done = twostep.turn_on(user, secret), "on"
        del request.session["new_totp"]
        request.session["code_at"] = int(time.time())
    forget_limit(f"security|{user.pk}")
    log(user, "access", f"Turned two-step login {done}")
    alert_user(user, f"Two-step login was turned {done} for your account. If this wasn't you, reset your password and contact us.", "/security", f"Two-step login turned {done}")
    if done == "on":
        return show(codes=codes)
    return go(request, "/security", "Two-step login is off.")


def two_step_required(user):
    return user.role == User.STAFF and settings.REQUIRE_STAFF_TWO_STEP
