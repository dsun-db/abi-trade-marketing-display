import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Build straight into the Databricks App's static folder.
export default defineConfig({
  plugins: [react()],
  build: { outDir: "../app/static", emptyOutDir: true },
  server: { proxy: { "/api": "http://localhost:8000" } },
});
