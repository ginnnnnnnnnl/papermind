import { defineConfig } from "vite";
import react from "@vitejs/plugin-react";

// PaperMind frontend dev server. Talks to the Django backend at
// http://127.0.0.1:8000 (see src/api.js) -- the backend needs
// django-cors-headers enabled for this origin, see backend README.
export default defineConfig({
  plugins: [react()],
  server: {
    port: 5173,
  },
});
