# AI Market Manager

## 1. Overview & Problem Solved

**AI Market Manager** is a Django-based web application for managing supermarkets, grocery stores, and retail warehouses.

Small and medium stores often rely on disconnected spreadsheets or basic POS tools that hide true margins and create stock headaches. This project solves those problems in one place by:
- Separating **products from purchase batches** so multiple cost prices and expiry dates are tracked accurately.
- Separating **COGS** (Cost of Goods Sold) from **operating expenses** to show real gross and net profit instead of rough estimates.
- Keeping checkout running during internet outages via **offline POS queueing** with idempotent sync.
- Catching **revenue leaks** (scanned barcodes never billed, price-check interest vs. actual sales, expense spikes, and count variances).
- Providing **AI-assisted restock, seasonal, and discount recommendations** that always require manager approval before applying.

---

## 2. Tech Stack & Versions

| Layer | Technology | Version / Constraint |
| :--- | :--- | :--- |
| **Language** | Python | `3.10+` (`3.12` / `3.13` recommended; runs on `3.14`) |
| **Web Framework** | Django | `>=5.2.19,<6.0` (in `requirements.txt`) |
| **Data & ML** | NumPy, Pandas, Scikit-Learn | `numpy>=2.0.0`, `pandas>=2.2.0`, `scikit-learn>=1.5.0` |
| **AI Assistant** | Google Gemini API (optional) | `gemini-3-flash-preview` (with fallback models) |
| **Database** | SQLite | Built-in (`WAL` mode + 64 MB cache pragma) |
| **Imaging & WSGI** | Pillow, Gunicorn, WhiteNoise | `Pillow>=13.0.0` (Py `>=3.11`) / `>=12.3.0`, `gunicorn>=23.0.0`, `whitenoise>=6.9.0` |
| **Frontend** | Bootstrap RTL, Bootstrap Icons, Chart.js | Bootstrap `5.3.3`, Icons `1.11.3`, Chart.js `4.4.2`, Vanilla JS |

---

## 3. Prerequisites & Dependencies

- **OS:** Windows (supports 1-click `.bat` launchers) or Linux/macOS (CLI setup).
- **Python:** `3.10+` with `pip` and `venv` enabled.
- **Python Packages** (defined in `requirements.txt`):
  - `Django>=5.2.19,<6.0`
  - `numpy>=2.0.0`, `pandas>=2.2.0`, `scikit-learn>=1.5.0`
  - `Pillow>=13.0.0` (or `>=12.3.0` on Python `<3.11`)
  - `asgiref>=3.8.0`, `sqlparse>=0.5.4`
  - `gunicorn>=23.0.0`, `whitenoise>=6.9.0`
- **Optional:** `cloudflared.exe` (auto-downloaded on Windows by `Run-Shared.bat` for public tunnel sharing) and a Google Gemini API key for the live AI chatbot.

---

## 4. Installation & Running Steps

### Option A: Quick Start (Windows)
Double-click **`Run-Market-Manager.bat`**. It automatically checks Python, sets up `.venv` and dependencies if needed, runs migrations and initial seed data, loads the starter product catalog, and opens `http://127.0.0.1:8000`. (See `HOW-TO-RUN.txt` for troubleshooting.)

### Option B: Manual Setup (Step-by-Step)
1. **Clone the repository:**
   ```bash
   git clone https://github.com/zezo3831849-dotcom/-AI-Market-.git
   cd -AI-Market-
   ```
2. **Create and activate a virtual environment:**
   ```bash
   python -m venv .venv
   # Windows:
   .venv\Scripts\activate
   # Linux / macOS:
   source .venv/bin/activate
   ```
3. **Install dependencies:**
   ```bash
   pip install -r requirements.txt
   ```
4. **Configure local environment variables:**
   Create a `.env` file in the project root (see Section 5) with `DEBUG=1` and `MM_FORCE_HTTPS=0` for plain HTTP local development.
5. **Run database migrations:**
   ```bash
   python manage.py migrate
   ```
6. **Seed initial users, store settings, and starter catalog:**
   ```bash
   python manage.py seed_market_data
   python manage.py add_more_products --count 1000
   ```
7. **Start the development server:**
   ```bash
   python manage.py runserver 127.0.0.1:8000
   ```
   Open `http://127.0.0.1:8000/` in your browser.

---

## 5. Environment Variables

`market_core/settings.py` automatically loads a `.env` file in the project root if present. **Do not commit real secrets.**

