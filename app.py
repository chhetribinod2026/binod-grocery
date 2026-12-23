"""Chhetri_issu Supermarket / Grocery app (Streamlit, single file).

Standalone app, separate from Binod's Subscription app: own repo,
own link, own data. English UI, mobile-first, green design like his
other apps.

Storage: whole app state is one JSON payload (same pattern as the
Subscription app). On Streamlit Cloud, if SUPABASE_URL + SUPABASE_KEY
secrets are present, the payload lives in a dedicated Supabase table
`grocery_app_state` (row id `grocery_v1`) — create it once with the
SQL in README.md. DATABASE_URL (Postgres) also works. With no
secrets, a local JSON file `grocery_state.json` next to app.py is
used (local testing only; Streamlit Cloud's filesystem is not
durable, so set the secrets there).

Stock rule: stock decreases ONCE when an order is first Confirmed
(not on Pending, not again on Packed/Delivered). If a confirmed
order is Cancelled, its stock is put back.
"""
import hashlib
import hmac
import html as _html
import json
import os
import re
import secrets as _secrets
from datetime import datetime, date, timedelta, time as dtime

try:
    import streamlit as st
except Exception:  # logic tests run without Streamlit installed
    st = None

ROW_ID = "grocery_v1"
TABLE = "grocery_app_state"
APP_NAME = "Grocery App"

CATEGORIES = ["Vegetables", "Fruits", "Dairy & Eggs", "Meat & Fish",
              "Bakery", "Rice & Grains", "Spices", "Frozen", "Drinks",
              "Snacks", "Personal Care", "Baby", "Cleaning",
              "Household", "Other"]
CATEGORY_ICONS = {"Vegetables": "🥦", "Fruits": "🍎",
                  "Dairy & Eggs": "🥛", "Meat & Fish": "🍗",
                  "Bakery": "🍞", "Rice & Grains": "🍚",
                  "Spices": "🌶️", "Frozen": "🧊", "Drinks": "🥤",
                  "Snacks": "🍪", "Personal Care": "🧴", "Baby": "🍼",
                  "Cleaning": "🧹", "Household": "🧼", "Other": "🛒"}
CATEGORY_ALIASES = {"Dairy": "Dairy & Eggs", "Meat": "Meat & Fish",
                    "Grocery": "Rice & Grains"}

# Real photos (Unsplash). Saved products with no image_url fall back
# to a photo by product name, then by category, then emoji (onerror).
_U = "https://images.unsplash.com/photo-%s?auto=format&fit=crop&w=600&q=70"
PRODUCT_PHOTOS = {
    "Tomato": _U % "1546094096-0df4bcaaa337",
    "Onion": _U % "1518977956812-cd3dbadaaf31",
    "Potato": _U % "1518977676601-b53f82aba655",
    "Banana": _U % "1571771894821-ce9b6c11b08e",
    "Apple": _U % "1568702846914-96b305d2aaeb",
    "Milk 1L": _U % "1550583724-b2692b85b150",
    "Eggs (12 pcs)": _U % "1582722872445-44dc5f8e3c8f",
    "Chicken": _U % "1587593810167-a84920ea0781",
    "Rice 5kg": _U % "1586201375761-83865001e31c",
    "Cooking Oil 1.5L": _U % "1474979266404-7eaacbcd87c5",
    "Sugar 1kg": _U % "1581441363689-1790c9a58d0d",
    "Tea 250g": _U % "1544787219-7f47ccb76574",
    "Coca-Cola 1L": _U % "1554866585-cd94860890b7",
    "Biscuits": _U % "1499636136210-6f4ee915583e",
    "Instant Noodles": _U % "1585032226651-759b368d7246",
    "Soap": _U % "1600857544200-b2f666a9a2ec",
    "Washing Powder 1kg": _U % "1610557892470-55d9e80c0bce",
}
CATEGORY_PHOTOS = {
    "Vegetables": _U % "1540420773420-3366772f4999",
    "Fruits": _U % "1490474418585-ba9bad8fd0ea",
    "Dairy & Eggs": _U % "1550583724-b2692b85b150",
    "Meat & Fish": _U % "1607623814075-e51df1bdc82f",
    "Bakery": _U % "1509440159596-0249088772ff",
    "Rice & Grains": _U % "1586201375761-83865001e31c",
    "Spices": _U % "1596040033229-a9821ebd058d",
    "Frozen": _U % "1563805042-7684c019e1cb",
    "Drinks": _U % "1600271886742-f049cd451bba",
    "Snacks": _U % "1566478989037-eec170784d0b",
    "Personal Care": _U % "1556228720-195a672e8a03",
    "Baby": _U % "1519689680058-324335c77eba",
    "Cleaning": _U % "1584820927498-cfe5211fd8bf",
    "Household": _U % "1584589167171-541ce45f1eea",
    "Other": _U % "1542838132-92c53300491e",
    "All": _U % "1542838132-92c53300491e",
    "Offers": _U % "1607083206869-4c7672e72a8a",
    "Popular": _U % "1488459716781-31db52582fe9",
    "Favourites": _U % "1490474418585-ba9bad8fd0ea",
}
# Vibrant soft gradient per folder (deep teal + warm orange family).
CATEGORY_GRADIENTS = {
    "All": ("#0f766e", "#14b8a6"), "Offers": ("#ea580c", "#f59e0b"),
    "Popular": ("#d97706", "#facc15"),
    "Favourites": ("#db2777", "#fb7185"),
    "Vegetables": ("#15803d", "#4ade80"),
    "Fruits": ("#ea580c", "#fb923c"),
    "Dairy & Eggs": ("#0284c7", "#38bdf8"),
    "Meat & Fish": ("#b91c1c", "#f87171"),
    "Bakery": ("#b45309", "#fbbf24"),
    "Rice & Grains": ("#a16207", "#eab308"),
    "Spices": ("#c2410c", "#ef4444"),
    "Frozen": ("#0369a1", "#67e8f9"),
    "Drinks": ("#7c3aed", "#c084fc"),
    "Snacks": ("#db2777", "#f472b6"),
    "Personal Care": ("#0d9488", "#5eead4"),
    "Baby": ("#2563eb", "#93c5fd"),
    "Cleaning": ("#0891b2", "#22d3ee"),
    "Household": ("#475569", "#94a3b8"),
    "Other": ("#0f766e", "#2dd4bf"),
}


def product_photo(product):
    """Admin image first, then starter-name photo, then category."""
    url = (product.get("image_url") or "").strip()
    if url:
        return url
    if product.get("name") in PRODUCT_PHOTOS:
        return PRODUCT_PHOTOS[product["name"]]
    return CATEGORY_PHOTOS.get(
        normalize_category(product.get("category")), "")
DEFAULT_TIME_SLOTS = ["9-11 AM", "11 AM-1 PM", "1-3 PM", "3-5 PM",
                      "5-7 PM", "7-9 PM"]
SORT_OPTIONS = ["Featured", "Name A-Z", "Price: low to high",
                "Price: high to low"]


def normalize_category(category):
    c = (category or "Other").strip()
    c = CATEGORY_ALIASES.get(c, c)
    return c if c in CATEGORIES else "Other"
UNITS = ["kg", "piece", "litre", "pack", "dozen", "box"]
ORDER_STATUSES = ["Pending", "Confirmed", "Packed",
                  "Out for delivery", "Delivered", "Cancelled"]
DEFAULT_BRANCH_ID = "BR-001"
ADMIN_PERMISSIONS = ["Billing", "Orders", "Products", "Stock",
                     "Inventory", "Reports", "Settings"]


# ---------------------------------------------------------------- state
def starter_products():
    """Small starter shelf so the shop does not open empty.
    Prices in QAR, all editable/deletable by admin."""
    rows = [
        ("Tomato", "Vegetables", 5, "kg", 50),
        ("Onion", "Vegetables", 4, "kg", 50),
        ("Potato", "Vegetables", 4, "kg", 50),
        ("Banana", "Fruits", 6, "kg", 30),
        ("Apple", "Fruits", 10, "kg", 30),
        ("Milk 1L", "Dairy & Eggs", 7, "litre", 40),
        ("Eggs (12 pcs)", "Dairy & Eggs", 14, "dozen", 30),
        ("Chicken", "Meat & Fish", 18, "kg", 25),
        ("Rice 5kg", "Rice & Grains", 25, "pack", 20),
        ("Cooking Oil 1.5L", "Other", 16, "pack", 20),
        ("Sugar 1kg", "Rice & Grains", 5, "pack", 30),
        ("Tea 250g", "Drinks", 12, "pack", 20),
        ("Coca-Cola 1L", "Drinks", 5, "litre", 40),
        ("Biscuits", "Snacks", 3, "pack", 60),
        ("Instant Noodles", "Snacks", 2, "pack", 80),
        ("Soap", "Personal Care", 4, "piece", 40),
        ("Washing Powder 1kg", "Cleaning", 14, "pack", 20),
    ]
    return [{"id": "PRD-%03d" % (i + 1), "name": n, "category": c,
             "price": float(p), "unit": u, "stock": float(s),
             "image_url": "", "hidden": False, "starter": True,
             "offer_price": 0.0, "featured": n in (
                 "Tomato", "Banana", "Milk 1L", "Eggs (12 pcs)",
                 "Chicken"), "expiry_date": "", "supplier": "",
             "manual_out": False, "cost_price": 0.0,
             "branch_stock": {DEFAULT_BRANCH_ID: float(s)}}
            for i, (n, c, p, u, s) in enumerate(rows)]


def empty_state():
    return {
        "settings": {
            "shop_name": "Chhetri_issu Supermarket",
            "shop_phone": "",
            "currency": "QAR",
            "delivery_charge": 10.0,
            "min_order": 0.0,
            "admin_username": "",
            "admin_salt": "",
            "admin_hash": "",
            "time_slots": list(DEFAULT_TIME_SLOTS),
            "open_time": "08:00",
            "close_time": "22:00",
            "low_stock_threshold": 5.0,
            "free_delivery_above": 0.0,
            "bank_name": "",
            "bank_account": "",
            "bank_iban": "",
        },
        "counters": {"order": 1001, "product": 100, "bill": 1001,
                     "branch": 2, "sub_admin": 1},
        "branches": [{"id": DEFAULT_BRANCH_ID, "name": "Main Branch",
                      "address": "", "phone": "", "open_time": "",
                      "close_time": "", "delivery_charge": None,
                      "min_order": None, "active": True}],
        "sub_admins": [],
        "login_log": [],
        "products": starter_products(),
        "orders": [],
        "bills": [],
        "stock_ledger": [],
        "notify_requests": [],
        "coupons": [],
    }


def _now():
    return datetime.now().isoformat(timespec="seconds")


def money(state, amount):
    cur = state["settings"].get("currency") or "QAR"
    return "%s %s" % (cur, ("%.2f" % float(amount)).rstrip("0")
                      .rstrip("."))


def get_time_slots(state):
    slots = state["settings"].get("time_slots") or DEFAULT_TIME_SLOTS
    out = [str(x).strip() for x in slots if str(x).strip()]
    return out or list(DEFAULT_TIME_SLOTS)


def _parse_hm(value, fallback):
    try:
        h, m = str(value).split(":")[:2]
        return dtime(int(h), int(m))
    except Exception:
        return fallback


def shop_is_open(state, now=None):
    now = now or datetime.now()
    open_t = _parse_hm(state["settings"].get("open_time"), dtime(8, 0))
    close_t = _parse_hm(state["settings"].get("close_time"),
                        dtime(22, 0))
    t = now.time()
    if open_t <= close_t:
        return open_t <= t < close_t
    return t >= open_t or t < close_t  # overnight shop


# ------------------------------------------------------------ branches
def branch_list(state, active_only=False):
    rows = state.get("branches") or []
    if active_only:
        rows = [b for b in rows if b.get("active", True)]
    return rows


def find_branch(state, branch_id):
    for b in branch_list(state):
        if b["id"] == branch_id:
            return b
    return None


def default_branch(state):
    rows = branch_list(state, active_only=True) or branch_list(state)
    return rows[0] if rows else {"id": DEFAULT_BRANCH_ID,
                                 "name": "Main Branch"}


def resolve_branch_id(state, branch_id=""):
    if branch_id and find_branch(state, branch_id):
        return branch_id
    return default_branch(state)["id"]


def branch_name(state, branch_id):
    b = find_branch(state, branch_id or "")
    return b["name"] if b else "Main Branch"


def create_branch(state, name, address="", phone="", open_time="",
                  close_time="", delivery_charge=None, min_order=None):
    name = (name or "").strip()
    if not name:
        raise ValueError("Branch name is needed.")
    if any(b["name"].lower() == name.lower()
           for b in branch_list(state)):
        raise ValueError("Branch already exists.")
    n = state["counters"].get("branch", 2)
    state["counters"]["branch"] = n + 1
    branch = {"id": "BR-%03d" % n, "name": name,
              "address": (address or "").strip(),
              "phone": (phone or "").strip(),
              "open_time": open_time or "", "close_time": close_time or "",
              "delivery_charge": delivery_charge,
              "min_order": min_order, "active": True}
    state.setdefault("branches", []).append(branch)
    for prod in state["products"]:
        prod.setdefault("branch_stock", {}).setdefault(branch["id"], 0.0)
    return branch


def update_branch(state, branch_id, **fields):
    b = find_branch(state, branch_id)
    if not b:
        raise ValueError("Branch not found.")
    for k in ("name", "address", "phone", "open_time", "close_time",
              "delivery_charge", "min_order", "active"):
        if k in fields:
            b[k] = fields[k]
    return b


def branch_setting(state, branch_id, key):
    """Branch value if set, else global setting."""
    b = find_branch(state, branch_id or "")
    if b and b.get(key) not in (None, ""):
        return b[key]
    return state["settings"].get(key)


def product_branch_stock(product, branch_id=None):
    if not branch_id or branch_id == "All":
        return float(product.get("stock") or 0)
    stock_map = product.get("branch_stock") or {}
    if branch_id in stock_map:
        return float(stock_map.get(branch_id) or 0)
    return float(product.get("stock") or 0) \
        if branch_id == DEFAULT_BRANCH_ID else 0.0


def _sync_product_stock(product):
    stock_map = product.get("branch_stock") or {}
    if stock_map:
        product["stock"] = round(
            sum(float(v or 0) for v in stock_map.values()), 2)
    return product


def set_branch_stock(state, product, branch_id, qty):
    branch_id = resolve_branch_id(state, branch_id)
    product.setdefault("branch_stock", {})[branch_id] = max(
        0.0, float(qty))
    return _sync_product_stock(product)


def add_branch_stock(state, product, branch_id, delta):
    branch_id = resolve_branch_id(state, branch_id)
    current = product_branch_stock(product, branch_id)
    return set_branch_stock(state, product, branch_id,
                            current + float(delta))


def branch_summary(state):
    out = []
    for b in branch_list(state):
        orders = [o for o in state["orders"]
                  if o.get("branch_id", DEFAULT_BRANCH_ID) == b["id"]]
        bills = [x for x in state.get("bills", [])
                 if x.get("branch_id", DEFAULT_BRANCH_ID) == b["id"]
                 and x["status"] != "Void"]
        out.append({"id": b["id"], "name": b["name"],
                    "orders": len(orders),
                    "pending": sum(1 for o in orders
                                   if o["status"] == "Pending"),
                    "sales": round(sum(o["total"] for o in orders
                                       if o["status"] != "Cancelled")
                                   + sum(x["total"] for x in bills), 2),
                    "stock_units": round(sum(
                        product_branch_stock(p, b["id"])
                        for p in state["products"]
                        if not p.get("hidden")), 2)})
    return out


def effective_price(product):
    price = float(product.get("price") or 0)
    offer = float(product.get("offer_price") or 0)
    return offer if 0 < offer < price else price


def category_counts(state):
    counts = {c: 0 for c in CATEGORIES}
    for p in state["products"]:
        if not p.get("hidden"):
            counts[normalize_category(p.get("category"))] += 1
    return counts


def low_stock_products(state, threshold=None, branch_id=None):
    if threshold is None:
        threshold = float(state["settings"].get(
            "low_stock_threshold") or 5)
    return [p for p in state["products"]
            if not p.get("hidden")
            and product_branch_stock(p, branch_id)
            <= float(threshold)]


def is_out_of_stock(product, branch_id=None):
    return bool(product.get("manual_out")) or \
        product_branch_stock(product, branch_id) <= 0


def out_of_stock_products(state, branch_id=None):
    return [p for p in state["products"]
            if not p.get("hidden") and is_out_of_stock(p, branch_id)]


def _ledger_entry(state, product, kind, qty_change, supplier="",
                  cost=0.0, reason="", ref="", when="",
                  branch_id=""):
    entry = {"id": "STK-%d" % (len(state.setdefault(
                 "stock_ledger", [])) + 1),
             "created_at": when or _now(),
             "product_id": product["id"],
             "product_name": product["name"], "kind": kind,
             "qty_change": float(qty_change),
             "branch_id": branch_id or DEFAULT_BRANCH_ID,
             "stock_after": product_branch_stock(
                 product, branch_id or None),
             "supplier": (supplier or "").strip(),
             "cost": float(cost or 0),
             "reason": (reason or "").strip(), "ref": ref}
    state["stock_ledger"].append(entry)
    return entry


