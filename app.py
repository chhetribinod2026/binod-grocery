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
from datetime import datetime

try:
    import streamlit as st
except Exception:  # logic tests run without Streamlit installed
    st = None

ROW_ID = "grocery_v1"
TABLE = "grocery_app_state"
APP_NAME = "Grocery App"

CATEGORIES = ["Vegetables", "Fruits", "Dairy", "Meat", "Drinks",
              "Snacks", "Household", "Other"]
CATEGORY_ICONS = {"Vegetables": "🥦", "Fruits": "🍎", "Dairy": "🥛",
                  "Meat": "🍗", "Drinks": "🥤", "Snacks": "🍪",
                  "Household": "🧼", "Other": "🛒"}
UNITS = ["kg", "piece", "litre", "pack", "dozen", "box"]
ORDER_STATUSES = ["Pending", "Confirmed", "Packed", "Delivered",
                  "Cancelled"]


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
        ("Milk 1L", "Dairy", 7, "litre", 40),
        ("Eggs (12 pcs)", "Dairy", 14, "dozen", 30),
        ("Chicken", "Meat", 18, "kg", 25),
        ("Rice 5kg", "Other", 25, "pack", 20),
        ("Cooking Oil 1.5L", "Other", 16, "pack", 20),
        ("Sugar 1kg", "Other", 5, "pack", 30),
        ("Tea 250g", "Drinks", 12, "pack", 20),
        ("Coca-Cola 1L", "Drinks", 5, "litre", 40),
        ("Biscuits", "Snacks", 3, "pack", 60),
        ("Instant Noodles", "Snacks", 2, "pack", 80),
        ("Soap", "Household", 4, "piece", 40),
        ("Washing Powder 1kg", "Household", 14, "pack", 20),
    ]
    return [{"id": "PRD-%03d" % (i + 1), "name": n, "category": c,
             "price": float(p), "unit": u, "stock": float(s),
             "image_url": "", "hidden": False, "starter": True}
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
        },
        "counters": {"order": 1001, "product": 100},
        "products": starter_products(),
        "orders": [],
    }


def _now():
    return datetime.now().isoformat(timespec="seconds")


def money(state, amount):
    cur = state["settings"].get("currency") or "QAR"
    return "%s %s" % (cur, ("%.2f" % float(amount)).rstrip("0")
                      .rstrip("."))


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


def visible_products(state, category="All", search=""):
    out = []
    q = (search or "").strip().lower()
    for p in state["products"]:
        if p.get("hidden"):
            continue
        if category != "All" and p["category"] != category:
            continue
        if q and q not in p["name"].lower():
            continue
        out.append(p)
    return out


def add_product(state, name, category, price, unit, stock,
                image_url=""):
    name = (name or "").strip()
    if not name:
        raise ValueError("Product name is needed.")
    n = state["counters"]["product"]
    state["counters"]["product"] = n + 1
    p = {"id": "PRD-%03d" % n, "name": name,
         "category": category if category in CATEGORIES else "Other",
         "price": float(price), "unit": unit or "piece",
         "stock": float(stock), "image_url": (image_url or "").strip(),
         "hidden": False, "starter": False}
    state["products"].append(p)
    return p


def update_product(state, product_id, **fields):
    p = find_product(state, product_id)
    if not p:
        raise ValueError("Product not found.")
    for k in ("name", "category", "unit", "image_url"):
        if k in fields:
            p[k] = str(fields[k]).strip()
    for k in ("price", "stock"):
        if k in fields:
            p[k] = float(fields[k])
    if "hidden" in fields:
        p["hidden"] = bool(fields["hidden"])
    p["starter"] = False
    return p


def delete_product(state, product_id):
    state["products"] = [p for p in state["products"]
                         if p["id"] != product_id]
    return True


# ----------------------------------------------------------------- cart
def cart_lines(state, cart):
    """cart: {product_id: qty} -> priced lines (skips gone/hidden)."""
    lines = []
    for pid, qty in (cart or {}).items():
        p = find_product(state, pid)
        if not p or qty <= 0:
            continue
        lines.append({"product_id": pid, "name": p["name"],
                      "unit": p["unit"], "price": float(p["price"]),
                      "qty": float(qty),
                      "total": round(float(p["price"]) * qty, 2)})
    return lines


def cart_total(state, cart, fulfilment="Delivery"):
    lines = cart_lines(state, cart)
    subtotal = round(sum(l["total"] for l in lines), 2)
    delivery = float(state["settings"].get("delivery_charge") or 0) \
        if (fulfilment == "Delivery" and lines) else 0.0
    return {"lines": lines, "subtotal": subtotal,
            "delivery_charge": delivery,
            "total": round(subtotal + delivery, 2)}


# --------------------------------------------------------------- orders
def place_order(state, cart, name, phone, address="",
                fulfilment="Delivery", note=""):
    name = (name or "").strip()
    phone = (phone or "").strip()
    if not name or not phone:
        raise ValueError("Name and phone are needed.")
    if fulfilment not in ("Delivery", "Pickup"):
        fulfilment = "Delivery"
    if fulfilment == "Delivery" and not (address or "").strip():
        raise ValueError("Delivery address is needed.")
    calc = cart_total(state, cart, fulfilment)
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


def set_order_status(state, order_id, status):
    """Stock decreases once on first Confirmed; Cancelled puts it back."""
    o = find_order(state, order_id)
    if not o:
        raise ValueError("Order not found.")
    if status not in ORDER_STATUSES:
        raise ValueError("Unknown status.")
    if status in ("Confirmed", "Packed", "Delivered") \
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


