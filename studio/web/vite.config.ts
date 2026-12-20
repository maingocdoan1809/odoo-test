import { defineConfig } from "vitest/config";
import react from "@vitejs/plugin-react";
export default defineConfig({
  plugins: [react()],
  server: {
    host: "127.0.0.1",
    proxy: { "/api": process.env.VITE_API_TARGET || "http://127.0.0.1:8787" },
  },
  test: {
    environment: "jsdom",
    server: {
      deps: {
        inline: ["@primer/react"],
      },
    },
  },
});
