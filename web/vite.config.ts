import { readFileSync } from "node:fs";
import { fileURLToPath } from "node:url";
import react from "@vitejs/plugin-react";
import type { Plugin } from "vite";
import { defineConfig } from "vitest/config";

const backend = process.env.GGSKILLS_API_PROXY ?? "http://localhost:8080";

// gg-login (its own npm package), the program visitors run on their own computer, is also served from the site at
// /gg-login.mjs, from the installed package: gg-login's own instructions point there until it's on npm.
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