def shop_page(state):
    s = state["settings"]
    st.markdown(
        '<div class="hero"><h2>🛒 %s</h2><div>Order online — '
        'delivery or pickup.%s</div></div>' % (
            s.get("shop_name") or "Supermarket",
            (" Call/WhatsApp: " + s["shop_phone"])
            if s.get("shop_phone") else ""),
        unsafe_allow_html=True)
    cart = st.session_state.setdefault("cart", {})
    search = st.text_input("🔎 Search products", key="shop_search")
    category = st.selectbox(
        "Category", ["All"] + CATEGORIES,
        format_func=lambda c: c if c == "All"
        else "%s %s" % (CATEGORY_ICONS.get(c, ""), c))
    products = visible_products(state, category, search)
    if not products:
        st.info("No products yet. Please check again soon.")
    for p in products:
        in_stock = float(p["stock"]) > 0
        with st.container(border=True):
            if p.get("image_url"):
                st.image(p["image_url"], width=140)
            st.markdown("**%s %s**" % (
                CATEGORY_ICONS.get(p["category"], ""), p["name"]))
            st.markdown(
                '<span class="price">%s</span> / %s &nbsp; %s' % (
                    money(state, p["price"]), p["unit"],
                    "✅ In stock" if in_stock
                    else '<span class="out">Out of stock</span>'),
                unsafe_allow_html=True)
            qty = cart.get(p["id"], 0)
            c1, c2, c3 = st.columns([1, 1, 2])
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
    calc = cart_total(state, cart, fulfilment)
    st.markdown(
        '<div class="card">Subtotal: <b>%s</b><br>Delivery charge: '
        '<b>%s</b><br>Total to pay: <b>%s</b></div>' % (
            money(state, calc["subtotal"]),
            money(state, calc["delivery_charge"]),
            money(state, calc["total"])), unsafe_allow_html=True)
    min_order = float(state["settings"].get("min_order") or 0)
    if min_order and calc["subtotal"] < min_order:
        st.warning("Minimum order is %s." % money(state, min_order))
    with st.form("checkout"):
        name = st.text_input("Your name *")
        phone = st.text_input("Phone / WhatsApp *")
        address = st.text_area("Delivery address"
                               + (" *" if fulfilment == "Delivery"
                                  else ""))
        note = st.text_input("Note (optional)")
        if st.form_submit_button("✅ Place order", type="primary",
                                 use_container_width=True):
            try:
                order = place_order(state, cart, name, phone, address,
                                    fulfilment, note)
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
            '<div class="card"><b>Order ID: %s</b><br>Status: %s<br>'
            'Total: %s<br>Keep your Order ID and phone to check '
            'status.</div>' % (order["id"], order["status"],
                               money(state, order["total"])),
            unsafe_allow_html=True)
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
                '<div class="card"><b>%s</b> · %s<br>%s<br>'
                'Delivery charge: %s<br><b>Total: %s</b> · Paid: %s'
                '<br>Status: <b>%s</b></div>' % (
                    order["id"], order["fulfilment"], items,
                    money(state, order["delivery_charge"]),
                    money(state, order["total"]),
                    money(state, order.get("paid", 0)),
                    order["status"]), unsafe_allow_html=True)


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
    orders = [o for o in reversed(state["orders"])
              if show == "All" or o["status"] == show]
    if not orders:
        st.info("No orders here yet.")
    for o in orders:
        with st.container(border=True):
            st.markdown("**%s** · %s · %s" % (
                o["id"], o["status"], o["fulfilment"]))
            st.write("%s · 📞 %s" % (o["customer_name"], o["phone"]))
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
            image_url = st.text_input("Image URL (optional)")
            if st.form_submit_button("Add product", type="primary"):
                try:
                    add_product(state, name, category, price, unit,
                                stock, image_url)
                    _save(state)
                    st.success("Product added.")
                    st.rerun()
                except ValueError as exc:
                    st.error(str(exc))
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
                    index=CATEGORIES.index(p["category"])
                    if p["category"] in CATEGORIES else 7)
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
                image_url = st.text_input(
                    "Image URL (optional)",
                    value=p.get("image_url", ""))
                hidden = st.checkbox("Hide from shop",
                                     value=bool(p.get("hidden")))
                if st.form_submit_button("Save product"):
                    update_product(state, p["id"], name=name,
                                   category=category, unit=unit,
                                   price=price, stock=stock,
                                   image_url=image_url, hidden=hidden)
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
        if st.form_submit_button("Save settings", type="primary"):
            s.update(shop_name=shop_name.strip(),
                     shop_phone=shop_phone.strip(),
                     currency=currency.strip() or "QAR",
                     delivery_charge=float(delivery),
                     min_order=float(min_order))
            _save(state)
            st.success("Settings saved.")
            st.rerun()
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


def admin_page(state):
    st.header("🏪 Admin")
    summ = dashboard_summary(state)
    c1, c2 = st.columns(2)
    c1.metric("Today orders", summ["today_orders"])
    c2.metric("Pending", summ["pending"])
    c3, c4 = st.columns(2)
    c3.metric("Delivered", summ["delivered"])
    c4.metric("Sales total", money(state, summ["sales_total"]))
    st.caption("Collected %s · Pending amount %s · Products %d" % (
        money(state, summ["collected"]),
        money(state, summ["pending_amount"]), summ["products"]))
    tab = st.radio("Admin section",
                   ["📋 Orders", "🧺 Products", "⚙️ Settings"],
                   horizontal=True, label_visibility="collapsed")
    if tab == "📋 Orders":
        admin_orders(state)
    elif tab == "🧺 Products":
        admin_products(state)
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
