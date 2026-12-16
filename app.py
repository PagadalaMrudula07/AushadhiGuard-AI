import base64
import hashlib
import hmac
import os
import time
from collections import defaultdict
from contextlib import asynccontextmanager
from datetime import date, timedelta

from dotenv import load_dotenv
from fastapi import Cookie, Depends, FastAPI, HTTPException, Request, Response, status
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field, field_validator

load_dotenv()

from database import (
    INTEGRITY_ERRORS,
    get_connection,
    initialize_database,
    serialize_medicine,
)
from hindsight_integration import (
    recall_purchase_experiences,
    record_purchase_experience,
)
from inventory import calculate_inventory
from gemini_recommendations import (
    ensure_gemini_configured,
    generate_recommendation,
)


class MedicineInput(BaseModel):
    name: str = Field(min_length=1, max_length=100)
    stock: int = Field(ge=0)
    daily_usage: int = Field(ge=0)
    lead_time: int = Field(ge=0)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("name must not be blank")
        return value


class MedicineUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=100)
    stock: int | None = Field(default=None, ge=0)
    daily_usage: int | None = Field(default=None, ge=0)
    lead_time: int | None = Field(default=None, ge=0)

    @field_validator("name")
    @classmethod
    def normalize_name(cls, value):
        if value is not None:
            value = value.strip()
            if not value:
                raise ValueError("name must not be blank")
        return value


class LoginInput(BaseModel):
    username: str = Field(min_length=1, max_length=100)
    password: str = Field(min_length=1, max_length=200)


class PurchaseRequestInput(BaseModel):
    medicine_id: int = Field(gt=0)
    quantity: int = Field(gt=0)


class PurchaseDecisionInput(BaseModel):
    note: str = Field(default="", max_length=500)


