"""O code de uso único: nasce no consentimento e é trocado pela credencial do dispositivo
(ADR 0011, itens 3, 4, 6 e 9).

Sem nomes do OAuth."""

import secrets
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from enum import Enum, auto

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Account
from apps.entitlements.models import BackupSubscription
from apps.entitlements.policy import Denial, Entitlement, evaluate
from apps.oauth.models import AuthorizationCode, DeviceCredential, IssueNotice
from apps.oauth.renewal import IDLE_LIMIT, hash_token

# O teto do ADR 0011, item 4, contado de `created_at`. Quem cria o code o deixa no padrão: uma
# data futura esticaria o prazo.
CODE_LIFETIME = timedelta(seconds=60)
# Depois de usado, o code ainda serve para o reuso revogar a credencial que emitiu (item 4). Essa
# detecção dura o que a linha durar.
CODE_RETENTION = timedelta(hours=24)
MAX_DEVICES = 5


@dataclass(frozen=True, slots=True)
class Issued:
    account_id: uuid.UUID
    entitlement: Entitlement
    credential: str = field(repr=False)


class Denied(Enum):
    INVALID = auto()
    DEVICE_LIMIT = auto()
    NO_ENTITLEMENT = auto()
    CLOSED = auto()


def find_code(code_hash: str, now: datetime) -> AuthorizationCode | None:
    """O code que ainda pode ser conferido: dentro do prazo, ou já usado, para o reuso."""
    return AuthorizationCode.objects.filter(
        Q(used_at__isnull=False) | Q(created_at__gt=now - CODE_LIFETIME), code_hash=code_hash
    ).first()


def purge_codes(now: datetime, batch: int) -> int:
    """Apaga até `batch` codes mais velhos que `CODE_RETENTION`, usados ou não, e diz quantos
    foram. A credencial que um code emitiu fica.

    Um code travado, por "desconectar todos" ou por outro expurgo, é pulado e sai numa chamada
    seguinte: esperar por ele poderia acabar em deadlock."""
    old = AuthorizationCode.objects.filter(created_at__lt=now - CODE_RETENTION)
    with transaction.atomic():
        doomed = list(old.select_for_update(skip_locked=True).values_list("pk", flat=True)[:batch])
        return AuthorizationCode.objects.filter(pk__in=doomed).delete()[0]


def may_connect(account_id: uuid.UUID, device_id: str, now: datetime) -> Entitlement | Denied:
    """Se a assinatura e o limite de aparelhos deixam conectar este. Vale no consentimento e na
    troca; o e-mail confirmado cada um confere à parte."""
    subscription = BackupSubscription.objects.filter(account_id=account_id).first()
    outcome = evaluate(subscription, now)
    if not isinstance(outcome, Entitlement):
        return Denied.CLOSED if outcome is Denial.CLOSED else Denied.NO_ENTITLEMENT
    if count_other_devices(account_id, device_id, now) >= MAX_DEVICES:
        return Denied.DEVICE_LIMIT
    return outcome


def issue_code(
    account_id: uuid.UUID,
    signed_at: float,
    device_id: str,
    code_challenge: str,
    redirect_uri: str,
    label: str = "",
    *,
    authenticated_at: datetime,
) -> str | Denied:
    """Um code novo para quem consentiu, ou por que não. `signed_at` é o início da sessão, ou o do
    corte a que ela sobreviveu; `authenticated_at` é a hora do login no emissor, que nenhum corte
    renova.

    O prazo não é passado: `created_at` fica no padrão do modelo.
    """
    with transaction.atomic():
        # A mesma trava da troca: quem derrubar as sessões e os codes da conta espera por aqui.
        account = Account.objects.select_for_update(no_key=True).get(pk=account_id)
        if account.sessions_dropped(signed_at) or account.login_dropped(authenticated_at):
            return Denied.INVALID
        outcome = may_connect(account_id, device_id, timezone.now())
        if isinstance(outcome, Denied):
            return outcome
        code = secrets.token_urlsafe(32)
        AuthorizationCode.objects.create(
            code_hash=hash_token(code),
            account=account,
            code_challenge=code_challenge,
            redirect_uri=redirect_uri,
            label=label,
            authenticated_at=authenticated_at,
        )
    return code


def redeem(code_hash: str, device_id: str, clock=timezone.now) -> Issued | Denied:
    """Consome o code e emite a credencial, ou diz por que não.

    Só chamar depois de conferidos a `redirect_uri` e o PKCE: um code já usado revoga a
    credencial que emitiu, e sem a prova quem só viu o code derrubaria o dono.
    """
    codes = AuthorizationCode.objects.filter(code_hash=code_hash)
    # Toda saída depois da trava grava: quem chama só levanta a recusa depois do `commit`.
    with transaction.atomic():
        account_id = codes.values_list("account_id", flat=True).first()
        if account_id is None:
            return Denied.INVALID
        # A trava é na conta: codes diferentes disputam o mesmo limite de aparelhos.
        account = Account.objects.select_for_update(no_key=True).get(pk=account_id)
        # Só depois da trava: um code que venceu na espera (até 5 s) não passa.
        now = clock()
        consumed = codes.filter(used_at__isnull=True, created_at__gt=now - CODE_LIFETIME).update(
            used_at=now
        )
        if consumed != 1:
            # Reuso; ou o code venceu desde `find_code`, ou `disconnect_all` o gastou (nos dois não
            # há credencial). A linha é lida de novo, já com o que a outra troca gravou. O expurgo
            # não pega a trava da conta: se ele apagou a linha, sumiu a ligação com a credencial,
            # que continua valendo.
            issued = codes.values_list("credential_id", flat=True).first()
            DeviceCredential.objects.filter(pk=issued, revoked_at__isnull=True).update(
                revoked_at=now
            )
            return Denied.INVALID

        # A linha é desta troca: o `update` de cima a travou.
        label, typed, issued_at = codes.values_list("label", "authenticated_at", "created_at").get()
        # Code de antes da coluna não diz quando o login foi feito: vale a hora dele.
        typed = typed or issued_at
        if account.login_dropped(typed):
            return Denied.INVALID
        # Sem e-mail não há a quem avisar (ADR 0011, item 8). O consentimento já o exigiu; outro
        # login pode tê-lo apagado desde então.
        if not account.email:
            return Denied.INVALID

        outcome = may_connect(account_id, device_id, now)
        if isinstance(outcome, Denied):
            return outcome

        DeviceCredential.objects.filter(
            account_id=account_id, device_id=device_id, revoked_at__isnull=True
        ).update(revoked_at=now)
        credential = secrets.token_urlsafe(32)
        row = DeviceCredential.objects.create(
            account_id=account_id,
            device_id=device_id,
            token_hash=hash_token(credential),
            created_at=now,
            last_used_at=now,
            label=label,
            authenticated_at=typed,
        )
        codes.update(credential=row)
        # Na mesma transação: não há credencial sem aviso na fila. O envio é do `send_notices`.
        IssueNotice.objects.create(email=account.email, created_at=now)
    return Issued(account_id, outcome, credential)


def count_other_devices(account_id: uuid.UUID, device_id: str, now: datetime) -> int:
    """As credenciais ativas da conta em outros aparelhos (ADR 0011, itens 3 e 6)."""
    return (
        DeviceCredential.objects.filter(
            account_id=account_id, revoked_at__isnull=True, last_used_at__gt=now - IDLE_LIMIT
        )
        .exclude(device_id=device_id)
        .count()
    )