def add_stock_purchase(state, product_id, qty, supplier="",
                       cost=0.0, when="", branch_id=""):
    """Stock in: purchase from supplier (qty added, cost recorded)."""
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    qty = float(qty)
    if qty <= 0:
        raise ValueError("Quantity must be more than 0.")
    branch_id = resolve_branch_id(state, branch_id)
    add_branch_stock(state, p, branch_id, qty)
    if float(cost or 0) > 0:
        p["cost_price"] = float(cost)
    if supplier:
        p["supplier"] = supplier.strip()
    if product_branch_stock(p, branch_id) > 0:
        p["manual_out"] = False
    return _ledger_entry(state, p, "Purchase", qty, supplier,
                         cost, "Stock purchase", "", when,
                         branch_id=branch_id)


def adjust_stock(state, product_id, qty_change, reason="",
                 branch_id=""):
    """Stock adjustment: qty_change can be + or - (damage, count…)."""
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    qty_change = float(qty_change)
    if qty_change == 0:
        raise ValueError("Adjustment quantity cannot be 0.")
    branch_id = resolve_branch_id(state, branch_id)
    add_branch_stock(state, p, branch_id, qty_change)
    return _ledger_entry(state, p, "Adjustment", qty_change,
                         reason=reason or "Manual adjustment",
                         branch_id=branch_id)


def set_manual_out(state, product_id, out=True):
    """Admin one-tap mark out of stock / back in stock."""
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    p["manual_out"] = bool(out)
    return p


def stock_history(state, product_id="", branch_id=""):
    rows = state.get("stock_ledger", [])
    if product_id:
        rows = [r for r in rows if r.get("product_id") == product_id]
    if branch_id and branch_id != "All":
        rows = [r for r in rows
                if r.get("branch_id", DEFAULT_BRANCH_ID) == branch_id]
    return list(reversed(rows))


def stock_value_report(state, branch_id=None):
    rows, total_cost, total_sale = [], 0.0, 0.0
    for p in state["products"]:
        stock = product_branch_stock(p, branch_id)
        cost = float(p.get("cost_price") or 0)
        sale = effective_price(p)
        rows.append({"product_id": p["id"], "name": p["name"],
                     "stock": stock, "unit": p["unit"],
                     "cost_price": cost, "sale_price": sale,
                     "value_cost": round(stock * cost, 2),
                     "value_sale": round(stock * sale, 2),
                     "out": is_out_of_stock(p, branch_id)})
        total_cost += stock * cost
        total_sale += stock * sale
    return {"rows": rows, "total_cost": round(total_cost, 2),
            "total_sale": round(total_sale, 2),
            "out_count": len(out_of_stock_products(state, branch_id)),
            "low_count": len(low_stock_products(
                state, branch_id=branch_id))}



def inventory_dashboard(state, today=None, branch_id=None):
    """Inventory aggregates for Admin -> Inventory dashboard."""
    today = today or date.today()
    today_s = today.isoformat()
    products = [x for x in state["products"] if not x.get("hidden")]
    rep = stock_value_report(
        state, None if branch_id == "All" else branch_id)
    units = round(sum(product_branch_stock(x, branch_id)
                      for x in products), 2)
    # category-wise
    cats = {}
    for x in products:
        cat = normalize_category(x.get("category"))
        stock = product_branch_stock(x, branch_id)
        c = cats.setdefault(cat, {"category": cat, "products": 0,
                                  "units": 0.0, "value_cost": 0.0,
                                  "value_sale": 0.0})
        c["products"] += 1
        c["units"] = round(c["units"] + stock, 2)
        c["value_cost"] = round(c["value_cost"] + stock * float(
            x.get("cost_price") or 0), 2)
        c["value_sale"] = round(c["value_sale"] + stock *
                                effective_price(x), 2)
    by_category = [cats[c] for c in CATEGORIES if c in cats]
    # sold qty per product (orders + bills, cancelled/void excluded)
    sold = {}
    for doc in list(state.get("orders", [])) + list(
            state.get("bills", [])):
        if doc.get("status") in ("Cancelled", "Void"):
            continue
        if branch_id and branch_id != "All" and doc.get(
                "branch_id", DEFAULT_BRANCH_ID) != branch_id:
            continue
        for line in doc.get("items", []):
            pid = line.get("product_id") or line.get("name")
            sold[pid] = sold.get(pid, 0.0) + float(line.get("qty") or 0)
    rows = []
    for x in products:
        stock = product_branch_stock(x, branch_id)
        rows.append({"product_id": x["id"], "name": x["name"],
                     "category": normalize_category(x.get("category")),
                     "stock": stock, "unit": x["unit"],
                     "cost_price": float(x.get("cost_price") or 0),
                     "sale_price": effective_price(x),
                     "value_cost": round(stock * float(
                         x.get("cost_price") or 0), 2),
                     "value_sale": round(stock * effective_price(x), 2),
                     "sold_qty": sold.get(x["id"], sold.get(x["name"], 0.0)),
                     "out": is_out_of_stock(x, branch_id),
                     "expiry_date": x.get("expiry_date", ""),
                     "supplier": x.get("supplier", "")})
    low = [x for x in low_stock_products(state, branch_id=branch_id)
           if not is_out_of_stock(x, branch_id)]
    near = near_expiry_products(state, days=30, today=today)
    # today's stock in/out from ledger
    in_today = out_today = 0.0
    for e in state.get("stock_ledger", []):
        if branch_id and branch_id != "All" and e.get(
                "branch_id", DEFAULT_BRANCH_ID) != branch_id:
            continue
        if str(e.get("created_at", ""))[:10] == today_s:
            q = float(e.get("qty_change") or 0)
            if q > 0:
                in_today += q
            else:
                out_today += -q
    dead = sorted([r for r in rows if r["sold_qty"] == 0
                   and r["stock"] > 0],
                  key=lambda r: -r["value_sale"])[:10]
    return {
        "total_products": len(products), "total_units": units,
        "value_cost": round(sum(r["value_cost"] for r in rows), 2),
        "value_sale": round(sum(r["value_sale"] for r in rows), 2),
        "low_count": len(low), "out_count": rep["out_count"],
        "near_expiry_count": len(near),
        "stock_in_today": round(in_today, 2),
        "stock_out_today": round(out_today, 2),
        "by_category": by_category, "rows": rows,
        "low_stock": low, "out_of_stock": out_of_stock_products(state, branch_id),
        "near_expiry": near,
        "top_value": sorted(rows, key=lambda r: -r["value_sale"])[:10],
        "dead_stock": dead,
        "recent_movements": stock_history(state, branch_id=branch_id or "")[:15],
    }


def inventory_csv(state, branch_id=None):
    """Inventory download: one row per product (Excel-ready CSV)."""
    import csv as _csv
    import io as _io
    buf = _io.StringIO()
    w = _csv.writer(buf)
    w.writerow(["Product", "Category", "Stock", "Unit", "Status",
                "Cost price", "Sale price", "Value (cost)",
                "Value (sale)", "Sold qty", "Expiry date", "Supplier"])
    for r in inventory_dashboard(state, branch_id=branch_id)["rows"]:
        w.writerow([r["name"], r["category"], r["stock"], r["unit"],
                    "Out of stock" if r["out"] else "In stock",
                    r["cost_price"], r["sale_price"], r["value_cost"],
                    r["value_sale"], r["sold_qty"], r["expiry_date"],
                    r["supplier"]])
    return buf.getvalue()


def add_notify_request(state, product_id, name, phone):
    """Customer 'Notify me' for an out-of-stock product."""
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    name, phone = (name or "").strip(), (phone or "").strip()
    if not name or not phone:
        raise ValueError("Name and phone are needed.")
    req = {"id": "NTF-%d" % (len(state.setdefault(
               "notify_requests", [])) + 1),
           "created_at": _now(), "product_id": product_id,
           "product_name": p["name"], "name": name, "phone": phone,
           "done": False}
    state["notify_requests"].append(req)
    return req


def near_expiry_products(state, days=7, today=None):
    today = today or date.today()
    out = []
    for p in state["products"]:
        exp = (p.get("expiry_date") or "").strip()
        if not exp or p.get("hidden"):
            continue
        try:
            exp_d = date.fromisoformat(exp[:10])
        except Exception:
            continue
        if today <= exp_d <= today + timedelta(days=days) \
                or exp_d < today:
            out.append(p)
    return out


def find_coupon(state, code):
    code = (code or "").strip().upper()
    for c in state.get("coupons", []):
        if c.get("code", "").upper() == code and c.get("active", True):
            return c
    return None


def add_coupon(state, code, kind, value, min_order=0.0):
    code = (code or "").strip().upper()
    if not code:
        raise ValueError("Coupon code is needed.")
    if any(c.get("code", "").upper() == code
           for c in state.get("coupons", [])):
        raise ValueError("Coupon code already exists.")
    coupon = {"code": code,
              "kind": "percent" if kind == "percent" else "fixed",
              "value": float(value), "min_order": float(min_order),
              "active": True}
    state.setdefault("coupons", []).append(coupon)
    return coupon


def coupon_discount(state, code, subtotal):
    c = find_coupon(state, code)
    if not c or subtotal < float(c.get("min_order") or 0):
        return 0.0
    if c["kind"] == "percent":
        disc = subtotal * float(c["value"]) / 100.0
    else:
        disc = float(c["value"])
    return round(min(disc, subtotal), 2)


def receipt_text(state, order):
    s = state["settings"]
    lines = [s.get("shop_name") or "Supermarket"]
    if s.get("shop_phone"):
        lines.append("Phone: " + s["shop_phone"])
    lines += [("%s: %s" % (
                 "Bill" if str(order["id"]).startswith("BILL")
                 else "Order", order["id"])),
             "Placed: %s" % str(order.get("created_at", ""))[:16]
             .replace("T", " "),
             "Customer: %s (%s)" % (order["customer_name"],
                                    order["phone"]),
             order["fulfilment"] + (
                 " · %s · %s" % (order.get("slot_date", ""),
                                 order.get("time_slot", ""))
                 if order.get("time_slot") else ""),
             "Branch: %s" % (order.get("branch_name")
                             or branch_name(
                                 state, order.get("branch_id", ""))),
             "-" * 32]
    for l in order["items"]:
        lines.append("%s x %s = %s" % (
            l["name"], "%g" % float(l["qty"]),
            money(state, l["total"])))
    lines += ["-" * 32,
              "Subtotal: %s" % money(state, order["subtotal"])]
    if order.get("discount"):
        label = order.get("coupon_code") or (
            "%g%%" % float(order["discount_percent"])
            if order.get("discount_percent") else "")
        lines.append("Discount (%s): -%s" % (
            label, money(state, order["discount"])))
    if order.get("delivery_charge"):
        lines.append("Delivery: %s" % money(
            state, order["delivery_charge"]))
    lines += ["TOTAL: %s" % money(state, order["total"])]
    if order.get("payment_method"):
        lines.append("Payment: %s" % order["payment_method"])
        if order["payment_method"] == "Bank transfer" \
                and not str(order["id"]).startswith("BILL"):
            lines.append(payment_instruction(state, order))
    lines.append("Paid: %s" % money(state, order.get("paid", 0)))
    if float(order.get("paid", 0)) > float(order["total"]):
        lines.append("Change: %s" % money(
            state, float(order["paid"]) - float(order["total"])))
    elif float(order.get("paid", 0)) < float(order["total"]):
        lines.append("Due: %s" % money(
            state, float(order["total"]) - float(order.get("paid", 0))))
    lines += ["Status: %s" % order["status"], "Thank you!"]
    return "\n".join(lines)


def _print_html(title, body_text):
    """80mm print-ready HTML; opening it opens the print dialog."""
    return ("<!DOCTYPE html><html><head><meta charset='utf-8'>"
            "<meta name='viewport' content='width=device-width,"
            "initial-scale=1'><title>%s</title><style>"
            "@page{size:80mm auto;margin:4mm}"
            "body{font-family:monospace;font-size:13px;width:72mm;"
            "margin:0 auto;color:#000}"
            "pre{white-space:pre-wrap;word-break:break-word;"
            "font-family:monospace;margin:0}"
            "</style></head><body><pre>%s</pre>"
            "<script>window.onload=function(){window.print();};"
            "</script></body></html>"
            % (_html.escape(title), _html.escape(body_text)))


def print_invoice_html(state, doc):
    """80mm bill/invoice for an order or a quick bill."""
    return _print_html("%s %s" % (
        state["settings"].get("shop_name") or "Supermarket",
        doc["id"]), receipt_text(state, doc))


def packing_slip_text(state, order):
    """Packing/kitchen slip: items + qty + address + slot, no prices."""
    s = state["settings"]
    lines = [s.get("shop_name") or "Supermarket",
             "PACKING SLIP", "Order: %s" % order["id"],
             "Placed: %s" % str(order.get("created_at", ""))[:16]
             .replace("T", " "),
             "Customer: %s (%s)" % (order["customer_name"],
                                    order["phone"]),
             order["fulfilment"] + (
                 " · %s · %s" % (order.get("slot_date", ""),
                                 order.get("time_slot", ""))
                 if order.get("time_slot") else "")]
    if order.get("address"):
        lines.append("Address: " + order["address"])
    lines.append("-" * 32)
    for l in order["items"]:
        lines.append("[ ] %s x %s %s" % (
            l["name"], "%g" % float(l["qty"]), l.get("unit", "")))
    if order.get("note"):
        lines += ["-" * 32, "Note: " + order["note"]]
    lines.append("Status: %s" % order["status"])
    return "\n".join(lines)


def print_packing_html(state, order):
    return _print_html("Packing %s" % order["id"],
                       packing_slip_text(state, order))


def sales_report(state, branch_id=""):
    by_day, by_cat, top, customers = {}, {}, {}, {}
    docs = [d for d in list(state["orders"])
            + list(state.get("bills", []))
            if not branch_id or branch_id == "All" or d.get(
                "branch_id", DEFAULT_BRANCH_ID) == branch_id]
    for o in docs:
        if o["status"] in ("Cancelled", "Void"):
            continue
        day = str(o.get("created_at", ""))[:10]
        d = by_day.setdefault(day, {"orders": 0, "sales": 0.0})
        d["orders"] += 1
        d["sales"] = round(d["sales"] + float(o["total"]), 2)
        for l in o["items"]:
            cat = normalize_category(l.get("category"))
            by_cat[cat] = round(by_cat.get(cat, 0)
                                + float(l["total"]), 2)
            t = top.setdefault(l["name"], {"qty": 0.0, "sales": 0.0})
            t["qty"] += float(l["qty"])
            t["sales"] = round(t["sales"] + float(l["total"]), 2)
        if o.get("phone"):
            key = _norm_phone(o["phone"]) or o["phone"]
            cu = customers.setdefault(key, {
                "name": o["customer_name"], "phone": o["phone"],
                "orders": 0, "spent": 0.0})
            cu["orders"] += 1
            cu["spent"] = round(cu["spent"] + float(o["total"]), 2)
    return {"by_day": by_day, "by_category": by_cat,
            "top_products": sorted(top.items(),
                                   key=lambda kv: -kv[1]["sales"]),
            "customers": sorted(customers.values(),
                                key=lambda c: -c["spent"])}


# ---------------------------------------------------------------- auth
def hash_password(password, salt=None):
    salt = salt or _secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode("utf-8"),
                                 bytes.fromhex(salt), 120_000)
    return salt, digest.hex()


def admin_exists(state):
    s = state["settings"]
    return bool(s.get("admin_username") and s.get("admin_hash"))


def create_admin(state, username, password):
    username = (username or "").strip()
    if not username or len(password or "") < 4:
        raise ValueError("Username and a password of 4+ characters "
                         "are needed.")
    if admin_exists(state):
        raise ValueError("Admin already exists.")
    salt, digest = hash_password(password)
    state["settings"].update(admin_username=username,
                             admin_salt=salt, admin_hash=digest)
    return True


def check_admin(state, username, password):
    s = state["settings"]
    if not admin_exists(state):
        return False
    if (username or "").strip().lower() != \
            s["admin_username"].strip().lower():
        return False
    _, digest = hash_password(password or "", s["admin_salt"])
    return hmac.compare_digest(digest, s["admin_hash"])


def change_admin_password(state, current, new):
    if not check_admin(state, state["settings"]["admin_username"],
                       current):
        raise ValueError("Current password is wrong.")
    if len(new or "") < 4:
        raise ValueError("New password must be 4+ characters.")
    salt, digest = hash_password(new)
    state["settings"].update(admin_salt=salt, admin_hash=digest)
    return True


# ---------------------------------------------------------- sub-admins
def create_sub_admin(state, username, password, branch_id,
                     permissions):
    username = (username or "").strip()
    if not username:
        raise ValueError("Username is needed.")
    if len(password or "") < 4:
        raise ValueError("Password must be 4+ characters.")
    if username.lower() == (state["settings"].get(
            "admin_username") or "").lower():
        raise ValueError("Username already used by main admin.")
    if any(u["username"].lower() == username.lower()
           for u in state.get("sub_admins", [])):
        raise ValueError("Username already exists.")
    branch_id = resolve_branch_id(state, branch_id)
    perms = [x for x in (permissions or []) if x in ADMIN_PERMISSIONS]
    salt, digest = hash_password(password)
    n = state["counters"].get("sub_admin", 1)
    state["counters"]["sub_admin"] = n + 1
    user = {"id": "SUB-%03d" % n, "username": username,
            "salt": salt, "hash": digest, "branch_id": branch_id,
            "permissions": perms, "active": True,
            "created_at": _now()}
    state.setdefault("sub_admins", []).append(user)
    return user


