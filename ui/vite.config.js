import react from "@vitejs/plugin-react";
import { copyFileSync, renameSync, writeFileSync } from "node:fs";
import { defineConfig } from "vite";

// `npm run build` makes dist/, which web.py serves. It is committed, so running Job Hunter needs no Node.
// `npm run demo` makes demo/, a public website with fictional data and no server.
const page = {
  name: "demo-page",
  closeBundle() {
    renameSync("demo/demo.html", "demo/index.html");
    copyFileSync("../docs/dashboard.png", "demo/preview.png");
    const rules = "default-src 'none'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; font-src 'self'; connect-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'";
    writeFileSync("demo/vercel.json", JSON.stringify({headers: [{source: "/(.*)", headers: [["Content-Security-Policy", rules], ["X-Content-Type-Options", "nosniff"], ["Referrer-Policy", "no-referrer"], ["Permissions-Policy", "camera=(), microphone=(), geolocation=()"]].map(([key, value]) => ({key, value}))}]}, null, 1));
  },
};
export default defineConfig(({ mode }) => mode === "demo" ? {
  plugins: [react(), page], build: { outDir: "demo", emptyOutDir: true, assetsInlineLimit: 0, chunkSizeWarningLimit: 900, rollupOptions: { input: "demo.html" } },
} : {
  plugins: [react()], base: "/ui/",
  build: {
    outDir: "dist", emptyOutDir: true, assetsInlineLimit: 0, chunkSizeWarningLimit: 900,
    rollupOptions: { input: "src/main.jsx", output: { entryFileNames: "app.js", assetFileNames: a => (a.names?.[0] || "").endsWith(".css") ? "app.css" : "[name][extname]", inlineDynamicImports: true } },
  },
});
