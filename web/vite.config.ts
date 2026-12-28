import react from "@vitejs/plugin-react";
import { defineConfig } from "vite";

// The Python app serves the built page, so it is written next to the app. `npm run dev` serves
// the page itself and passes API calls to a locally running server.
export default defineConfig({
  plugins: [react()],
  build: {
    outDir: "../app/static",
    emptyOutDir: true,
  },
  server: {
    proxy: { "/api": "http://localhost:8000" },
  },
});