def update_sub_admin(state, sub_id, branch_id=None, permissions=None,
                     active=None, password=""):
    for u in state.get("sub_admins", []):
        if u["id"] == sub_id:
            if branch_id:
                u["branch_id"] = resolve_branch_id(state, branch_id)
            if permissions is not None:
                u["permissions"] = [x for x in permissions
                                    if x in ADMIN_PERMISSIONS]
            if active is not None:
                u["active"] = bool(active)
            if password:
                if len(password) < 4:
                    raise ValueError("Password must be 4+ characters.")
                u["salt"], u["hash"] = hash_password(password)
            return u
    raise ValueError("Sub-admin not found.")


def delete_sub_admin(state, sub_id):
    state["sub_admins"] = [u for u in state.get("sub_admins", [])
                           if u["id"] != sub_id]
    return True


def check_login(state, username, password):
    """Returns user dict for main/sub admin, else None."""
    if check_admin(state, username, password):
        return {"role": "main",
                "username": state["settings"]["admin_username"],
                "branch_id": "All",
                "permissions": list(ADMIN_PERMISSIONS)}
    for u in state.get("sub_admins", []):
        if not u.get("active", True):
            continue
        if u["username"].lower() != (username or "").strip().lower():
            continue
        _, digest = hash_password(password or "", u["salt"])
        if hmac.compare_digest(digest, u["hash"]):
            return {"role": "sub", "id": u["id"],
                    "username": u["username"],
                    "branch_id": u["branch_id"],
                    "permissions": list(u.get("permissions", []))}
    return None


def can_access(user, section):
    if not user:
        return False
    if user.get("role") == "main":
        return True
    return section in (user.get("permissions") or [])


def allowed_sections(user):
    return [x for x in ADMIN_PERMISSIONS if can_access(user, x)]


def record_login(state, user):
    entry = {"username": user["username"], "role": user["role"],
             "branch_id": user.get("branch_id", "All"),
             "branch_name": "All branches"
             if user.get("branch_id") == "All"
             else branch_name(state, user.get("branch_id")),
             "time": _now()}
    state.setdefault("login_log", []).append(entry)
    state["login_log"] = state["login_log"][-100:]
    return entry


# ------------------------------------------------------------- products
def find_product(state, product_id):
    for p in state["products"]:
        if p["id"] == product_id:
            return p
    return None


def visible_products(state, category="All", search="",
                     sort="Featured"):
    out = []
    q = (search or "").strip().lower()
    category = normalize_category(category) \
        if category != "All" else "All"
    for p in state["products"]:
        if p.get("hidden"):
            continue
        if category != "All" and \
                normalize_category(p.get("category")) != category:
            continue
        if q and q not in p["name"].lower():
            continue
        out.append(p)
    if sort == "Name A-Z":
        out.sort(key=lambda p: p["name"].lower())
    elif sort == "Price: low to high":
        out.sort(key=lambda p: effective_price(p))
    elif sort == "Price: high to low":
        out.sort(key=lambda p: -effective_price(p))
    else:  # Featured first, then name
        out.sort(key=lambda p: (not p.get("featured"),
                                p["name"].lower()))
    return out


def add_product(state, name, category, price, unit, stock,
                image_url="", offer_price=0.0, featured=False,
                expiry_date="", supplier="", cost_price=0.0,
                branch_id=""):
    name = (name or "").strip()
    if not name:
        raise ValueError("Product name is needed.")
    n = state["counters"]["product"]
    state["counters"]["product"] = n + 1
    p = {"id": "PRD-%03d" % n, "name": name,
         "category": normalize_category(category),
         "price": float(price), "unit": unit or "piece",
         "stock": float(stock), "image_url": (image_url or "").strip(),
         "hidden": False, "starter": False,
         "offer_price": float(offer_price or 0),
         "featured": bool(featured),
         "expiry_date": (expiry_date or "").strip(),
         "supplier": (supplier or "").strip(),
         "manual_out": False, "cost_price": float(cost_price or 0),
         "branch_stock": {resolve_branch_id(state, branch_id):
                          float(stock)}}
    state["products"].append(p)
    if float(stock or 0):
        _ledger_entry(state, p, "Opening stock", float(stock),
                      supplier, cost_price, "Product added",
                      branch_id=resolve_branch_id(state, branch_id))
    return p


def update_product(state, product_id, **fields):
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    for k in ("name", "unit", "image_url", "expiry_date", "supplier"):
        if k in fields:
            p[k] = str(fields[k] or "").strip()
    if "category" in fields:
        p["category"] = normalize_category(fields["category"])
    branch_id = resolve_branch_id(state, fields.get("branch_id", ""))
    old_stock = product_branch_stock(p, branch_id)
    for k in ("price", "offer_price", "cost_price"):
        if k in fields:
            p[k] = float(fields[k] or 0)
    if "stock" in fields:
        set_branch_stock(state, p, branch_id,
                         float(fields["stock"] or 0))
    for k in ("hidden", "featured", "manual_out"):
        if k in fields:
            p[k] = bool(fields[k])
    if "stock" in fields and product_branch_stock(
            p, branch_id) != old_stock:
        _ledger_entry(state, p, "Adjustment",
                      product_branch_stock(p, branch_id) - old_stock,
                      reason="Manual stock edit", branch_id=branch_id)
    p["starter"] = False
    return p


def delete_product(state, product_id):
    state["products"] = [p for p in state["products"]
                         if p["id"] != product_id]
    return True


def bulk_edit_products(state, category="All", price_percent=0.0,
                       stock_add=0.0, branch_id=""):
    """Admin bulk edit: % price change and/or stock add by category."""
    changed = 0
    for p in state["products"]:
        if category != "All" and normalize_category(
                p.get("category")) != normalize_category(category):
            continue
        if price_percent:
            p["price"] = round(float(p["price"])
                               * (1 + float(price_percent) / 100), 2)
            if float(p.get("offer_price") or 0):
                p["offer_price"] = round(
                    float(p["offer_price"])
                    * (1 + float(price_percent) / 100), 2)
        if stock_add:
            add_branch_stock(state, p, branch_id, float(stock_add))
            _ledger_entry(state, p, "Adjustment", float(stock_add),
                          reason="Bulk stock edit",
                          branch_id=resolve_branch_id(state, branch_id))
        p["starter"] = False
        changed += 1
    return changed


# ----------------------------------------------------------------- cart
def cart_lines(state, cart):
    """cart: {product_id: qty} -> priced lines (skips gone/hidden)."""
    lines = []
    for pid, qty in (cart or {}).items():
        p = find_product(state, pid)
        if not p or qty <= 0:
            continue
        price = effective_price(p)
        lines.append({"product_id": pid, "name": p["name"],
                      "category": normalize_category(
                          p.get("category")),
                      "unit": p["unit"], "price": price,
                      "old_price": float(p["price"]),
                      "qty": float(qty),
                      "total": round(price * qty, 2)})
    return lines


def cart_total(state, cart, fulfilment="Delivery", coupon_code="",
               branch_id=""):
    lines = cart_lines(state, cart)
    subtotal = round(sum(l["total"] for l in lines), 2)
    discount = coupon_discount(state, coupon_code, subtotal)
    free_above = float(state["settings"].get(
        "free_delivery_above") or 0)
    delivery = float(branch_setting(state, branch_id,
                                    "delivery_charge") or 0) \
        if (fulfilment == "Delivery" and lines) else 0.0
    if free_above and subtotal - discount >= free_above:
        delivery = 0.0
    return {"lines": lines, "subtotal": subtotal,
            "discount": discount,
            "coupon_code": (coupon_code or "").strip().upper()
            if discount else "",
            "delivery_charge": delivery,
            "total": round(subtotal - discount + delivery, 2)}


# --------------------------------------------------------------- orders
def place_order(state, cart, name, phone, address="",
                fulfilment="Delivery", note="", slot_date="",
                time_slot="", coupon_code="", now=None,
                payment_method="", branch_id=""):
    name = (name or "").strip()
    phone = (phone or "").strip()
    if not name or not phone:
        raise ValueError("Name and phone are needed.")
    if fulfilment not in ("Delivery", "Pickup"):
        fulfilment = "Delivery"
    if fulfilment == "Delivery" and not (address or "").strip():
        raise ValueError("Delivery address is needed.")
    options = payment_options(state, fulfilment)
    payment_method = (payment_method or options[0]).strip()
    if payment_method not in options:
        raise ValueError("Please choose a valid payment method.")
    slot_date = str(slot_date or "").strip()
    time_slot = (time_slot or "").strip()
    if time_slot and time_slot not in get_time_slots(state):
        raise ValueError("Please choose a valid time slot.")
    if slot_date:
        try:
            chosen = date.fromisoformat(slot_date[:10])
        except Exception:
            raise ValueError("Please choose a valid date.")
        today = (now or datetime.now()).date()
        if chosen < today:
            raise ValueError("Date cannot be in the past.")
        slot_date = chosen.isoformat()
    branch_id = resolve_branch_id(state, branch_id)
    calc = cart_total(state, cart, fulfilment, coupon_code, branch_id)
    if not calc["lines"]:
        raise ValueError("Cart is empty.")
    min_order = float(branch_setting(state, branch_id,
                                     "min_order") or 0)
    if calc["subtotal"] < min_order:
        raise ValueError("Minimum order is %s."
                         % money(state, min_order))
    for line in calc["lines"]:
        p = find_product(state, line["product_id"])
        if p and is_out_of_stock(p, branch_id):
            raise ValueError("%s is out of stock." % p["name"])
        if p and product_branch_stock(p, branch_id) < line["qty"]:
            raise ValueError("Only %s %s of %s in stock."
                             % (product_branch_stock(p, branch_id),
                                p["unit"], p["name"]))
    n = state["counters"]["order"]
    state["counters"]["order"] = n + 1
    order = {
        "id": "ORD-%d" % n, "created_at": _now(),
        "customer_name": name, "phone": phone,
        "address": (address or "").strip(),
        "fulfilment": fulfilment, "note": (note or "").strip(),
        "items": calc["lines"], "subtotal": calc["subtotal"],
        "discount": calc["discount"],
        "coupon_code": calc["coupon_code"],
        "slot_date": slot_date, "time_slot": time_slot,
        "delivery_charge": calc["delivery_charge"],
        "payment_method": payment_method,
        "branch_id": branch_id,
        "branch_name": branch_name(state, branch_id),
        "total": calc["total"], "paid": 0.0,
        "status": "Pending", "stock_deducted": False,
    }
    state["orders"].append(order)
    return order


def find_order(state, order_id):
    oid = (order_id or "").strip().upper()
    for o in state["orders"]:
        if o["id"] == oid:
            return o
    return None


def _norm_phone(phone):
    return re.sub(r"\D", "", phone or "")


def lookup_order(state, order_id, phone):
    """Customer status check: ID and phone must both match."""
    o = find_order(state, order_id)
    if not o:
        return None
    given, saved = _norm_phone(phone), _norm_phone(o["phone"])
    if not given or not (given == saved or
                         given.endswith(saved[-8:]) and len(saved) >= 8
                         or saved.endswith(given[-8:])
                         and len(given) >= 8):
        return None
    return o


def filter_orders(state, status="All", slot_date="",
                  time_slot="All", branch_id=""):
    out = []
    for o in reversed(state["orders"]):
        if branch_id and branch_id != "All" and o.get(
                "branch_id", DEFAULT_BRANCH_ID) != branch_id:
            continue
        if status != "All" and o["status"] != status:
            continue
        if slot_date and o.get("slot_date") != str(slot_date):
            continue
        if time_slot != "All" and o.get("time_slot") != time_slot:
            continue
        out.append(o)
    return out


def set_order_status(state, order_id, status):
    """Stock decreases once on first Confirmed; Cancelled puts it back."""
    o = find_order(state, order_id)
    if not o:
        raise ValueError("Order not found.")
    if status not in ORDER_STATUSES:
        raise ValueError("Unknown status.")
    if status in ("Confirmed", "Packed", "Out for delivery",
                  "Delivered") \
            and not o.get("stock_deducted"):
        for line in o["items"]:
            p = find_product(state, line["product_id"])
            if p:
                add_branch_stock(state, p, o.get("branch_id", ""),
                                 -line["qty"])
                _ledger_entry(state, p, "Order sale", -line["qty"],
                              reason="Order confirmed", ref=o["id"],
                              branch_id=o.get("branch_id", ""))
        o["stock_deducted"] = True
    if status == "Cancelled" and o.get("stock_deducted"):
        for line in o["items"]:
            p = find_product(state, line["product_id"])
            if p:
                add_branch_stock(state, p, o.get("branch_id", ""),
                                 line["qty"])
                _ledger_entry(state, p, "Order cancel", line["qty"],
                              reason="Order cancelled", ref=o["id"],
                              branch_id=o.get("branch_id", ""))
        o["stock_deducted"] = False
    o["status"] = status
    return o


def set_order_paid(state, order_id, paid):
    o = find_order(state, order_id)
    if not o:
        raise ValueError("Order not found.")
    o["paid"] = max(0.0, float(paid))
    return o


PAYMENT_METHODS = ["Cash", "Card", "Transfer"]


def bill_calc(state, cart, discount_percent=0.0, paid=0.0):
    lines = cart_lines(state, cart)
    subtotal = round(sum(l["total"] for l in lines), 2)
    pct = min(100.0, max(0.0, float(discount_percent or 0)))
    discount = round(subtotal * pct / 100.0, 2)
    total = round(subtotal - discount, 2)
    paid = max(0.0, float(paid or 0))
    return {"lines": lines, "subtotal": subtotal,
            "discount_percent": pct, "discount": discount,
            "total": total, "paid": paid,
            "change": round(max(0.0, paid - total), 2),
            "due": round(max(0.0, total - paid), 2)}


def create_bill(state, cart, customer_name="", phone="",
                discount_percent=0.0, payment_method="Cash",
                paid=0.0, branch_id=""):
    """POS-style walk-in bill: stock decreases, BILL-1001…"""
    calc = bill_calc(state, cart, discount_percent, paid)
    if not calc["lines"]:
        raise ValueError("Bill is empty. Add products first.")
    if payment_method not in PAYMENT_METHODS:
        payment_method = "Cash"
    branch_id = resolve_branch_id(state, branch_id)
    for line in calc["lines"]:
        p = find_product(state, line["product_id"])
        if p and is_out_of_stock(p, branch_id):
            raise ValueError("%s is out of stock." % p["name"])
        if p and product_branch_stock(p, branch_id) < line["qty"]:
            raise ValueError("Only %s %s of %s in stock."
                             % (product_branch_stock(p, branch_id),
                                p["unit"], p["name"]))
    state["counters"].setdefault("bill", 1001)
    n = state["counters"]["bill"]
    state["counters"]["bill"] = n + 1
    bill = {"id": "BILL-%d" % n, "created_at": _now(),
            "customer_name": (customer_name or "").strip()
            or "Walk-in customer",
            "phone": (phone or "").strip(), "address": "",
            "fulfilment": "Walk-in", "note": "",
            "items": calc["lines"], "subtotal": calc["subtotal"],
            "discount": calc["discount"],
            "discount_percent": calc["discount_percent"],
            "coupon_code": "", "slot_date": "", "time_slot": "",
            "delivery_charge": 0.0, "total": calc["total"],
            "paid": calc["paid"], "change": calc["change"],
            "due": calc["due"], "payment_method": payment_method,
            "status": "Paid" if calc["due"] <= 0 else "Due",
            "branch_id": branch_id,
            "branch_name": branch_name(state, branch_id),
            "stock_deducted": True}
    for line in calc["lines"]:
        p = find_product(state, line["product_id"])
        if p:
            add_branch_stock(state, p, branch_id, -line["qty"])
            _ledger_entry(state, p, "Bill sale", -line["qty"],
                          reason="Quick bill", ref=bill["id"],
                          branch_id=branch_id)
    state.setdefault("bills", []).append(bill)
    return bill


def find_bill(state, bill_id):
    bid = (bill_id or "").strip().upper()
    for b in state.get("bills", []):
        if b["id"] == bid:
            return b
    return None


def void_bill(state, bill_id):
    b = find_bill(state, bill_id)
    if not b:
        raise ValueError("Bill not found.")
    if b["status"] == "Void":
        return b
    if b.get("stock_deducted"):
        for line in b["items"]:
            p = find_product(state, line["product_id"])
            if p:
                add_branch_stock(state, p, b.get("branch_id", ""),
                                 line["qty"])
                _ledger_entry(state, p, "Bill void", line["qty"],
                              reason="Bill voided", ref=b["id"],
                              branch_id=b.get("branch_id", ""))
        b["stock_deducted"] = False
    b["status"] = "Void"
    return b


def dashboard_summary(state, today=None, branch_id=""):
    today = today or datetime.now().date().isoformat()
    orders = [o for o in state["orders"]
              if not branch_id or branch_id == "All" or o.get(
                  "branch_id", DEFAULT_BRANCH_ID) == branch_id]
    bills = [b for b in state.get("bills", [])
             if b["status"] != "Void"
             and (not branch_id or branch_id == "All" or b.get(
                 "branch_id", DEFAULT_BRANCH_ID) == branch_id)]
    live = [o for o in orders if o["status"] != "Cancelled"] + bills
    return {
        "today_bills": sum(1 for b in bills
                           if b["created_at"][:10] == today),
        "today_billing_total": round(sum(
            b["total"] for b in bills
            if b["created_at"][:10] == today), 2),
        "out_of_stock": len(out_of_stock_products(state, branch_id or None)),
        "notify_pending": sum(
            1 for r in state.get("notify_requests", [])
            if not r.get("done")),
        "today_orders": sum(1 for o in orders
                            if o["created_at"][:10] == today),
        "pending": sum(1 for o in orders if o["status"] == "Pending"),
        "delivered": sum(1 for o in orders
                         if o["status"] == "Delivered"),
        "sales_total": round(sum(o["total"] for o in live), 2),
        "collected": round(sum(o.get("paid", 0) for o in live), 2),
        "pending_amount": round(
            sum(max(0.0, o["total"] - o.get("paid", 0))
                for o in live), 2),
        "products": len(state["products"]),
        "low_stock": len(low_stock_products(state, branch_id=branch_id or None)),
        "near_expiry": len(near_expiry_products(state)),
        "today_slot_orders": sum(
            1 for o in orders if o.get("slot_date") == today),
    }


