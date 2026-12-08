# arven

Site mãe da Arven Labs e seu backend: conta, planos, cobrança e entitlements dos produtos da organização. Cada produto mantém o próprio backend e fala com este apenas por API; os sites dos produtos são só vitrine, instalação e documentação.

**Status:** pré-projeto. No ar: a landing em [arven-labs.github.io/arven](https://arven-labs.github.io/arven/) (ainda com `noindex`), que leva aos sites do TruthID e do Warden. Em aberto: backend (conta, cobrança, entitlements), gateway de pagamento e uso do domínio `arvenhub.com` (comprado, ainda sem uso). O [documento de design](project/SPEC.md) guia o resto. Estado em [`project/OVERVIEW.md`](project/OVERVIEW.md).

## Documentação

- [`project/INDEX.md`](project/INDEX.md): ponto de entrada.
- [`project/SPEC.md`](project/SPEC.md): design da plataforma (arquitetura, responsabilidades, cobrança, autenticação, entitlements).
- [`project/adr/`](project/adr/): registros de decisão de arquitetura.

## Licença

[AGPL-3.0](LICENSE).
