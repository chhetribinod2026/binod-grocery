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
                 "Chicken"), "expiry_date": "", "supplier": ""}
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
        },
        "counters": {"order": 1001, "product": 100},
        "products": starter_products(),
        "orders": [],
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


def low_stock_products(state, threshold=None):
    if threshold is None:
        threshold = float(state["settings"].get(
            "low_stock_threshold") or 5)
    return [p for p in state["products"]
            if not p.get("hidden") and float(p.get("stock") or 0)
            <= float(threshold)]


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
    lines = [s.get("shop_name") or "Supermarket",
             "Order: %s" % order["id"],
             "Placed: %s" % str(order.get("created_at", ""))[:16]
             .replace("T", " "),
             "Customer: %s (%s)" % (order["customer_name"],
                                    order["phone"]),
             order["fulfilment"] + (
                 " · %s · %s" % (order.get("slot_date", ""),
                                 order.get("time_slot", ""))
                 if order.get("time_slot") else ""),
             "-" * 32]
    for l in order["items"]:
        lines.append("%s x %s = %s" % (
            l["name"], "%g" % float(l["qty"]),
            money(state, l["total"])))
    lines += ["-" * 32,
              "Subtotal: %s" % money(state, order["subtotal"])]
    if order.get("discount"):
        lines.append("Discount (%s): -%s" % (
            order.get("coupon_code", ""),
            money(state, order["discount"])))
    lines += ["Delivery: %s" % money(state,
                                      order["delivery_charge"]),
              "TOTAL: %s" % money(state, order["total"]),
              "Paid: %s" % money(state, order.get("paid", 0)),
              "Status: %s" % order["status"],
              "Thank you!"]
    return "\n".join(lines)


def sales_report(state):
    by_day, by_cat, top, customers = {}, {}, {}, {}
    for o in state["orders"]:
        if o["status"] == "Cancelled":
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
                expiry_date="", supplier=""):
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
         "supplier": (supplier or "").strip()}
    state["products"].append(p)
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
    for k in ("price", "stock", "offer_price"):
        if k in fields:
            p[k] = float(fields[k] or 0)
    for k in ("hidden", "featured"):
        if k in fields:
            p[k] = bool(fields[k])
    p["starter"] = False
    return p


def delete_product(state, product_id):
    state["products"] = [p for p in state["products"]
                         if p["id"] != product_id]
    return True


def bulk_edit_products(state, category="All", price_percent=0.0,
                       stock_add=0.0):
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
            p["stock"] = max(0.0, float(p["stock"])
                             + float(stock_add))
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


def cart_total(state, cart, fulfilment="Delivery", coupon_code=""):
    lines = cart_lines(state, cart)
    subtotal = round(sum(l["total"] for l in lines), 2)
    discount = coupon_discount(state, coupon_code, subtotal)
    free_above = float(state["settings"].get(
        "free_delivery_above") or 0)
    delivery = float(state["settings"].get("delivery_charge") or 0) \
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
                time_slot="", coupon_code="", now=None):
    name = (name or "").strip()
    phone = (phone or "").strip()
    if not name or not phone:
        raise ValueError("Name and phone are needed.")
    if fulfilment not in ("Delivery", "Pickup"):
        fulfilment = "Delivery"
    if fulfilment == "Delivery" and not (address or "").strip():
        raise ValueError("Delivery address is needed.")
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
    calc = cart_total(state, cart, fulfilment, coupon_code)
    if not calc["lines"]:
        raise ValueError("Cart is empty.")
    min_order = float(state["settings"].get("min_order") or 0)
    if calc["subtotal"] < min_order:
        raise ValueError("Minimum order is %s."
                         % money(state, min_order))
    for line in calc["lines"]:
        p = find_product(state, line["product_id"])
        if p and float(p["stock"]) < line["qty"]:
            raise ValueError("Only %s %s of %s in stock."
                             % (p["stock"], p["unit"], p["name"]))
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
                  time_slot="All"):
    out = []
    for o in reversed(state["orders"]):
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
                p["stock"] = max(0.0, float(p["stock"]) - line["qty"])
        o["stock_deducted"] = True
    if status == "Cancelled" and o.get("stock_deducted"):
        for line in o["items"]:
            p = find_product(state, line["product_id"])
            if p:
                p["stock"] = float(p["stock"]) + line["qty"]
        o["stock_deducted"] = False
    o["status"] = status
    return o


