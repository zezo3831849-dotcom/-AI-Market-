# AI Market Manager

A web-based store, inventory, and POS management system built with Django and Python. It handles daily retail operations—sales, stock batches, suppliers, expenses, and true net profit—alongside practical AI tools for restocking, offers, anomaly detection, and store Q&A.

## Quick Start (Windows)

Double-click **`Run-Market-Manager.bat`** in the project folder:
- Uses an existing Python 3.10+ environment (3.12 or 3.13 recommended) if compatible packages are installed, or creates `.venv` and installs dependencies once.
- Initializes the SQLite database, default accounts, and a starter catalog (1,000+ products across 13 categories).
- Opens `http://127.0.0.1:8000` and creates a **Market Manager** desktop shortcut.

See `HOW-TO-RUN.txt` for troubleshooting details.

## Manual Setup

```bash
git clone https://github.com/zezo3831849-dotcom/-AI-Market-.git
cd -AI-Market-
python -m venv .venv

# Windows: .venv\Scripts\activate
# Linux/Mac: source .venv/bin/activate
pip install -r requirements.txt

python manage.py migrate
python manage.py seed_market_data
python manage.py runserver 127.0.0.1:8000
```

## Live Online Sharing

Double-click **`Run-Shared.bat`** to expose the local server over a temporary `cloudflared` tunnel:
- Prompts to rotate default passwords first (saved to `SHARED-PASSWORDS.txt`).
- Downloads `cloudflared.exe` on first run and copies the public `trycloudflare.com` URL.
- Press `Enter` in the console window to stop sharing.

Password helper commands:
```bash
python shared_access.py --show
python shared_access.py
python shared_access.py --restore-defaults
```

## Catalog, Simulation & Benchmarking

```bash
python manage.py add_more_products               # Fill missing starter catalog items
python manage.py add_more_products --count 5000  # Expand catalog for load testing
python manage.py add_more_products --clear         # Remove generated items
python bench_market.py                             # Measure page load time and query counts
```

You can also run `Run-Simulation*.bat` to generate realistic multi-day store activity for testing reports and AI recommendations.

## Default Accounts

| Role | Username | Password | Access |
| :--- | :--- | :--- | :--- |
| **Admin** | `admin` | Generated on first seed (printed in terminal) | Full system access |
| **Cashier** | `cashier1` | Generated on first seed (printed in terminal) | POS and invoices |
| **Accountant** | `accountant` | Generated on first seed (printed in terminal) | Expenses, suppliers, financial reports |

## Tech Stack

- **Backend:** Python 3.10+, Django 5.2+
- **Data & AI:** NumPy, Pandas, Scikit-Learn, optional Google Gemini API for the chatbot
- **Database:** SQLite
- **Frontend:** HTML5, CSS3, Bootstrap 5 (RTL), Chart.js, Vanilla JS, Dark/Light themes
- **Offline POS:** `LocalStorage` queue with idempotent UUID sync

## Core Features

- **Products & Batches:** Separate product definitions from purchase batches to track multiple cost prices and expiry dates.
- **Fast POS & Offline Mode:** Barcode-ready checkout with real-time cost/discount calculation and offline invoice syncing.
- **Profit & Financial Tracking:** Separates COGS from operating expenses for accurate gross and net profit reporting.
- **Inventory & Price Monitoring:** Stock movements, physical inventory counts, barcode scan vs. invoice checks, customer price-check screen, and price-interest analytics.
- **Returns, Suppliers & Expenses:** Return handling (restockable vs. damaged), supplier visit schedules, special deals, smart purchase orders, and operating expense tracking.
- **AI Center:** Restock suggestions, seasonal insights, smart discount offers, anomaly detection, and a store-grounded AI chatbot—all requiring manager approval before applying changes.
- **Security & Recovery:** Role-based access control, audit logs, and one-click database backups/restores.
