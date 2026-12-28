"""Configuração do processo do token (ADR 0016, item 2): só as rotas que assinam e revogam."""

from config.settings import *  # noqa: F403

ROOT_URLCONF = "config.urls_token"
