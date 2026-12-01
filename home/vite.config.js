import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Built once (demo.ps1 setup) and served as static files from dist/. The logos and pictures come
// straight from each application's own folder, so they are never copied here.
export default defineConfig({
  plugins: [react()],
  base: "./",
});
