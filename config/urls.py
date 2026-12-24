from django.urls import path

from store.views import accounts, author, cart, public, staff

handler404 = "store.views.public.not_found"
handler500 = "store.views.public.server_error"

urlpatterns = [
    path("", public.landing),
    path("books", public.books),
    path("books/<int:pk>", public.book),
    path("authors", public.authors),
    path("authors/<int:pk>", public.author_page),
    path("covers/<str:name>", public.cover_image),
    path("find-order", public.find_order),
    *[path(slug, public.page, {"slug": slug}) for slug in public.PAGES],

    path("cart", cart.cart),
    path("cart/update", cart.update),
    path("checkout", cart.checkout),
    path("pay/simulate/<str:ref>", cart.simulate),
    path("pay/return", cart.pay_return),
    path("order/<str:token>", cart.order),
    path("order/<str:token>/download/<int:pk>", cart.download),
    path("webhooks/paystack", cart.webhook),

    path("login", accounts.log_in),
    path("login/code", accounts.login_code),
    path("security", accounts.security),
    path("security/confirm", accounts.confirm),
    path("logout", accounts.log_out),
    path("register", accounts.register),
    path("forgot", accounts.forgot),
    path("reset/<str:token>", accounts.reset),
    path("library", accounts.library),
    path("notifications", accounts.notifications),

    path("author", author.dashboard),
    path("author/books/new", author.new_book),
    path("author/books", author.new_book),
    path("author/withdraw", author.withdraw),
    path("author/phone", author.phone),
    path("author/bio", author.bio),

    path("admin", staff.overview),
    path("admin/books", staff.books),
    path("admin/books/<int:pk>", staff.book),
    path("admin/books/<int:pk>/file", staff.book_file),
    path("admin/storefront", staff.storefront),
    path("admin/storefront/categories", staff.add_category),
    path("admin/storefront/categories/<int:pk>", staff.category),
    path("admin/orders", staff.orders),
    path("admin/orders/<int:pk>", staff.order),
    path("admin/emails", staff.emails),
    path("admin/withdrawals", staff.withdrawals),
    path("admin/withdrawals/<int:pk>", staff.withdrawal),
    path("admin/finance", staff.finance),
    path("admin/finance.csv", staff.finance_csv),
    path("admin/people", staff.people),
    path("admin/people/<int:pk>", staff.person),
    path("admin/permissions", staff.permissions),
    path("admin/permissions/<int:pk>", staff.permission),
    path("admin/permissions/<int:pk>/reset-two-step", staff.reset_two_step),
    path("admin/activity", staff.activity),
]
