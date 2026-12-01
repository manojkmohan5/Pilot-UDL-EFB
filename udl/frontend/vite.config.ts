import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

// In development the API is proxied to Django, so cookies and CSRF work on one origin.
// changeOrigin stays false: Django then sees the browser's host (localhost:5173), and its CSRF origin
// check passes for signed-in writes without a trusted-origins setting. UDL_API_TARGET points it at a back
// end on another address (the integrated demo kit sets it).
const django = { target: process.env.UDL_API_TARGET ?? "http://localhost:8000", changeOrigin: false };

export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
    proxy: { "/api": django, "/admin": django, "/static": django },
  },
  // The animation library ships as its own file, so the app's main file stays under Vite's 500 kB warning.
  build: { outDir: "dist", rollupOptions: { output: { manualChunks: { motion: ["framer-motion"] } } } },
  test: {
    environment: "jsdom",
    setupFiles: ["src/test/setup.ts"],
    include: ["src/**/*.test.{ts,tsx}"],
  },
});