def set_order_paid(state, order_id, paid):
    o = find_order(state, order_id)
    if not o:
        raise ValueError("Order not found.")
    o["paid"] = max(0.0, float(paid))
    return o


def dashboard_summary(state, today=None):
    today = today or datetime.now().date().isoformat()
    orders = state["orders"]
    live = [o for o in orders if o["status"] != "Cancelled"]
    return {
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
        "low_stock": len(low_stock_products(state)),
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
    for p in state.get("products", []):
        p["category"] = normalize_category(p.get("category"))
        p.setdefault("offer_price", 0.0)
        p.setdefault("featured", False)
        p.setdefault("expiry_date", "")
        p.setdefault("supplier", "")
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
.block-container {max-width: 760px; padding-top: 1rem;}
div.stButton > button {border-radius: 14px; min-height: 48px;
  font-weight: 600;}
div.stButton > button[kind="primary"] {background: #0b7a43;
  border-color: #0b7a43;}
.card {background: #eef7f1; border: 1px solid #cfe6d8;
  border-radius: 16px; padding: 14px 16px; margin: 8px 0;}
.hero {background: linear-gradient(135deg,#0b7a43,#12a35c);
  color: white; border-radius: 18px; padding: 18px; margin-bottom: 10px;}
.hero h2 {color: white; margin: 0;}
.price {color: #0b7a43; font-weight: 800; font-size: 1.05rem;}
.out {color: #b3261e; font-weight: 700;}
.old {color: #888; text-decoration: line-through;}
.offer {background:#b3261e; color:white; border-radius:8px;
  padding:1px 7px; font-weight:700; font-size:.85rem;}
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


def shop_page(state):
    s = state["settings"]
    st.markdown(
        '<div class="hero"><h2>🛒 %s</h2><div>Order online — '
        'delivery or pickup. Open %s-%s.%s</div></div>' % (
            s.get("shop_name") or "Supermarket",
            s.get("open_time", "08:00"), s.get("close_time", "22:00"),
            (" Call/WhatsApp: " + s["shop_phone"])
            if s.get("shop_phone") else ""),
        unsafe_allow_html=True)
    if not shop_is_open(state):
        st.warning("🌙 Shop closed now — you can still order "
                   "for a later time slot.")
    free_above = float(s.get("free_delivery_above") or 0)
    if free_above:
        st.info("🚚 Free delivery on orders above %s."
                % money(state, free_above))
    cart = st.session_state.setdefault("cart", {})
    wishlist = st.session_state.setdefault("wishlist", [])
    search = st.text_input("🔎 Search products", key="shop_search")
    counts = category_counts(state)
    category = st.session_state.setdefault("shop_category", "All")
    labels = ["All"] + CATEGORIES
    for row_start in range(0, len(labels), 4):
        cols = st.columns(4)
        for col, label in zip(cols, labels[row_start:row_start + 4]):
            n = sum(counts.values()) if label == "All" \
                else counts.get(label, 0)
            text = "%s %s (%d)" % (
                "🛒" if label == "All"
                else CATEGORY_ICONS.get(label, ""), label, n)
            if col.button(text, key="cat_" + label,
                          use_container_width=True,
                          type="primary" if category == label
                          else "secondary"):
                st.session_state.shop_category = label
                st.rerun()
    c1, c2 = st.columns(2)
    sort = c1.selectbox("Sort", SORT_OPTIONS)
    only_wish = c2.checkbox("❤️ My favourites only (%d)"
                            % len(wishlist))
    products = visible_products(state, category, search, sort)
    if only_wish:
        products = [p for p in products if p["id"] in wishlist]
    if not products:
        st.info("No products here yet. Please check again soon.")
    for p in products:
        in_stock = float(p["stock"]) > 0
        price = effective_price(p)
        on_offer = price < float(p["price"])
        with st.container(border=True):
            if p.get("image_url"):
                st.image(p["image_url"], width=140)
            st.markdown("**%s %s**%s" % (
                CATEGORY_ICONS.get(p["category"], ""), p["name"],
                " ⭐ Popular" if p.get("featured") else ""))
            offer_html = ""
            if on_offer:
                pct = round(100 * (1 - price / float(p["price"])))
                offer_html = (' <span class="old">%s</span> '
                              '<span class="offer">-%d%%</span>'
                              % (money(state, p["price"]), pct))
            st.markdown(
                '<span class="price">%s</span>%s / %s &nbsp; %s' % (
                    money(state, price), offer_html, p["unit"],
                    "✅ In stock" if in_stock
                    else '<span class="out">Out of stock</span>'),
                unsafe_allow_html=True)
            if p.get("expiry_date"):
                st.caption("Expiry: " + p["expiry_date"])
            qty = cart.get(p["id"], 0)
            c1, c2, c3, c4 = st.columns([1, 1, 2, 1])
            if c1.button("➖", key="minus_" + p["id"],
                         disabled=qty <= 0):
                cart[p["id"]] = max(0, qty - 1)
                if cart[p["id"]] == 0:
                    cart.pop(p["id"], None)
                st.rerun()
            c2.markdown("### %s" % _qty_text(qty))
            if c3.button("➕ Add", key="plus_" + p["id"],
                         disabled=not in_stock
                         or qty >= float(p["stock"])):
                cart[p["id"]] = qty + 1
                st.rerun()
            heart = "❤️" if p["id"] in wishlist else "🤍"
            if c4.button(heart, key="wish_" + p["id"]):
                if p["id"] in wishlist:
                    wishlist.remove(p["id"])
                else:
                    wishlist.append(p["id"])
                st.rerun()
    calc = cart_total(state, cart)
    if calc["lines"]:
        st.success("🛒 Cart: %d item(s) · Subtotal %s"
                   % (len(calc["lines"]),
                      money(state, calc["subtotal"])))
        if st.button("Go to cart & checkout ➜", type="primary",
                     use_container_width=True):
            st.session_state.page = "cart"
            st.rerun()

def cart_page(state):
    st.header("🛒 Your cart")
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
    calc = cart_total(state, cart, fulfilment, coupon_code)
    if coupon_code.strip() and not calc["discount"]:
        st.caption("Coupon not valid for this order.")
    st.markdown(
        '<div class="card">Subtotal: <b>%s</b>%s<br>Delivery '
        'charge: <b>%s</b><br>Total to pay: <b>%s</b></div>' % (
            money(state, calc["subtotal"]),
            ("<br>Coupon discount: <b>-%s</b>"
             % money(state, calc["discount"]))
            if calc["discount"] else "",
            money(state, calc["delivery_charge"]),
            money(state, calc["total"])), unsafe_allow_html=True)
    min_order = float(state["settings"].get("min_order") or 0)
    if min_order and calc["subtotal"] < min_order:
        st.warning("Minimum order is %s." % money(state, min_order))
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
                    time_slot=time_slot, coupon_code=coupon_code)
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
    st.success("🎉 Order placed!")
    if order:
        st.markdown(
            '<div class="card"><b>Order ID: %s</b><br>%s<br>'
            'Status: %s<br>Total: %s<br>Keep your Order ID and '
            'phone to check status.</div>' % (
                order["id"], _order_when_text(state, order),
                order["status"], money(state, order["total"])),
            unsafe_allow_html=True)
        st.write(_timeline(order))
        st.download_button(
            "🧾 Download invoice", receipt_text(state, order),
            file_name="invoice-%s.txt" % order["id"])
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
            st.error("Order not found. Check Order ID and phone.")
        else:
            items = "<br>".join(
                "%s × %s — %s" % (l["name"], _qty_text(l["qty"]),
                                  money(state, l["total"]))
                for l in order["items"])
            st.markdown(
                '<div class="card"><b>%s</b> · %s<br>%s<br>%s<br>'
                'Delivery charge: %s<br><b>Total: %s</b> · Paid: %s'
                '<br>Status: <b>%s</b></div>' % (
                    order["id"], order["fulfilment"],
                    _order_when_text(state, order), items,
                    money(state, order["delivery_charge"]),
                    money(state, order["total"]),
                    money(state, order.get("paid", 0)),
                    order["status"]), unsafe_allow_html=True)
            st.write(_timeline(order))
            st.download_button(
                "🧾 Download invoice", receipt_text(state, order),
                file_name="invoice-%s.txt" % order["id"])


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
                        _save(state)
                        st.session_state.admin = True
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        return
    with st.form("admin_login"):
        username = st.text_input("Username")
        password = st.text_input("Password", type="password")
        if st.form_submit_button("Login", type="primary"):
            if check_admin(state, username, password):
                st.session_state.admin = True
                st.rerun()
            else:
                st.error("Wrong username or password.")


def admin_orders(state):
    st.subheader("📋 Orders")
    show = st.selectbox("Show", ["All"] + ORDER_STATUSES)
    c1, c2, c3 = st.columns(3)
    use_date = c1.checkbox("Filter by date")
    filter_date = c2.date_input("Delivery/pickup date",
                                value=date.today())
    slot_filter = c3.selectbox("Time slot",
                               ["All"] + get_time_slots(state))
    orders = filter_orders(
        state, show,
        filter_date.isoformat() if use_date else "", slot_filter)
    if not orders:
        st.info("No orders here yet.")
    for o in orders:
        with st.container(border=True):
            st.markdown("**%s** · %s · %s" % (
                o["id"], o["status"], o["fulfilment"]))
            st.write("%s · 📞 %s" % (o["customer_name"], o["phone"]))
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
            link = whatsapp_link(
                o["phone"], "Hello %s, about your order %s (%s)."
                % (o["customer_name"], o["id"], o["status"]))
            if link:
                st.link_button("💬 WhatsApp customer", link)
            st.download_button(
                "🧾 Invoice", receipt_text(state, o),
                file_name="invoice-%s.txt" % o["id"],
                key="inv_" + o["id"])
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


def admin_products(state):
    st.subheader("🧺 Products")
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
                        if expiry else "", supplier=supplier)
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
                changed = bulk_edit_products(state, bulk_cat, pct,
                                             stock_add)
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
                _qty_text(p["stock"]),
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
                stock = c4.number_input("Stock qty", min_value=0.0,
                                        value=float(p["stock"]),
                                        step=1.0)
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
                        if expiry else "", supplier=supplier)
                    _save(state)
                    st.success("Saved.")
                    st.rerun()
            confirm = st.checkbox("Confirm delete " + p["name"],
                                  key="delc_" + p["id"])
            if st.button("🗑 Delete product", key="del_" + p["id"],
                         disabled=not confirm):
                delete_product(state, p["id"])
                _save(state)
                st.rerun()


def admin_settings(state):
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
                     time_slots=[x.strip() for x in
                                 slots_text.splitlines()
                                 if x.strip()]
                     or list(DEFAULT_TIME_SLOTS))
            _save(state)
            st.success("Settings saved.")
            st.rerun()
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



def admin_reports(state):
    st.subheader("📊 Reports")
    rep_data = sales_report(state)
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
    st.header("🏪 Admin")
    summ = dashboard_summary(state)
    c1, c2 = st.columns(2)
    c1.metric("Today orders", summ["today_orders"])
    c2.metric("Pending", summ["pending"])
    c3, c4 = st.columns(2)
    c3.metric("Delivered", summ["delivered"])
    c4.metric("Sales total", money(state, summ["sales_total"]))
    st.caption("Collected %s · Pending amount %s · Products %d · "
               "Today slot orders %d" % (
                   money(state, summ["collected"]),
                   money(state, summ["pending_amount"]),
                   summ["products"], summ["today_slot_orders"]))
    low = low_stock_products(state)
    if low:
        st.warning("⚠️ Low stock: " + ", ".join(
            "%s (%s)" % (p["name"], _qty_text(p["stock"]))
            for p in low[:10]))
    near = near_expiry_products(state)
    if near:
        st.warning("⏳ Near expiry / expired: " + ", ".join(
            "%s (%s)" % (p["name"], p.get("expiry_date", ""))
            for p in near[:10]))
    tab = st.radio("Admin section",
                   ["📋 Orders", "🧺 Products", "📊 Reports",
                    "⚙️ Settings"],
                   horizontal=True, label_visibility="collapsed")
    if tab == "📋 Orders":
        admin_orders(state)
    elif tab == "🧺 Products":
        admin_products(state)
    elif tab == "📊 Reports":
        admin_reports(state)
    else:
        admin_settings(state)
    if st.button("Logout"):
        st.session_state.admin = False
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
    nav = st.columns(4)
    for col, label, target in (
            (nav[0], "🛒 Shop", "shop"), (nav[1], "🧺 Cart", "cart"),
            (nav[2], "🔎 My order", "myorder"),
            (nav[3], "🔐 Admin", "admin")):
        if col.button(label, use_container_width=True,
                      type="primary" if page == target else "secondary"):
            st.session_state.page = target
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
