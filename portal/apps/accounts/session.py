"""A sessão do portal. O `authorize` lê a conta por `current_account`.

Guarda o login em andamento e, depois dele, só a conta, as duas horas (a da volta e a da senha)
e o hash do `state` que entrou. Nenhum token do emissor.
"""

import hashlib
import secrets
from datetime import UTC, datetime, timedelta

from django.contrib.sessions.backends.base import UpdateError
from django.middleware.csrf import rotate_token
from django.utils import timezone
from django.views.decorators.debug import sensitive_variables

from apps.accounts.models import Account

PENDING_KEY = "oidc_pending"
ACCOUNT_KEY = "account_id"
SIGNED_AT_KEY = "signed_in_at"
SIGNED_STATE_KEY = "signed_in_state"
# A hora da senha no emissor. `keep_this_one` não a renova: é o que um corte de login compara.
AUTHENTICATED_KEY = "authenticated_at"
# O mesmo que o anchor espera pelo retorno (`MAX_LOGIN_WAIT`): com menos, quem cria a conta no
# meio do login perde o pedido.
PENDING_SECONDS = 15 * 60
SESSION_SECONDS = 12 * 60 * 60


@sensitive_variables()
def keep_pending(request, pending: dict) -> None:
    """Um login em andamento por sessão: o segundo substitui o primeiro."""
    request.session[PENDING_KEY] = pending
    # Quem já entrou mantém o prazo dele.
    if ACCOUNT_KEY not in request.session:
        request.session.set_expiry(timezone.now() + timedelta(seconds=PENDING_SECONDS))


@sensitive_variables()
def pending_return(request) -> str:
    """Para onde volta o login em andamento, se houver um."""
    return (request.session.get(PENDING_KEY) or {}).get("return_to", "/")


@sensitive_variables()
def is_the_return_that_signed_in(request, state: str) -> bool:
    """O `state` é o do login que criou esta sessão: o "voltar" de quem entrou, e não o de
    outra pessoa que tentou entrar neste navegador."""
    return request.session.get(SIGNED_STATE_KEY) == _digest(state)


@sensitive_variables()
def take_pending(request, state: str) -> dict | None:
    """O login em andamento com este `state`, que sai da sessão.

    Um `state` errado não o consome, senão um link de fora derrubaria o login em curso. Duas
    voltas simultâneas passam ambas: quem as separa é o `code`, de uso único no emissor.
    """
    pending = request.session.get(PENDING_KEY)
    if not pending or not secrets.compare_digest(pending["state"].encode(), state.encode()):
        return None
    del request.session[PENDING_KEY]
    # Já, e não no fim do pedido: num 500 o middleware não grava a sessão.
    try:
        request.session.save()
    except UpdateError:
        # A sessão foi apagada no meio ("Sair" em outra aba).
        saved = False
    else:
        saved = True
    # Já gravada, ou não há onde: o middleware não a regrava no fim. Se ela for apagada
    # durante a conversa com o emissor, ele trocaria a nossa página de falha pelo 400 dele.
    request.session.modified = False
    if not saved:
        return None
    if timezone.now().timestamp() - pending["started_at"] > PENDING_SECONDS:
        return None
    return pending


@sensitive_variables()
def sign_in(request, account: Account, state: str, authenticated_at: float) -> None:
    """Sessão nova: nada do que havia na anterior passa para esta."""
    request.session.flush()
    now = timezone.now()
    request.session[ACCOUNT_KEY] = str(account.id)
    request.session[SIGNED_AT_KEY] = now.timestamp()
    request.session[SIGNED_STATE_KEY] = _digest(state)
    request.session[AUTHENTICATED_KEY] = authenticated_at
    # Um `datetime` é um prazo fixo: gravar na sessão depois não o empurra.
    request.session.set_expiry(now + timedelta(seconds=SESSION_SECONDS))
    rotate_token(request)


def current_account(request) -> Account | None:
    """A conta da sessão, ou `None`."""
    account_id = request.session.get(ACCOUNT_KEY)
    signed_at = request.session.get(SIGNED_AT_KEY)
    # Sessão de antes de a hora da senha ser guardada: entra de novo.
    if not account_id or not signed_at or AUTHENTICATED_KEY not in request.session:
        return None
    if timezone.now().timestamp() - signed_at >= SESSION_SECONDS:
        return None
    account = Account.objects.filter(id=account_id).first()
    if account is None or account.sessions_dropped(signed_at):
        return None
    if account.login_dropped(authenticated_at(request)):
        return None
    return account


def keep_this_one(request, dropped_at: datetime) -> None:
    """Depois de um corte em `dropped_at`, mantém só esta sessão. A chave muda: uma cópia do
    cookie cai com as outras.

    O `signed_at` passa a ser o do corte, então a conta das 12 h em `current_account` recomeça;
    quem segura o prazo do login é o da linha da sessão, que não anda.
    """
    # Depois do corte mesmo com o relógio parado ou atrasado: no instante exato ela cairia.
    signed_at = max(timezone.now(), dropped_at + timedelta(microseconds=1))
    # Um login começado antes do corte pode ser de quem copiou o cookie, e não passa.
    request.session.pop(PENDING_KEY, None)
    try:
        # Ainda com o `signed_at` antigo: é a linha da chave que uma cópia do cookie usa.
        request.session.save()
    except UpdateError:
        # A sessão foi apagada no meio ("Sair" em outra aba): o `cycle_key` a recriaria.
        request.session.modified = False
        return
    # Só depois: o valor novo vai apenas para a chave nova.
    request.session[SIGNED_AT_KEY] = signed_at.timestamp()
    request.session.cycle_key()


def signed_in_at(request) -> float:
    """Só para quem acabou de receber a conta de `current_account`."""
    return request.session[SIGNED_AT_KEY]


def authenticated_at(request) -> datetime:
    """Quando a senha foi digitada no login desta sessão."""
    return datetime.fromtimestamp(request.session[AUTHENTICATED_KEY], UTC)


def _digest(state: str) -> str:
    return hashlib.sha256(state.encode()).hexdigest()
