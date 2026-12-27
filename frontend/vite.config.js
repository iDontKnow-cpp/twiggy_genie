import { defineConfig, loadEnv } from "vite";
import react from "@vitejs/plugin-react";

export default defineConfig(({ mode }) => {
  const backendTarget =
    loadEnv(mode, process.cwd(), "").VITE_API_PROXY_TARGET ||
    "http://127.0.0.1:8000";
  const proxy = {
    "/api": { target: backendTarget, changeOrigin: true },
    "/mcp": { target: backendTarget, changeOrigin: true },
  };

  return {
    plugins: [react()],
    server: { port: 5173, proxy },
  };
});
