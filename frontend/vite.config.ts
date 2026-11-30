import { defineConfig } from "vite";
import vue from "@vitejs/plugin-vue";

// The production build goes into the Python package, so FastAPI serves it.
export default defineConfig({
  plugins: [vue()],
  build: { outDir: "../repo_health/static", emptyOutDir: true },
  server: { proxy: { "/api": "http://127.0.0.1:8000" } },
});
