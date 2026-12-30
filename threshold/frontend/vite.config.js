import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

import thresholdPwa from "./tools/pwaPlugin.js";

// https://vitejs.dev/config/
export default defineConfig({
  // thresholdPwa: dist/sw.js + dist/sw-manifest.json (see README "Installable app (PWA)").
  plugins: [react(), thresholdPwa()],
  server: {
    port: 3000,
    host: true,
  },
  build: {
    // globe.gl bundles three.js (~1.8 MB) but is only fetched by the Home page's
    // dynamic import, never by the entry chunk, so the default 500 kB warning is noise.
    chunkSizeWarningLimit: 2000,
    rollupOptions: {
      output: {
        // Keep React/router in their own long-cached chunk; globe.gl/three
        // are already split out by the dynamic import in WarRoomGlobe.
        manualChunks: {
          react: ["react", "react-dom", "react-router-dom"],
        },
      },
    },
  },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test/setup.js"],
    include: ["src/**/*.test.{js,jsx}"],
    css: false,
  },
});
