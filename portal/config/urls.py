from django.urls import path

from apps.accounts import views as accounts
from apps.oauth import authorize, views

# Os caminhos de `oauth/` são os que o anchor já chama (ADR 0011, item 1).
urlpatterns = [
    path("", accounts.home),
    path("login", accounts.login),
    path("login/callback", accounts.callback),
    path("logout", accounts.logout),
    path("oauth/authorize", authorize.authorize),
    path("oauth/token", views.token),
    path("oauth/revoke", views.revoke),
]
