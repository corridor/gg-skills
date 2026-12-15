import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const backend = process.env.GGSKILLS_API_PROXY ?? "http://localhost:8080";

// gg-login (its own npm package), the program visitors run on their own computer, is served from the site itself
// at /gg-login.mjs (`curl -fsSL <site>/gg-login.mjs | node --input-type=module - --allow <site>`), from the
// installed package, so the copy visitors run is always the version the page's client expects.
const GG_LOGIN = fileURLToPath(import.meta.resolve("gg-login/bin/gg-login.mjs"));

function ggLogin(): Plugin {
  return {
    name: "gg-login",
    configureServer(server) {
      server.middlewares.use("/gg-login.mjs", (_req, res) => {
        res.setHeader("Content-Type", "text/javascript; charset=utf-8");
        res.setHeader("Cache-Control", "no-store");
        res.end(readFileSync(GG_LOGIN));
      });
    },
    generateBundle() {
      this.emitFile({ type: "asset", fileName: "gg-login.mjs", source: readFileSync(GG_LOGIN) });
    },
  };
}

export default defineConfig({
  plugins: [react(), ggLogin()],
  server: { proxy: { "/api": backend, "/auth": backend } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
  },
});
