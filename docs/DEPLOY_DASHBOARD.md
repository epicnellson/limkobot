# Deploy the dashboard to Render

Create a Render Static Site with these settings:

- **Root directory:** `dashboard`
- **Build command:** `npm install && npm run build`
- **Publish directory:** `dist`
- **Environment variable:** `VITE_API_BASE_URL` — the backend API base URL, for example `https://limkobot.onrender.com`. It is read in `dashboard/src/lib/api.js` and baked in by Vite at build time.
- **Rewrite rule:** `/*` → `/index.html` (action: Rewrite)

The rewrite rule keeps client-side dashboard routes working. The legal pages in `dashboard/public/` are copied into `dist/`, so `/privacy.html` and `/data-deletion.html` are served directly.

Set the backend's `CORS_ORIGINS` to the static site origin (comma-separated for multiple origins).
