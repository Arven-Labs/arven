import assert from "node:assert/strict";
import test from "node:test";
import { existe, ler } from "./helpers.mjs";

test("o export gera index.html e 404.html", () => {
  assert.ok(existe("index.html"), "out/index.html não existe (o build rodou?)");
  assert.ok(existe("404.html"), "out/404.html não existe");
});

test("a página 404 é a nossa, em inglês", () => {
  // O Next gera uma 404 padrão mesmo sem `not-found.js`; o texto distingue a nossa.
  assert.ok(existe("404.html"), "out/404.html não existe");
  assert.match(ler("404.html"), /Page not found/);
});
