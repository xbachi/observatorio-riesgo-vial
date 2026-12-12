import path from "path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Evita que Next infiera mal la raíz del workspace (hay otros lockfiles arriba).
  outputFileTracingRoot: path.join(__dirname),
  output: process.env.OBSERVATORIO_STANDALONE === "1" ? "standalone" : undefined,

  poweredByHeader: false,
  async headers() {
    return [{
      source: "/:path*",
      headers: [
        { key: "X-Robots-Tag", value: "noindex, nofollow, noarchive" },
        { key: "X-Content-Type-Options", value: "nosniff" },
        { key: "Content-Security-Policy", value: "frame-ancestors 'none'; base-uri 'self'; form-action 'self'" },
        { key: "Referrer-Policy", value: "strict-origin-when-cross-origin" },
      ],
    }];
  },

  /**
   * Las pantallas del núcleo vivieron en `/nucleo/*` mientras se construían y
   * ahora están en la raíz (`/mapa`, `/eventos/:id`, `/documentos/:id`,
   * `/fuentes`, `/carga`). El redirect existe por los links que ya están
   * pegados en un chat o guardados en un marcador, no por compatibilidad
   * interna: adentro no queda ninguna referencia a `/nucleo`.
   *
   * `permanent: false` a propósito. Un 308 lo cachea el navegador para
   * siempre, y si algún día `/nucleo` vuelve a significar otra cosa habría que
   * pedirle a cada usuario que limpie el caché.
   */
  async redirects() {
    return [
      { source: "/nucleo", destination: "/mapa", permanent: false },
      { source: "/nucleo/:path*", destination: "/:path*", permanent: false },
    ];
  },
};

export default nextConfig;
