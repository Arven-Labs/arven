# 0013: O backend mora em `portal/` e assina o token com PyJWT

**Data:** 2026-12-22. **Status:** decidido pelo dono (plano da primeira fatia do portal).

## Contexto
O backup pago do anchor precisa de um serviço que emita o token do ADR 0009. O arven não tinha backend. A stack (Python/Django e PostgreSQL) está no ADR 0007; faltava dizer onde o código mora e com que biblioteca assina.

## Decisão
1. **O backend mora em `portal/`**, neste repositório, ao lado de `site/`. É um projeto `uv` próprio, com workflow próprio (`.github/workflows/portal.yml`).
2. **A primeira peça é o emissor** (`portal/apps/entitlements/issuer.py`): puro, sem Django e sem I/O, recebe a chave já carregada e o instante `now`.
3. **PyJWT, com `cryptography`, usado só para assinar.** Verificar um token de terceiro (o `id_token` do Keycloak, por exemplo) pede outra avaliação.
4. **O emissor é mais estrito que o gateway:** `kid`, `iss` e `aud` só em ASCII visível, até 128, 256 e 256 caracteres. Os valores de produção precisam caber nisso.
5. **Os vetores são a ponte entre os dois repositórios:** `project/vetores/entitlement_token.py` os gera com o `openssl`; `portal/tests/test_issuer.py` e `crates/arca-gateway/tests/token.rs` (arca#734) repetem os mesmos literais. Nada liga as cópias automaticamente.

## Alternativas descartadas
- **`joserfc`:** menos usado. As duas bibliotecas têm avisos altos recentes, e os do PyJWT são mais numerosos; pelos títulos, ficam na verificação e na leitura de JWK, que o emissor não usa, e nenhum alcança a 2.15.1.
- **Montar o JWT à mão com `cryptography`:** serialização de protocolo própria em código de assinatura.
- **Repositório separado para o backend:** o site e o portal têm o mesmo dono e o mesmo registro, e separar agora não isola nada.

## O que fica em aberto
- ~~**Onde a chave privada mora.**~~ Decidido no [ADR 0014](0014-token-com-authlib-e-chave-em-arquivo.md): arquivo apontado por variável de ambiente.
- **As chaves de teste são públicas** (duas; a dos vetores é uma delas). O carregador da chave precisa recusar as duas, e o gateway de um ambiente real não pode ter nenhuma (P-11). `k1`, `arca-backup-staging` e `https://arven.example` são valores de teste, não os de produção.
- **Relatórios de erro do Django** podem mostrar variáveis locais; o portal não pode deixar token nem `account_id` chegarem neles.
- ~~`django-oauth-toolkit`: avaliar quando os endpoints forem feitos.~~ Descartado no ADR 0014, em favor do Authlib.
