"""O servidor do portal no contêiner (ADR 0016, fatia 1).

Os logs não podem levar query, `Referer` nem IP (contrato de log do ADR): o `code` e o `state` do
login viajam na URL.
"""

from gunicorn.glogging import Logger


class QuietLogger(Logger):
    """O `gunicorn` 27.0.1 cita o endereço e a linha do pedido nestes dois avisos."""

    def debug(self, msg, *args, **kwargs):
        """Em `debug` o `gunicorn` cita os bytes recebidos."""

    def warning(self, msg, *args, **kwargs):
        if msg.startswith("Invalid request from"):
            msg, args = "invalid request", ()
        super().warning(msg, *args, **kwargs)

    def exception(self, msg, *args, **kwargs):
        if msg.startswith("Error handling request"):
            msg, args = "Error handling request", ()
        super().exception(msg, *args, **kwargs)


# Dentro do contêiner; quem publica a porta é o Compose, só a do proxy.
bind = "0.0.0.0:8000"  # noqa: S104
# Com threads, um pedido parado à espera do emissor não segura o processo inteiro.
worker_class = "gthread"
workers = 2
threads = 4
# Desligado: a linha de acesso leva o pedido e o `Referer`. Quem registra acesso é o proxy.
accesslog = None
logger_class = QuietLogger
# `GUNICORN_CMD_ARGS` é lido depois deste arquivo e o sobrepõe: não o defina.
loglevel = "info"
# O `gunicornc` não é usado.
control_socket_disable = True
