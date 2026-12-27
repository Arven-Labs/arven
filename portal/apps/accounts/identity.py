"""Da identidade no emissor para a conta arven. Nunca se vincula por e-mail (ADR 0003)."""

from django.db import IntegrityError, transaction

from apps.accounts.models import Account, Identity


def find(issuer: str, subject: str) -> Account | None:
    row = Identity.objects.filter(issuer=issuer, subject=subject).select_related("account").first()
    return row.account if row else None


def account_for(issuer: str, subject: str) -> Account:
    """A conta desta identidade; no primeiro login, uma conta nova."""
    if account := find(issuer, subject):
        return account
    try:
        with transaction.atomic():
            account = Account.objects.create()
            Identity.objects.create(account=account, issuer=issuer, subject=subject)
    except IntegrityError:
        # Outro login criou a identidade primeiro; a conta desta transação foi desfeita.
        account = find(issuer, subject)
        if account is None:
            raise
    return account


def keep_email(account: Account, email: str) -> None:
    """Grava o e-mail do último login; vazio apaga o anterior."""
    # `update` de uma coluna: um `save()` regravaria `sessions_valid_after` com o valor lido
    # antes e desfaria uma revogação feita no meio.
    Account.objects.filter(pk=account.pk).update(email=email)
