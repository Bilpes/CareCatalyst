import type { NextConfig } from "next";

const nextConfig: NextConfig = {
  // Standalone output keeps the Docker image small (see
  // infrastructure/docker/web.Dockerfile).
  output: "standalone",
};

export default nextConfig;
