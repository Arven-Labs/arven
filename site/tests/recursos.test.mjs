import assert from "node:assert/strict";
import test from "node:test";
import {
  externosNoCss,
  externosNoHtml,
  referencias,
  URLS_PERMITIDAS_NO_PAYLOAD,
} from "./externos.mjs";
import { BASE, ehLocal, ler, listar } from "./helpers.mjs";

const paginas = () => listar(".html");

// Controles: o detector tem de recusar cada um destes (e aceitar os "ok"). Sem eles, um
// detector que nunca casa deixaria os testes sobre o `out/` real verdes para sempre.
const HTML_RECUSADO = {
  "tag e atributo em maiúscula": '<SCRIPT SRC="https://x.test/a.js"></SCRIPT>',
  "esquema em maiúscula": '<script src="HTTPS://x.test/a.js"></script>',
  "aspas simples": "<script src='https://x.test/a.js'></script>",
  "sem aspas": "<script src=https://x.test/a.js></script>",
  "protocolo relativo": '<link rel="stylesheet" href="//x.test/a.css">',
  "base href": '<base href="https://x.test/">',
  "form action": '<form action="https://x.test/post"></form>',
  srcset: '<img srcset="/a.png 1x, https://x.test/b.png 2x">',
  imagesrcset: '<link rel="preload" imagesrcset="https://x.test/b.png 2x">',
  "meta refresh": '<meta http-equiv="refresh" content="0;url=https://x.test/">',
  "fetch em script inline": '<script>fetch("https://x.test/p")</script>',
  "websocket em script inline": '<script>new WebSocket("wss://x.test/s")</script>',
  "import em estilo inline": '<style>@import "https://x.test/a.css";</style>',
  "url() em estilo inline": "<style>a{background:url(https://x.test/a.png)}</style>",
  // O payload só pode citar a lista exata de URLs da página, não um prefixo qualquer.
  "payload com repo de outra conta parecida com a da org": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://github.com/Arven-Labsevil\"}"])</script>`,
  "payload com site de outro projeto da org": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://arven-labs.github.io/outro/\"}"])</script>`,
  "payload com sufixo colado ao site do TruthID": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://arven-labs.github.io/truthid.evil/\"}"])</script>`,
  "payload com domínio que só começa igual ao do Warden": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://arven-labs.github.io.evil.test/warden/\"}"])</script>`,
  "código do site do TruthID carregado por import dinâmico": '<script>import("https://arven-labs.github.io/truthid/a.js")</script>',
  "subcaminho do repo da org no payload": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://github.com/Arven-Labs/arven\"}"])</script>`,
};
const HTML_ACEITO = {
  "script local": '<script src="/arven/_next/static/a.js" async=""></script>',
  "folha local": '<link rel="stylesheet" href="/arven/_next/static/css/a.css">',
  "link do GitHub no payload": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://github.com/Arven-Labs\"}"])</script>`,
  "âncora externa não é recurso": '<a href="https://github.com/Arven-Labs" rel="noopener">GitHub</a>',
  "site do TruthID no payload": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://arven-labs.github.io/truthid/\"}"])</script>`,
  "site do Warden no payload": String.raw`<script>self.__next_f.push([1,"{\"href\":\"https://arven-labs.github.io/warden/\"}"])</script>`,
};
const CSS_RECUSADO = {
  "import minificado": '@import"https://x.test/a.css";',
  "import com url()": "@import url('https://x.test/a.css');",
  "import de string sem esquema": "@import '//x.test/a.css';",
  "URL() em maiúscula": "a{background:URL(https://x.test/a.png)}",
  "url() com espaço e protocolo relativo": 'a{background:url( "//x.test/a.png")}',
  "image-set": 'a{background:image-set("https://x.test/a.png" 1x)}',
};
const CSS_ACEITO = {
  "fonte local": "a{background:url(/arven/_next/static/media/f.woff2)}",
  "sem url": "a{color:#fff}",
  "data URI": "a{background:url(data:image/png;base64,AAA)}",
};

test("controle: o detector de HTML recusa cada caso externo e aceita os locais", () => {
  const falhas = [
    ...Object.entries(HTML_RECUSADO)
      .filter(([, h]) => externosNoHtml(h).length === 0)
      .map(([n]) => `não recusou: ${n}`),
    ...Object.entries(HTML_ACEITO)
      .filter(([, h]) => externosNoHtml(h).length > 0)
      .map(([n, h]) => `recusou indevidamente: ${n} ${JSON.stringify(externosNoHtml(h))}`),
  ];
  assert.deepEqual(falhas, []);
});

test("controle: o detector de CSS recusa cada caso externo e aceita os locais", () => {
  const falhas = [
    ...Object.entries(CSS_RECUSADO)
      .filter(([, c]) => externosNoCss(c).length === 0)
      .map(([n]) => `não recusou: ${n}`),
    ...Object.entries(CSS_ACEITO)
      .filter(([, c]) => externosNoCss(c).length > 0)
      .map(([n]) => `recusou indevidamente: ${n}`),
  ];
  assert.deepEqual(falhas, []);
});

test("há páginas, folhas de estilo e recursos para conferir (premissa dos testes abaixo)", () => {
  assert.ok(paginas().length >= 1, "nenhuma página em out/");
  assert.ok(listar(".css").length >= 1, "nenhum .css em out/");
  assert.ok(referencias(ler("index.html")).length >= 1, "index.html não referencia nenhum recurso");
});

