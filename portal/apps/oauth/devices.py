"""Os aparelhos conectados de uma conta (ADR 0011, itens 6 e 8)."""

import unicodedata
import uuid
from datetime import datetime

from django.db import transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import Account
from apps.oauth.models import AuthorizationCode, DeviceCredential
from apps.oauth.renewal import IDLE_LIMIT

LABEL_LIMIT = DeviceCredential._meta.get_field("label").max_length


def clean_label(text: str) -> str | None:
    """O rótulo como é guardado, ou `None` se não é aceito (ADR 0011, item 12b). Espaço e quebra
    de linha nas pontas são aparados (`str.strip`); o que sobra não pode ter quebra nem
    controle."""
    label = unicodedata.normalize("NFC", text).strip()
    if len(label) > LABEL_LIMIT:
        return None
    # `C*`: controle, formato (bidi e parte dos invisíveis), substituto, uso privado e não
    # atribuído. `Zl` e `Zp`: quebra de linha e de parágrafo. Outros invisíveis (U+3164, U+2800)
    # passam, e o emoji composto com U+200D é recusado.
    for character in label:
        category = unicodedata.category(character)
        if category.startswith("C") or category in ("Zl", "Zp"):
            return None
    return label


def current_label(account_id: uuid.UUID, device_id: str) -> str:
    """O rótulo da credencial não revogada deste aparelho nesta conta, ou vazio."""
    rows = DeviceCredential.objects.filter(
        account_id=account_id, device_id=device_id, revoked_at__isnull=True
    )
    return rows.values_list("label", flat=True).first() or ""


def active(account_id: uuid.UUID, now: datetime) -> list[DeviceCredential]:
    """As credenciais não revogadas e usadas há menos de 90 dias, a mais nova primeiro. A conta
    encerrada ou sem assinatura as mantém aqui, e a renovação as recusa."""
    return list(
        DeviceCredential.objects.filter(
            account_id=account_id, revoked_at__isnull=True, last_used_at__gt=now - IDLE_LIMIT
        ).order_by("-created_at", "-pk")
    )


def disconnect(account_id: uuid.UUID, credential_id: int, now: datetime) -> bool:
    """Revoga uma credencial **desta** conta. O número vem do formulário: sem o filtro da conta,
    qualquer um cortaria o aparelho de outra."""
    rows = DeviceCredential.objects.filter(
        pk=credential_id, account_id=account_id, revoked_at__isnull=True
    )
    return rows.update(revoked_at=now) == 1


def revoke_older_logins(account_id: uuid.UUID, cutoff: datetime, now: datetime) -> int:
    """Revoga as credenciais e gasta os codes de login anterior a `cutoff`, e passa a recusar esses
    logins. Devolve quantas credenciais revogou; corte que não avança não muda nada."""
    with transaction.atomic():
        # A mesma trava do consentimento e da troca, como em `disconnect_all`.
        account = Account.objects.select_for_update(no_key=True).get(pk=account_id)
        if account.logins_valid_after and account.logins_valid_after >= cutoff:
            return 0
        Account.objects.filter(pk=account_id).update(logins_valid_after=cutoff)
        # Linha de antes da coluna não diz quando o login foi feito: vale a criação dela.
        older = Q(authenticated_at__lte=cutoff) | Q(
            authenticated_at__isnull=True, created_at__lt=cutoff
        )
        AuthorizationCode.objects.filter(older, account_id=account_id, used_at__isnull=True).update(
            used_at=now
        )
        return DeviceCredential.objects.filter(
            older, account_id=account_id, revoked_at__isnull=True
        ).update(revoked_at=now)


def disconnect_all(
    account_id: uuid.UUID,
    signed_at: float,
    clock=timezone.now,
    *,
    authenticated_at: datetime,
) -> datetime | None:
    """Revoga todas as credenciais, gasta os codes pendentes e derruba as sessões abertas até
    agora. Devolve o instante do corte, ou `None`, sem mudar nada, se a sessão que pede
    (`signed_at`, `authenticated_at`) já tinha sido derrubada."""
    with transaction.atomic():
        # A mesma trava do consentimento e da troca: o que está em voo termina antes e é apanhado,
        # ou espera e é recusado.
        account = Account.objects.select_for_update(no_key=True).get(pk=account_id)
        # Só depois da trava: quem um corte simultâneo derrubou não derruba quem o cortou.
        if account.sessions_dropped(signed_at) or account.login_dropped(authenticated_at):
            return None
        now = clock()
        DeviceCredential.objects.filter(account_id=account_id, revoked_at__isnull=True).update(
            revoked_at=now
        )
        # Gastos e não apagados: a troca que espera a trava relê a linha do code.
        AuthorizationCode.objects.filter(account_id=account_id, used_at__isnull=True).update(
            used_at=now
        )
        # Um relógio que recuou não devolve sessões já derrubadas.
        dropped = max(now, account.sessions_valid_after or now)
        Account.objects.filter(pk=account_id).update(sessions_valid_after=dropped)
    return dropped