Example `.env` (safe placeholders):
```env
DEBUG=1
MM_FORCE_HTTPS=0
SECRET_KEY=replace-with-a-long-random-secret-key
ALLOWED_HOSTS=localhost,127.0.0.1
MM_ADMIN_URL=admin/
GEMINI_API_KEY=
```

| Variable | Default / Behavior | Purpose |
| :--- | :--- | :--- |
| `DEBUG` | `False` | Set `1` for local development (`Run-Market-Manager.bat` sets this automatically). |
| `MM_FORCE_HTTPS` | `not DEBUG` | Set `0` for plain-HTTP local/LAN access without TLS. |
| `SECRET_KEY` / `DJANGO_SECRET_KEY` | Auto-generated in `.secret_key` | Django cryptographic signing key. |
| `ALLOWED_HOSTS` | `localhost,127.0.0.1,[::1]` + tunnel/cloud domains | Comma-separated allowed hostnames. |
| `MM_ADMIN_URL` | `admin/` | Custom path prefix for Django admin. |
| `MM_DB_PATH` | `db.sqlite3` | Optional custom path for the SQLite database file. |
| `MM_CACHE_DIR` | `.cache/` | File-based cache directory (used for throttling counters). |
| `GEMINI_API_KEY` | Empty (`""`) | Optional Google Gemini API key for the AI chatbot. |
| `MM_ADMIN_PASSWORD`, `MM_CASHIER_PASSWORD`, `MM_ACCOUNTANT_PASSWORD` | Generated randomly on first seed | Optional initial passwords used by `seed_market_data`. |
| `MM_CASHIER_MAX_DISCOUNT_PCT` | `20` | Maximum POS discount percentage allowed for cashiers. |
| `MM_PREP_AHEAD`, `MM_MAX_COVER`, `MM_SAFETY_DAYS`, `MM_SHELF_CAP`, `MM_COVER_BY_SHELF` | `1`, `8`, `2`, `0.8`, `0` | Optional tuning parameters for AI restock calculations. |

---

## 6. Usage & Key Features

### Default User Roles
- **`admin`** (Admin): Full access to dashboard, inventory, sales, AI center, backups, users, and settings.
- **`cashier1`** (Cashier): POS checkout, invoices, and customer price-check screen.
- **`accountant`** (Accountant): Operating expenses, supplier invoices, and financial reports.

*(Passwords are generated once and printed in the terminal when `seed_market_data` runs, or rotated into `SHARED-PASSWORDS.txt` when using `Run-Shared.bat`.)*

### Core Functionality
- **Fast POS & Offline Mode:** Barcode-ready checkout, real-time cost/discount calculation, and `LocalStorage` invoice queueing with idempotent UUID sync when back online.
- **Products, Batches & Inventory:** Multi-batch cost and expiry tracking, stock movement logs, physical inventory count adjustments, barcode scan vs. invoice mismatch tracking, and a customer price-check screen with price-interest analytics.
- **Returns, Suppliers & Expenses:** Restockable vs. damaged return workflows, supplier visit schedules, special deals, smart purchase orders, and full/partial operating expense tracking.
- **AI Center & Chatbot:** Restock suggestions based on daily sales velocity and supplier lead times, seasonal calendar awareness, smart discount suggestions for slow/near-expiry stock, anomaly detection, and a store-grounded Gemini AI chatbot.
- **Security & Recovery:** Role-based access control, login/API rate limiting, security audit logs, and one-click database backups and restores.
- **Simulation & Load Tools:** Run `Run-Simulation*.bat` to generate realistic multi-day sales/stock data, or `python manage.py add_more_products --count 5000` to scale the catalog for performance testing.

---

## 7. Demo & Screenshots

- **Live Demo (On-Demand Tunnel):** No permanent public demo URL is hosted; you can launch a live temporary demo link (`https://*.trycloudflare.com`) in one click on Windows by running **`Run-Shared.bat`** (manage shared passwords via `python shared_access.py --show` or `--restore-defaults`).
- **Screenshots:** Not included in the repository yet.

---

## 8. Running Tests & Checks

Run the Django test suite from the project root:
```bash
python manage.py test apps
```

Run tests for a specific module (e.g., `sales`, `inventory`, `intelligence`, `core`):
```bash
python manage.py test apps.sales
```

Additional verification and benchmark scripts:
```bash
python verify_pages.py     # Smoke-check page responses
python verify_pos.py       # Verify POS flow
python bench_market.py     # Measure page load latency and SQL query counts
```
