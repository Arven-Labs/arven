"""Todas as rotas, para os testes e o `manage.py`. Cada servidor usa só a lista do seu processo."""

from config import urls_login, urls_token

urlpatterns = urls_login.urlpatterns + urls_token.urlpatterns + urls_token.urlpatterns[:1]
