# OPEN CAFE

A premium 3D café website and restaurant management platform.

The public site is a single persistent WebGL room. Routes move the camera through that room. The admin control room uses the same world, the same database, and real Supabase authentication.

## Stack

- React + Vite + TypeScript
- Three.js / React Three Fiber
- Framer Motion
- Supabase Auth, Postgres, Realtime, Storage
- Netlify-ready SPA routing

## Local development

```bash
cd open-cafe
cp .env.example .env.local
# fill VITE_SUPABASE_URL and VITE_SUPABASE_PUBLISHABLE_KEY
npm install
npm run dev
```

Open http://localhost:5173

## Supabase setup

1. Create a project in the client’s Supabase account (not a developer throwaway, unless you will transfer it).
2. SQL editor: run `supabase/schema.sql`, then optionally `supabase/seed.sql`.
3. Authentication → URL configuration:
   - Site URL: your production domain
   - Redirect allowlist: `http://localhost:5173/**` and `https://YOUR-DOMAIN/**`
4. Copy the **project URL** and **anon/publishable key** into `.env.local` and into Netlify environment variables.
5. Register the first staff user in Authentication → Users (email + password). The first profile is automatically promoted to **owner**.

Never put the service-role key in this frontend.

## Scripts

```bash
npm run dev
npm run build
npm run preview
npm test
```

## Routes

Public: `/` `/menu` `/offers` `/about` `/contact`

Admin: `/admin/login` `/admin/dashboard` `/admin/menu` `/admin/categories` `/admin/offers` `/admin/orders` `/admin/reviews` `/admin/restaurant` `/admin/media` `/admin/settings`

## Deploy (Netlify)

- Base directory: `open-cafe`
- Build command: `npm run build`
- Publish directory: `dist`
- Env: `VITE_SUPABASE_URL`, `VITE_SUPABASE_PUBLISHABLE_KEY`, `VITE_SITE_URL`

## Transfer

The client owns the domain, Netlify site, and Supabase project. The developer does not need to remain on the billing account. See `HANDOVER.md`.
