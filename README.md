# Gather & Grain — Smart Restaurant Management & Nutrition

A locally runnable restaurant platform with a Three.js dining-room preview, menu and nutrition transparency, allergy-aware filtering, bookings, ordering, a meal planner, and staff operations.

## Stack choice

The two supplied briefs specify incompatible core stacks. This project uses **FastAPI, SQLite, HTML/CSS, and vanilla JavaScript** because Python and FastAPI are available in this workspace, while Java 21/Maven and Node.js are not. Three.js is loaded from jsDelivr for the interactive room scenes; if the CDN or WebGL is unavailable, the rest of the site and its 2D table picker continue to work.

## Run locally

```sh
cd Restaurant_Management
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main_code:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The API health check is `/api/health`; FastAPI's interactive API documentation is at `/docs`.

The application creates `restaurant.db` and seeds sample menu, table, employee, ingredient, and coupon data on startup. Set `RESTAURANT_DB_PATH` to use another SQLite file. Nutrition values are estimates per serving and are not medical advice.

### Create the first restaurant administrator

Set a private one-time bootstrap key before starting the server:

```sh
export RESTAURANT_ADMIN_BOOTSTRAP_KEY='choose-a-long-private-value'
export RESTAURANT_SESSION_SECRET='choose-another-long-random-value'
uvicorn main_code:app --reload
```

In the website, choose **Sign in → Set up the restaurant administrator** and enter the bootstrap key. The server allows this only until an administrator exists. Customer registration is open; staff roles cannot be assigned through customer registration. Use HTTPS and set `COOKIE_SECURE=true` when deploying behind TLS. Do not use the development session-secret fallback in production.

## Included workflows

- Customer registration, sign-in/out, signed HTTP-only session cookies, and role-checked API access.
- Searchable sample menu with ingredient, allergen and nutrition details; dietary filters, sorting, preference-based recommendations, comparison, and ingredient exclusions.
- Transactional table reservations with seating-capacity and overlapping-booking checks.
- Server-priced orders with coupon validation, estimated tax/delivery charges, order status history, ingredient stock checks, and idempotent status transitions. Eligible order cancellation restores recipe stock once.
- Persistent weekly meal planning, order history, customer feedback eligibility checks, and a responsive cart.
- Admin dashboard backed by database totals, kitchen queue updates, stock adjustments, menu creation, expense entry, a daily close summary, and transparent historical demand/wait estimates.
- A sample 3D room and live table status sourced from the reservation API; clicking an available table selects it for a booking.

## API groups

- `/api/auth/*` — registration, login, logout, current user, one-time admin bootstrap.
- `/api/menu*`, `/api/recommendations` — menu discovery and rule-based meal suggestions.
- `/api/tables`, `/api/reservations/*` — availability and reservations.
- `/api/orders*`, `/api/reviews` — ordering, kitchen status, order history and verified reviews.
- `/api/meal-plan*` — customer-owned weekly meal plans.
- `/api/inventory*` — role-protected inventory reads and stock adjustments.
- `/api/admin/*` — operational dashboard, menu management, forecasts, employee summary, expenses and daily close.

## Demo limitations

This project does not process card/UPI payments, send external email/SMS, provide medical nutrition advice, or claim physical sensing of the restaurant. Payment-provider integration, production MySQL migration, payroll approvals, supplier purchasing, refunds, and deployment hardening need real provider credentials and additional production configuration. The sample inventory and historical forecasts are demonstration data, not live supplier or demand feeds.
