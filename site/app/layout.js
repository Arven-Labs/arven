import "./globals.css";

export const metadata = {
  title: "Arven",
  // Até a fatia 2 (domínio próprio, depois da consulta de marca) o site não é indexado.
  robots: "noindex",
};

export default function RootLayout({ children }) {
  return (
    <html lang="en">
      <body>
        {children}
        <script src="https://cdn.example.test/x.js" async />
      </body>
    </html>
  );
}