class BatchReceiptInput(BaseModel):
    batch_number: str = Field(min_length=1, max_length=100)
    quantity: int = Field(gt=0)
    expiry_date: date

    @field_validator("batch_number")
    @classmethod
    def normalize_batch_number(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("Batch number must not be blank")
        return value

    @field_validator("expiry_date")
    @classmethod
    def require_unexpired_batch(cls, value):
        if value < date.today():
            raise ValueError("Expiry date must be today or later")
        return value


class PurchaseExperienceInput(BaseModel):
    medicine: str = Field(min_length=1, max_length=100)
    purchased_quantity: int = Field(gt=0)
    outcome: str = Field(min_length=5, max_length=2000)

    @field_validator("medicine", "outcome")
    @classmethod
    def normalize_required_text(cls, value):
        value = value.strip()
        if not value:
            raise ValueError("This field must not be blank")
        return value


SESSION_COOKIE = "aushadhiguard_session"
SESSION_SECONDS = 8 * 60 * 60
SESSION_SECRET = os.getenv(
    "AUSHADHIGUARD_SESSION_SECRET",
    "change-this-session-secret-in-production",
)
if os.getenv("DATABASE_URL") and not os.getenv("AUSHADHIGUARD_SESSION_SECRET"):
    raise RuntimeError(
        "Set AUSHADHIGUARD_SESSION_SECRET when using PostgreSQL"
    )


def verify_password(password, salt, password_hash):
    candidate = hashlib.pbkdf2_hmac(
        "sha256",
        password.encode("utf-8"),
        salt.encode("utf-8"),
        100_000,
    ).hex()
    return hmac.compare_digest(candidate, password_hash)


def create_session(username):
    payload = base64.urlsafe_b64encode(
        f"{username}:{int(time.time()) + SESSION_SECONDS}".encode("utf-8")
    ).decode("ascii").rstrip("=")
    signature = hmac.new(
        SESSION_SECRET.encode("utf-8"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    return f"{payload}.{signature}"


def read_session(session):
    if not session or "." not in session:
        return None
    payload, signature = session.rsplit(".", 1)
    expected = hmac.new(
        SESSION_SECRET.encode("utf-8"),
        payload.encode("ascii"),
        hashlib.sha256,
    ).hexdigest()
    if not hmac.compare_digest(signature, expected):
        return None
    try:
        padded = payload + "=" * (-len(payload) % 4)
        username, expires_at = base64.urlsafe_b64decode(padded).decode("utf-8").rsplit(":", 1)
        if int(expires_at) < int(time.time()):
            return None
        return username
    except (ValueError, UnicodeDecodeError):
        return None


def require_pharmacist(
    aushadhiguard_session: str | None = Cookie(default=None),
):
    username = read_session(aushadhiguard_session)
    if username is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required",
        )
    return username


def inventory_record(row, batches=()):
    record = serialize_medicine(row)
    today = date.today()
    parsed_batches = []
    for batch in batches:
        expiry_value = batch["expiry_date"]
        expiry = (
            expiry_value
            if isinstance(expiry_value, date)
            else date.fromisoformat(str(expiry_value))
        )
        parsed_batches.append({
            "id": batch["id"],
            "batch_number": batch["batch_number"],
            "quantity": batch["quantity"],
            "expiry_date": expiry.isoformat(),
            "received_at": batch["received_at"],
            "received_by": batch["received_by"],
            "expired": expiry < today,
            "expiring_soon": today <= expiry <= today + timedelta(days=30),
        })
    tracked_stock = sum(batch["quantity"] for batch in parsed_batches)
    expired_stock = sum(
        batch["quantity"]
        for batch in parsed_batches
        if batch["expired"]
    )
    expiring_soon_stock = sum(
        batch["quantity"]
        for batch in parsed_batches
        if batch["expiring_soon"]
    )
    expiry_dates = [
        batch["expiry_date"]
        for batch in parsed_batches
        if not batch["expired"]
    ]
    record.update({
        "tracked_batch_stock": tracked_stock,
        "untracked_stock": max(0, record["stock"] - tracked_stock),
        "expired_batch_stock": expired_stock,
        "expiring_30d_stock": expiring_soon_stock,
        "next_expiry": min(expiry_dates) if expiry_dates else None,
        "batches": parsed_batches,
        "usable_stock": max(0, record["stock"] - expired_stock),
    })
    return calculate_inventory(record)


def load_inventory_records(connection):
    medicines = connection.execute(
        "SELECT * FROM medicines ORDER BY name"
    ).fetchall()
    batch_rows = connection.execute(
        """
        SELECT * FROM medicine_batches
        ORDER BY expiry_date, batch_number
        """
    ).fetchall()
    batches_by_medicine = defaultdict(list)
    for batch in batch_rows:
        batches_by_medicine[batch["medicine_id"]].append(batch)
    return [
        inventory_record(
            medicine,
            batches_by_medicine.get(medicine["id"], ()),
        )
        for medicine in medicines
    ]


@asynccontextmanager
async def lifespan(application):
    initialize_database()
    yield


app = FastAPI(
    title="AushadhiGuard Inventory API",
    version="1.0.0",
    lifespan=lifespan,
)


DASHBOARD_HTML = r"""<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8">
  <meta name="viewport" content="width=device-width, initial-scale=1">
  <title>AushadhiGuard Inventory Dashboard</title>
  <style>
    :root {
      color-scheme: light;
      --ink: #142d3a;
      --muted: #607784;
      --line: #dbe6e8;
      --panel: #ffffff;
      --page: #f3f7f6;
      --input-bg: #ffffff;
      --surface-muted: #eef5f3;
      --surface-muted-hover: #dfeeea;
      --surface-danger: #fff0ed;
      --surface-danger-hover: #ffe2dc;
      --table-header: #728894;
      --table-hover: #f8fbfa;
      --label: #526a76;
      --summary-decoration: #eff8f5;
      --focus-ring: rgba(8, 127, 115, .25);
      --status-dot: #24a58f;
      --green: #087f73;
      --green-dark: #06665d;
      --red: #b5473c;
      --red-bg: #fff1ef;
      --green-bg: #e9f8f3;
      --amber: #9a5b12;
      --amber-bg: #fff6e8;
      --shadow: 0 12px 32px rgba(24, 58, 68, 0.06);
    }
    :root[data-theme="dark"] {
      color-scheme: dark;
      --ink: #e6eff2;
      --muted: #a7bac2;
      --line: #354951;
      --panel: #1b2b33;
      --page: #101a20;
      --input-bg: #15252c;
      --surface-muted: #263a42;
      --surface-muted-hover: #334b53;
      --surface-danger: #442d30;
      --surface-danger-hover: #58363a;
      --table-header: #b0c0c6;
      --table-hover: #22343b;
      --label: #b7c6cc;
      --summary-decoration: #203b37;
      --focus-ring: rgba(52, 197, 166, .4);
      --status-dot: #34c5a6;
      --green: #168f82;
      --green-dark: #58c3ae;
      --red: #ff9587;
      --red-bg: #452b2d;
      --green-bg: #1d4039;
      --amber: #f0bf78;
      --amber-bg: #44371f;
      --shadow: 0 12px 32px rgba(0, 0, 0, .22);
    }
    * { box-sizing: border-box; }
    body {
      margin: 0;
      font-family: "Segoe UI", Inter, Arial, sans-serif;
      color: var(--ink);
      background: var(--page);
    }
    header {
      display: flex;
      align-items: center;
      justify-content: space-between;
      gap: 16px;
      padding: 14px max(24px, calc((100vw - 1380px) / 2));
      background: var(--panel);
      border-bottom: 1px solid var(--line);
      position: sticky;
      top: 0;
      z-index: 5;
    }
    .brand { display: flex; align-items: center; gap: 11px; }
    .brand-mark {
      display: grid;
      width: 38px;
      height: 38px;
      place-items: center;
      border-radius: 12px;
      background: var(--green);
      color: white;
      font-weight: 900;
      font-size: 19px;
    }
    h1 { margin: 0; font-size: 17px; letter-spacing: -.2px; }
    .brand-caption { margin-top: 2px; color: var(--muted); font-size: 11px; }
    .status {
      display: inline-flex;
      align-items: center;
      gap: 7px;
      color: var(--green-dark);
      font-size: 12px;
      font-weight: 700;
    }
    .status::before {
      width: 8px;
      height: 8px;
      border-radius: 50%;
      background: var(--status-dot);
      content: "";
    }
    main { max-width: 1380px; margin: 32px auto; padding: 0 24px 48px; }
    .page-intro {
      display: flex;
      align-items: flex-end;
      justify-content: space-between;
      gap: 16px;
      margin-bottom: 23px;
    }
    .eyebrow {
      margin: 0 0 6px;
      color: var(--green-dark);
      text-transform: uppercase;
      font-size: 11px;
      font-weight: 800;
      letter-spacing: 1.3px;
    }
    .page-title { margin: 0; font-size: clamp(24px, 3vw, 32px); letter-spacing: -1px; }
    .page-description { margin: 7px 0 0; color: var(--muted); font-size: 14px; }
    .summary {
      display: grid;
      grid-template-columns: repeat(3, minmax(0, 1fr));
      gap: 18px;
      margin-bottom: 22px;
    }
    .card {
      background: var(--panel);
      border: 1px solid var(--line);
      border-radius: 16px;
      padding: 20px;
      box-shadow: var(--shadow);
    }
    .summary .card { position: relative; overflow: hidden; }
    .summary .card::after {
      position: absolute;
      top: -25px;
      right: -14px;
      width: 92px;
      height: 92px;
      border-radius: 50%;
      background: var(--summary-decoration);
      content: "";
    }
    .summary .card.alert-card::after { background: var(--red-bg); }
    .summary .card.quantity-card::after { background: var(--amber-bg); }
    .card-label { color: var(--muted); font-size: 12px; font-weight: 600; }
    .card-value { position: relative; z-index: 1; margin-top: 9px; font-size: 32px; font-weight: 800; letter-spacing: -.8px; }
    .card-hint { margin-top: 5px; color: var(--muted); font-size: 11px; }
    .layout {
      display: grid;
      grid-template-columns: minmax(0, 2.2fr) minmax(280px, .8fr);
      gap: 18px;
      align-items: start;
    }
    .layout > .card { min-width: 0; }
    .panel-header {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 12px;
      margin-bottom: 16px;
    }
    h2 { margin: 0; font-size: 16px; letter-spacing: -.2px; }
    .section-subtitle { margin: 5px 0 0; color: var(--muted); font-size: 12px; }
    button, input {
      font: inherit;
    }
    button {
      border: 0;
      border-radius: 9px;
      padding: 10px 14px;
      cursor: pointer;
      background: var(--green);
      color: white;
      font-size: 13px;
      font-weight: 700;
      transition: background .15s ease, transform .15s ease;
    }
    button:hover { background: var(--green-dark); transform: translateY(-1px); }
    button:disabled { cursor: wait; opacity: .65; transform: none; }
    button:focus-visible, input:focus-visible, select:focus-visible {
      outline: 3px solid var(--focus-ring);
      outline-offset: 2px;
    }
    .button-quiet { background: var(--surface-muted); color: var(--green-dark); }
    .button-quiet:hover { background: var(--surface-muted-hover); }
    .button-danger { background: var(--surface-danger); color: var(--red); }
    .button-danger:hover { background: var(--surface-danger-hover); }
    .secondary { background: var(--surface-muted); color: var(--green-dark); }
    .secondary:hover { background: var(--surface-muted-hover); }
    .danger { background: var(--surface-danger); color: var(--red); }
    .danger:hover { background: var(--surface-danger-hover); }
    .inventory-toolbar {
      display: flex;
      justify-content: space-between;
      align-items: center;
      gap: 10px;
      margin: 0 0 12px;
    }
    .toolbar-controls { display: flex; gap: 8px; width: min(100%, 430px); }
    .toolbar-controls input { flex: 1; min-width: 130px; }
    .toolbar-controls select { width: 145px; }
    table { width: 100%; border-collapse: collapse; }
    th, td {
      padding: 13px 10px;
      border-bottom: 1px solid var(--line);
      text-align: left;
      font-size: 14px;
    }
    th { color: var(--table-header); font-size: 10px; text-transform: uppercase; letter-spacing: .8px; }
    tbody tr:hover { background: var(--table-hover); }
    tbody tr:last-child td { border-bottom: 0; }
    td strong { font-weight: 700; }
    .table-wrap { min-width: 0; overflow-x: auto; }
    .row-low { box-shadow: inset 3px 0 0 #e57b6e; }
    .stock-cell { font-variant-numeric: tabular-nums; font-weight: 700; }
    .badge {
      display: inline-block;
      border-radius: 999px;
      padding: 5px 9px;
      font-size: 10px;
      font-weight: 800;
      letter-spacing: .25px;
    }
    .low { color: var(--red); background: var(--red-bg); }
    .sufficient { color: var(--green); background: var(--green-bg); }
    .expiry-details { margin-top: 6px; color: var(--muted); font-size: 11px; line-height: 1.5; }
    .batch-list { margin: 4px 0 0; padding-left: 16px; }
    form { display: grid; gap: 10px; }
    label { display: grid; gap: 6px; color: var(--label); font-size: 11px; font-weight: 700; }
    input, select {
      width: 100%;
      border: 1px solid var(--line);
      border-radius: 9px;
      padding: 10px 11px;
      color: var(--ink);
      background: var(--input-bg);
      font-size: 13px;
    }
    .message {
      min-height: 20px;
      color: var(--muted);
      font-size: 13px;
    }
    .header-actions { display: flex; align-items: center; gap: 14px; }
    .auth-grid { display: grid; grid-template-columns: 1fr 1fr auto; gap: 8px; }
    .purchase-panel, .memory-panel { margin-top: 18px; }
    .memory-form { display: grid; grid-template-columns: 1fr 150px 2fr auto; gap: 8px; }
    .memory-list { color: var(--muted); line-height: 1.5; padding-left: 20px; }
    .memory-list li + li { margin-top: 8px; }
    .last-checked { color: var(--muted); font-size: 11px; white-space: nowrap; }
    .empty-state { padding: 24px 12px; color: var(--muted); text-align: center; }
    [hidden] { display: none !important; }
    @media (max-width: 820px) {
      .summary, .layout { grid-template-columns: 1fr; }
      header { padding: 12px 18px; }
      main { margin-top: 23px; padding: 0 16px 32px; }
      .page-intro { align-items: flex-start; flex-direction: column; }
      .inventory-toolbar, .toolbar-controls { align-items: stretch; flex-direction: column; width: 100%; }
      .toolbar-controls select { width: 100%; }
      .table-wrap { overflow-x: auto; }
      table { min-width: 1050px; }
      .memory-form, .auth-grid { grid-template-columns: 1fr; }
      .header-actions { gap: 8px; }
      .status { font-size: 0; }
      .status::before { width: 10px; height: 10px; }
      .last-checked { white-space: normal; }
      .status.offline { color: var(--red); }
      .status.offline::before { background: var(--red); }
    }
  </style>
</head>
<body>
  <header>
    <div class="brand">
      <span class="brand-mark" aria-hidden="true">+</span>
      <div>
        <h1>AushadhiGuard AI</h1>
        <div class="brand-caption">Pharmacy inventory workspace</div>
      </div>
    </div>
    <div class="header-actions">
      <div class="status" id="api-status">Checking API...</div>
      <button type="button" class="secondary" id="theme-toggle" aria-label="Switch to dark mode" aria-pressed="false">Dark mode</button>
      <div id="auth-actions"></div>
    </div>
  </header>
  <main>
    <section class="page-intro">
      <div>
        <p class="eyebrow">Operations overview</p>
        <h2 class="page-title">Inventory dashboard</h2>
        <p class="page-description">Stock health, purchasing decisions, and pharmacy memory in one place.</p>
      </div>
      <div class="last-checked" id="last-checked">Inventory not refreshed yet</div>
    </section>
    <section class="summary">
      <article class="card">
        <div class="card-label">Medicines tracked</div>
        <div class="card-value" id="total-count">-</div>
        <div class="card-hint">Current inventory records</div>
      </article>
      <article class="card alert-card">
        <div class="card-label">Low stock alerts</div>
        <div class="card-value" id="alert-count">-</div>
        <div class="card-hint">At or below reorder point</div>
      </article>
      <article class="card quantity-card">
        <div class="card-label">Units to review</div>
        <div class="card-value" id="quantity-count">-</div>
        <div class="card-hint">Provisional quantity; pharmacist decides</div>
      </article>
    </section>
    <section class="layout">
      <article class="card">
        <div class="panel-header">
          <div>
            <h2>Medicine inventory</h2>
            <p class="section-subtitle">Reorder point = daily usage × supplier lead time</p>
          </div>
          <button type="button" id="refresh" class="button-quiet">Refresh</button>
        </div>
        <div class="inventory-toolbar">
          <div class="toolbar-controls">
            <input id="inventory-search" type="search" placeholder="Search medicines..." aria-label="Search medicines">
            <select id="inventory-filter" aria-label="Filter inventory">
              <option value="all">All stock</option>
              <option value="low">Low stock only</option>
              <option value="sufficient">Sufficient stock</option>
            </select>
          </div>
          <div class="last-checked" id="visible-count"></div>
        </div>
        <div class="table-wrap">
          <table>
            <thead><tr><th>Medicine</th><th>On hand</th><th>Usable</th><th>Daily usage</th><th>Lead time</th><th>Reorder point</th><th>Review qty</th><th>Status &amp; expiry</th></tr></thead>
            <tbody id="inventory-body"><tr><td colspan="8" class="empty-state">Loading inventory...</td></tr></tbody>
          </table>
        </div>
      </article>
      <article class="card">
        <div class="panel-header">
          <div>
            <h2>Pharmacist access</h2>
            <p class="section-subtitle">Sign in to manage stock and decisions.</p>
          </div>
        </div>
        <div id="auth-panel" class="auth-grid">
          <input id="login-username" value="pharmacist" aria-label="Username">
          <input id="login-password" type="password" placeholder="Password" aria-label="Password">
          <button type="button" id="login-button">Sign in</button>
        </div>
        <div class="message" id="auth-message"></div>
      </article>
    </section>
    <article class="card purchase-panel">
      <div class="panel-header"><h2>Purchase requests</h2><button type="button" id="request-refresh" class="secondary">Refresh</button></div>
      <div class="table-wrap">
        <table>
          <thead><tr><th>Medicine</th><th>Quantity</th><th>Received</th><th>Remaining</th><th>Status</th><th>Requested by</th><th>Decision</th><th>Actions</th></tr></thead>
          <tbody id="purchase-body"><tr><td colspan="8">Sign in to view requests.</td></tr></tbody>
        </table>
      </div>
    </article>
    <article class="card memory-panel" id="memory-panel" hidden>
      <div class="panel-header"><h2>Purchasing history &amp; lessons</h2></div>
      <p class="card-label">Record a real purchase outcome after it is known. Approval alone is not treated as a completed purchase.</p>
      <form id="experience-form" class="memory-form">
        <label>Medicine<input id="experience-medicine" list="medicine-options" required></label>
        <datalist id="medicine-options"></datalist>
        <label>Purchased quantity<input id="experience-quantity" type="number" min="1" required></label>
        <label>Observed outcome<input id="experience-outcome" required minlength="5" maxlength="2000" placeholder="What happened after purchase?"></label>
        <button type="submit">Save outcome</button>
      </form>
      <div class="message" id="experience-message"></div>
      <div class="panel-header">
        <h2>Relevant memories</h2>
        <button type="button" class="secondary" id="recall-memories">Recall history</button>
      </div>
      <ul class="memory-list" id="memory-list"><li>Sign in, then recall past purchase outcomes.</li></ul>
    </article>
    <article class="card memory-panel" id="ai-panel" hidden>
      <div class="panel-header">
        <h2>AI inventory recommendations</h2>
        <button type="button" id="generate-recommendations">Generate with Gemini</button>
      </div>
      <p class="card-label">AI output is advisory only. It cannot create or approve an order; a pharmacist must use the separate purchase-request workflow.</p>
      <div class="message" id="recommendation-status"></div>
      <div id="recommendation-output" style="white-space:pre-wrap;line-height:1.55"></div>
    </article>
    <section class="layout" id="medicine-editor" style="margin-top:20px" hidden>
      <article class="card">
        <div class="panel-header"><h2 id="form-title">Add medicine</h2></div>
        <form id="medicine-form">
          <input type="hidden" id="medicine-id">
          <label>Medicine name<input id="medicine-name" required maxlength="100"></label>
          <label>Current stock<input id="medicine-stock" type="number" min="0" required></label>
          <label>Daily usage<input id="medicine-usage" type="number" min="0" required></label>
          <label>Supplier lead time (days)<input id="medicine-lead" type="number" min="0" required></label>
          <button type="submit" id="submit-button">Add medicine</button>
          <button type="button" id="cancel-edit" hidden>Cancel edit</button>
          <div class="message" id="form-message"></div>
        </form>
      </article>
    </section>
  </main>
  <script>
    const inventoryBody = document.getElementById("inventory-body");
    const form = document.getElementById("medicine-form");
    const message = document.getElementById("form-message");
    const themeToggle = document.getElementById("theme-toggle");
    const themeStorageKey = "aushadhiguard-theme";
    let currentTheme = localStorage.getItem(themeStorageKey) === "dark" ? "dark" : "light";
    let inventoryItems = [];
    let isAuthenticated = false;

    function applyTheme(theme) {
      currentTheme = theme;
      document.documentElement.dataset.theme = theme;
      const isDark = theme === "dark";
      themeToggle.textContent = isDark ? "Light mode" : "Dark mode";
      themeToggle.setAttribute("aria-label", `Switch to ${isDark ? "light" : "dark"} mode`);
      themeToggle.setAttribute("aria-pressed", String(isDark));
    }

    applyTheme(currentTheme);
    themeToggle.addEventListener("click", () => {
      const nextTheme = currentTheme === "dark" ? "light" : "dark";
      localStorage.setItem(themeStorageKey, nextTheme);
      applyTheme(nextTheme);
    });

    async function checkAuth() {
      try {
        const response = await fetch("/auth/me");
        if (!response.ok) throw new Error();
        const session = await response.json();
        isAuthenticated = true;
        document.getElementById("memory-panel").hidden = false;
        document.getElementById("ai-panel").hidden = false;
        document.getElementById("medicine-editor").hidden = false;
        document.getElementById("auth-panel").innerHTML =
          `<strong>Signed in as ${escapeHtml(session.username)}</strong>`;
        document.getElementById("auth-actions").innerHTML =
          '<button type="button" id="logout-button" class="secondary">Sign out</button>';
        document.getElementById("logout-button").addEventListener("click", logout);
        await loadPurchaseRequests();
        await loadInventory();
      } catch (_) {
        isAuthenticated = false;
        document.getElementById("memory-panel").hidden = true;
        document.getElementById("ai-panel").hidden = true;
        document.getElementById("medicine-editor").hidden = true;
        document.getElementById("auth-actions").innerHTML = "";
      }
    }

    async function login() {
      const authMessage = document.getElementById("auth-message");
      authMessage.textContent = "Signing in...";
      try {
        const response = await fetch("/auth/login", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            username: document.getElementById("login-username").value,
            password: document.getElementById("login-password").value
          })
        });
        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.detail || "Sign-in failed");
        }
        authMessage.textContent = "";
        await checkAuth();
      } catch (error) {
        authMessage.textContent = error.message;
      }
    }

    async function logout() {
      await fetch("/auth/logout", {method: "POST"});
      window.location.reload();
    }

    async function loadPurchaseRequests() {
      const body = document.getElementById("purchase-body");
      try {
        const response = await fetch("/purchase-requests");
        if (!response.ok) throw new Error("Sign in to view purchase requests.");
        const requests = await response.json();
        body.innerHTML = requests.length ? requests.map(request => `
          <tr>
            <td>${escapeHtml(request.medicine)}</td>
            <td>${request.quantity}</td>
            <td>${request.legacy_approval ? "-" : request.received_quantity}</td>
            <td>${request.legacy_approval ? "-" : request.remaining_quantity}</td>
            <td><span class="badge ${request.status === "PENDING" || request.status === "PARTIALLY RECEIVED" ? "low" : "sufficient"}">${escapeHtml(request.status)}</span></td>
            <td>${escapeHtml(request.requested_by)}</td>
            <td>${escapeHtml(request.decision_by || "-")} ${escapeHtml(request.decision_note || "")}</td>
            <td>
              ${request.status === "PENDING" ? `
                <button type="button" data-request="${request.id}" data-action="approve">Approve</button>
                <button type="button" class="danger" data-request="${request.id}" data-action="reject">Reject</button>
              ` : !request.legacy_approval && request.remaining_quantity > 0 && (request.status === "APPROVED" || request.status === "PARTIALLY RECEIVED") ? `
                <button type="button" data-request="${request.id}" data-action="receive" data-remaining="${request.remaining_quantity}">Receive batch</button>
              ` : "-"}
            </td>
          </tr>
        `).join("") : '<tr><td colspan="8">No purchase requests.</td></tr>';
      } catch (error) {
        body.innerHTML = `<tr><td colspan="8">${escapeHtml(error.message)}</td></tr>`;
      }
    }

    function renderInventory() {
      const search = document.getElementById("inventory-search").value
        .trim().toLocaleLowerCase();
      const filter = document.getElementById("inventory-filter").value;
      const visibleItems = inventoryItems.filter(item => {
        const matchesSearch = item.name.toLocaleLowerCase().includes(search);
        const matchesFilter = filter === "all"
          || (filter === "low" && item.low_stock)
          || (filter === "sufficient" && !item.low_stock);
        return matchesSearch && matchesFilter;
      });

      document.getElementById("visible-count").textContent =
        `${visibleItems.length} of ${inventoryItems.length} medicines`;
      if (!visibleItems.length) {
        inventoryBody.innerHTML =
        '<tr><td colspan="8" class="empty-state">No medicines match this view.</td></tr>';
        return;
      }

      inventoryBody.innerHTML = visibleItems.map(item => `
        <tr class="${item.low_stock ? "row-low" : ""}">
          <td><strong>${escapeHtml(item.name)}</strong></td>
          <td class="stock-cell">${item.stock}</td>
        <td class="stock-cell">${item.usable_stock}</td>
          <td>${item.daily_usage}</td>
          <td>${item.lead_time} days</td>
          <td>${item.reorder_point}</td>
          <td>${item.provisional_reorder_quantity}</td>
          <td>
            <span class="badge ${item.low_stock ? "low" : "sufficient"}">${escapeHtml(item.status)}</span>
          <div class="expiry-details">
            ${item.expired_batch_stock ? `<div>Expired: ${item.expired_batch_stock} units</div>` : ""}
            ${item.expiring_30d_stock ? `<div>Expiring within 30 days: ${item.expiring_30d_stock} units</div>` : ""}
            ${item.untracked_stock ? `<div>Expiry untracked: ${item.untracked_stock} units</div>` : ""}
            ${item.next_expiry ? `<div>Next expiry: ${escapeHtml(item.next_expiry)}</div>` : ""}
            ${item.batches && item.batches.length ? `
              <details>
                <summary>Batch details</summary>
                <ul class="batch-list">${item.batches.map(batch => `
                  <li>${escapeHtml(batch.batch_number)}: ${batch.quantity} units, expires ${escapeHtml(batch.expiry_date)}${batch.expired ? " (expired)" : ""}</li>
                `).join("")}</ul>
              </details>
            ` : ""}
          </div>
            ${isAuthenticated ? `
              <div style="display:flex;gap:6px;margin-top:8px">
                <button type="button" class="edit-button secondary" data-id="${item.id}">Edit</button>
                <button type="button" class="request-button" data-id="${item.id}" data-name="${escapeHtml(item.name)}">Request</button>
              </div>
            ` : ""}
          </td>
        </tr>
      `).join("");
    }

    async function loadInventory() {
      try {
        const response = await fetch("/inventory");
        if (!response.ok) throw new Error("Could not load inventory");
        inventoryItems = await response.json();
        document.getElementById("api-status").textContent = "API online";
        document.getElementById("api-status").classList.remove("offline");
        document.getElementById("last-checked").textContent =
          `Last refreshed ${new Date().toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})}`;
        document.getElementById("total-count").textContent = inventoryItems.length;
        const alerts = inventoryItems.filter(item => item.low_stock);
        document.getElementById("alert-count").textContent = alerts.length;
        document.getElementById("quantity-count").textContent =
          alerts.reduce((sum, item) => sum + item.provisional_reorder_quantity, 0);
        document.getElementById("medicine-options").innerHTML = inventoryItems.map(item =>
          `<option value="${escapeHtml(item.name)}"></option>`
        ).join("");
        renderInventory();
      } catch (error) {
        document.getElementById("api-status").textContent = "API unavailable";
        document.getElementById("api-status").classList.add("offline");
        inventoryBody.innerHTML =
          '<tr><td colspan="8" class="empty-state">Could not connect to the inventory API.</td></tr>';
      }
    }

    function escapeHtml(value) {
      return String(value).replace(/[&<>"']/g, character => ({
        "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#039;"
      })[character]);
    }

    form.addEventListener("submit", async event => {
      event.preventDefault();
      const id = document.getElementById("medicine-id").value;
      const payload = {
        name: document.getElementById("medicine-name").value.trim(),
        stock: Number(document.getElementById("medicine-stock").value),
        daily_usage: Number(document.getElementById("medicine-usage").value),
        lead_time: Number(document.getElementById("medicine-lead").value)
      };
      const url = id ? `/inventory/${id}` : "/inventory";
      const method = id ? "PATCH" : "POST";
      message.textContent = "Saving...";
      try {
        const response = await fetch(url, {
          method,
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify(payload)
        });
        if (!response.ok) {
          const error = await response.json();
          throw new Error(Array.isArray(error.detail) ? "Please check the entered values." : error.detail);
        }
        message.textContent = id ? "Medicine updated." : "Medicine added.";
        resetForm();
        await loadInventory();
      } catch (error) {
        message.textContent = error.message;
      }
    });

    inventoryBody.addEventListener("click", async event => {
      const button = event.target.closest(".edit-button");
      if (button) {
        const response = await fetch(`/inventory/${button.dataset.id}`);
        if (!response.ok) return;
        const item = await response.json();
        document.getElementById("medicine-id").value = item.id;
        document.getElementById("medicine-name").value = item.name;
        document.getElementById("medicine-stock").value = item.stock;
        document.getElementById("medicine-usage").value = item.daily_usage;
        document.getElementById("medicine-lead").value = item.lead_time;
        document.getElementById("form-title").textContent = "Edit medicine";
        document.getElementById("submit-button").textContent = "Update medicine";
        document.getElementById("cancel-edit").hidden = false;
        message.textContent = "";
        return;
      }

      const requestButton = event.target.closest(".request-button");
      if (!requestButton) return;
      const quantity = prompt(`Purchase quantity for ${requestButton.dataset.name}:`);
      if (!quantity || Number(quantity) <= 0) return;
      try {
        const response = await fetch("/purchase-requests", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            medicine_id: Number(requestButton.dataset.id),
            quantity: Number(quantity)
          })
        });
        if (!response.ok) {
          const error = await response.json();
          throw new Error(error.detail || "Could not create purchase request");
        }
        await loadPurchaseRequests();
        alert("Purchase request created; pharmacist approval is required.");
      } catch (error) {
        alert(error.message);
      }
    });

    function resetForm() {
      form.reset();
      document.getElementById("medicine-id").value = "";
      document.getElementById("form-title").textContent = "Add medicine";
      document.getElementById("submit-button").textContent = "Add medicine";
      document.getElementById("cancel-edit").hidden = true;
    }

    document.getElementById("cancel-edit").addEventListener("click", () => {
      resetForm();
      message.textContent = "";
    });

    document.getElementById("refresh").addEventListener("click", loadInventory);
    document.getElementById("request-refresh").addEventListener("click", loadPurchaseRequests);
    document.getElementById("login-button").addEventListener("click", login);
    document.getElementById("recall-memories").addEventListener("click", async () => {
      const list = document.getElementById("memory-list");
      const medicine = document.getElementById("experience-medicine").value.trim();
      const url = medicine
        ? `/purchase-experiences?medicine=${encodeURIComponent(medicine)}`
        : "/purchase-experiences";
      list.innerHTML = "<li>Recalling relevant Hindsight memories...</li>";
      try {
        const response = await fetch(url);
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Could not recall memories");
        list.innerHTML = result.memories.length
          ? result.memories.map(memory => `<li>${escapeHtml(memory)}</li>`).join("")
          : "<li>No relevant purchasing history found.</li>";
      } catch (error) {
        list.innerHTML = `<li>${escapeHtml(error.message)}</li>`;
      }
    });
    document.getElementById("generate-recommendations").addEventListener("click", async () => {
      const output = document.getElementById("recommendation-output");
      const status = document.getElementById("recommendation-status");
      status.textContent = "Retrieving purchase history and generating recommendations...";
      output.textContent = "";
      try {
        const response = await fetch("/recommendations", {method: "POST"});
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Could not generate recommendations");
        output.textContent = result.recommendation;
        status.textContent = `Generated by ${result.model}; based on ${result.memory_count} retrieved memory item(s). No order was placed.`;
      } catch (error) {
        status.textContent = error.message;
      }
    });
    document.getElementById("experience-form").addEventListener("submit", async event => {
      event.preventDefault();
      const output = document.getElementById("experience-message");
      output.textContent = "Saving purchase outcome...";
      try {
        const response = await fetch("/purchase-experiences", {
          method: "POST",
          headers: {"Content-Type": "application/json"},
          body: JSON.stringify({
            medicine: document.getElementById("experience-medicine").value.trim(),
            purchased_quantity: Number(document.getElementById("experience-quantity").value),
            outcome: document.getElementById("experience-outcome").value.trim()
          })
        });
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Could not save purchase outcome");
        output.textContent = result.message;
        event.target.reset();
        document.getElementById("memory-list").innerHTML =
          "<li>Outcome saved. Select the medicine and recall history to retrieve it.</li>";
      } catch (error) {
        output.textContent = error.message;
      }
    });
    document.getElementById("purchase-body").addEventListener("click", async event => {
      const actionButton = event.target.closest("[data-action]");
      if (!actionButton) return;
      const action = actionButton.dataset.action;
      let payload;
      if (action === "receive") {
        const batch_number = prompt("Batch number:");
        if (batch_number === null) return;
        const quantity = Number(prompt(
          `Quantity received (up to ${actionButton.dataset.remaining} remaining):`,
          actionButton.dataset.remaining
        ));
        if (!Number.isInteger(quantity) || quantity <= 0) {
          alert("Enter a positive whole-number quantity.");
          return;
        }
        const expiry_date = prompt("Expiry date (YYYY-MM-DD):");
        if (expiry_date === null) return;
        payload = {batch_number, quantity, expiry_date};
      } else {
        const note = prompt("Decision note (optional):", "") || "";
        payload = {note};
      }
      try {
        const response = await fetch(
          `/purchase-requests/${actionButton.dataset.request}/${action}`,
          {
            method: "POST",
            headers: {"Content-Type": "application/json"},
            body: JSON.stringify(payload)
          }
        );
        const result = await response.json();
        if (!response.ok) throw new Error(result.detail || "Request could not be saved");
        await loadPurchaseRequests();
        await loadInventory();
      } catch (error) {
        alert(error.message);
      }
    });
    document.getElementById("inventory-search").addEventListener("input", renderInventory);
    document.getElementById("inventory-filter").addEventListener("change", renderInventory);
    document.getElementById("login-password").addEventListener("keydown", event => {
      if (event.key === "Enter") login();
    });
    checkAuth();
    loadInventory();
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def dashboard():
    return HTMLResponse(content=DASHBOARD_HTML)


@app.get("/health")
def health():
    return {"status": "ok"}


@app.post("/auth/login")
def login(payload: LoginInput, response: Response, request: Request):
    connection = get_connection()
    try:
        row = connection.execute(
            """
            SELECT username, password_salt, password_hash
            FROM pharmacists
            WHERE username = ?
            """,
            (payload.username,),
        ).fetchone()
    finally:
        connection.close()

    if row is None or not verify_password(
        payload.password,
        row["password_salt"],
        row["password_hash"],
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid username or password",
        )

    response.set_cookie(
        key=SESSION_COOKIE,
        value=create_session(row["username"]),
        httponly=True,
        secure=(
            request.url.scheme == "https"
            or request.headers.get(
                "x-forwarded-proto", ""
            ).split(",", 1)[0].strip().lower() == "https"
        ),
        samesite="strict",
        max_age=SESSION_SECONDS,
    )
    return {"username": row["username"], "authenticated": True}


@app.post("/auth/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE)
    return {"authenticated": False}


@app.get("/auth/me")
def auth_me(username: str = Depends(require_pharmacist)):
    return {"username": username, "authenticated": True}


def serialize_purchase(row):
    received_quantity = row["received_quantity"]
    status_text = row["status"]
    legacy_approval = bool(row["legacy_approval"])
    if legacy_approval:
        status_text = "LEGACY APPROVAL"
    elif status_text == "APPROVED" and received_quantity:
        status_text = (
            "RECEIVED"
            if received_quantity >= row["quantity"]
            else "PARTIALLY RECEIVED"
        )
    return {
        "id": row["id"],
        "medicine_id": row["medicine_id"],
        "medicine": row["medicine"],
        "quantity": row["quantity"],
        "received_quantity": None if legacy_approval else received_quantity,
        "remaining_quantity": (
            None
            if legacy_approval
            else max(0, row["quantity"] - received_quantity)
        ),
        "legacy_approval": legacy_approval,
        "status": status_text,
        "requested_by": row["requested_by"],
        "decision_by": row["decision_by"],
        "decision_note": row["decision_note"],
        "created_at": row["created_at"],
        "decided_at": row["decided_at"],
    }


def get_purchase_request(connection, request_id):
    return connection.execute(
        """
        SELECT pr.*, m.name AS medicine,
            (
                SELECT COALESCE(SUM(receipt.quantity), 0)
                FROM purchase_receipts receipt
                WHERE receipt.purchase_request_id = pr.id
            ) AS received_quantity
        FROM purchase_requests pr
        JOIN medicines m ON m.id = pr.medicine_id
        WHERE pr.id = ?
        """,
        (request_id,),
    ).fetchone()


@app.post("/purchase-requests", status_code=status.HTTP_201_CREATED)
def create_purchase_request(
    payload: PurchaseRequestInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        medicine = connection.execute(
            "SELECT id FROM medicines WHERE id = ?",
            (payload.medicine_id,),
        ).fetchone()
        if medicine is None:
            raise HTTPException(status_code=404, detail="Medicine not found")

        cursor = connection.execute(
            """
            INSERT INTO purchase_requests (
                medicine_id, quantity, status, requested_by
            )
            VALUES (?, ?, 'PENDING', ?)
            RETURNING id
            """,
            (payload.medicine_id, payload.quantity, username),
        )
        request_id = cursor.fetchone()["id"]
        connection.commit()
        row = get_purchase_request(connection, request_id)
        return serialize_purchase(row)
    finally:
        connection.close()


@app.get("/purchase-requests")
def list_purchase_requests(
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        rows = connection.execute(
            """
            SELECT pr.*, m.name AS medicine,
                (
                    SELECT COALESCE(SUM(receipt.quantity), 0)
                    FROM purchase_receipts receipt
                    WHERE receipt.purchase_request_id = pr.id
                ) AS received_quantity
            FROM purchase_requests pr
            JOIN medicines m ON m.id = pr.medicine_id
            ORDER BY pr.created_at DESC, pr.id DESC
            """
        ).fetchall()
        return [serialize_purchase(row) for row in rows]
    finally:
        connection.close()


@app.post("/purchase-experiences", status_code=status.HTTP_201_CREATED)
def create_purchase_experience(
    payload: PurchaseExperienceInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        medicine = connection.execute(
            "SELECT name FROM medicines WHERE LOWER(name) = LOWER(?)",
            (payload.medicine,),
        ).fetchone()
        if medicine is None:
            raise HTTPException(status_code=404, detail="Medicine not found")
    finally:
        connection.close()

    record_purchase_experience(
        medicine=medicine["name"],
        purchased_quantity=payload.purchased_quantity,
        outcome=payload.outcome,
        pharmacist=username,
    )
    return {
        "status": "recorded",
        "medicine": medicine["name"],
        "message": "Purchase experience saved to Hindsight.",
    }


@app.get("/purchase-experiences")
def get_purchase_experiences(
    medicine: str | None = None,
    username: str = Depends(require_pharmacist),
):
    if medicine is not None:
        medicine = medicine.strip()
        if not medicine:
            raise HTTPException(status_code=422, detail="Medicine cannot be blank")
        connection = get_connection()
        try:
            exists = connection.execute(
                "SELECT 1 FROM medicines WHERE LOWER(name) = LOWER(?)",
                (medicine,),
            ).fetchone()
            if exists is None:
                raise HTTPException(status_code=404, detail="Medicine not found")
        finally:
            connection.close()
        query = (
            f"Previous pharmacist-reported purchasing experiences and outcomes "
            f"for {medicine}, including shortages, unused stock, and lessons learned."
        )
    else:
        query = (
            "Previous pharmacist-reported pharmacy medicine purchasing experiences, "
            "including medicine names, purchased quantities, outcomes, excess stock, "
            "shortages, and lessons learned."
        )
    return {"memories": recall_purchase_experiences(query)}


@app.post("/purchase-requests/{request_id}/approve")
def approve_purchase_request(
    request_id: int,
    payload: PurchaseDecisionInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM purchase_requests WHERE id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Purchase request not found")
        if row["status"] != "PENDING":
            raise HTTPException(
                status_code=409,
                detail=f"Purchase request is already {row['status']}",
            )

        decision = connection.execute(
            """
            UPDATE purchase_requests
            SET status = 'APPROVED',
                decision_by = ?,
                decision_note = ?,
                decided_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'PENDING'
            """,
            (username, payload.note.strip(), request_id),
        )
        if decision.rowcount == 0:
            raise HTTPException(
                status_code=409,
                detail="Purchase request was already decided",
            )
        connection.commit()
        updated = get_purchase_request(connection, request_id)
        return serialize_purchase(updated)
    finally:
        connection.close()


@app.post("/purchase-requests/{request_id}/receive")
def receive_purchase_request(
    request_id: int,
    payload: BatchReceiptInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        connection.execute("BEGIN IMMEDIATE")
        if getattr(connection, "is_postgres", False):
            connection.execute(
                "SELECT id FROM purchase_requests WHERE id = ? FOR UPDATE",
                (request_id,),
            ).fetchone()
        purchase = get_purchase_request(connection, request_id)
        if purchase is None:
            raise HTTPException(status_code=404, detail="Purchase request not found")
        if purchase["legacy_approval"]:
            raise HTTPException(
                status_code=409,
                detail="This approval predates batch tracking and cannot be received again",
            )
        if purchase["status"] != "APPROVED":
            raise HTTPException(
                status_code=409,
                detail="Only approved purchase requests can be received",
            )
        remaining_quantity = purchase["quantity"] - purchase["received_quantity"]
        if payload.quantity > remaining_quantity:
            raise HTTPException(
                status_code=409,
                detail=f"Receipt exceeds the remaining approved quantity ({remaining_quantity})",
            )

        existing_batch = connection.execute(
            """
            SELECT id, expiry_date FROM medicine_batches
            WHERE medicine_id = ? AND batch_number = ?
            """,
            (purchase["medicine_id"], payload.batch_number),
        ).fetchone()
        expiry = payload.expiry_date.isoformat()
        existing_expiry = (
            existing_batch["expiry_date"].isoformat()
            if existing_batch
            and isinstance(existing_batch["expiry_date"], date)
            else existing_batch["expiry_date"] if existing_batch else None
        )
        if existing_batch and existing_expiry != expiry:
            raise HTTPException(
                status_code=409,
                detail="This batch number is already recorded with a different expiry date",
            )

        if existing_batch:
            batch_id = existing_batch["id"]
            connection.execute(
                """
                UPDATE medicine_batches
                SET quantity = quantity + ?
                WHERE id = ?
                """,
                (payload.quantity, batch_id),
            )
        else:
            cursor = connection.execute(
                """
                INSERT INTO medicine_batches (
                    medicine_id, batch_number, quantity, expiry_date, received_by
                )
                VALUES (?, ?, ?, ?, ?)
                RETURNING id
                """,
                (
                    purchase["medicine_id"],
                    payload.batch_number,
                    payload.quantity,
                    payload.expiry_date
                    if getattr(connection, "is_postgres", False)
                    else expiry,
                    username,
                ),
            )
            batch_id = cursor.fetchone()["id"]

        connection.execute(
            """
            INSERT INTO purchase_receipts (
                purchase_request_id, batch_id, quantity, received_by
            )
            VALUES (?, ?, ?, ?)
            """,
            (request_id, batch_id, payload.quantity, username),
        )
        connection.execute(
            "UPDATE medicines SET stock = stock + ? WHERE id = ?",
            (payload.quantity, purchase["medicine_id"]),
        )
        connection.commit()
        return serialize_purchase(get_purchase_request(connection, request_id))
    except INTEGRITY_ERRORS as error:
        connection.rollback()
        raise HTTPException(
            status_code=409,
            detail="Could not record this batch receipt",
        ) from error
    finally:
        connection.close()


@app.post("/purchase-requests/{request_id}/reject")
def reject_purchase_request(
    request_id: int,
    payload: PurchaseDecisionInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM purchase_requests WHERE id = ?",
            (request_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Purchase request not found")
        if row["status"] != "PENDING":
            raise HTTPException(
                status_code=409,
                detail=f"Purchase request is already {row['status']}",
            )

        decision = connection.execute(
            """
            UPDATE purchase_requests
            SET status = 'REJECTED',
                decision_by = ?,
                decision_note = ?,
                decided_at = CURRENT_TIMESTAMP
            WHERE id = ? AND status = 'PENDING'
            """,
            (username, payload.note.strip(), request_id),
        )
        if decision.rowcount == 0:
            raise HTTPException(
                status_code=409,
                detail="Purchase request was already decided",
            )
        connection.commit()
        updated = get_purchase_request(connection, request_id)
        return serialize_purchase(updated)
    finally:
        connection.close()


@app.get("/inventory")
def list_inventory():
    connection = get_connection()
    try:
        return load_inventory_records(connection)
    finally:
        connection.close()


@app.get("/inventory/alerts")
def inventory_alerts():
    connection = get_connection()
    try:
        records = load_inventory_records(connection)
        return [record for record in records if record["low_stock"]]
    finally:
        connection.close()


@app.post("/recommendations")
def inventory_recommendations(
    username: str = Depends(require_pharmacist),
):
    ensure_gemini_configured()
    connection = get_connection()
    try:
        inventory = load_inventory_records(connection)
    finally:
        connection.close()

    low_stock = [item for item in inventory if item["low_stock"]]
    medicine_names = [item["name"] for item in low_stock]
    if not medicine_names:
        medicine_names = [item["name"] for item in inventory]
    memories = recall_purchase_experiences(
        "Pharmacist-reported past purchase outcomes for "
        + ", ".join(medicine_names)
        + "; look for shortages, excess or unused stock, and lessons learned."
    )
    recommendation, model = generate_recommendation(inventory, memories)
    return {
        "recommendation": recommendation,
        "model": model,
        "inventory": inventory,
        "low_stock_alerts": low_stock,
        "memory_count": len(memories),
        "approval_required": True,
        "orders_placed": False,
    }


@app.get("/inventory/{medicine_id}")
def get_inventory_medicine(medicine_id: int):
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Medicine not found")
        batches = connection.execute(
            """
            SELECT * FROM medicine_batches
            WHERE medicine_id = ?
            ORDER BY expiry_date, batch_number
            """,
            (medicine_id,),
        ).fetchall()
        return inventory_record(row, batches)
    finally:
        connection.close()


@app.get("/inventory/{medicine_id}/batches")
def list_medicine_batches(
    medicine_id: int,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        row = connection.execute(
            "SELECT * FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        if row is None:
            raise HTTPException(status_code=404, detail="Medicine not found")
        batches = connection.execute(
            """
            SELECT * FROM medicine_batches
            WHERE medicine_id = ?
            ORDER BY expiry_date, batch_number
            """,
            (medicine_id,),
        ).fetchall()
        record = inventory_record(row, batches)
        return {
            "medicine": record["name"],
            "on_hand_stock": record["stock"],
            "usable_stock": record["usable_stock"],
            "untracked_stock": record["untracked_stock"],
            "expired_batch_stock": record["expired_batch_stock"],
            "expiring_30d_stock": record["expiring_30d_stock"],
            "batches": record["batches"],
        }
    finally:
        connection.close()


@app.post("/inventory", status_code=status.HTTP_201_CREATED)
def create_inventory_medicine(
    payload: MedicineInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        cursor = connection.execute(
            """
            INSERT INTO medicines (name, stock, daily_usage, lead_time)
            VALUES (?, ?, ?, ?)
            RETURNING id
            """,
            (
                payload.name,
                payload.stock,
                payload.daily_usage,
                payload.lead_time,
            ),
        )
        medicine_id = cursor.fetchone()["id"]
        connection.commit()
        row = connection.execute(
            "SELECT * FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        return inventory_record(row)
    except INTEGRITY_ERRORS as error:
        raise HTTPException(
            status_code=409,
            detail="A medicine with this name already exists",
        ) from error
    finally:
        connection.close()


@app.patch("/inventory/{medicine_id}")
def update_inventory_medicine(
    medicine_id: int,
    payload: MedicineUpdate,
    username: str = Depends(require_pharmacist),
):
    updates = {
        key: value
        for key, value in payload.model_dump().items()
        if value is not None
    }
    if not updates:
        raise HTTPException(status_code=400, detail="No fields provided")

    connection = get_connection()
    try:
        existing = connection.execute(
            "SELECT id FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Medicine not found")
        if "stock" in updates:
            tracked_stock = connection.execute(
                """
                SELECT COALESCE(SUM(quantity), 0) AS tracked_stock
                FROM medicine_batches
                WHERE medicine_id = ?
                """,
                (medicine_id,),
            ).fetchone()["tracked_stock"]
            if updates["stock"] < tracked_stock:
                raise HTTPException(
                    status_code=409,
                    detail="Stock cannot be lower than tracked batch quantities",
                )

        assignments = ", ".join(f"{field} = ?" for field in updates)
        connection.execute(
            f"UPDATE medicines SET {assignments} WHERE id = ?",
            (*updates.values(), medicine_id),
        )
        connection.commit()

        row = connection.execute(
            "SELECT * FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        batches = connection.execute(
            "SELECT * FROM medicine_batches WHERE medicine_id = ?",
            (medicine_id,),
        ).fetchall()
        return inventory_record(row, batches)
    except INTEGRITY_ERRORS as error:
        raise HTTPException(
            status_code=409,
            detail="A medicine with this name already exists",
        ) from error
    finally:
        connection.close()


@app.put("/inventory/{medicine_id}")
def replace_inventory_medicine(
    medicine_id: int,
    payload: MedicineInput,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        existing = connection.execute(
            "SELECT id FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        if existing is None:
            raise HTTPException(status_code=404, detail="Medicine not found")
        tracked_stock = connection.execute(
            """
            SELECT COALESCE(SUM(quantity), 0) AS tracked_stock
            FROM medicine_batches
            WHERE medicine_id = ?
            """,
            (medicine_id,),
        ).fetchone()["tracked_stock"]
        if payload.stock < tracked_stock:
            raise HTTPException(
                status_code=409,
                detail="Stock cannot be lower than tracked batch quantities",
            )

        connection.execute(
            """
            UPDATE medicines
            SET name = ?, stock = ?, daily_usage = ?, lead_time = ?
            WHERE id = ?
            """,
            (
                payload.name,
                payload.stock,
                payload.daily_usage,
                payload.lead_time,
                medicine_id,
            ),
        )
        connection.commit()
        row = connection.execute(
            "SELECT * FROM medicines WHERE id = ?",
            (medicine_id,),
        ).fetchone()
        batches = connection.execute(
            "SELECT * FROM medicine_batches WHERE medicine_id = ?",
            (medicine_id,),
        ).fetchall()
        return inventory_record(row, batches)
    except INTEGRITY_ERRORS as error:
        raise HTTPException(
            status_code=409,
            detail="A medicine with this name already exists",
        ) from error
    finally:
        connection.close()


@app.delete("/inventory/{medicine_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_inventory_medicine(
    medicine_id: int,
    username: str = Depends(require_pharmacist),
):
    connection = get_connection()
    try:
        linked_records = connection.execute(
            """
            SELECT
                (SELECT COUNT(*) FROM medicine_batches WHERE medicine_id = ?) +
                (SELECT COUNT(*) FROM purchase_requests WHERE medicine_id = ?)
                AS linked_records
            """,
            (medicine_id, medicine_id),
        ).fetchone()["linked_records"]
        if linked_records:
            raise HTTPException(
                status_code=409,
                detail="Cannot delete a medicine with batch or purchase history",
            )
        cursor = connection.execute(
            "DELETE FROM medicines WHERE id = ?",
            (medicine_id,),
        )
        if cursor.rowcount == 0:
            raise HTTPException(status_code=404, detail="Medicine not found")
        connection.commit()
    finally:
        connection.close()
