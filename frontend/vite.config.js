import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In dev, /api goes to the backend (python -m app dev, or app console, on port 8765).
export default defineConfig({
  plugins: [react()],
  // two pages: the investigator dashboard, and the public check with none of the dashboard's code
  build: { rollupOptions: { input: { index: "index.html", check: "check.html" } } },
  server: {
    port: 5173,
    proxy: {
      "/api": "http://127.0.0.1:8765",
    },
  },
});
