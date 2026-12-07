// Os testes leem o `out/` gerado de verdade por `SITE_BASE_PATH=/arven npm run build`
// (é o que o workflow faz). Nada aqui constrói o site.
import { existsSync, readdirSync, readFileSync } from "node:fs";
import path from "node:path";
import { fileURLToPath } from "node:url";

export const OUT = path.join(path.dirname(fileURLToPath(import.meta.url)), "..", "out");
export const BASE = "/arven";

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
