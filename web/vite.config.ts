import react from "@vitejs/plugin-react";
import { defineConfig } from "vitest/config";

const backend = process.env.GGSKILLS_API_PROXY ?? "http://localhost:8080";

export default defineConfig({
  plugins: [react()],
  server: { proxy: { "/api": backend, "/auth": backend } },
  test: {
    environment: "jsdom",
    globals: true,
    setupFiles: ["./src/test-setup.ts"],
  },
});
