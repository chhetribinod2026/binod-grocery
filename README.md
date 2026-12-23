# Chhetri_issu Supermarket / Grocery App

Standalone Streamlit app, separate from the Subscription app:
own repo, own link, own data. English UI, mobile-first.

## Links (after deploy)

- Shop (customer, no login): `https://<app>.streamlit.app/?embed=true`
- Admin: same link, tap **🔐 Admin** (or `?admin=1&embed=true`).
  First time only: create admin username + password. Remember it —
  it is stored hashed and never shown again.

## What it does

- Customer: browse/search products by category, cart with +/−,
  checkout (name, phone, address, Delivery/Pickup, note),
  order ID `ORD-1001…`, check status with Order ID + phone.
- Admin: dashboard (today orders, pending, delivered, sales),
  orders with status Pending → Confirmed → Packed → Delivered /
  Cancelled, paid/pending per order, WhatsApp customer button,
  products add/edit/delete/hide, delivery charge, minimum order,
  shop name/phone, currency.
- Stock decreases **once when an order is Confirmed**; cancelling a
  confirmed order puts the stock back.
- First run seeds starter grocery products (QAR prices) so the shop
  does not open empty — admin edits or deletes them in Products.
  They are never re-seeded over a saved shop.
- No online payment yet: customer orders, shop confirms and collects
  payment outside the app, admin records Paid amount.

## Data / secrets (important)

Set these in Streamlit Cloud → app Settings → Secrets **before**
creating the admin or adding real products, otherwise data is lost
on restart (local JSON fallback is for testing only):

```toml
SUPABASE_URL = "https://<project>.supabase.co"
SUPABASE_KEY = "<service_role key>"
```

Run this ONCE in Supabase → SQL Editor (same Supabase project as the
POS/Subscription apps is fine — this is a separate table, their data
is not touched):

```sql
create table if not exists public.grocery_app_state (
  id text primary key,
  payload jsonb not null,
  updated_at timestamptz default now()
);
alter table public.grocery_app_state enable row level security;
```

`DATABASE_URL` (Postgres) also works instead of the Supabase pair.
Keep secret values out of chat and out of GitHub.

## Run locally

```bash
pip install -r requirements.txt
streamlit run app.py
```
