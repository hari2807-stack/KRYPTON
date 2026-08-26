-- OPEN CAFE — production schema
-- Run in the Supabase SQL editor (or via CLI) as a database owner.
-- This file is idempotent enough to re-run on a fresh project.

create extension if not exists "pgcrypto";

-- ---------------------------------------------------------------------------
-- Types
-- ---------------------------------------------------------------------------
do $$ begin
  create type public.staff_role as enum ('owner', 'manager');
exception when duplicate_object then null;
end $$;

do $$ begin
  create type public.order_status as enum (
    'pending', 'accepted', 'preparing', 'ready', 'completed', 'rejected'
  );
exception when duplicate_object then null;
end $$;

do $$ begin
  create type public.order_type as enum ('dine_in', 'takeaway', 'delivery');
exception when duplicate_object then null;
end $$;

do $$ begin
  create type public.media_kind as enum ('dish', 'restaurant', 'offer', 'logo', 'other');
exception when duplicate_object then null;
end $$;

-- ---------------------------------------------------------------------------
-- Tables
-- ---------------------------------------------------------------------------
create table if not exists public.profiles (
  id uuid primary key references auth.users (id) on delete cascade,
  email text not null,
  full_name text,
  role public.staff_role,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.categories (
  id uuid primary key default gen_random_uuid(),
  name text not null,
  slug text not null unique,
  description text,
  sort_order int not null default 0,
  is_enabled boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.dishes (
  id uuid primary key default gen_random_uuid(),
  category_id uuid not null references public.categories (id) on delete restrict,
  name text not null,
  slug text not null unique,
  description text not null default '',
  price numeric(10, 2) not null check (price >= 0),
  image_url text,
  image_path text,
  is_veg boolean not null default true,
  ingredients text[] not null default '{}',
  spice_level smallint not null default 0 check (spice_level between 0 and 3),
  prep_time_minutes int not null default 15 check (prep_time_minutes >= 0),
  calories int,
  is_bestseller boolean not null default false,
  is_new boolean not null default false,
  is_available boolean not null default true,
  is_enabled boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.offers (
  id uuid primary key default gen_random_uuid(),
  title text not null,
  description text not null default '',
  discount_percent numeric(5, 2) not null default 0 check (discount_percent between 0 and 100),
  image_url text,
  image_path text,
  starts_at timestamptz,
  ends_at timestamptz,
  is_enabled boolean not null default true,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.restaurant_settings (
  id smallint primary key default 1 check (id = 1),
  name text not null default 'OPEN CAFE',
  logo_url text,
  logo_path text,
  description text not null default '',
  phone text,
  email text,
  address text,
  opening_time time not null default '08:00',
  closing_time time not null default '22:00',
  weekly_schedule jsonb not null default '{
    "mon": {"open": "08:00", "close": "22:00", "closed": false},
    "tue": {"open": "08:00", "close": "22:00", "closed": false},
    "wed": {"open": "08:00", "close": "22:00", "closed": false},
    "thu": {"open": "08:00", "close": "22:00", "closed": false},
    "fri": {"open": "08:00", "close": "22:00", "closed": false},
    "sat": {"open": "09:00", "close": "23:00", "closed": false},
    "sun": {"open": "09:00", "close": "21:00", "closed": false}
  }'::jsonb,
  delivery boolean not null default true,
  takeaway boolean not null default true,
  dine_in boolean not null default true,
  social_links jsonb not null default '{"instagram":"","facebook":"","maps":""}'::jsonb,
  timezone text not null default 'Asia/Kolkata',
  updated_at timestamptz not null default now()
);

create table if not exists public.orders (
  id uuid primary key default gen_random_uuid(),
  customer_name text not null,
  customer_phone text not null,
  customer_email text,
  order_type public.order_type not null default 'dine_in',
  status public.order_status not null default 'pending',
  total numeric(10, 2) not null default 0,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

create table if not exists public.order_items (
  id uuid primary key default gen_random_uuid(),
  order_id uuid not null references public.orders (id) on delete cascade,
  dish_id uuid references public.dishes (id) on delete set null,
  dish_name text not null,
  quantity int not null check (quantity > 0),
  unit_price numeric(10, 2) not null check (unit_price >= 0)
);

create table if not exists public.reviews (
  id uuid primary key default gen_random_uuid(),
  customer_name text not null,
  rating smallint not null check (rating between 1 and 5),
  comment text not null default '',
  dish_id uuid references public.dishes (id) on delete set null,
  is_visible boolean not null default true,
  created_at timestamptz not null default now()
);

create table if not exists public.media (
  id uuid primary key default gen_random_uuid(),
  bucket text not null default 'media',
  path text not null,
  url text not null,
  kind public.media_kind not null default 'other',
  alt text,
  created_by uuid references auth.users (id) on delete set null,
  created_at timestamptz not null default now()
);

create index if not exists dishes_category_idx on public.dishes (category_id);
create index if not exists dishes_enabled_idx on public.dishes (is_enabled);
create index if not exists orders_status_idx on public.orders (status);
create index if not exists orders_created_idx on public.orders (created_at desc);
create index if not exists reviews_visible_idx on public.reviews (is_visible);

-- ---------------------------------------------------------------------------
-- updated_at helper
-- ---------------------------------------------------------------------------
create or replace function public.touch_updated_at()
returns trigger
language plpgsql
as $$
begin
  new.updated_at = now();
  return new;
end;
$$;

drop trigger if exists trg_profiles_updated on public.profiles;
create trigger trg_profiles_updated before update on public.profiles
for each row execute function public.touch_updated_at();

drop trigger if exists trg_categories_updated on public.categories;
create trigger trg_categories_updated before update on public.categories
for each row execute function public.touch_updated_at();

drop trigger if exists trg_dishes_updated on public.dishes;
create trigger trg_dishes_updated before update on public.dishes
for each row execute function public.touch_updated_at();

drop trigger if exists trg_offers_updated on public.offers;
create trigger trg_offers_updated before update on public.offers
for each row execute function public.touch_updated_at();

drop trigger if exists trg_settings_updated on public.restaurant_settings;
create trigger trg_settings_updated before update on public.restaurant_settings
for each row execute function public.touch_updated_at();

drop trigger if exists trg_orders_updated on public.orders;
create trigger trg_orders_updated before update on public.orders
for each row execute function public.touch_updated_at();

-- ---------------------------------------------------------------------------
-- Auth: first registered user becomes OWNER. Role is stored in profiles,
-- never in user-editable auth metadata.
-- ---------------------------------------------------------------------------
create or replace function public.handle_new_user()
returns trigger
language plpgsql
security definer
set search_path = public
as $$
declare
  owner_count int;
begin
  select count(*) into owner_count from public.profiles where role = 'owner';
  insert into public.profiles (id, email, full_name, role)
  values (
    new.id,
    coalesce(new.email, ''),
    coalesce(new.raw_user_meta_data->>'full_name', split_part(coalesce(new.email, 'guest'), '@', 1)),
    case when owner_count = 0 then 'owner'::public.staff_role else null end
  );
  return new;
end;
$$;

drop trigger if exists on_auth_user_created on auth.users;
create trigger on_auth_user_created
  after insert on auth.users
  for each row execute function public.handle_new_user();

create or replace function public.is_staff()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.profiles
    where id = auth.uid() and role in ('owner', 'manager')
  );
$$;

create or replace function public.is_owner()
returns boolean
language sql
stable
security definer
set search_path = public
as $$
  select exists (
    select 1 from public.profiles
    where id = auth.uid() and role = 'owner'
  );
$$;

-- ---------------------------------------------------------------------------
-- Row Level Security
-- ---------------------------------------------------------------------------
alter table public.profiles enable row level security;
alter table public.categories enable row level security;
alter table public.dishes enable row level security;
alter table public.offers enable row level security;
alter table public.restaurant_settings enable row level security;
alter table public.orders enable row level security;
alter table public.order_items enable row level security;
alter table public.reviews enable row level security;
alter table public.media enable row level security;

drop policy if exists "profiles self read" on public.profiles;
create policy "profiles self read" on public.profiles
  for select using (id = auth.uid() or public.is_staff());

drop policy if exists "profiles owner manage" on public.profiles;
create policy "profiles owner manage" on public.profiles
  for update using (public.is_owner()) with check (public.is_owner());

drop policy if exists "categories public read" on public.categories;
create policy "categories public read" on public.categories
  for select using (is_enabled = true or public.is_staff());

drop policy if exists "categories staff write" on public.categories;
create policy "categories staff write" on public.categories
  for all using (public.is_staff()) with check (public.is_staff());

drop policy if exists "dishes public read" on public.dishes;
create policy "dishes public read" on public.dishes
  for select using (is_enabled = true or public.is_staff());

drop policy if exists "dishes staff write" on public.dishes;
create policy "dishes staff write" on public.dishes
  for all using (public.is_staff()) with check (public.is_staff());

drop policy if exists "offers public read" on public.offers;
create policy "offers public read" on public.offers
  for select using (is_enabled = true or public.is_staff());

drop policy if exists "offers staff write" on public.offers;
create policy "offers staff write" on public.offers
  for all using (public.is_staff()) with check (public.is_staff());

drop policy if exists "settings public read" on public.restaurant_settings;
create policy "settings public read" on public.restaurant_settings
  for select using (true);

drop policy if exists "settings staff write" on public.restaurant_settings;
create policy "settings staff write" on public.restaurant_settings
  for update using (public.is_staff()) with check (public.is_staff());

drop policy if exists "orders public insert" on public.orders;
create policy "orders public insert" on public.orders
  for insert with check (true);

drop policy if exists "orders staff read" on public.orders;
create policy "orders staff read" on public.orders
  for select using (public.is_staff());

drop policy if exists "orders staff update" on public.orders;
create policy "orders staff update" on public.orders
  for update using (public.is_staff()) with check (public.is_staff());

drop policy if exists "order items public insert" on public.order_items;
create policy "order items public insert" on public.order_items
  for insert with check (true);

drop policy if exists "order items staff read" on public.order_items;
create policy "order items staff read" on public.order_items
  for select using (public.is_staff());

drop policy if exists "reviews public read" on public.reviews;
create policy "reviews public read" on public.reviews
  for select using (is_visible = true or public.is_staff());

drop policy if exists "reviews public insert" on public.reviews;
create policy "reviews public insert" on public.reviews
  for insert with check (true);

drop policy if exists "reviews staff write" on public.reviews;
create policy "reviews staff write" on public.reviews
  for all using (public.is_staff()) with check (public.is_staff());

drop policy if exists "media public read" on public.media;
create policy "media public read" on public.media
  for select using (true);

drop policy if exists "media staff write" on public.media;
create policy "media staff write" on public.media
  for all using (public.is_staff()) with check (public.is_staff());

-- ---------------------------------------------------------------------------
-- Realtime
-- ---------------------------------------------------------------------------
alter table public.dishes replica identity full;
alter table public.categories replica identity full;
alter table public.offers replica identity full;
alter table public.restaurant_settings replica identity full;
alter table public.orders replica identity full;
alter table public.reviews replica identity full;

do $$
begin
  begin
    alter publication supabase_realtime add table public.dishes;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.categories;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.offers;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.restaurant_settings;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.orders;
  exception when duplicate_object then null;
  end;
  begin
    alter publication supabase_realtime add table public.reviews;
  exception when duplicate_object then null;
  end;
end $$;

-- ---------------------------------------------------------------------------
-- Storage
-- ---------------------------------------------------------------------------
insert into storage.buckets (id, name, public)
values ('media', 'media', true)
on conflict (id) do update set public = true;

drop policy if exists "media public read" on storage.objects;
create policy "media public read" on storage.objects
  for select using (bucket_id = 'media');

drop policy if exists "media staff write" on storage.objects;
create policy "media staff write" on storage.objects
  for insert to authenticated
  with check (bucket_id = 'media' and public.is_staff());

drop policy if exists "media staff update" on storage.objects;
create policy "media staff update" on storage.objects
  for update to authenticated
  using (bucket_id = 'media' and public.is_staff())
  with check (bucket_id = 'media' and public.is_staff());

drop policy if exists "media staff delete" on storage.objects;
create policy "media staff delete" on storage.objects
  for delete to authenticated
  using (bucket_id = 'media' and public.is_staff());

-- ---------------------------------------------------------------------------
-- Seed restaurant + categories (safe to re-run)
-- ---------------------------------------------------------------------------
insert into public.restaurant_settings (id, name, description, phone, email, address)
values (
  1,
  'OPEN CAFE',
  'A sunlit neighbourhood café for slow mornings, shared tables, and food made with care.',
  '+91 98765 43210',
  'hello@opencafe.example',
  '14 Park Street, Bandra West, Mumbai'
)
on conflict (id) do nothing;

insert into public.categories (name, slug, description, sort_order)
values
  ('Starters', 'starters', 'Small plates to open the table.', 1),
  ('Main Course', 'main-course', 'Hearty plates from the kitchen.', 2),
  ('Pizza', 'pizza', 'Wood-fired, thin and generous.', 3),
  ('Burger', 'burger', 'Stacked, toasted, unforgettable.', 4),
  ('Pasta', 'pasta', 'Silky sauces, handmade comfort.', 5),
  ('Rice & Biryani', 'rice-biryani', 'Fragrant rice, slow spice.', 6),
  ('Desserts', 'desserts', 'A last sweet pause.', 7),
  ('Beverages', 'beverages', 'Coffee, tea, and cold pours.', 8)
on conflict (slug) do nothing;
