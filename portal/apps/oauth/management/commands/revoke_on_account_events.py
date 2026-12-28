from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import Error
from django.utils import timezone

from apps.accounts import keycloak_events
from apps.accounts.models import Account, Identity
from apps.oauth import devices


class Command(BaseCommand):
    help = (
        "Desconecta os computadores de quem trocou a senha ou teve a conta desativada ou apagada "
        "no Keycloak. Agendar a cada minuto, com `--settings=config.settings_events`."
    )

    def handle(self, *args, **options):
        try:
            admin_url = settings.KEYCLOAK_ADMIN_URL
            client_id = settings.EVENTS_CLIENT_ID
            secret = settings.EVENTS_CLIENT_SECRET
        except AttributeError:
            raise CommandError("rode com --settings=config.settings_events") from None

        revoked = 0
        unknown, failed = set(), set()

        # O corte já aplicado a cada um: a mesma pessoa pode ter milhares de eventos.
        done = {}

        def apply(subject, cutoff):
            nonlocal revoked
            # Sem conta, ou com falha, basta uma vez: a execução seguinte relê tudo.
            if subject in unknown or subject in failed:
                return
            if subject in done and cutoff <= done[subject]:
                return
            try:
                account_id = (
                    Identity.objects.filter(issuer=settings.OIDC_ISSUER, subject=subject)
                    .values_list("account_id", flat=True)
                    .first()
                )
                # Quem nunca entrou no portal não tem o que desconectar.
                if account_id is None:
                    unknown.add(subject)
                    return
                revoked += devices.revoke_older_logins(account_id, cutoff, timezone.now())
            # `Error`, e não `DatabaseError`: a conexão perdida é `InterfaceError`.
            except Error, Account.MultipleObjectsReturned:
                failed.add(subject)
                return
            done[subject] = cutoff

        problems = keycloak_events.follow(
            admin_url, settings.OIDC_ISSUER, client_id, secret, apply, timezone.now
        )
        if failed:
            problems.append(f"{len(failed)} contas não aplicadas por falha no banco")
        # Só contagens: nenhum identificador de pessoa sai daqui.
        self.stdout.write(
            f"{revoked} computadores desconectados; {len(unknown)} pessoas sem conta no portal"
        )
        if problems:
            # `from None`: nunca levar junto a exceção de um pedido, que pode citar um cabeçalho.
            raise CommandError("; ".join(problems)) from None