def whatsapp_link(phone, text=""):
    digits = _norm_phone(phone)
    if not digits:
        return ""
    from urllib.parse import quote
    return "https://wa.me/%s%s" % (
        digits, ("?text=" + quote(text)) if text else "")


# --------------------------------------------------------- online order
def bank_transfer_ready(state):
    """Transfer is offered only after admin fills bank details."""
    s = state["settings"]
    return bool((s.get("bank_account") or "").strip()
                or (s.get("bank_iban") or "").strip())


def payment_options(state, fulfilment="Delivery"):
    when = "delivery" if fulfilment == "Delivery" else "pickup"
    opts = ["Cash on " + when, "Card on " + when]
    if bank_transfer_ready(state):
        opts.append("Bank transfer")
    return opts


def payment_instruction(state, order):
    method = order.get("payment_method") or "Cash on delivery"
    total = money(state, order.get("total", 0))
    if method == "Bank transfer":
        s = state["settings"]
        bits = ["Please transfer %s to:" % total]
        if (s.get("bank_name") or "").strip():
            bits.append("Bank: " + s["bank_name"].strip())
        if (s.get("bank_account") or "").strip():
            bits.append("Account: " + s["bank_account"].strip())
        if (s.get("bank_iban") or "").strip():
            bits.append("IBAN: " + s["bank_iban"].strip())
        bits.append("Write your Order ID %s in the transfer note."
                    % order.get("id", ""))
        return "\n".join(bits)
    if method.startswith("Card"):
        return ("Pay %s by card when your order is %s."
                % (total, "delivered"
                   if order.get("fulfilment") == "Delivery"
                   else "picked up"))
    return ("Pay %s in Cash when your order is %s."
            % (total, "delivered"
               if order.get("fulfilment") == "Delivery"
               else "picked up"))


def payment_status(order):
    total = float(order.get("total", 0))
    paid = float(order.get("paid", 0))
    pending = round(max(0.0, total - paid), 2)
    if total > 0 and paid >= total:
        label = "Paid"
    elif paid > 0:
        label = "Partly paid"
    else:
        label = "Payment pending"
    return {"label": label, "paid": paid, "pending": pending,
            "total": total}


def pending_orders(state, branch_id=""):
    """Newest pending online orders first (admin new-order notice)."""
    return [o for o in reversed(state["orders"])
            if o["status"] == "Pending"
            and (not branch_id or branch_id == "All" or o.get(
                "branch_id", DEFAULT_BRANCH_ID) == branch_id)]


def order_whatsapp_text(state, order):
    lines = ["Hello %s, I placed an online order."
             % (state["settings"].get("shop_name") or "Supermarket"),
             "Order ID: %s" % order["id"],
             "Name: %s (%s)" % (order["customer_name"],
                                order["phone"])]
    for l in order["items"]:
        lines.append("- %s x %s = %s" % (
            l["name"], "%g" % float(l["qty"]),
            money(state, l["total"])))
    lines.append("Total: %s" % money(state, order["total"]))
    lines.append("%s: %s %s" % (order["fulfilment"],
                                order.get("slot_date", ""),
                                order.get("time_slot", "")))
    if order.get("address"):
        lines.append("Address: " + order["address"])
    lines.append("Payment: %s"
                 % (order.get("payment_method")
                    or "Cash on delivery"))
    return "\n".join(lines)


def reorder_cart(state, order, cart=None, branch_id=""):
    """Add an old order's items to cart. Returns (cart, added, skipped)."""
    cart = dict(cart or {})
    added, skipped = [], []
    for line in order.get("items", []):
        p = find_product(state, line["product_id"])
        branch_id = branch_id or order.get("branch_id", "")
        if not p or p.get("hidden") or is_out_of_stock(p, branch_id):
            skipped.append(line["name"])
            continue
        want = float(cart.get(p["id"], 0)) + float(line["qty"])
        qty = min(want, product_branch_stock(p, branch_id))
        if qty <= 0:
            skipped.append(line["name"])
            continue
        cart[p["id"]] = qty
        added.append(p["name"])
        if qty < want:
            skipped.append("%s (only %g in stock)"
                           % (p["name"], qty))
    return cart, added, skipped


# -------------------------------------------------------------- storage
def _secret(name, secrets_map=None):
    if secrets_map is not None:
        try:
            val = secrets_map.get(name)
        except Exception:
            val = None
        if val:
            return str(val).strip()
    return (os.environ.get(name) or "").strip()


def storage_config(secrets_map=None):
    """('supabase', url, key) / ('postgres', url) / ('json', path)."""
    surl = _secret("SUPABASE_URL", secrets_map)
    skey = (_secret("SUPABASE_KEY", secrets_map)
            or _secret("SUPABASE_SERVICE_ROLE_KEY", secrets_map)
            or _secret("SUPABASE_ANON_KEY", secrets_map))
    if surl and skey:
        return ("supabase", surl.rstrip("/"), skey)
    url = (_secret("GROCERY_DATABASE_URL", secrets_map)
           or _secret("DATABASE_URL", secrets_map))
    if url:
        return ("postgres", url)
    path = os.environ.get("GROCERY_STATE_PATH") or os.path.join(
        os.path.dirname(os.path.abspath(__file__)),
        "grocery_state.json")
    return ("json", path)


def _supabase_request(cfg, method, suffix, body=None):
    import urllib.request
    headers = {"apikey": cfg[2], "Authorization": "Bearer " + cfg[2]}
    data = None
    if body is not None:
        data = json.dumps(body).encode("utf-8")
        headers["Content-Type"] = "application/json"
        headers["Prefer"] = "resolution=merge-duplicates"
    req = urllib.request.Request(cfg[1] + "/rest/v1/" + suffix,
                                 data=data, method=method,
                                 headers=headers)
    with urllib.request.urlopen(req, timeout=10) as resp:
        raw = resp.read().decode("utf-8")
    return json.loads(raw) if raw else None


def _merge_defaults(state):
    base = empty_state()
    for key, val in base.items():
        if key not in state:
            # Never re-seed starter products over a saved shop.
            state[key] = [] if key == "products" else val
        elif isinstance(val, dict):
            for sub, subval in val.items():
                state[key].setdefault(sub, subval)
    state.setdefault("coupons", [])
    state.setdefault("bills", [])
    state.setdefault("stock_ledger", [])
    state.setdefault("notify_requests", [])
    state.setdefault("counters", {"order": 1001, "product": 100})
    state["counters"].setdefault("bill", 1001)
    state["counters"].setdefault("branch", 2)
    state["counters"].setdefault("sub_admin", 1)
    if not state.get("branches"):
        state["branches"] = empty_state()["branches"]
    state.setdefault("sub_admins", [])
    state.setdefault("login_log", [])
    for doc in list(state.get("orders", [])) + list(
            state.get("bills", [])):
        doc.setdefault("branch_id", DEFAULT_BRANCH_ID)
        doc.setdefault("branch_name", branch_name(
            state, doc["branch_id"]))
    for p in state.get("products", []):
        p["category"] = normalize_category(p.get("category"))
        p.setdefault("offer_price", 0.0)
        p.setdefault("featured", False)
        p.setdefault("expiry_date", "")
        p.setdefault("supplier", "")
        p.setdefault("manual_out", False)
        p.setdefault("cost_price", 0.0)
        if not p.get("branch_stock"):
            p["branch_stock"] = {DEFAULT_BRANCH_ID:
                                 float(p.get("stock") or 0)}
        _sync_product_stock(p)
    return state


def load_state(secrets_map=None):
    cfg = storage_config(secrets_map)
    payload = None
    if cfg[0] == "supabase":
        rows = _supabase_request(
            cfg, "GET", "%s?id=eq.%s&select=payload" % (TABLE, ROW_ID))
        if rows:
            payload = rows[0].get("payload")
    elif cfg[0] == "postgres":
        import psycopg2
        conn = psycopg2.connect(cfg[1], connect_timeout=5)
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS %s (id text PRIMARY KEY,"
                    " payload jsonb NOT NULL,"
                    " updated_at timestamptz DEFAULT now())" % TABLE)
                cur.execute("SELECT payload FROM %s WHERE id = %%s"
                            % TABLE, (ROW_ID,))
                row = cur.fetchone()
            payload = row[0] if row else None
        finally:
            conn.close()
    else:
        if os.path.exists(cfg[1]):
            with open(cfg[1], "r", encoding="utf-8") as fh:
                payload = fh.read()
    if not payload:
        return empty_state()
    state = payload if isinstance(payload, dict) else json.loads(payload)
    return _merge_defaults(state)


def save_state(state, secrets_map=None):
    cfg = storage_config(secrets_map)
    if cfg[0] == "supabase":
        _supabase_request(cfg, "POST", TABLE,
                          [{"id": ROW_ID, "payload": state}])
    elif cfg[0] == "postgres":
        import psycopg2
        conn = psycopg2.connect(cfg[1], connect_timeout=5)
        conn.autocommit = True
        try:
            with conn.cursor() as cur:
                cur.execute(
                    "CREATE TABLE IF NOT EXISTS %s (id text PRIMARY KEY,"
                    " payload jsonb NOT NULL,"
                    " updated_at timestamptz DEFAULT now())" % TABLE)
                cur.execute(
                    "INSERT INTO %s (id, payload, updated_at)"
                    " VALUES (%%s, %%s::jsonb, now())"
                    " ON CONFLICT (id) DO UPDATE SET"
                    " payload = EXCLUDED.payload, updated_at = now()"
                    % TABLE, (ROW_ID, json.dumps(state)))
        finally:
            conn.close()
    else:
        tmp = cfg[1] + ".tmp"
        with open(tmp, "w", encoding="utf-8") as fh:
            json.dump(state, fh, ensure_ascii=False)
        os.replace(tmp, cfg[1])
    return True



# ------------------------------------------------------------------- UI
CSS = """
<style>
:root {--teal:#07332f; --teal2:#0f766e; --orange:#ff7a1a;
  --orange2:#ffb020; --ink:#12312d;}
.block-container {max-width: 820px; padding-top: .6rem;
  padding-bottom: 150px;}
.stApp {background: linear-gradient(180deg,#fff7ed 0,#f0fdfa 260px,#ffffff 70%);}
div.stButton > button {border-radius: 999px; min-height: 48px;
  font-weight: 800; border: 1px solid #99f6e4; color: var(--ink);
  background: #fff; box-shadow: 0 3px 10px rgba(7,51,47,.10);
  transition: transform .12s ease, box-shadow .12s ease;}
div.stButton > button:hover {transform: translateY(-2px);
  box-shadow: 0 8px 18px rgba(7,51,47,.18); color: var(--teal2);
  border-color: var(--orange);}
div.stButton > button:active {transform: scale(.96);}
div.stButton > button[kind="primary"] {
  background: linear-gradient(135deg,var(--orange),var(--orange2));
  border-color: transparent; color: #fff;
  box-shadow: 0 8px 20px rgba(255,122,26,.38);}
div.stButton > button[kind="primary"]:hover {color:#fff;}
div[data-testid="stTextInput"] input {
  border-radius: 999px; min-height: 54px; font-size: 1.05rem;
  border: 2px solid #5eead4; background:#fff;
  box-shadow: 0 6px 18px rgba(15,118,110,.16); padding-left: 18px;}
div[data-testid="stSelectbox"] > div > div {border-radius: 14px;}
.card {background: #fff; border: 1px solid #ccfbf1;
  border-radius: 20px; padding: 14px 16px; margin: 8px 0;
  box-shadow: 0 6px 18px rgba(7,51,47,.08);}
.hero {background:
  radial-gradient(circle at 88% 8%,rgba(255,176,32,.85),transparent 42%),
  linear-gradient(130deg,#04211d,#0f766e 55%,#14b8a6);
  color: white; border-radius: 28px; padding: 24px 20px 18px;
  margin-bottom: 12px; box-shadow: 0 16px 34px rgba(4,33,29,.38);}
.hero h2 {color: white; margin: 0 0 4px; font-size: 1.7rem;}
.hero .sub {opacity: .94; font-size: .95rem;}
.hero .pills {margin-top: 12px; display: flex; flex-wrap: wrap; gap: 8px;}
.hero .pill {background: rgba(255,255,255,.18);
  border: 1px solid rgba(255,255,255,.4); backdrop-filter: blur(6px);
  border-radius: 999px; padding: 5px 12px; font-size: .85rem;
  font-weight: 800;}
.folder-title {font-size: 1.3rem; font-weight: 900; margin: 14px 2px 8px;
  color: var(--teal);}
[class*="st-key-folder_"] button {
  height: 118px; border-radius: 24px; white-space: pre-line;
  line-height: 1.35; font-size: 1rem; color: #fff; border: none;
  text-shadow: 0 2px 8px rgba(0,0,0,.55);
  box-shadow: 0 10px 24px rgba(7,51,47,.28),
    inset 0 1px 0 rgba(255,255,255,.45);}
[class*="st-key-folder_"] button p {white-space: pre-line;
  font-weight: 900;}
[class*="st-key-folder_"] button:hover {color:#fff;
  transform: translateY(-3px) scale(1.015);}
div[data-testid="stVerticalBlockBorderWrapper"] {
  border-radius: 24px !important; border: 1px solid #ccfbf1 !important;
  background: #ffffff; overflow: hidden;
  box-shadow: 0 10px 26px rgba(7,51,47,.13); padding: 6px;
  transition: transform .12s ease, box-shadow .12s ease;}
div[data-testid="stVerticalBlockBorderWrapper"]:hover {
  transform: translateY(-2px);
  box-shadow: 0 16px 32px rgba(7,51,47,.18);}
.prod-photo {width:100%; height:138px; object-fit:cover;
  border-radius:18px; display:block; margin-bottom:8px;
  background: linear-gradient(135deg,#ccfbf1,#ffedd5);}
.prod-emoji {font-size: 3rem; text-align: center; line-height: 1.15;
  height:138px; display:flex; align-items:center; justify-content:center;
  background: radial-gradient(circle at 50% 35%,#ffedd5,#ccfbf1);
  border-radius: 18px; margin-bottom: 8px;}
.prod-name {font-weight: 900; font-size: 1.02rem; min-height: 2.4em;
  color: var(--ink);}
.price-pill {display:inline-block; background:#fff7ed;
  border:1px solid #fed7aa; border-radius:999px; padding:3px 11px;}
.price {color: #ea580c; font-weight: 900; font-size: 1.12rem;}
.out {color: #b3261e; font-weight: 800;}
.instock {color: #0f766e; font-weight: 800;}
.old {color: #888; text-decoration: line-through;}
.offer {background:linear-gradient(135deg,#dc2626,#f97316); color:white;
  border-radius:999px; padding:2px 9px; font-weight:900; font-size:.8rem;}
.pop {background:linear-gradient(135deg,#f59e0b,#facc15); color:#713f12;
  border-radius:999px; padding:2px 9px; font-weight:900; font-size:.8rem;}
.qty {text-align:center; font-size:1.25rem; font-weight:900;
  padding-top: 8px;}
.st-key-bottom_nav {position: fixed; left: 0; right: 0; bottom: 0;
  z-index: 1000; background: rgba(255,255,255,.94);
  backdrop-filter: blur(16px); border-top: 1px solid #ccfbf1;
  padding: 8px 10px calc(8px + env(safe-area-inset-bottom));
  box-shadow: 0 -10px 28px rgba(7,51,47,.16);}
.st-key-bottom_nav button {min-height: 54px; border-radius: 18px;
  font-size: .92rem; border:none; box-shadow:none; background:transparent;}
.st-key-bottom_nav button[kind="primary"] {
  background: linear-gradient(135deg,var(--orange),var(--orange2));
  color:#fff; box-shadow: 0 8px 20px rgba(255,122,26,.4);}
.st-key-cart_bar {position: fixed; left: 10px; right: 10px; bottom: 82px;
  z-index: 999; background: linear-gradient(130deg,#04211d,#0f766e);
  border-radius: 22px; padding: 10px 14px; color: #fff;
  box-shadow: 0 16px 34px rgba(4,33,29,.45);}
.st-key-cart_bar button {background: linear-gradient(135deg,var(--orange),var(--orange2)) !important;
  color: #fff; border: none; min-height: 48px;}
.cartbar-text {color:#fff; font-weight:900; font-size:1.05rem;
  padding-top: 10px;}
div[data-testid="stRadio"] label {background:#f0fdfa;
  border:1px solid #99f6e4; border-radius:999px; padding:6px 12px;
  margin:2px;}
@media (max-width: 640px) {
  .hero h2 {font-size: 1.35rem;}
  [class*="st-key-folder_"] button {height: 104px; font-size: .88rem;}
  .prod-photo, .prod-emoji {height: 108px;}
  .prod-emoji {font-size: 2.4rem;}
}

/* --- Smart v3: delivery-app polish --- */
html, body, .stApp {overflow-x: hidden;}
@keyframes fadeUp {from {opacity:0; transform:translateY(14px);}
  to {opacity:1; transform:none;}}
.hero, .card, div[data-testid="stVerticalBlockBorderWrapper"],
[class*="st-key-folder_"] button {animation: fadeUp .45s ease both;}
.hero h2 {font-size: 1.95rem; font-weight: 950; letter-spacing:-.02em;}
.section-head {display:flex; align-items:center; justify-content:space-between;
  margin: 18px 2px 8px;}
.section-title {font-size:1.35rem; font-weight:950; color:var(--teal);
  letter-spacing:-.01em;}
.st-key-banner_row [data-testid="stHorizontalBlock"],
.st-key-chip_row [data-testid="stHorizontalBlock"],
.st-key-pop_row [data-testid="stHorizontalBlock"],
.st-key-offer_row [data-testid="stHorizontalBlock"] {
  flex-wrap: nowrap !important; overflow-x: auto; overflow-y: hidden;
  padding: 4px 2px 12px; scrollbar-width: none;
  scroll-snap-type: x mandatory; -webkit-overflow-scrolling: touch;}
.st-key-banner_row [data-testid="stHorizontalBlock"]::-webkit-scrollbar,
.st-key-chip_row [data-testid="stHorizontalBlock"]::-webkit-scrollbar,
.st-key-pop_row [data-testid="stHorizontalBlock"]::-webkit-scrollbar,
.st-key-offer_row [data-testid="stHorizontalBlock"]::-webkit-scrollbar {display:none;}
.st-key-banner_row [data-testid="stColumn"] {min-width: 78%; scroll-snap-align:start;}
.st-key-chip_row [data-testid="stColumn"] {min-width: max-content;}
.st-key-pop_row [data-testid="stColumn"],
.st-key-offer_row [data-testid="stColumn"] {min-width: 46%; scroll-snap-align:start;}
[class*="st-key-banner_"] button {height:104px; border-radius:26px; border:none;
  color:#fff; white-space:pre-line; line-height:1.4; text-align:left;
  font-size:1.05rem; text-shadow:0 2px 8px rgba(0,0,0,.4);
  box-shadow:0 14px 30px rgba(7,51,47,.3);}
[class*="st-key-banner_"] button p {white-space:pre-line; font-weight:950;}
.st-key-banner_0 button {background:linear-gradient(120deg,#04211d,#0f766e 55%,#ff7a1a);}
.st-key-banner_1 button {background:linear-gradient(120deg,#7c2d12,#ea580c 55%,#facc15);}
.st-key-banner_2 button {background:linear-gradient(120deg,#052e16,#15803d 55%,#4ade80);}
[class*="st-key-chip_"] button {min-height:42px; padding:4px 16px;
  background:rgba(255,255,255,.85); backdrop-filter:blur(8px);
  border:1px solid #99f6e4; font-size:.92rem; white-space:nowrap;}
.mini-photo {width:100%; height:96px; object-fit:cover; border-radius:18px;
  display:block; margin-bottom:6px;}
.mini-name {font-weight:900; font-size:.95rem; min-height:2.2em; color:var(--ink);}
.st-key-bottom_nav button[kind="primary"] {position:relative;}
.st-key-bottom_nav button[kind="primary"]::after {content:""; position:absolute;
  left:50%; bottom:5px; width:6px; height:6px; border-radius:50%;
  background:#fff; transform:translateX(-50%);}
.st-key-cart_bar {border-radius:999px; padding:8px 10px 8px 18px;
  backdrop-filter:blur(14px);}
.st-key-cart_bar button {border-radius:999px;}
@media (max-width:640px) {
  .st-key-banner_row [data-testid="stColumn"] {min-width:82%;}
  .st-key-pop_row [data-testid="stColumn"],
  .st-key-offer_row [data-testid="stColumn"] {min-width:48%;}
  .hero h2 {font-size:1.55rem;}
}
</style>
"""