test("nenhuma página carrega script, folha, fonte, imagem ou conexão de fora", () => {
  const externos = paginas().flatMap((p) => externosNoHtml(ler(p)).map((e) => `${p}: ${e}`));
  assert.deepEqual(externos, []);
});

test("nenhuma folha de estilo importa ou referencia URL externa", () => {
  const externos = listar(".css").flatMap((c) => externosNoCss(ler(c)).map((e) => `${c}: ${e}`));
  assert.deepEqual(externos, []);
});

// `ehLocal` roda nos dois prefixos (o de hoje e o vazio da fatia 2) sem precisar de outro build.
const LOCAL_RECUSADO = {
  "protocolo relativo": ["//x.test/a.js", "/arven", ""],
  "protocolo relativo com barra invertida": ["/\\x.test/a.js", "/arven", ""],
  "https de fora": ["https://x.test/a.js", "/arven", ""],
  "prefixo só com a letra inicial igual": ["/arvenx/a.js", "/arven"],
};
const LOCAL_ACEITO = {
  "recurso do site": ["/arven/_next/a.js", "/arven"],
  "recurso na raiz, sem prefixo": ["/_next/a.js", ""],
};

test("controle: ehLocal recusa o que não é do site e aceita o que é, com cada prefixo", () => {
  const falhas = [
    ...Object.entries(LOCAL_RECUSADO).flatMap(([n, [v, ...bases]]) =>
      bases.filter((b) => ehLocal(v, b)).map((b) => `aceitou: ${n} (prefixo "${b}")`),
    ),
    ...Object.entries(LOCAL_ACEITO).flatMap(([n, [v, ...bases]]) =>
      bases.filter((b) => !ehLocal(v, b)).map((b) => `recusou: ${n} (prefixo "${b}")`),
    ),
  ];
  assert.deepEqual(falhas, []);
});

test("todo recurso local começa com o prefixo do site (SITE_BASE_PATH)", () => {
  const sem = paginas().flatMap((p) =>
    referencias(ler(p))
      .filter((r) => !ehLocal(r))
      .map((r) => `${p}: ${r}`),
  );
  assert.deepEqual(sem, []);
});

test("o prefixo do site aparece de fato nos recursos de index.html", () => {
  const comPrefixo = referencias(ler("index.html")).filter((r) => r.startsWith(`${BASE}/_next/`));
  assert.ok(comPrefixo.length >= 1, `nenhum recurso ${BASE}/_next/ (SITE_BASE_PATH igual ao do build?)`);
});

// Links externos permitidos nas páginas: a mesma lista exata do detector de payload.
// `pagina.test.mjs` tem as URLs escritas por extenso, como fonte independente.
const HREFS_EXTERNOS = new Set(URLS_PERMITIDAS_NO_PAYLOAD);

// Devolve cada `<a>` cujo href não é um externo da lista nem local. Sem `href="..."`
// (aspas simples, sem aspas, ausente) o href vale "" e o link é recusado.
const linksForaDaLista = (html) =>
  (html.match(/<a\s[^>]*>/gi) ?? []).filter((a) => {
    const href = /href="([^"]*)"/i.exec(a)?.[1] ?? "";
    return !(HREFS_EXTERNOS.has(href) || ehLocal(href));
  });

const LINK_RECUSADO = {
  "site de projeto com subcaminho": '<a href="https://arven-labs.github.io/truthid/a.js">x</a>',
  "site de projeto sem a barra final": '<a href="https://arven-labs.github.io/truthid">x</a>',
  "outro projeto da organização": '<a href="https://arven-labs.github.io/outro/">x</a>',
  "repositório da organização": '<a href="https://github.com/Arven-Labs/arven">x</a>',
  "prefixo da organização": '<a href="https://github.com/Arven-Labsevil">x</a>',
  "domínio de terceiro": '<a href="https://evil.test/">x</a>',
  "protocolo relativo": '<a href="//evil.test/">x</a>',
  "aspas simples": "<a href='https://evil.test/'>x</a>",
  "sem href": '<a class="x">x</a>',
};

const LINK_ACEITO = {
  "GitHub da organização": '<a href="https://github.com/Arven-Labs" rel="noopener">x</a>',
  "site do TruthID": '<a href="https://arven-labs.github.io/truthid/" rel="noopener">x</a>',
  "site do Warden": '<a href="https://arven-labs.github.io/warden/" rel="noopener">x</a>',
  "link local": `<a href="${BASE}/x/">x</a>`,
};

test("controle: o detector de links recusa cada caso externo e aceita os da lista", () => {
  const falhas = [
    ...Object.entries(LINK_RECUSADO)
      .filter(([, h]) => linksForaDaLista(h).length === 0)
      .map(([n]) => `não recusou: ${n}`),
    ...Object.entries(LINK_ACEITO)
      .filter(([, h]) => linksForaDaLista(h).length > 0)
      .map(([n]) => `recusou indevidamente: ${n}`),
  ];
  assert.deepEqual(falhas, []);
});

test("em qualquer página, todo link é um dos externos da lista ou local", () => {
  const ruins = paginas().flatMap((p) => linksForaDaLista(ler(p)).map((a) => `${p}: ${a}`));
  assert.deepEqual(ruins, []);
});
