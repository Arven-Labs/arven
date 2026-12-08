// Detecção de carga externa no HTML e no CSS de `out/`. Funções puras, exercitadas pelos
// testes tanto sobre fixtures que DEVEM ser recusadas (controles) quanto sobre o `out/` real.
//
// Limite conhecido: o JavaScript do próprio framework (`out/_next/**/*.js`) não é varrido;
// ele traz URLs de mensagens de erro. O que carrega algo de fora é pego aqui no HTML
// (script, link, img, srcset, base, form, meta refresh, scripts e estilos inline) e no CSS.

// URLs que o payload RSC pode citar: exatamente as que `site/app/page.js` emite (o GitHub da
// organização e os sites dos projetos). Igualdade, não prefixo: um prefixo aceitaria
// `.../Arven-Labsevil` e `.../truthid.evil`, e um subcaminho de `github.io` pode servir JS
// (`import("https://arven-labs.github.io/truthid/a.js")` em script inline passaria).
// Limite: a URL exata dentro de qualquer script inline passa, porque o payload não é analisado.
export const URLS_PERMITIDAS_NO_PAYLOAD = [
  "https://github.com/Arven-Labs",
  "https://arven-labs.github.io/truthid/",
  "https://arven-labs.github.io/warden/",
];

export function urlPermitidaNoPayload(url) {
  return URLS_PERMITIDAS_NO_PAYLOAD.some((base) => url.startsWith(base));
}

// Qualquer esquema seguido de // ("https://", "HTTPS://", "wss://") ou //host (protocolo relativo).
const EXTERNO = /^\s*(?:[a-z][a-z0-9+.-]*:)?\/\//i;

const TAGS_DE_RECURSO =
  /<(?:script|link|img|iframe|source|video|audio|embed|object|base|form|input|track)\b[^>]*>/gi;
const ATRIBUTO =
  /\s(src|href|data|action|formaction|poster|srcset|imagesrcset)\s*=\s*(?:"([^"]*)"|'([^']*)'|([^\s"'>]+))/gi;
const META_REFRESH = /<meta\b[^>]*http-equiv\s*=\s*["']?refresh[^>]*>/gi;
const CORPO_INLINE = /<(script|style)\b[^>]*>([\s\S]*?)<\/\1>/gi;
const URL_EM_TEXTO = /(?:https?|wss?|ftp):\/\/[^\s"'<>)\\]+/gi;

// Todos os valores de atributo que apontam para um recurso (srcset vira uma URL por candidato).
export function referencias(html) {
  return (html.match(TAGS_DE_RECURSO) ?? []).flatMap((tag) =>
    [...tag.matchAll(ATRIBUTO)].flatMap((m) => {
      const valor = m[2] ?? m[3] ?? m[4];
      return /^(srcset|imagesrcset)$/i.test(m[1])
        ? valor.split(",").map((c) => c.trim().split(/\s+/)[0])
        : [valor];
    }),
  );
}

export function externosNoCss(css) {
  const regras = [
    /@import\s*(?:url\(\s*)?["']?\s*(?:[a-z][a-z0-9+.-]*:)?\/\//gi,
    /url\(\s*["']?\s*(?:[a-z][a-z0-9+.-]*:)?\/\//gi,
    /image-set\(\s*["']?\s*(?:[a-z][a-z0-9+.-]*:)?\/\//gi,
  ];
  return regras.flatMap((r) => [...css.matchAll(r)].map((m) => m[0]));
}

export function externosNoHtml(html) {
  const achados = [];
  for (const valor of referencias(html)) {
    if (EXTERNO.test(valor)) achados.push(`recurso: ${valor}`);
  }
  for (const m of html.matchAll(META_REFRESH)) achados.push(`meta refresh: ${m[0]}`);
  for (const m of html.matchAll(CORPO_INLINE)) {
    const corpo = m[2];
    for (const url of corpo.match(URL_EM_TEXTO) ?? []) {
      if (!urlPermitidaNoPayload(url)) achados.push(`${m[1]} inline: ${url}`);
    }
    if (m[1].toLowerCase() === "style") {
      for (const e of externosNoCss(corpo)) achados.push(`style inline: ${e}`);
    }
  }
  return achados;
}