def _secrets_map():
    try:
        return dict(st.secrets)
    except Exception:
        return None


def _get_state():
    if "state" not in st.session_state:
        st.session_state.state = load_state(_secrets_map())
    return st.session_state.state


def _save(state):
    save_state(state, _secrets_map())


def _qty_text(qty):
    return ("%g" % float(qty))



def _order_when_text(state, order):
    bits = ["Placed: " + str(order.get("created_at", ""))[:16]
            .replace("T", " ")]
    if order.get("slot_date") or order.get("time_slot"):
        bits.append("%s: %s %s" % (
            order.get("fulfilment", "Delivery"),
            order.get("slot_date", ""), order.get("time_slot", "")))
    return " · ".join(bits)


def _timeline(order):
    steps = ORDER_STATUSES[:-1]
    if order["status"] == "Cancelled":
        return "❌ Cancelled"
    idx = steps.index(order["status"]) \
        if order["status"] in steps else 0
    return " ➜ ".join(("✅ " if i <= idx else "⬜ ") + step
                       for i, step in enumerate(steps))


def _print_buttons(state, doc, packing=False):
    """80mm print download (opens print dialog) + text invoice."""
    c1, c2 = st.columns(2)
    c1.download_button(
        "🖨️ Print bill (80mm)", print_invoice_html(state, doc),
        file_name="bill-%s.html" % doc["id"], mime="text/html",
        key="print_" + doc["id"])
    c2.download_button(
        "🧾 Invoice (.txt)", receipt_text(state, doc),
        file_name="invoice-%s.txt" % doc["id"],
        key="invtxt_" + doc["id"])
    if packing:
        st.download_button(
            "📦 Print packing slip (80mm)",
            print_packing_html(state, doc),
            file_name="packing-%s.html" % doc["id"], mime="text/html",
            key="pack_" + doc["id"])


def _shop_branch_id(state):
    bid = st.session_state.get("branch_id", "")
    bid = resolve_branch_id(state, bid)
    st.session_state.branch_id = bid
    return bid


def _admin_user():
    return st.session_state.get("admin_user") or {
        "role": "main", "username": "Admin", "branch_id": "All",
        "permissions": list(ADMIN_PERMISSIONS)}


def _effective_admin_branch(state, branch_id):
    """All is fine for viewing; writes go to default branch."""
    return resolve_branch_id(state, branch_id) \
        if branch_id != "All" else default_branch(state)["id"]


SPECIAL_FOLDERS = [("All", "🛒", "All items"),
                   ("Offers", "🏷️", "Offers"),
                   ("Popular", "⭐", "Popular"),
                   ("Favourites", "❤️", "Favourites")]


def _open_folder(folder):
    st.session_state.shop_folder = folder
    st.session_state.shop_category = folder


def _back_to_folders():
    st.session_state.shop_folder = None
    st.session_state.shop_search = ""


def _folder_products(state, folder, wishlist):
    products = visible_products(state, "All", "", "Featured")
    if folder == "All":
        return products
    if folder == "Offers":
        return [p for p in products
                if effective_price(p) < float(p["price"])]
    if folder == "Popular":
        return [p for p in products if p.get("featured")]
    if folder == "Favourites":
        return [p for p in products if p["id"] in wishlist]
    return [p for p in products
            if normalize_category(p.get("category")) == folder]


def _product_card(state, p, branch_id, cart, wishlist):
    in_stock = not is_out_of_stock(p, branch_id)
    price = effective_price(p)
    on_offer = price < float(p["price"])
    with st.container(border=True):
        photo = product_photo(p)
        emoji = CATEGORY_ICONS.get(
            normalize_category(p.get("category")), "🛒")
        if photo:
            st.markdown(
                '<img class="prod-photo" src="%s" alt="%s" '
                'loading="lazy" onerror="this.outerHTML='
                '\'<div class=&quot;prod-emoji&quot;>%s</div>\'">'
                % (_html.escape(photo, quote=True),
                   _html.escape(p["name"], quote=True), emoji),
                unsafe_allow_html=True)
        else:
            st.markdown('<div class="prod-emoji">%s</div>' % emoji,
                        unsafe_allow_html=True)
        badges = []
        if p.get("featured"):
            badges.append('<span class="pop">⭐ Popular</span>')
        if on_offer:
            pct = round(100 * (1 - price / float(p["price"])))
            badges.append('<span class="offer">-%d%% OFF</span>' % pct)
        if badges:
            st.markdown(" ".join(badges), unsafe_allow_html=True)
        cname, cheart = st.columns([4, 1])
        cname.markdown('<div class="prod-name">%s</div>'
                       % _html.escape(p["name"]),
                       unsafe_allow_html=True)
        heart = "❤️" if p["id"] in wishlist else "🤍"
        if cheart.button(heart, key="wish_" + p["id"]):
            if p["id"] in wishlist:
                wishlist.remove(p["id"])
            else:
                wishlist.append(p["id"])
            st.rerun()
        offer_html = ""
        if on_offer:
            offer_html = (' <span class="old">%s</span>'
                          % money(state, p["price"]))
        st.markdown(
            '<span class="price-pill"><span class="price">%s</span>'
            '%s / %s</span><br>%s' % (
                money(state, price), offer_html, p["unit"],
                '<span class="instock">✅ In stock</span>'
                if in_stock
                else '<span class="out">❌ Out of stock</span>'),
            unsafe_allow_html=True)
        if p.get("expiry_date"):
            st.caption("Expiry: " + p["expiry_date"])
        qty = cart.get(p["id"], 0)
        c1, c2, c3 = st.columns([1, 1, 2])
        if c1.button("➖", key="minus_" + p["id"],
                     disabled=qty <= 0, use_container_width=True):
            cart[p["id"]] = max(0, qty - 1)
            if cart[p["id"]] == 0:
                cart.pop(p["id"], None)
            st.rerun()
        c2.markdown('<div class="qty">%s</div>' % _qty_text(qty),
                    unsafe_allow_html=True)
        if c3.button("➕ Add" if qty == 0 else "➕",
                     key="plus_" + p["id"],
                     disabled=not in_stock
                     or qty >= product_branch_stock(p, branch_id),
                     use_container_width=True, type="primary"):
            cart[p["id"]] = qty + 1
            st.rerun()
        if not in_stock:
            with st.expander("🔔 Notify me when back"):
                with st.form("notify_" + p["id"]):
                    profile = st.session_state.get("profile", {})
                    nname = st.text_input(
                        "Your name", value=profile.get("name", ""))
                    nphone = st.text_input(
                        "Phone / WhatsApp",
                        value=profile.get("phone", ""))
                    if st.form_submit_button("🔔 Notify me"):
                        try:
                            add_notify_request(
                                state, p["id"], nname, nphone)
                            _save(state)
                            st.success(
                                "Saved. We will contact you "
                                "when %s is back." % p["name"])
                        except ValueError as exc:
                            st.error(str(exc))


def _product_grid(state, products, branch_id, cart, wishlist):
    if not products:
        st.info("No items here yet. Please check again soon.")
        return
    for i in range(0, len(products), 2):
        cols = st.columns(2)
        for col, p in zip(cols, products[i:i + 2]):
            with col:
                _product_card(state, p, branch_id, cart, wishlist)



def _mini_card(state, p, branch_id, cart, key_prefix):
    in_stock = not is_out_of_stock(p, branch_id)
    price = effective_price(p)
    with st.container(border=True):
        photo = product_photo(p)
        if photo:
            st.markdown(
                '<img class="mini-photo" src="%s" alt="%s" '
                'loading="lazy">' % (
                    _html.escape(photo, quote=True),
                    _html.escape(p["name"], quote=True)),
                unsafe_allow_html=True)
        badges = []
        if p.get("featured"):
            badges.append('<span class="pop">⭐ Popular</span>')
        if price < float(p["price"]):
            pct = round(100 * (1 - price / float(p["price"])))
            badges.append('<span class="offer">-%d%% OFF</span>' % pct)
        if badges:
            st.markdown(" ".join(badges), unsafe_allow_html=True)
        st.markdown('<div class="mini-name">%s</div>'
                    % _html.escape(p["name"]), unsafe_allow_html=True)
        st.markdown(
            '<span class="price-pill"><span class="price">%s</span>'
            ' / %s</span>' % (money(state, price), p["unit"]),
            unsafe_allow_html=True)
        qty = cart.get(p["id"], 0)
        label = "➕ Add" if qty == 0 else "➕ %s in cart" % _qty_text(qty)
        if st.button(label, key=key_prefix + p["id"],
                     disabled=not in_stock
                     or qty >= product_branch_stock(p, branch_id),
                     use_container_width=True, type="primary"):
            cart[p["id"]] = qty + 1
            st.rerun()
        if not in_stock:
            st.markdown('<span class="out">❌ Out of stock</span>',
                        unsafe_allow_html=True)


def _home_sections(state, branch_id, cart, wishlist):
    """Smart home: banners, category chips, popular + offers rows."""
    free_above = float(state["settings"].get(
        "free_delivery_above") or 0)
    banners = [
        ("🚚 FREE delivery\n%s" % (
            "on orders above " + money(state, free_above)
            if free_above else "fast delivery to your door"),
         "Popular"),
        ("🏷️ Offers today\nSave more, shop smart", "Offers"),
        ("🥦 Fresh vegetables\nDaily fresh, best price",
         "Vegetables"),
    ]
    with st.container(key="banner_row"):
        cols = st.columns(len(banners))
        for i, (col, (text, folder)) in enumerate(
                zip(cols, banners)):
            col.button(text, key="banner_%d" % i,
                       use_container_width=True,
                       on_click=_open_folder, args=(folder,))
    with st.container(key="chip_row"):
        chips = SPECIAL_FOLDERS + [
            (c, CATEGORY_ICONS.get(c, "📁"), c) for c in CATEGORIES]
        cols = st.columns(len(chips))
        for i, (col, (key, icon, label)) in enumerate(
                zip(cols, chips)):
            col.button("%s %s" % (icon, label), key="chip_%d" % i,
                       on_click=_open_folder, args=(key,))
    for title, folder, row_key, prefix in (
            ("⭐ Popular items", "Popular", "pop_row", "pop_plus_"),
            ("🏷️ Offers for you", "Offers", "offer_row",
             "offer_plus_")):
        items = _folder_products(state, folder, wishlist)[:10]
        if not items:
            continue
        c1, c2 = st.columns([3, 1])
        c1.markdown('<div class="section-title">%s</div>' % title,
                    unsafe_allow_html=True)
        c2.button("See all ➜", key="seeall_" + folder,
                  on_click=_open_folder, args=(folder,))
        with st.container(key=row_key):
            cols = st.columns(len(items))
            for col, p in zip(cols, items):
                with col:
                    _mini_card(state, p, branch_id, cart, prefix)


def shop_page(state):
    s = state["settings"]
    branches = branch_list(state, active_only=True)
    branch_id = _shop_branch_id(state)
    branch = find_branch(state, branch_id) or {}
    phone = branch.get("phone") or s.get("shop_phone", "")
    pills = ["📍 Deliver to: %s" % _html.escape(branch.get("address") or branch.get("name", "Main Branch")),
             "🏪 %s" % _html.escape(branch.get("name", "Main Branch")),
             "🕗 Open %s-%s" % (
                 branch_setting(state, branch_id, "open_time")
                 or "08:00",
                 branch_setting(state, branch_id, "close_time")
                 or "22:00"),
             "🚚 Delivery / Pickup"]
    if phone:
        pills.append("📞 " + _html.escape(phone))
    st.markdown(
        '<div class="hero"><h2>🛒 %s</h2>'
        '<div class="sub">Fresh groceries, smart online order</div>'
        '<div class="pills">%s</div></div>' % (
            _html.escape(s.get("shop_name") or "Supermarket"),
            "".join('<span class="pill">%s</span>' % x
                    for x in pills)),
        unsafe_allow_html=True)
    if len(branches) > 1:
        labels = {b["id"]: "🏪 %s" % b["name"] for b in branches}
        chosen = st.selectbox(
            "Choose branch", list(labels),
            index=list(labels).index(branch_id)
            if branch_id in labels else 0,
            format_func=lambda i: labels[i], key="shop_branch")
        if chosen != branch_id:
            st.session_state.branch_id = chosen
            st.session_state.cart = {}
            st.session_state.shop_folder = None
            st.rerun()
        branch_id = chosen
    if branch.get("address"):
        st.caption("📍 " + branch["address"])
    if not shop_is_open(state):
        st.warning("🌙 Shop closed now — you can still order "
                   "for a later time slot.")
    free_above = float(s.get("free_delivery_above") or 0)
    if free_above:
        st.info("🚚 Free delivery on orders above %s."
                % money(state, free_above))
    cart = st.session_state.setdefault("cart", {})
    wishlist = st.session_state.setdefault("wishlist", [])
    search = st.text_input(
        "🔎 Search products", key="shop_search",
        placeholder="Search rice, milk, tomato…")
    folder = st.session_state.get("shop_folder")
    if search and search.strip():
        st.markdown('<div class="folder-title">🔎 Results for '
                    '“%s”</div>' % _html.escape(search.strip()),
                    unsafe_allow_html=True)
        st.button("⬅ Back to folders", key="back_search",
                  on_click=_back_to_folders)
        sort = st.selectbox("Sort", SORT_OPTIONS, key="search_sort")
        _product_grid(state,
                      visible_products(state, "All", search, sort),
                      branch_id, cart, wishlist)
    elif folder:
        icon = dict((k, i) for k, i, _ in SPECIAL_FOLDERS).get(
            folder, CATEGORY_ICONS.get(folder, "📁"))
        st.button("⬅ Back to folders", key="back_folder",
                  on_click=_back_to_folders)
        st.markdown('<div class="folder-title">📁 %s %s</div>'
                    % (icon, _html.escape(folder)),
                    unsafe_allow_html=True)
        sort = st.selectbox("Sort", SORT_OPTIONS, key="folder_sort")
        products = _folder_products(state, folder, wishlist)
        if sort != "Featured":
            order = {p["id"]: i for i, p in enumerate(
                visible_products(state, "All", "", sort))}
            products = sorted(products,
                              key=lambda p: order.get(p["id"], 9999))
        _product_grid(state, products, branch_id, cart, wishlist)
    else:
        _home_sections(state, branch_id, cart, wishlist)
        st.markdown('<div class="section-title">📁 Shop by folder'
                    '</div>', unsafe_allow_html=True)
        folders = [(key, icon, label,
                    _folder_products(state, key, wishlist))
                   for key, icon, label in SPECIAL_FOLDERS]
        folders += [(c, CATEGORY_ICONS.get(c, "📁"), c,
                     _folder_products(state, c, wishlist))
                    for c in CATEGORIES]
        # Colourful photo folder cards (same size as before).
        folder_css = []
        for idx, (key, icon, label, items) in enumerate(folders):
            c1, c2 = CATEGORY_GRADIENTS.get(key, ("#0f766e", "#14b8a6"))
            photo = CATEGORY_PHOTOS.get(key, "")
            bg = ("linear-gradient(160deg,%scc,%s99),url('%s')"
                  % (c1, c2, photo)) if photo else \
                "linear-gradient(160deg,%s,%s)" % (c1, c2)
            folder_css.append(
                ".st-key-folder_%d button {background:%s;"
                "background-size:cover;background-position:center;}"
                % (idx, bg))
        st.markdown("<style>%s</style>" % "".join(folder_css),
                    unsafe_allow_html=True)
        for i in range(0, len(folders), 3):
            cols = st.columns(3)
            for j, (col, (key, icon, label, items)) in enumerate(
                    zip(cols, folders[i:i + 3])):
                in_stock = sum(
                    1 for p in items
                    if not is_out_of_stock(p, branch_id))
                col.button(
                    "%s\n%s\n%d items · %d in stock"
                    % (icon, label, len(items), in_stock),
                    key="folder_%d" % (i + j),
                    use_container_width=True,
                    on_click=_open_folder, args=(key,))
    calc = cart_total(state, cart, branch_id=branch_id)
    if calc["lines"]:
        with st.container(key="cart_bar"):
            c1, c2 = st.columns([3, 2])
            c1.markdown(
                '<div class="cartbar-text">🧺 %d item(s) · %s</div>'
                % (sum(cart.values()), money(state, calc["subtotal"])),
                unsafe_allow_html=True)
            if c2.button("Checkout ➜", key="cartbar_checkout",
                         use_container_width=True):
                st.session_state.page = "cart"
                st.rerun()


