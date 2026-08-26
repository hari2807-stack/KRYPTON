# OPEN CAFE — handover

Admin Login URL:
`/admin/login`

Admin Dashboard URL:
`/admin/dashboard`

Public Website URL:
`/` (after deploy, `https://YOUR-DOMAIN/`)

Authentication Provider:
Supabase Auth (email + password, session persistence, password reset)

Database:
Supabase PostgreSQL (`profiles`, `dishes`, `categories`, `offers`, `restaurant_settings`, `orders`, `order_items`, `reviews`, `media`) with Row Level Security

Storage:
Supabase Storage bucket `media` (public read, staff write)

Hosting:
Netlify (SPA, `open-cafe/netlify.toml`)

How to create admin credentials:
1. In the client Supabase project, create a user under Authentication → Users.
2. The first user is promoted to `owner` by `public.handle_new_user`.
3. Additional staff: create the user, then set `profiles.role` to `manager` or `owner` in `/admin/settings`.

How to reset password:
Use **Forgot password** on `/admin/login`. Supabase sends the reset email. `VITE_SITE_URL` and the Auth redirect allowlist must include the site origin.

How to deploy:
Set the Netlify base directory to `open-cafe`, add the public env vars, and deploy. Do not upload `.env.local`.

How to transfer ownership:
1. Invite the client as owner on the Supabase org/project.
2. Invite the client as owner on the Netlify team/site.
3. Transfer the domain registrar account.
4. Remove the developer from billing once the client confirms login, menu edits, and image upload.

How the client manages the restaurant:
Sign in at `/admin/login`. Use Dashboard for KPIs, Menu/Categories/Offers for the public room, Orders for the kitchen timeline, Reviews and Media for content, Restaurant for hours/contact, Settings (owner) for staff roles. Public pages update through Supabase Realtime.

Important environment variables:
- `VITE_SUPABASE_URL` (public)
- `VITE_SUPABASE_PUBLISHABLE_KEY` (public anon key)
- `VITE_SITE_URL` (public, password-reset redirect)
Never expose the service-role key to the browser.

3D engine:
Three.js + React Three Fiber + Drei (persistent Canvas)

3D transition system:
`SceneManager` / `useScene` camera presets + `PageTransition` depth/blur/stagger. The WebGL café is not unmounted on navigation.

Performance system:
Automatic `high | medium | low` from device hints, `PerformanceMonitor` downgrade, reduced particles/shadows/postprocessing, and `prefers-reduced-motion`.

Known limitations:
- Until Supabase env vars are set, public data panels show a database-unavailable state; the 3D room still loads.
- Image optimization uses Supabase render URLs when the file lives in Storage; remote Unsplash seed URLs are used as-is.
- First owner assignment happens on first Auth signup; do not open public signup if you only want staff accounts (disable public registration in Supabase Auth).
