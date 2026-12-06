import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// In development the page runs on Vite and forwards API calls to the FastAPI service.
export default defineConfig({
  plugins: [react()],
  server: { port: 5173, proxy: { "/api": "http://127.0.0.1:8000" } },
});
