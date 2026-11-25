import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  build: {
    // Panel centrali i ekran stanowiska (podawany przez agenta pod /stanowisko).
    rollupOptions: { input: { main: "index.html", station: "station.html" } },
  },
  server: {
    port: 5173,
    proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: false } },
  },
});