def cart_page(state):
    branch_id = _shop_branch_id(state)
    st.header("🛒 Your cart — %s" % branch_name(state, branch_id))
    cart = st.session_state.setdefault("cart", {})
    calc = cart_total(state, cart)
    if not calc["lines"]:
        st.info("Your cart is empty.")
        if st.button("⬅ Back to shop"):
            st.session_state.page = "shop"
            st.rerun()
        return
    for line in calc["lines"]:
        c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
        c1.write("**%s**\n%s / %s" % (
            line["name"], money(state, line["price"]), line["unit"]))
        if c2.button("➖", key="cminus_" + line["product_id"]):
            cart[line["product_id"]] -= 1
            if cart[line["product_id"]] <= 0:
                cart.pop(line["product_id"], None)
            st.rerun()
        c3.write("### %s" % _qty_text(line["qty"]))
        if c4.button("➕", key="cplus_" + line["product_id"]):
            cart[line["product_id"]] += 1
            st.rerun()
        st.caption("Line total: %s" % money(state, line["total"]))
    fulfilment = st.radio("Delivery or pickup?",
                          ["Delivery", "Pickup"], horizontal=True)
    if not shop_is_open(state):
        st.warning("🌙 Shop closed now — choose a later time slot.")
    c1, c2 = st.columns(2)
    slot_date = c1.date_input(
        "%s date" % fulfilment, value=date.today(),
        min_value=date.today(),
        max_value=date.today() + timedelta(days=7))
    time_slot = c2.selectbox("%s time" % fulfilment,
                             get_time_slots(state))
    coupon_code = st.text_input("Coupon code (if you have one)")
    calc = cart_total(state, cart, fulfilment, coupon_code,
                      branch_id)
    if coupon_code.strip() and not calc["discount"]:
        st.caption("Coupon not valid for this order.")
    min_order = float(branch_setting(state, branch_id,
                                     "min_order") or 0)
    free_above = float(state["settings"].get(
        "free_delivery_above") or 0)
    delivery_text = ("FREE" if fulfilment == "Delivery"
                     and not calc["delivery_charge"]
                     else money(state, calc["delivery_charge"]))
    extra = ""
    if min_order:
        extra += "<br>Minimum order: <b>%s</b>" % money(
            state, min_order)
    if free_above and fulfilment == "Delivery":
        if calc["delivery_charge"]:
            extra += ("<br>Add <b>%s</b> more for FREE delivery"
                      % money(state, free_above
                              - (calc["subtotal"]
                                 - calc["discount"])))
        else:
            extra += "<br>🚚 You got <b>FREE delivery</b>"
    st.markdown(
        '<div class="card">Subtotal: <b>%s</b>%s<br>Delivery '
        'charge: <b>%s</b>%s<br>Total to pay: <b>%s</b></div>' % (
            money(state, calc["subtotal"]),
            ("<br>Coupon discount: <b>-%s</b>"
             % money(state, calc["discount"]))
            if calc["discount"] else "",
            delivery_text, extra,
            money(state, calc["total"])), unsafe_allow_html=True)
    if min_order and calc["subtotal"] < min_order:
        st.warning("Minimum order is %s. Add %s more to order."
                   % (money(state, min_order),
                      money(state, min_order - calc["subtotal"])))
    payment_method = st.radio(
        "💳 How will you pay?", payment_options(state, fulfilment),
        horizontal=True)
    if payment_method == "Bank transfer":
        st.info("Bank details will show after you place the order.")
    st.caption("No account needed — order as guest with your phone.")
    profile = st.session_state.setdefault("profile", {})
    with st.form("checkout"):
        name = st.text_input("Your name *",
                             value=profile.get("name", ""))
        phone = st.text_input("Phone / WhatsApp *",
                              value=profile.get("phone", ""))
        address = st.text_area(
            "Delivery address"
            + (" *" if fulfilment == "Delivery" else ""),
            value=profile.get("address", ""))
        note = st.text_input("Note (optional)")
        if st.form_submit_button("✅ Place order", type="primary",
                                 use_container_width=True):
            try:
                order = place_order(
                    state, cart, name, phone, address, fulfilment,
                    note, slot_date=slot_date.isoformat(),
                    time_slot=time_slot, coupon_code=coupon_code,
                    payment_method=payment_method,
                    branch_id=branch_id)
                st.session_state.profile = {
                    "name": name.strip(), "phone": phone.strip(),
                    "address": address.strip()}
                _save(state)
                st.session_state.cart = {}
                st.session_state.last_order = order["id"]
                st.session_state.page = "done"
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
    if st.button("⬅ Continue shopping"):
        st.session_state.page = "shop"
        st.rerun()


def done_page(state):
    oid = st.session_state.get("last_order", "")
    order = find_order(state, oid)
    st.success("🎉 Order placed! Thank you.")
    if order:
        st.markdown("# %s" % order["id"])
        items = "<br>".join(
            "%s × %s — %s" % (l["name"], _qty_text(l["qty"]),
                              money(state, l["total"]))
            for l in order["items"])
        st.markdown(
            '<div class="card">%s<br>%s<br>Delivery charge: %s<br>'
            '<b>Total to pay: %s</b><br>Branch: %s<br>'
            'Status: <b>%s</b><br>'
            'Keep your Order ID and phone to check status.</div>' % (
                _order_when_text(state, order), items,
                money(state, order["delivery_charge"]),
                money(state, order["total"]),
                order.get("branch_name")
                or branch_name(state, order.get("branch_id", "")),
                order["status"]),
            unsafe_allow_html=True)
        st.info("💳 " + payment_instruction(state, order))
        st.write(_timeline(order))
        shop_phone = state["settings"].get("shop_phone", "")
        link = whatsapp_link(
            shop_phone, order_whatsapp_text(state, order))
        if link:
            st.link_button("💬 Send order to shop on WhatsApp",
                           link, type="primary",
                           use_container_width=True)
        _print_buttons(state, order)
    if st.button("⬅ Back to shop", type="primary"):
        st.session_state.page = "shop"
        st.rerun()


def my_order_page(state):
    st.header("🔎 My order — check status")
    with st.form("lookup"):
        oid = st.text_input("Order ID (example ORD-1001)")
        phone = st.text_input("Your phone")
        submitted = st.form_submit_button("Check status",
                                         type="primary")
    if submitted:
        order = lookup_order(state, oid, phone)
        if not order:
            st.session_state.pop("my_order_id", None)
            st.error("Order not found. Check Order ID and phone.")
        else:
            st.session_state.my_order_id = order["id"]
    order = find_order(state, st.session_state.get("my_order_id", ""))
    if order:
        items = "<br>".join(
            "%s × %s — %s" % (l["name"], _qty_text(l["qty"]),
                              money(state, l["total"]))
            for l in order["items"])
        pay = payment_status(order)
        st.markdown(
            '<div class="card"><b>%s</b> · %s<br>%s<br>%s<br>'
            'Delivery charge: %s<br><b>Total: %s</b><br>'
            'Payment: %s · <b>%s</b> · Paid: %s · Pending: %s<br>'
            'Status: <b>%s</b></div>' % (
                order["id"], order["fulfilment"],
                _order_when_text(state, order), items,
                money(state, order["delivery_charge"]),
                money(state, order["total"]),
                order.get("payment_method") or "Cash on delivery",
                pay["label"], money(state, pay["paid"]),
                money(state, pay["pending"]),
                order["status"]), unsafe_allow_html=True)
        st.write(_timeline(order))
        if pay["pending"] > 0:
            st.info("💳 " + payment_instruction(state, order))
        if st.button("🔁 Reorder — add same items to cart",
                     type="primary", use_container_width=True):
            st.session_state.branch_id = resolve_branch_id(
                state, order.get("branch_id", ""))
            cart, added, skipped = reorder_cart(
                state, order, st.session_state.setdefault("cart", {}))
            st.session_state.cart = cart
            if added:
                st.success("Added to cart: " + ", ".join(added))
            if skipped:
                st.warning("Not added (out of stock): "
                           + ", ".join(skipped))
            if added:
                st.session_state.page = "cart"
                st.rerun()
        _print_buttons(state, order)


def admin_login_page(state):
    st.header("🔐 Admin login")
    if not admin_exists(state):
        st.info("First time: create the admin account. "
                "Remember this password — it is not shown again.")
        with st.form("create_admin"):
            username = st.text_input("Admin username")
            password = st.text_input("Admin password", type="password")
            again = st.text_input("Password again", type="password")
            if st.form_submit_button("Create admin", type="primary"):
                if password != again:
                    st.error("Passwords do not match.")
                else:
                    try:
                        create_admin(state, username, password)
                        user = check_login(state, username, password)
                        record_login(state, user)
                        _save(state)
                        st.session_state.admin = True
                        st.session_state.admin_user = user
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        return
    with st.form("admin_login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Login", type="primary"):
            user = check_login(state, username, password)
            if user:
                record_login(state, user)
                _save(state)
                st.session_state.admin = True
                st.session_state.admin_user = user
                st.rerun()
            else:
                st.error("Wrong username or password.")


def admin_orders(state, branch_id="All", user=None):
    st.subheader("📋 Orders")
    new_orders = pending_orders(state, branch_id)
    if new_orders:
        st.error("🔔 %d NEW order(s) waiting! Newest: %s" % (
            len(new_orders),
            ", ".join(o["id"] for o in new_orders[:5])))
    show = st.selectbox("Show", ["All"] + ORDER_STATUSES)
    c1, c2, c3 = st.columns(3)
    use_date = c1.checkbox("Filter by date")
    filter_date = c2.date_input("Delivery/pickup date",
                                value=date.today())
    slot_filter = c3.selectbox("Time slot",
                               ["All"] + get_time_slots(state))
    orders = filter_orders(
        state, show,
        filter_date.isoformat() if use_date else "", slot_filter,
        branch_id)
    if not orders:
        st.info("No orders here yet.")
    for o in orders:
        with st.container(border=True):
            st.markdown("**%s**%s · %s · %s" % (
                o["id"],
                " 🔔 NEW" if o["status"] == "Pending" else "",
                o["status"], o["fulfilment"]))
            st.write("%s · 📞 %s · 🏪 %s" % (
                o["customer_name"], o["phone"],
                o.get("branch_name") or branch_name(
                    state, o.get("branch_id", ""))))
            st.caption(_order_when_text(state, o))
            st.caption(_timeline(o))
            if o.get("address"):
                st.write("📍 " + o["address"])
            for l in o["items"]:
                st.write("• %s × %s — %s" % (
                    l["name"], _qty_text(l["qty"]),
                    money(state, l["total"])))
            if o.get("note"):
                st.caption("Note: " + o["note"])
            pending = max(0.0, o["total"] - o.get("paid", 0))
            st.write("Total %s · Paid %s · Pending %s" % (
                money(state, o["total"]), money(state, o.get("paid", 0)),
                money(state, pending)))
            st.write("💳 Payment: %s · %s" % (
                o.get("payment_method") or "Cash on delivery",
                payment_status(o)["label"]))
            link = whatsapp_link(
                o["phone"], "Hello %s, about your order %s (%s)."
                % (o["customer_name"], o["id"], o["status"]))
            if link:
                st.link_button("💬 WhatsApp customer", link)
            _print_buttons(state, o, packing=True)
            c1, c2 = st.columns(2)
            status = c1.selectbox(
                "Status", ORDER_STATUSES,
                index=ORDER_STATUSES.index(o["status"]),
                key="status_" + o["id"])
            paid = c2.number_input(
                "Paid amount", min_value=0.0,
                value=float(o.get("paid", 0)), step=1.0,
                key="paid_" + o["id"])
            if st.button("Save order " + o["id"],
                         key="save_" + o["id"]):
                set_order_status(state, o["id"], status)
                set_order_paid(state, o["id"], paid)
                _save(state)
                st.success("Saved.")
                st.rerun()


