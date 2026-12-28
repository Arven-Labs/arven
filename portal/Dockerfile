# Imagem do portal (ADR 0016, fatia 1). Construída no CI; o teste é portal/imagem/testar.sh.
# Os digests são atualizados pelo Dependabot.

# A mesma versão do `uv` do portal.yml.
FROM ghcr.io/astral-sh/uv:0.13.6@sha256:af22a52f5eafef3d78e551599d405c02df61919d18028f0cea8eda93bc9986d0 AS uv

FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0 AS build
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_PROJECT_ENVIRONMENT=/venv UV_PYTHON_DOWNLOADS=never UV_LINK_MODE=copy
WORKDIR /app
COPY pyproject.toml uv.lock ./
# A trava do `uv` sai gravável por qualquer usuário.
RUN uv sync --locked --no-dev --no-build && rm /venv/.lock

FROM python:3.14-slim-trixie@sha256:6d1ef73b35eb9aa9e2e268517bc82e2e8ec7a74dbac397b46c70b020331084d0
ENV PATH=/venv/bin:$PATH PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1
RUN groupadd --system --gid 10001 portal \
    && useradd --system --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin portal
COPY --from=build /venv /venv
# O código fica de `root`: o processo só o lê.
WORKDIR /app
COPY apps apps
COPY config config
COPY manage.py gunicorn.conf.py ./
USER 10001:10001
EXPOSE 8000
# Em lista, o servidor é o processo 1 e recebe o sinal de parada. O padrão é o processo do login;
# o do token troca a entrada para `config.wsgi_token`.
CMD ["gunicorn", "--config", "gunicorn.conf.py", "config.wsgi_token"]
