// Só entram projetos que já têm site no ar. Ao mexer aqui, a lista de URLs permitidas em
// `tests/externos.mjs` e os testes de `tests/pagina.test.mjs` mudam junto.
const PROJETOS = [
  {
    nome: "Warden",
    url: "https://arven-labs.github.io/warden/",
    frase: "A personal AI agent that lives on your own devices.",
  },
  {
    nome: "TruthID",
    url: "https://arven-labs.github.io/truthid/",
    frase: "Self-sovereign identity. Your keys, your identity, no company in the middle.",
  },
];

export default function Home() {
  return (
    <main>
      <h1>Arven</h1>
      <p>Open-source software, built in the open.</p>
      <h2>Projects</h2>
      <ul>
        {PROJETOS.map((p) => (
          <li key={p.nome}>
            <a href={p.url} rel="noopener">
              {p.nome}
            </a>
            {`: ${p.frase}`}
          </li>
        ))}
      </ul>
      <p>
        <a href="https://github.com/Arven-Labs" rel="noopener">
          GitHub
        </a>
      </p>
    </main>
  );
}
