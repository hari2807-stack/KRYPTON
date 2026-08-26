-- Optional sample menu, offers, and a review.
-- Run after schema.sql. Safe-ish to re-run: uses stable slugs.

insert into public.dishes (
  category_id, name, slug, description, price, is_veg, ingredients,
  spice_level, prep_time_minutes, calories, is_bestseller, is_new, image_url
)
select c.id, v.name, v.slug, v.description, v.price, v.is_veg, v.ingredients,
       v.spice_level, v.prep_time_minutes, v.calories, v.is_bestseller, v.is_new, v.image_url
from public.categories c
join (values
  ('starters', 'Paneer Tikka', 'paneer-tikka',
   'Charred cottage cheese with smoked paprika yogurt and mint chutney.',
   249, true, array['paneer','yogurt','paprika','mint'], 2, 18, 320, true, false,
   'https://images.unsplash.com/photo-1567188040759-fb8a883dc6d8?auto=format&fit=crop&w=1200&q=80'),
  ('starters', 'Truffle Mushroom Bruschetta', 'truffle-bruschetta',
   'Sourdough, wild mushrooms, thyme butter and a whisper of truffle.',
   279, true, array['sourdough','mushroom','thyme','truffle oil'], 0, 12, 280, false, true,
   'https://images.unsplash.com/photo-1506280754576-f6fa8a873550?auto=format&fit=crop&w=1200&q=80'),
  ('main-course', 'Herb Roast Chicken', 'herb-roast-chicken',
   'Slow-roasted chicken, lemon pan juices, and buttered garden vegetables.',
   449, false, array['chicken','lemon','herbs','butter'], 1, 28, 540, true, false,
   'https://images.unsplash.com/photo-1532550907401-a532c00947da?auto=format&fit=crop&w=1200&q=80'),
  ('pizza', 'Margherita Classica', 'margherita-classica',
   'San Marzano tomato, fior di latte, basil, extra virgin olive oil.',
   399, true, array['tomato','mozzarella','basil'], 0, 16, 610, true, false,
   'https://images.unsplash.com/photo-1574071318508-1cdbab80d002?auto=format&fit=crop&w=1200&q=80'),
  ('burger', 'OPEN CAFE Smash', 'open-cafe-smash',
   'Double smash patty, caramelised onion, aged cheddar, house sauce.',
   379, false, array['beef','cheddar','onion','brioche'], 1, 16, 780, true, false,
   'https://images.unsplash.com/photo-1568901346375-23c9450c58cd?auto=format&fit=crop&w=1200&q=80'),
  ('pasta', 'Saffron Tagliatelle', 'saffron-tagliatelle',
   'Ribbon pasta, saffron cream, roasted pumpkin and toasted pine nuts.',
   429, true, array['tagliatelle','saffron','pumpkin','pine nuts'], 0, 20, 690, false, true,
   'https://images.unsplash.com/photo-1621996346565-e3dbc646d9a9?auto=format&fit=crop&w=1200&q=80'),
  ('rice-biryani', 'Dum Hyderabadi Biryani', 'dum-hyderabadi-biryani',
   'Layered basmati, slow spice, saffron milk, and a sealed pastry lid.',
   459, false, array['basmati','spice','saffron','yogurt'], 2, 32, 720, true, false,
   'https://images.unsplash.com/photo-1589302168068-964664d93dc0?auto=format&fit=crop&w=1200&q=80'),
  ('desserts', 'Dark Chocolate Fondant', 'dark-chocolate-fondant',
   'Warm fondant, molten centre, vanilla bean ice cream.',
   249, true, array['chocolate','butter','vanilla'], 0, 14, 430, false, false,
   'https://images.unsplash.com/photo-1606313564200-e75d5e30476c?auto=format&fit=crop&w=1200&q=80'),
  ('beverages', 'Single Origin Pour Over', 'single-origin-pour-over',
   'Rotating estate coffee, poured to order, served with a tasting card.',
   189, true, array['coffee','filtered water'], 0, 6, 5, true, false,
   'https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=1200&q=80')
) as v(slug_cat, name, slug, description, price, is_veg, ingredients, spice_level, prep_time_minutes, calories, is_bestseller, is_new, image_url)
  on c.slug = v.slug_cat
on conflict (slug) do nothing;

insert into public.offers (title, description, discount_percent, starts_at, ends_at, is_enabled, image_url)
select * from (values
  ('Morning Light Menu', 'Any pour-over with a pastry before 11am.', 20::numeric,
   now() - interval '2 days', now() + interval '40 days', true,
   'https://images.unsplash.com/photo-1495474472287-4d71bcdd2085?auto=format&fit=crop&w=1200&q=80'),
  ('Table for Two', 'Shared mains on weekday evenings.', 15::numeric,
   now() - interval '1 day', now() + interval '20 days', true,
   'https://images.unsplash.com/photo-1414235077428-338989a2e8c0?auto=format&fit=crop&w=1200&q=80')
) as o(title, description, discount_percent, starts_at, ends_at, is_enabled, image_url)
where not exists (select 1 from public.offers x where x.title = o.title);

insert into public.reviews (customer_name, rating, comment, is_visible)
select * from (values
  ('Aanya M.', 5, 'Felt like walking into a film set of a café — and the paneer tikka kept the promise.', true),
  ('Rohit S.', 4, 'Beautiful room, unhurried service, coffee that actually tastes like the origin card.', true)
) as r(customer_name, rating, comment, is_visible)
where not exists (select 1 from public.reviews);
