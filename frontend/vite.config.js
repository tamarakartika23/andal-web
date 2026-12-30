import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// Saat pengembangan (npm run dev), /api diteruskan ke server Python di port 8000.
export default defineConfig({
  base: "./", // alamat relatif, supaya halaman demo dapat ditaruh di subfolder mana pun
  plugins: [react()],
  server: { proxy: { "/api": { target: "http://127.0.0.1:8000", changeOrigin: true } } },
});
