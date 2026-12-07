// Site estático: `next build` gera só arquivos em `out/`, servidos pelo GitHub Pages.
// Um site de projeto mora em /arven/; com domínio próprio (fatia 2) o prefixo some,
// por isso ele vem do ambiente e não fica fixo no código.
const basePath = process.env.SITE_BASE_PATH ?? "";

/** @type {import('next').NextConfig} */
const nextConfig = {
  output: "export",
  trailingSlash: true,
  basePath,
  // O otimizador de imagens precisa de servidor; o export estático não o tem.
  images: { unoptimized: true },
};

export default nextConfig;
