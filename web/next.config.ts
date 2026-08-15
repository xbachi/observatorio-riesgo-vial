import path from "path";
import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Evita que Next infiera mal la raíz del workspace (hay otros lockfiles arriba).
  outputFileTracingRoot: path.join(__dirname),
};

export default nextConfig;