def admin_products(state, branch_id="All", user=None):
    write_branch = _effective_admin_branch(state, branch_id)
    st.subheader("🧺 Products — %s" % (
        "All branches (stock edits: %s)"
        % branch_name(state, write_branch)
        if branch_id == "All" else branch_name(state, branch_id)))
    if any(p.get("starter") for p in state["products"]):
        st.info("Starter products are on the shelf — edit prices/stock "
                "or delete them, then add your own.")
    with st.expander("➕ Add product"):
        with st.form("add_product"):
            name = st.text_input("Product name")
            c1, c2 = st.columns(2)
            category = c1.selectbox("Category", CATEGORIES)
            unit = c2.selectbox("Unit", UNITS)
            c3, c4 = st.columns(2)
            price = c3.number_input("Price", min_value=0.0, step=0.5)
            stock = c4.number_input("Stock qty", min_value=0.0,
                                    step=1.0)
            c5, c6 = st.columns(2)
            offer = c5.number_input(
                "Offer price (0 = no offer)", min_value=0.0, step=0.5)
            featured = c6.checkbox("⭐ Popular / featured")
            expiry = st.date_input("Expiry date (optional)",
                                   value=None)
            supplier = st.text_input("Supplier name (optional)")
            cost_price = st.number_input(
                "Cost price (for stock value)", min_value=0.0,
                step=0.5)
            image_url = st.text_input("Image URL (optional)")
            if image_url.strip():
                st.image(image_url.strip(), width=140)
            if st.form_submit_button("Add product", type="primary"):
                try:
                    add_product(
                        state, name, category, price, unit, stock,
                        image_url, offer_price=offer,
                        featured=featured,
                        expiry_date=expiry.isoformat()
                        if expiry else "", supplier=supplier,
                        cost_price=cost_price,
                        branch_id=write_branch)
                    _save(state)
                    st.success("Product added.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    with st.expander("🛠️ Bulk price / stock edit"):
        with st.form("bulk_edit"):
            bulk_cat = st.selectbox("Category", ["All"] + CATEGORIES)
            c1, c2 = st.columns(2)
            pct = c1.number_input(
                "Price change % (example 10 or -5)", step=1.0)
            stock_add = c2.number_input("Add stock qty", step=1.0)
            if st.form_submit_button("Apply to products"):
                changed = bulk_edit_products(
                    state, bulk_cat, pct, stock_add,
                    branch_id=write_branch)
                _save(state)
                st.success("Updated %d product(s)." % changed)
                st.rerun()
    search = st.text_input("🔎 Search products", key="admin_search")
    for p in visible_products(state, "All", search) + \
            [p for p in state["products"] if p.get("hidden")
             and search.strip().lower() in p["name"].lower()]:
        with st.expander("%s %s — %s/%s · stock %s%s" % (
                CATEGORY_ICONS.get(p["category"], ""), p["name"],
                money(state, p["price"]), p["unit"],
                _qty_text(product_branch_stock(
                    p, None if branch_id == "All" else branch_id)),
                " · hidden" if p.get("hidden") else "")):
            with st.form("edit_" + p["id"]):
                name = st.text_input("Name", value=p["name"])
                c1, c2 = st.columns(2)
                category = c1.selectbox(
                    "Category", CATEGORIES,
                    index=CATEGORIES.index(
                        normalize_category(p["category"])))
                unit = c2.selectbox(
                    "Unit", UNITS,
                    index=UNITS.index(p["unit"])
                    if p["unit"] in UNITS else 1)
                c3, c4 = st.columns(2)
                price = c3.number_input("Price", min_value=0.0,
                                        value=float(p["price"]),
                                        step=0.5)
                stock = c4.number_input(
                    "Stock qty (%s)" % branch_name(
                        state, write_branch),
                    min_value=0.0,
                    value=float(product_branch_stock(
                        p, write_branch)), step=1.0)
                c5, c6 = st.columns(2)
                offer = c5.number_input(
                    "Offer price (0 = no offer)", min_value=0.0,
                    value=float(p.get("offer_price") or 0), step=0.5)
                featured = c6.checkbox(
                    "⭐ Popular / featured",
                    value=bool(p.get("featured")))
                try:
                    exp_val = date.fromisoformat(
                        p["expiry_date"][:10]) \
                        if p.get("expiry_date") else None
                except Exception:
                    exp_val = None
                expiry = st.date_input("Expiry date (optional)",
                                       value=exp_val)
                supplier = st.text_input(
                    "Supplier name (optional)",
                    value=p.get("supplier", ""))
                cost_price = st.number_input(
                    "Cost price (for stock value)", min_value=0.0,
                    value=float(p.get("cost_price") or 0), step=0.5)
                image_url = st.text_input(
                    "Image URL (optional)",
                    value=p.get("image_url", ""))
                if image_url.strip():
                    st.image(image_url.strip(), width=140)
                hidden = st.checkbox("Hide from shop",
                                     value=bool(p.get("hidden")))
                if st.form_submit_button("Save product"):
                    update_product(
                        state, p["id"], name=name, category=category,
                        unit=unit, price=price, stock=stock,
                        image_url=image_url, hidden=hidden,
                        offer_price=offer, featured=featured,
                        expiry_date=expiry.isoformat()
                        if expiry else "", supplier=supplier,
                        cost_price=cost_price,
                        branch_id=write_branch)
                    _save(state)
                    st.success("Saved.")
                    st.rerun()
            if p.get("manual_out"):
                if st.button("✅ Mark in stock",
                             key="pin_" + p["id"]):
                    set_manual_out(state, p["id"], False)
                    _save(state)
                    st.rerun()
            elif st.button("❌ Mark out of stock",
                           key="pout_" + p["id"]):
                set_manual_out(state, p["id"], True)
                _save(state)
                st.rerun()
            confirm = st.checkbox("Confirm delete " + p["name"],
                                  key="delc_" + p["id"])
            if st.button("🗑 Delete product", key="del_" + p["id"],
                         disabled=not confirm):
                delete_product(state, p["id"])
                _save(state)
                st.rerun()


def admin_billing(state, branch_id="All", user=None):
    write_branch = _effective_admin_branch(state, branch_id)
    st.subheader("🧾 Billing — %s" % branch_name(
        state, write_branch))
    bill_cart = st.session_state.setdefault("bill_cart", {})
    search = st.text_input("🔎 Search product to add",
                           key="bill_search")
    for p in visible_products(state, "All", search)[:20]:
        c1, c2 = st.columns([3, 1])
        c1.write("**%s** · %s/%s · stock %s%s" % (
            p["name"], money(state, effective_price(p)), p["unit"],
            _qty_text(product_branch_stock(p, write_branch)),
            " · ❌ Out of stock"
            if is_out_of_stock(p, write_branch) else ""))
        if c2.button("➕ Add", key="billadd_" + p["id"],
                     disabled=is_out_of_stock(p, write_branch)):
            bill_cart[p["id"]] = bill_cart.get(p["id"], 0) + 1
            st.rerun()
    if bill_cart:
        st.markdown("**Bill items**")
        for line in cart_lines(state, bill_cart):
            c1, c2, c3, c4 = st.columns([3, 1, 1, 1])
            c1.write("%s — %s" % (line["name"],
                                  money(state, line["total"])))
            if c2.button("➖", key="billminus_" + line["product_id"]):
                bill_cart[line["product_id"]] -= 1
                if bill_cart[line["product_id"]] <= 0:
                    bill_cart.pop(line["product_id"], None)
                st.rerun()
            c3.write("### %s" % _qty_text(line["qty"]))
            if c4.button("➕", key="billplus_" + line["product_id"]):
                bill_cart[line["product_id"]] += 1
                st.rerun()
        c1, c2, c3 = st.columns(3)
        discount_pct = c1.number_input(
            "Discount %", min_value=0.0, max_value=100.0, step=1.0,
            key="bill_discount")
        payment = c2.selectbox("Payment", PAYMENT_METHODS,
                               key="bill_payment")
        paid = c3.number_input("Paid amount", min_value=0.0,
                               step=1.0, key="bill_paid")
        calc = bill_calc(state, bill_cart, discount_pct, paid)
        st.markdown(
            '<div class="card">Subtotal: <b>%s</b> · Discount: '
            '<b>-%s</b><br>Total: <b>%s</b> · Paid: <b>%s</b><br>'
            'Change: <b>%s</b> · Due: <b>%s</b></div>' % (
                money(state, calc["subtotal"]),
                money(state, calc["discount"]),
                money(state, calc["total"]),
                money(state, calc["paid"]),
                money(state, calc["change"]),
                money(state, calc["due"])), unsafe_allow_html=True)
        c1, c2 = st.columns(2)
        cust_name = c1.text_input("Customer name (optional)",
                                  key="bill_name")
        cust_phone = c2.text_input("Customer phone (optional)",
                                   key="bill_phone")
        if st.button("✅ Save bill", type="primary",
                     use_container_width=True):
            try:
                bill = create_bill(state, bill_cart, cust_name,
                                   cust_phone, discount_pct, payment,
                                   paid, branch_id=write_branch)
                _save(state)
                st.session_state.bill_cart = {}
                st.session_state.last_bill = bill["id"]
                st.success("Bill %s saved. Change %s" % (
                    bill["id"], money(state, bill["change"])))
                st.rerun()
            except ValueError as exc:
                st.error(str(exc))
        if st.button("🗑 Clear bill"):
            st.session_state.bill_cart = {}
            st.rerun()
    last = find_bill(state, st.session_state.get("last_bill", ""))
    if last:
        st.markdown("**Last bill: %s** · %s · Total %s" % (
            last["id"], last["status"], money(state, last["total"])))
        _print_buttons(state, last)
    st.markdown("**All bills**")
    bills = [b for b in reversed(state.get("bills", []))
             if branch_id == "All" or b.get(
                 "branch_id", DEFAULT_BRANCH_ID) == branch_id]
    if not bills:
        st.info("No bills yet.")
    for b in bills[:30]:
        with st.expander("%s · %s · %s · %s · %s" % (
                b["id"], b["status"], b["payment_method"],
                money(state, b["total"]),
                str(b["created_at"])[:16].replace("T", " "))):
            for l in b["items"]:
                st.write("• %s × %s — %s" % (
                    l["name"], _qty_text(l["qty"]),
                    money(state, l["total"])))
            st.write("Paid %s · Change %s · Due %s" % (
                money(state, b["paid"]), money(state, b["change"]),
                money(state, b["due"])))
            _print_buttons(state, b)
            if b["status"] != "Void" and st.button(
                    "Void bill " + b["id"], key="void_" + b["id"]):
                void_bill(state, b["id"])
                _save(state)
                st.rerun()


def admin_stock(state, branch_id="All", user=None):
    write_branch = _effective_admin_branch(state, branch_id)
    st.subheader("📦 Stock — %s" % (
        "All branches" if branch_id == "All"
        else branch_name(state, branch_id)))
    rep = stock_value_report(
        state, None if branch_id == "All" else branch_id)
    c1, c2 = st.columns(2)
    c1.metric("Stock value (cost)", money(state, rep["total_cost"]))
    c2.metric("Stock value (sale price)",
              money(state, rep["total_sale"]))
    st.caption("Out of stock: %d · Low stock: %d" % (
        rep["out_count"], rep["low_count"]))
    out = out_of_stock_products(
        state, None if branch_id == "All" else branch_id)
    if out:
        st.error("❌ Out of stock: " + ", ".join(
            p["name"] for p in out))
    low = [p for p in low_stock_products(
        state, branch_id=None if branch_id == "All" else branch_id)
        if not is_out_of_stock(
            p, None if branch_id == "All" else branch_id)]
    if low:
        st.warning("⚠️ Low stock: " + ", ".join(
            "%s (%s)" % (p["name"], _qty_text(
                product_branch_stock(
                    p, None if branch_id == "All" else branch_id)))
            for p in low))
    notify = [r for r in reversed(state.get("notify_requests", []))
              if not r.get("done")]
    if notify:
        st.markdown("**🔔 Notify-me requests (%d)**" % len(notify))
        for r in notify:
            c1, c2, c3 = st.columns([3, 1, 1])
            c1.write("%s — %s · 📞 %s" % (
                r["product_name"], r["name"], r["phone"]))
            link = whatsapp_link(
                r["phone"], "Hello %s, %s is back in stock at %s."
                % (r["name"], r["product_name"],
                   state["settings"].get("shop_name", "our shop")))
            if link:
                c2.link_button("💬 WhatsApp", link)
            if c3.button("Done", key="ntfdone_" + r["id"]):
                r["done"] = True
                _save(state)
                st.rerun()
    names = {p["id"]: "%s (stock %s %s)" % (
        p["name"], _qty_text(product_branch_stock(
            p, write_branch)), p["unit"])
        for p in state["products"]}
    if not names:
        st.info("No products yet.")
        return
    with st.expander("➕ Stock in — purchase from supplier"):
        with st.form("stock_purchase"):
            pid = st.selectbox("Product", list(names),
                               format_func=lambda i: names[i])
            c1, c2 = st.columns(2)
            qty = c1.number_input("Quantity in", min_value=0.0,
                                  step=1.0)
            cost = c2.number_input("Cost price per unit",
                                   min_value=0.0, step=0.5)
            supplier = st.text_input("Supplier name")
            when = st.date_input("Purchase date", value=date.today())
            if st.form_submit_button("Add stock", type="primary"):
                try:
                    add_stock_purchase(
                        state, pid, qty, supplier, cost,
                        when=when.isoformat(),
                        branch_id=write_branch)
                    _save(state)
                    st.success("Stock added.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    with st.expander("🛠️ Stock adjustment (damage / count / correction)"):
        with st.form("stock_adjust"):
            pid = st.selectbox("Product", list(names),
                               format_func=lambda i: names[i],
                               key="adj_pid")
            qty_change = st.number_input(
                "Quantity change (+ add / - remove)", step=1.0)
            reason = st.text_input(
                "Reason (example: damaged, counted)")
            if st.form_submit_button("Save adjustment"):
                try:
                    adjust_stock(state, pid, qty_change, reason,
                                 branch_id=write_branch)
                    _save(state)
                    st.success("Stock adjusted.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    st.markdown("**Current stock**")
    st.table([{"Product": r["name"],
               "Stock": "%s %s" % (_qty_text(r["stock"]), r["unit"]),
               "Status": "❌ Out" if r["out"] else "✅ In",
               "Cost value": money(state, r["value_cost"]),
               "Sale value": money(state, r["value_sale"])}
              for r in rep["rows"]])
    for p in state["products"]:
        c1, c2 = st.columns([3, 1])
        c1.write("%s — stock %s %s%s" % (
            p["name"], _qty_text(product_branch_stock(
                p, None if branch_id == "All" else branch_id)),
            p["unit"], " · ❌ Out of stock" if is_out_of_stock(
                p, None if branch_id == "All" else branch_id)
            else ""))
        if p.get("manual_out"):
            if c2.button("✅ Mark in stock", key="in_" + p["id"]):
                set_manual_out(state, p["id"], False)
                _save(state)
                st.rerun()
        elif c2.button("❌ Mark out", key="out_" + p["id"]):
            set_manual_out(state, p["id"], True)
            _save(state)
            st.rerun()
    st.markdown("**Stock history**")
    hist_pid = st.selectbox(
        "History for", [""] + list(names),
        format_func=lambda i: "All products" if not i else names[i],
        key="hist_pid")
    rows = stock_history(state, hist_pid, branch_id)
    if rows:
        st.table([{"Date": str(r["created_at"])[:16]
                   .replace("T", " "),
                   "Product": r["product_name"], "Type": r["kind"],
                   "Qty": "%+g" % r["qty_change"],
                   "Stock after": _qty_text(r["stock_after"]),
                   "Supplier/Reason": r.get("supplier")
                   or r.get("reason", ""), "Ref": r.get("ref", "")}
                  for r in rows[:50]])
    else:
        st.info("No stock history yet.")



def admin_inventory(state, branch_id="All", user=None):
    st.subheader("🗃️ Inventory dashboard")
    write_branch = _effective_admin_branch(state, branch_id)
    inv = inventory_dashboard(
        state, branch_id=None if branch_id == "All" else branch_id)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Total products", inv["total_products"])
    c2.metric("Total stock units", _qty_text(inv["total_units"]))
    c3.metric("Stock value (cost)", money(state, inv["value_cost"]))
    c4.metric("Stock value (sale)", money(state, inv["value_sale"]))
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("⚠️ Low stock", inv["low_count"])
    c2.metric("❌ Out of stock", inv["out_count"])
    c3.metric("⏳ Near expiry (30 days)", inv["near_expiry_count"])
    c4.metric("Today stock in / out", "%s / %s" % (
        _qty_text(inv["stock_in_today"]),
        _qty_text(inv["stock_out_today"])))
    st.download_button("⬇️ Download inventory CSV",
                       inventory_csv(
                           state, None if branch_id == "All"
                           else branch_id),
                       file_name="inventory.csv", mime="text/csv")
    st.markdown("**Category-wise stock**")
    if inv["by_category"]:
        st.table([{"Category": "%s %s" % (
                        CATEGORY_ICONS.get(c["category"], "🛒"),
                        c["category"]),
                   "Products": c["products"],
                   "Units": _qty_text(c["units"]),
                   "Cost value": money(state, c["value_cost"]),
                   "Sale value": money(state, c["value_sale"])}
                  for c in inv["by_category"]])
    else:
        st.info("No products yet.")

    def _plist(title, items, extra=None):
        st.markdown("**%s (%d)**" % (title, len(items)))
        if not items:
            st.caption("None.")
            return
        for x in items:
            c1, c2 = st.columns([3, 1])
            note = (" · " + extra(x)) if extra else ""
            c1.write("%s — stock %s %s%s" % (
                x["name"], _qty_text(product_branch_stock(
                    x, None if branch_id == "All" else branch_id)),
                x["unit"], note))
            if x.get("manual_out"):
                if c2.button("✅ Mark in", key="inv_in_" + x["id"]):
                    set_manual_out(state, x["id"], False)
                    _save(state)
                    st.rerun()
            elif c2.button("❌ Mark out", key="inv_out_" + x["id"]):
                set_manual_out(state, x["id"], True)
                _save(state)
                st.rerun()

    _plist("⚠️ Low stock", inv["low_stock"])
    _plist("❌ Out of stock", inv["out_of_stock"])
    _plist("⏳ Near expiry / expired (30 days)", inv["near_expiry"],
           extra=lambda x: "expiry " + str(x.get("expiry_date", "")))
    st.markdown("**💰 Top stock value products**")
    if inv["top_value"]:
        st.table([{"Product": r["name"], "Category": r["category"],
                   "Stock": "%s %s" % (_qty_text(r["stock"]), r["unit"]),
                   "Sale value": money(state, r["value_sale"]),
                   "Cost value": money(state, r["value_cost"])}
                  for r in inv["top_value"]])
    st.markdown("**🐌 Slow / dead stock (no sale yet)**")
    if inv["dead_stock"]:
        st.table([{"Product": r["name"], "Category": r["category"],
                   "Stock": "%s %s" % (_qty_text(r["stock"]), r["unit"]),
                   "Sale value": money(state, r["value_sale"])}
                  for r in inv["dead_stock"]])
    else:
        st.caption("None — every stocked product has sold.")
    st.markdown("**🕘 Recent stock movements**")
    if inv["recent_movements"]:
        st.table([{"Date": str(r["created_at"])[:16].replace("T", " "),
                   "Product": r["product_name"], "Type": r["kind"],
                   "Qty": "%+g" % r["qty_change"],
                   "Stock after": _qty_text(r["stock_after"]),
                   "Ref": r.get("ref", "")}
                  for r in inv["recent_movements"]])
    else:
        st.caption("No stock movements yet.")
    names = {x["id"]: "%s (stock %s %s)" % (
        x["name"], _qty_text(product_branch_stock(
            x, write_branch)), x["unit"])
        for x in state["products"]}
    if names:
        with st.expander("➕ Quick add stock"):
            with st.form("inv_add_stock"):
                pid = st.selectbox("Product", list(names),
                                   format_func=lambda i: names[i],
                                   key="inv_pid")
                c1, c2 = st.columns(2)
                qty = c1.number_input("Quantity in", min_value=0.0,
                                      step=1.0, key="inv_qty")
                cost = c2.number_input("Cost price per unit",
                                       min_value=0.0, step=0.5,
                                       key="inv_cost")
                supplier = st.text_input("Supplier name",
                                         key="inv_supplier")
                if st.form_submit_button("Add stock", type="primary"):
                    try:
                        add_stock_purchase(
                            state, pid, qty, supplier, cost,
                            branch_id=write_branch)
                        _save(state)
                        st.success("Stock added.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))


def admin_settings(state, branch_id="All", user=None):
    st.subheader("⚙️ Settings")
    s = state["settings"]
    with st.form("settings"):
        shop_name = st.text_input("Shop name",
                                  value=s.get("shop_name", ""))
        shop_phone = st.text_input("Shop phone / WhatsApp",
                                   value=s.get("shop_phone", ""))
        currency = st.text_input("Currency (example QAR, Rs., $)",
                                 value=s.get("currency", "QAR"))
        c1, c2 = st.columns(2)
        delivery = c1.number_input(
            "Delivery charge", min_value=0.0,
            value=float(s.get("delivery_charge") or 0), step=1.0)
        min_order = c2.number_input(
            "Minimum order (0 = none)", min_value=0.0,
            value=float(s.get("min_order") or 0), step=1.0)
        c3, c4 = st.columns(2)
        free_above = c3.number_input(
            "Free delivery above (0 = off)", min_value=0.0,
            value=float(s.get("free_delivery_above") or 0), step=1.0)
        low_stock = c4.number_input(
            "Low-stock warning at qty", min_value=0.0,
            value=float(s.get("low_stock_threshold") or 5), step=1.0)
        c5, c6 = st.columns(2)
        open_t = c5.time_input(
            "Shop open time",
            value=_parse_hm(s.get("open_time"), dtime(8, 0)))
        close_t = c6.time_input(
            "Shop close time",
            value=_parse_hm(s.get("close_time"), dtime(22, 0)))
        st.markdown("**🏦 Bank transfer (online order)**")
        st.caption("Fill bank details to show Bank transfer at "
                   "checkout. Leave empty to hide it.")
        bank_name = st.text_input(
            "Bank name", value=s.get("bank_name", ""))
        c7, c8 = st.columns(2)
        bank_account = c7.text_input(
            "Bank account number",
            value=s.get("bank_account", ""))
        bank_iban = c8.text_input(
            "IBAN", value=s.get("bank_iban", ""))
        slots_text = st.text_area(
            "Order time slots (one per line)",
            value="\n".join(get_time_slots(state)))
        if st.form_submit_button("Save settings", type="primary"):
            s.update(shop_name=shop_name.strip(),
                     shop_phone=shop_phone.strip(),
                     currency=currency.strip() or "QAR",
                     delivery_charge=float(delivery),
                     min_order=float(min_order),
                     free_delivery_above=float(free_above),
                     low_stock_threshold=float(low_stock),
                     open_time=open_t.strftime("%H:%M"),
                     close_time=close_t.strftime("%H:%M"),
                     bank_name=bank_name.strip(),
                     bank_account=bank_account.strip(),
                     bank_iban=bank_iban.strip(),
                     time_slots=[x.strip() for x in
                                 slots_text.splitlines()
                                 if x.strip()]
                     or list(DEFAULT_TIME_SLOTS))
            _save(state)
            st.success("Settings saved.")
            st.rerun()
    user = user or _admin_user()
    if user.get("role") == "main":
        with st.expander("🏪 Branches (multi branch)"):
            for b in branch_list(state):
                st.write("**%s** (%s) · %s · %s%s" % (
                    b["name"], b["id"], b.get("address", ""),
                    b.get("phone", ""),
                    "" if b.get("active", True) else " · OFF"))
                st.caption("Customer link: ?branch=%s&embed=true"
                           % b["id"])
                with st.form("edit_branch_" + b["id"]):
                    bname = st.text_input("Branch name",
                                          value=b["name"])
                    baddr = st.text_input(
                        "Address", value=b.get("address", ""))
                    bphone = st.text_input(
                        "Phone / WhatsApp", value=b.get("phone", ""))
                    c1, c2 = st.columns(2)
                    bdel = c1.number_input(
                        "Delivery charge (-1 = shop setting)",
                        value=float(b["delivery_charge"])
                        if b.get("delivery_charge") is not None
                        else -1.0, step=1.0)
                    bmin = c2.number_input(
                        "Minimum order (-1 = shop setting)",
                        value=float(b["min_order"])
                        if b.get("min_order") is not None else -1.0,
                        step=1.0)
                    c3, c4 = st.columns(2)
                    bopen = c3.text_input(
                        "Open time (HH:MM, blank = shop)",
                        value=b.get("open_time", ""))
                    bclose = c4.text_input(
                        "Close time (HH:MM, blank = shop)",
                        value=b.get("close_time", ""))
                    bactive = st.checkbox(
                        "Branch open/active",
                        value=bool(b.get("active", True)))
                    if st.form_submit_button("Save branch"):
                        update_branch(
                            state, b["id"], name=bname.strip(),
                            address=baddr.strip(),
                            phone=bphone.strip(),
                            delivery_charge=None if bdel < 0
                            else float(bdel),
                            min_order=None if bmin < 0
                            else float(bmin),
                            open_time=bopen.strip(),
                            close_time=bclose.strip(),
                            active=bactive)
                        _save(state)
                        st.success("Branch saved.")
                        st.rerun()
            with st.form("add_branch"):
                st.markdown("**➕ Add new branch**")
                nname = st.text_input("New branch name")
                naddr = st.text_input("New branch address")
                nphone = st.text_input("New branch phone")
                if st.form_submit_button("Add branch",
                                         type="primary"):
                    try:
                        create_branch(state, nname, naddr, nphone)
                        _save(state)
                        st.success("Branch added. Add stock for "
                                   "this branch in Stock tab.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        with st.expander("👥 Sub-admins (multi admin)"):
            for u in state.get("sub_admins", []):
                st.write("**%s** · 🏪 %s · %s · %s" % (
                    u["username"],
                    branch_name(state, u["branch_id"]),
                    ", ".join(u.get("permissions", [])) or "none",
                    "active" if u.get("active", True) else "OFF"))
                with st.form("edit_sub_" + u["id"]):
                    blabels = {b["id"]: b["name"]
                               for b in branch_list(state)}
                    ubranch = st.selectbox(
                        "Branch", list(blabels),
                        index=list(blabels).index(u["branch_id"])
                        if u["branch_id"] in blabels else 0,
                        format_func=lambda i: blabels[i])
                    uperms = st.multiselect(
                        "Permissions (tick sections)",
                        ADMIN_PERMISSIONS,
                        default=u.get("permissions", []))
                    uactive = st.checkbox(
                        "Active", value=bool(u.get("active", True)))
                    unewpw = st.text_input(
                        "New password (blank = keep)",
                        type="password")
                    if st.form_submit_button("Save sub-admin"):
                        try:
                            update_sub_admin(
                                state, u["id"], ubranch, uperms,
                                uactive, unewpw)
                            _save(state)
                            st.success("Saved.")
                            st.rerun()
                        except ValueError as exc:
                            st.error(str(exc))
                if st.button("🗑 Delete " + u["username"],
                             key="delsub_" + u["id"]):
                    delete_sub_admin(state, u["id"])
                    _save(state)
                    st.rerun()
            with st.form("add_sub"):
                st.markdown("**➕ Add sub-admin**")
                suname = st.text_input("Username")
                supw = st.text_input("Password", type="password")
                blabels = {b["id"]: b["name"]
                           for b in branch_list(state)}
                subranch = st.selectbox(
                    "Branch", list(blabels),
                    format_func=lambda i: blabels[i],
                    key="new_sub_branch")
                superms = st.multiselect(
                    "Permissions (tick sections)", ADMIN_PERMISSIONS,
                    default=["Billing", "Orders"],
                    key="new_sub_perms")
                if st.form_submit_button("Add sub-admin",
                                         type="primary"):
                    try:
                        create_sub_admin(state, suname, supw,
                                         subranch, superms)
                        _save(state)
                        st.success("Sub-admin added.")
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        with st.expander("👀 Who logged in"):
            logs = list(reversed(state.get("login_log", [])))
            if logs:
                st.table([{"User": x["username"],
                           "Role": x["role"],
                           "Branch": x.get("branch_name", ""),
                           "Time": str(x["time"])[:16]
                           .replace("T", " ")}
                          for x in logs[:30]])
            else:
                st.caption("No logins recorded yet.")
    with st.expander("🎟️ Coupons"):
        for cpn in state.get("coupons", []):
            st.write("**%s** · %s %s · min %s · %s" % (
                cpn["code"],
                cpn["value"], "%" if cpn["kind"] == "percent"
                else money(state, cpn["value"]),
                money(state, cpn.get("min_order", 0)),
                "active" if cpn.get("active", True) else "off"))
            if st.button("Turn %s %s" % (
                    cpn["code"],
                    "off" if cpn.get("active", True) else "on"),
                    key="cpn_" + cpn["code"]):
                cpn["active"] = not cpn.get("active", True)
                _save(state)
                st.rerun()
        with st.form("add_coupon"):
            code = st.text_input("Coupon code (example SAVE10)")
            kind = st.selectbox("Discount type",
                                ["percent", "fixed"],
                                format_func=lambda k:
                                "Percent %" if k == "percent"
                                else "Fixed amount")
            c1, c2 = st.columns(2)
            value = c1.number_input("Discount value", min_value=0.0,
                                    step=1.0)
            cmin = c2.number_input("Minimum order", min_value=0.0,
                                   step=1.0)
            if st.form_submit_button("Add coupon"):
                try:
                    add_coupon(state, code, kind, value, cmin)
                    _save(state)
                    st.success("Coupon added.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
    if user.get("role") == "main":
     with st.expander("🔑 Change admin password"):
         with st.form("change_pw"):
             current = st.text_input("Current password", type="password")
             new = st.text_input("New password", type="password")
             if st.form_submit_button("Change password"):
                 try:
                     change_admin_password(state, current, new)
                     _save(state)
                     st.success("Password changed.")
                 except ValueError as exc:
                     st.error(str(exc))



def admin_reports(state, branch_id="All", user=None):
    st.subheader("📊 Reports")
    summ = dashboard_summary(state, branch_id=branch_id)
    sval = stock_value_report(
        state, None if branch_id == "All" else branch_id)
    st.markdown("**Billing & stock**")
    st.table([
        {"Item": "Today billing (%d bills)" % summ["today_bills"],
         "Amount": money(state, summ["today_billing_total"])},
        {"Item": "Stock value (cost)",
         "Amount": money(state, sval["total_cost"])},
        {"Item": "Stock value (sale price)",
         "Amount": money(state, sval["total_sale"])},
        {"Item": "Out of stock products",
         "Amount": str(sval["out_count"])},
        {"Item": "Low stock products",
         "Amount": str(sval["low_count"])}])
    rep_data = sales_report(state, branch_id)
    st.markdown("**Sales by day**")
    if rep_data["by_day"]:
        st.table([{"Date": day, "Orders": v["orders"],
                   "Sales": money(state, v["sales"])}
                  for day, v in sorted(rep_data["by_day"].items(),
                                       reverse=True)])
    else:
        st.info("No sales yet.")
    st.markdown("**Sales by category**")
    if rep_data["by_category"]:
        st.table([{"Category": "%s %s" % (
                       CATEGORY_ICONS.get(c, ""), c),
                   "Sales": money(state, v)}
                  for c, v in sorted(rep_data["by_category"].items(),
                                     key=lambda kv: -kv[1])])
    st.markdown("**Top products**")
    if rep_data["top_products"]:
        st.table([{"Product": name, "Qty sold": _qty_text(v["qty"]),
                   "Sales": money(state, v["sales"])}
                  for name, v in rep_data["top_products"][:10]])
    st.markdown("**Customers**")
    if rep_data["customers"]:
        st.table([{"Name": c["name"], "Phone": c["phone"],
                   "Orders": c["orders"],
                   "Spent": money(state, c["spent"])}
                  for c in rep_data["customers"]])
        for c in rep_data["customers"][:10]:
            link = whatsapp_link(c["phone"])
            if link:
                st.link_button("💬 WhatsApp %s" % c["name"], link)


def admin_page(state):
    user = _admin_user()
    st.header("🏪 Admin — %s (%s)" % (user["username"],
                                      user["role"]))
    if user.get("role") == "main":
        labels = {"All": "🌍 All branches"}
        labels.update({b["id"]: "🏪 " + b["name"]
                       for b in branch_list(state)})
        current = st.session_state.get("admin_branch", "All")
        branch_id = st.selectbox(
            "Branch", list(labels),
            index=list(labels).index(current)
            if current in labels else 0,
            format_func=lambda i: labels[i], key="admin_branch_sel")
        st.session_state.admin_branch = branch_id
        if branch_id == "All" and len(branch_list(state)) > 1:
            st.markdown("**All branches summary**")
            st.table([{"Branch": x["name"], "Orders": x["orders"],
                       "Pending": x["pending"],
                       "Sales": money(state, x["sales"]),
                       "Stock units": _qty_text(x["stock_units"])}
                      for x in branch_summary(state)])
    else:
        branch_id = user.get("branch_id", DEFAULT_BRANCH_ID)
        st.info("🏪 Your branch: %s" % branch_name(state, branch_id))
    summ = dashboard_summary(state, branch_id=branch_id)
    c1, c2 = st.columns(2)
    c1.metric("Today orders", summ["today_orders"])
    c2.metric("Pending", summ["pending"])
    c3, c4 = st.columns(2)
    c3.metric("Delivered", summ["delivered"])
    c4.metric("Sales total", money(state, summ["sales_total"]))
    if summ["pending"]:
        newest = pending_orders(state, branch_id)
        st.error("🔔 %d NEW online order(s) pending! Newest: %s — "
                 "open 📋 Orders tab." % (
                     summ["pending"],
                     ", ".join(o["id"] for o in newest[:5])))
    st.caption("Collected %s · Pending amount %s · Products %d · "
               "Today slot orders %d" % (
                   money(state, summ["collected"]),
                   money(state, summ["pending_amount"]),
                   summ["products"], summ["today_slot_orders"]))
    c5, c6 = st.columns(2)
    c5.metric("Today billing (%d bills)" % summ["today_bills"],
              money(state, summ["today_billing_total"]))
    c6.metric("❌ Out of stock", summ["out_of_stock"])
    if summ["notify_pending"]:
        st.info("🔔 %d notify-me request(s) waiting — see Stock tab."
                % summ["notify_pending"])
    low = low_stock_products(
        state, branch_id=None if branch_id == "All" else branch_id)
    if low:
        st.warning("⚠️ Low stock: " + ", ".join(
            "%s (%s)" % (p["name"], _qty_text(product_branch_stock(
                p, None if branch_id == "All" else branch_id)))
            for p in low[:10]))
    near = near_expiry_products(state)
    if near:
        st.warning("⏳ Near expiry / expired: " + ", ".join(
            "%s (%s)" % (p["name"], p.get("expiry_date", ""))
            for p in near[:10]))
    icons = {"Billing": "🧾 Billing", "Orders": "📋 Orders",
             "Products": "🧺 Products", "Stock": "📦 Stock",
             "Inventory": "🗃️ Inventory", "Reports": "📊 Reports",
             "Settings": "⚙️ Settings"}
    sections = allowed_sections(user)
    if not sections:
        st.warning("No section permission. Ask main admin.")
    else:
        tab = st.radio("Admin section",
                       [icons[x] for x in sections],
                       horizontal=True,
                       label_visibility="collapsed")
        section = [k for k, v in icons.items() if v == tab][0]
        if section == "Billing":
            admin_billing(state, branch_id, user)
        elif section == "Orders":
            admin_orders(state, branch_id, user)
        elif section == "Products":
            admin_products(state, branch_id, user)
        elif section == "Stock":
            admin_stock(state, branch_id, user)
        elif section == "Inventory":
            admin_inventory(state, branch_id, user)
        elif section == "Reports":
            admin_reports(state, branch_id, user)
        else:
            admin_settings(state, branch_id, user)
    if st.button("Logout"):
        st.session_state.admin = False
        st.session_state.pop("admin_user", None)
        st.session_state.page = "shop"
        st.rerun()


def main():
    st.set_page_config(page_title="Supermarket", page_icon="🛒",
                       layout="centered")
    st.markdown(CSS, unsafe_allow_html=True)
    state = _get_state()
    page = st.session_state.setdefault("page", "shop")
    params = st.query_params
    if params.get("admin") == "1" and page == "shop" \
            and not st.session_state.get("admin"):
        page = "admin"
    if params.get("branch"):
        bid = resolve_branch_id(state, params.get("branch"))
        if st.session_state.get("branch_id") != bid:
            st.session_state.branch_id = bid
            st.session_state.cart = {}
    cart_count = sum(
        (st.session_state.get("cart") or {}).values())
    with st.container(key="bottom_nav"):
        nav = st.columns(4)
        for col, label, target in (
                (nav[0], "📁 Folders", "shop"),
                (nav[1], "🧺 Cart (%d)" % cart_count
                 if cart_count else "🧺 Cart", "cart"),
                (nav[2], "🔎 My order", "myorder"),
                (nav[3], "🔐 Admin", "admin")):
            if col.button(
                    label, use_container_width=True,
                    key="nav_" + target,
                    type="primary" if page == target
                    or (target == "shop" and page == "done")
                    else "secondary"):
                st.session_state.page = target
                if target == "shop":
                    st.session_state.shop_folder = None
                    st.session_state.shop_search = ""
                st.rerun()
    if page == "cart":
        cart_page(state)
    elif page == "done":
        done_page(state)
    elif page == "myorder":
        my_order_page(state)
    elif page == "admin":
        if st.session_state.get("admin"):
            admin_page(state)
        else:
            admin_login_page(state)
    else:
        shop_page(state)


if __name__ == "__main__" and st is not None:
    main()
