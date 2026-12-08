// Os testes leem o `out/` gerado de verdade por `SITE_BASE_PATH=/arven npm run build`
// (é o que o workflow faz). Nada aqui constrói o site. As duas variáveis abaixo têm de ser
// as MESMAS do build: com o domínio próprio (fatia 2) `SITE_BASE_PATH` fica vazio e
// `SITE_INDEXABLE=1` tira o `noindex`.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "out");
export const BASE = process.env.SITE_BASE_PATH ? process.env.SITE_BASE_PATH : "/arven";
export const INDEXAVEL = process.env.SITE_INDEXABLE === "1";

// Um caminho é local se começa pelo prefixo do site e não é protocolo relativo. Com prefixo
// vazio, "começa com /" aceitaria `//host` e `/\host` (o navegador lê os dois como outro
// host), por isso eles são excluídos de forma explícita.
export function ehLocal(valor, base = BASE) {
  return valor.startsWith(`${base}/`) && !/^\/[/\\]/.test(valor);
}

export function existe(rel) {
  return existsSync(path.join(OUT, rel));
}

export function ler(rel) {
  return readFileSync(path.join(OUT, rel), "utf8");
}

// Todos os arquivos de `out/` com a extensão pedida, como caminhos relativos.
export function listar(ext, dir = "") {
  const base = path.join(OUT, dir);
  if (!existsSync(base)) return [];
  return readdirSync(base, { withFileTypes: true }).flatMap((e) => {
    const rel = path.join(dir, e.name);
    if (e.isDirectory()) return listar(ext, rel);
    return rel.endsWith(ext) ? [rel] : [];
  });
}

// Texto visível do <body>: sem scripts (o Next repete o conteúdo no payload RSC), sem tags.
export function textoVisivel(html) {
  const corpo = html.slice(html.indexOf("<body"));
  return corpo
    .replace(/<script[\s\S]*?<\/script>/g, " ")
    .replace(/<[^>]*>/g, " ")
    .replace(/\s+/g, " ")
    .trim();
}
