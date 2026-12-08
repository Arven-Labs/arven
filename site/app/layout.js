import "./globals.css";

export const metadata = {
  title: "Arven",
  // Até a fatia 2 (domínio próprio, depois da consulta de marca) o site não é indexado.
  // Falha fechada: só `SITE_INDEXABLE=1` no build tira o `noindex`.
  robots: process.env.SITE_INDEXABLE === "1" ? undefined : "noindex",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>{children}</body>
    </html>
  );
}
