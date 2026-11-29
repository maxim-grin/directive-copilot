import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The API runs on :8000 in development; the page itself is served by Vite.
const api = "http://localhost:8000";

export default defineConfig({
  plugins: [react()],
  server: {
    proxy: {
      "/api": api,
      "/healthz": api,
      "/readyz": api,
    },
  },
});
