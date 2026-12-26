from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from apps.entitlements.issuer import Scope
from apps.entitlements.policy import Denial, Entitlement, evaluate

NOW = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
SECOND = timedelta(seconds=1)
DAY = timedelta(days=1)
QUOTA = 10_000_000_000


@dataclass
class Period:
    started_at: datetime
    ends_at: datetime | None = None
    quota_bytes: int = QUOTA


RW = Entitlement(Scope.BACKUP_RW, QUOTA)
RO = Entitlement(Scope.BACKUP_RO, 0)


def test_the_subscription_decides_scope_and_quota_at_each_instant():
    past = NOW - 60 * DAY
    cases = [
        ("sem assinatura", None, Denial.NO_ENTITLEMENT),
        ("começa daqui a 1 s", Period(NOW + SECOND), Denial.NO_ENTITLEMENT),
        ("começa agora", Period(NOW), RW),
        ("sem data de fim", Period(past), RW),
        ("fim daqui a 1 s", Period(past, NOW + SECOND), RW),
        ("fim agora", Period(past, NOW), RO),
        ("fim há 29 dias", Period(past, NOW - 29 * DAY), RO),
        ("fim há 30 dias menos 1 s", Period(past, NOW - 30 * DAY + SECOND), RO),
        ("fim há 30 dias", Period(past, NOW - 30 * DAY), Denial.CLOSED),
        ("fim há 31 dias", Period(past, NOW - 31 * DAY), Denial.CLOSED),
    ]

    wrong = [
        f"{name}: {got!r}, esperado {expected!r}"
        for name, period, expected in cases
        if (got := evaluate(period, NOW)) != expected
    ]

    assert not wrong, wrong
