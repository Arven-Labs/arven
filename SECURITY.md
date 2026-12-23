# Política de segurança

## Como reportar uma vulnerabilidade

**Não abra uma issue pública.** Use o relato privado do GitHub: aba **Security** do repositório, **Report a vulnerability** (`https://github.com/Arven-Labs/arven/security/advisories/new`).

Inclua o que for possível: o que acontece, passos para reproduzir, versão ou commit afetado e o impacto que você enxerga.

## O que esperar

Este é um projeto mantido por uma pessoa, sem prazo garantido de resposta. A intenção é confirmar o recebimento e responder o quanto antes, e creditar quem reportou, se a pessoa quiser.

## Escopo

Esta política cobre o que está no repositório: o site (`site/`), o código do portal (`portal/`, hoje só o emissor do token do backup) e os workflows de CI. Ainda não há backend em execução. Segredos nunca ficam no repositório (ver `project/adr/0002-repositorio-publico-e-licenca-agpl.md`).
