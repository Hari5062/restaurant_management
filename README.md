# Gather & Grain — Smart Restaurant Management & Nutrition

A locally runnable restaurant platform with a Three.js dining-room preview, menu and nutrition transparency, allergy-aware filtering, bookings, ordering, a meal planner, and staff operations.

## Stack choice

The two supplied briefs specify incompatible core stacks. This project uses **FastAPI, SQLite, HTML/CSS, and vanilla JavaScript** because Python and FastAPI are available in this workspace, while Java 21/Maven and Node.js are not. Three.js is loaded from jsDelivr for the interactive room scenes; if the CDN or WebGL is unavailable, the rest of the site and its 2D table picker continue to work. Menu photography uses dish-matched Unsplash and Pexels images, with the dish emoji retained as a fallback when a photo cannot load.

## Run locally

```sh
cd Restaurant_Management
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn main_code:app --reload
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The API health check is `/api/health`; FastAPI's interactive API documentation is at `/docs`.

The application creates `restaurant.db` and seeds sample menu, table, employee, ingredient, and coupon data on startup. Set `RESTAURANT_DB_PATH` to use another SQLite file and `RESTAURANT_TIMEZONE` to set the restaurant's local timezone (defaults to `Asia/Kolkata`). Nutrition values are estimates per serving and are not medical advice.

Admins and owners can add dishes, edit available dishes, enter complete nutrition and inventory recipes, and upload JPEG, PNG, or WebP menu images up to 2 MB. Uploaded images are stored under `RESTAURANT_UPLOADS_PATH` (defaults to `Restaurant_Management/uploads`). For Render, attach a persistent disk and set this path to a directory on its mount, such as `/var/data/uploads`; otherwise image files can be lost when the service is redeployed. Older orders created before inventory-usage snapshots were added have no exact recipe record for cancellation restocking and may need a manual stock adjustment.

### Set up administrator and owner accounts

Set private, one-time bootstrap keys before starting the server. Admin and owner setup each work only until the first account of that type is created:

```sh
export RESTAURANT_ADMIN_BOOTSTRAP_KEY='choose-a-long-private-value'
export RESTAURANT_OWNER_BOOTSTRAP_KEY='choose-a-different-long-private-value'
export RESTAURANT_SESSION_SECRET='choose-another-long-random-value'
uvicorn main_code:app --reload
```

In the website, choose **Sign in → Set up administrator** or **Set up owner account** and enter the matching bootstrap key. Keep these keys private and configure them as server environment variables (including Render) rather than putting them in source control. The owner role has master access; administrators can manage day-to-day operations and staff. Customer registration is open, but staff accounts must be created by an administrator or owner. Use HTTPS and set `COOKIE_SECURE=true` when deploying behind TLS. Production startup fails if `RESTAURANT_SESSION_SECRET` is missing; set a long, random value in the service environment. Set `APP_ENV=production` on hosts that do not provide Render's `RENDER=true` marker. Local development generates a fresh session secret at startup, so local sessions expire when the app restarts.

### Enable Continue with Google

Create a Google OAuth client ID for a **Web application** and add the exact callback URL to its authorized redirect URIs:

- Local: `http://127.0.0.1:8000/api/auth/google/callback`
- Render: `https://YOUR-SERVICE.onrender.com/api/auth/google/callback`

Set these server environment variables (and keep the client secret private):

```sh
export GOOGLE_CLIENT_ID='your-client-id'
export GOOGLE_CLIENT_SECRET='your-client-secret'
export GOOGLE_REDIRECT_URI='http://127.0.0.1:8000/api/auth/google/callback'
```

Set `GOOGLE_REDIRECT_URI` to the matching local or Render callback URL; it must exactly match a URI registered in the Google OAuth client. Google sign-in is for customers. It accepts verified Google email addresses, creates a customer account on first sign-in, and links later sign-ins to that account. Employee, admin, and owner accounts must continue to use their assigned sign-in mode.

## Included workflows

- Customer registration, sign-in/out, signed HTTP-only session cookies, and role-checked API access.
- Customer sign-in and registration with Google OpenID Connect; verified Google identities are linked to customer accounts.
- Searchable sample menu with ingredient, allergen and nutrition details; dietary filters, sorting, preference-based recommendations, comparison, and ingredient exclusions.
- Nine Indian dishes across Breakfast, Lunch and Dinner, with working meal-category filters and recipe-linked stock usage.
- Transactional table reservations with seating-capacity and overlapping-booking checks.
- Server-priced orders with coupon validation, estimated tax/delivery charges, order status history, ingredient stock checks, and idempotent status transitions. Eligible order cancellation restores recipe stock once.
- Persistent weekly meal planning, order history, customer feedback eligibility checks, and a responsive cart.
- Employee accounts with role-specific sign-in, personal employment details, clock-in/out, and work-session history.
- Admin/owner tools to create staff accounts, view monthly hours and salaries, correct closed work sessions, and record salary changes.
- Admin/owner menu management to add and edit dishes, maintain complete nutrition and inventory recipe data, and upload dish photos.
- Admin dashboard backed by database totals, kitchen queue updates, stock adjustments, menu editing, expense entry, a daily close summary, and transparent historical demand/wait estimates.
- A sample 3D room and live table status sourced from the reservation API; clicking an available table selects it for a booking.

## API groups

- `/api/auth/*` — customer registration, role-specific login, Google OpenID Connect, logout, current user, one-time admin and owner bootstrap.
- `/api/menu*`, `/api/recommendations` — menu discovery and rule-based meal suggestions.
- `/api/tables`, `/api/reservations/*` — availability and reservations.
- `/api/orders*`, `/api/reviews` — ordering, kitchen status, order history and verified reviews.
- `/api/meal-plan*` — customer-owned weekly meal plans.
- `/api/inventory*` — role-protected inventory reads and stock adjustments.
- `/api/employees/*` — employee-owned employment details, work history, and clock-in/out.
- `/api/admin/*` — operational dashboard, menu management, forecasts, employee summary, expenses and daily close.

## Demo limitations

This project does not process card/UPI payments, send external email/SMS, provide medical nutrition advice, or claim physical sensing of the restaurant. Payment-provider integration, production MySQL migration, payroll approvals, supplier purchasing, refunds, and deployment hardening need real provider credentials and additional production configuration. The sample inventory and historical forecasts are demonstration data, not live supplier or demand feeds.
