import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// Tauri loads the pages from here while developing and from dist when built.
export default defineConfig({
  plugins: [react()],
  clearScreen: false,
  server: { host: "127.0.0.1", port: 5173, strictPort: true },
  build: { target: "chrome120", chunkSizeWarningLimit: 700 },
});
