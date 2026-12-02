from __future__ import annotations

import hashlib
import hmac
import json
import math
import os
import secrets
import sqlite3
from io import BytesIO
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal
from zoneinfo import ZoneInfo

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import Cookie, Depends, FastAPI, File, Header, HTTPException, Query, Request, Response, UploadFile
from fastapi.responses import FileResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, field_validator
from PIL import Image, UnidentifiedImageError
from starlette.middleware.sessions import SessionMiddleware


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATABASE_PATH = Path(os.getenv("RESTAURANT_DB_PATH", BASE_DIR / "restaurant.db"))
UPLOADS_DIR = Path(os.getenv("RESTAURANT_UPLOADS_PATH", BASE_DIR / "uploads")).expanduser()
UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
MAX_MENU_IMAGE_BYTES = 2 * 1024 * 1024
MAX_MENU_IMAGE_PIXELS = 20_000_000
RESTAURANT_TIMEZONE = ZoneInfo(os.getenv("RESTAURANT_TIMEZONE", "Asia/Kolkata"))
SESSION_SECRET = os.getenv("RESTAURANT_SESSION_SECRET", "").strip()
if not SESSION_SECRET:
    is_production = (
        os.getenv("RENDER", "").lower() == "true"
        or os.getenv("APP_ENV", "").lower() in {"prod", "production"}
    )
    if is_production:
        raise RuntimeError("Set RESTAURANT_SESSION_SECRET in the production environment.")
    SESSION_SECRET = secrets.token_urlsafe(32)
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
SESSION_COOKIE = "restaurant_session"
SESSION_LIFETIME = 60 * 60 * 24 * 7
GOOGLE_CLIENT_ID = os.getenv("GOOGLE_CLIENT_ID", "").strip()
GOOGLE_CLIENT_SECRET = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
GOOGLE_REDIRECT_URI = os.getenv("GOOGLE_REDIRECT_URI", "").strip()

ROLES = {
    "owner", "super_admin", "restaurant_admin", "restaurant_manager", "employee", "receptionist",
    "chef", "kitchen_staff", "waiter", "cashier", "inventory_manager",
    "hr_manager", "customer",
}
EMPLOYEE_ROLES = {
    "employee", "receptionist", "chef", "kitchen_staff", "waiter", "cashier",
    "inventory_manager", "hr_manager",
}

app = FastAPI(title="Gather & Grain Restaurant", version="1.0.0")
app.add_middleware(
    SessionMiddleware,
    secret_key=SESSION_SECRET,
    max_age=600,
    same_site="lax",
    https_only=COOKIE_SECURE,
)
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")
app.mount("/uploads", StaticFiles(directory=UPLOADS_DIR), name="uploads")
google_oauth = OAuth()
if GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET and GOOGLE_REDIRECT_URI:
    google_oauth.register(
        name="google",
        client_id=GOOGLE_CLIENT_ID,
        client_secret=GOOGLE_CLIENT_SECRET,
        server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
        client_kwargs={"scope": "openid email profile"},
    )


class ClosingConnection(sqlite3.Connection):
    def __exit__(self, exc_type, exc_value, traceback):
        try:
            return super().__exit__(exc_type, exc_value, traceback)
        finally:
            self.close()


def connect() -> sqlite3.Connection:
    DATABASE_PATH.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(DATABASE_PATH, timeout=10, isolation_level=None, factory=ClosingConnection)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys = ON")
    db.execute("PRAGMA busy_timeout = 10000")
    return db


@contextmanager
def transaction():
    db = connect()
    try:
        db.execute("BEGIN IMMEDIATE")
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def restaurant_local_now() -> datetime:
    return datetime.now(RESTAURANT_TIMEZONE).replace(tzinfo=None)


def make_reference(prefix: str) -> str:
    return f"{prefix}-{secrets.token_hex(3).upper()}"


def item_dict(row: sqlite3.Row) -> dict:
    item = dict(row)
    for key in ("nutrition", "ingredients", "allergens", "dietary", "recipe", "optional_ingredients"):
        if key in item:
            item[key] = json.loads(item[key])
    return item


def has_avoided_allergen(allergens: list[str], avoided: set[str]) -> bool:
    return any(
        term in allergen.casefold()
        for allergen in allergens
        for term in avoided
    )


def hash_password(password: str, salt: bytes | None = None) -> str:
    salt = salt or secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, 310_000)
    return f"{salt.hex()}:{digest.hex()}"


def verify_password(password: str, stored: str) -> bool:
    try:
        salt_hex, digest_hex = stored.split(":", 1)
        candidate = hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt_hex), 310_000)
        return hmac.compare_digest(candidate.hex(), digest_hex)
    except (ValueError, TypeError):
        return False


def sign_session(user_id: int) -> str:
    expires = int(datetime.now(timezone.utc).timestamp()) + SESSION_LIFETIME
    payload = f"{user_id}:{expires}"
    signature = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
    return f"{payload}:{signature}"


def user_from_token(token: str | None) -> dict | None:
    if not token:
        return None
    try:
        user_id, expiry, signature = token.split(":", 2)
        payload = f"{user_id}:{expiry}"
        expected = hmac.new(SESSION_SECRET.encode(), payload.encode(), hashlib.sha256).hexdigest()
        if not hmac.compare_digest(signature, expected) or int(expiry) < int(datetime.now(timezone.utc).timestamp()):
            return None
        with connect() as db:
            row = db.execute("SELECT id, email, full_name, role FROM users WHERE id = ?", (int(user_id),)).fetchone()
        return dict(row) if row else None
    except (ValueError, TypeError):
        return None


def optional_user(
    restaurant_session: Annotated[str | None, Cookie()] = None,
    authorization: Annotated[str | None, Header()] = None,
) -> dict | None:
    token = restaurant_session
    if authorization and authorization.lower().startswith("bearer "):
        token = authorization[7:]
    return user_from_token(token)


def require_user(user: Annotated[dict | None, Depends(optional_user)]) -> dict:
    if not user:
        raise HTTPException(401, "Please sign in to continue.")
    return user


def require_roles(*roles: str):
    def dependency(user: Annotated[dict, Depends(require_user)]) -> dict:
        if user["role"] not in roles:
            raise HTTPException(403, "Your account does not have permission for this action.")
        return user
    return dependency


ADMIN_ROLES = ("owner", "super_admin", "restaurant_admin", "restaurant_manager")
app_admin = require_roles(*ADMIN_ROLES)
inventory_access = require_roles(*ADMIN_ROLES, "inventory_manager")
kitchen_access = require_roles(*ADMIN_ROLES, "chef", "kitchen_staff")


MENU_SEED = [
    {
        "name": "Garden Paneer Bowl", "category": "Lunch", "description": "Grilled paneer, warm grains, crisp greens and a bright mint-yogurt dressing.",
        "price": 285, "calories": 510, "protein": 27, "carbs": 58, "fat": 19, "satFat": 7, "fibre": 9, "sugar": 8, "sodium": 620,
        "ingredients": ["Paneer", "Brown rice", "Spinach", "Cucumber", "Tomato", "Yogurt", "Mint"], "allergens": ["Milk"],
        "dietary": ["Vegetarian", "High protein"], "portion": "380 g", "prep": 18, "image": "🥗", "recipe": [["Paneer", 0.12], ["Brown rice", 0.1], ["Spinach", 0.04]],
        "optional": ["Mint dressing"],
    },
    {
        "name": "Citrus Chickpea Salad", "category": "Salads", "description": "Chickpeas, seasonal greens, orange, toasted seeds and lemon vinaigrette.",
        "price": 235, "calories": 390, "protein": 16, "carbs": 52, "fat": 13, "satFat": 2, "fibre": 13, "sugar": 12, "sodium": 410,
        "ingredients": ["Chickpeas", "Mixed greens", "Orange", "Sesame", "Olive oil", "Lemon"], "allergens": ["Sesame"],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free", "High fibre"], "portion": "320 g", "prep": 12, "image": "🥙", "recipe": [["Chickpeas", 0.15], ["Mixed greens", 0.08]],
        "optional": ["Sesame"],
    },
    {
        "name": "Smoky Tofu Wrap", "category": "Wraps", "description": "Smoky tofu, crunchy slaw and tahini in a whole-wheat flatbread.",
        "price": 245, "calories": 460, "protein": 24, "carbs": 54, "fat": 16, "satFat": 3, "fibre": 8, "sugar": 6, "sodium": 590,
        "ingredients": ["Tofu", "Whole-wheat flatbread", "Cabbage", "Carrot", "Tahini", "Lime"], "allergens": ["Soy", "Wheat", "Gluten", "Sesame"],
        "dietary": ["Vegan", "Vegetarian", "High protein"], "portion": "290 g", "prep": 15, "image": "🌯", "recipe": [["Tofu", 0.12], ["Whole-wheat flour", 0.08], ["Cabbage", 0.04]],
        "optional": ["Tahini"],
    },
    {
        "name": "Lemon Herb Chicken", "category": "Mains", "description": "Tender grilled chicken with herbed quinoa and seasonal vegetables.",
        "price": 345, "calories": 540, "protein": 42, "carbs": 49, "fat": 17, "satFat": 4, "fibre": 7, "sugar": 5, "sodium": 680,
        "ingredients": ["Chicken", "Quinoa", "Zucchini", "Lemon", "Olive oil", "Herbs"], "allergens": [],
        "dietary": ["High protein", "Gluten-free"], "portion": "400 g", "prep": 22, "image": "🍗", "recipe": [["Chicken", 0.18], ["Quinoa", 0.1], ["Zucchini", 0.07]],
        "optional": [],
    },
    {
        "name": "Miso Mushroom Rice", "category": "Mains", "description": "Umami mushrooms over brown rice with sesame and fresh scallions.",
        "price": 265, "calories": 430, "protein": 14, "carbs": 68, "fat": 12, "satFat": 2, "fibre": 7, "sugar": 5, "sodium": 730,
        "ingredients": ["Brown rice", "Mushrooms", "Miso", "Soy", "Sesame", "Scallions"], "allergens": ["Soy", "Sesame"],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free"], "portion": "360 g", "prep": 17, "image": "🍚", "recipe": [["Brown rice", 0.14], ["Mushrooms", 0.12]],
        "optional": ["Sesame"],
    },
    {
        "name": "Avocado Egg Toast", "category": "Breakfast", "description": "Sourdough toast with smashed avocado, soft egg and garden herbs.",
        "price": 220, "calories": 370, "protein": 17, "carbs": 35, "fat": 19, "satFat": 5, "fibre": 8, "sugar": 3, "sodium": 480,
        "ingredients": ["Sourdough", "Avocado", "Egg", "Lemon", "Chives"], "allergens": ["Wheat", "Gluten", "Egg"],
        "dietary": ["Vegetarian", "High fibre"], "portion": "240 g", "prep": 11, "image": "🍳", "recipe": [["Sourdough", 0.1], ["Avocado", 0.08], ["Egg", 1]],
        "optional": [],
    },
    {
        "name": "Berry Oat Jar", "category": "Breakfast", "description": "Overnight oats layered with berries, chia and creamy oat milk.",
        "price": 185, "calories": 320, "protein": 11, "carbs": 48, "fat": 10, "satFat": 2, "fibre": 10, "sugar": 11, "sodium": 130,
        "ingredients": ["Oats", "Oat milk", "Berries", "Chia seeds", "Maple syrup"], "allergens": ["Oats", "Gluten may be present"],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free", "High fibre"], "portion": "280 g", "prep": 5, "image": "🫐", "recipe": [["Oats", 0.08], ["Berries", 0.08]],
        "optional": [],
    },
    {
        "name": "Cocoa Date Bites", "category": "Desserts", "description": "A little chocolatey, naturally sweet bite with dates and almonds.",
        "price": 120, "calories": 210, "protein": 6, "carbs": 29, "fat": 10, "satFat": 2, "fibre": 5, "sugar": 18, "sodium": 45,
        "ingredients": ["Dates", "Almonds", "Cocoa", "Coconut"], "allergens": ["Tree nuts"],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free", "Gluten-free"], "portion": "2 pieces", "prep": 5, "image": "🍫", "recipe": [["Dates", 0.05], ["Almonds", 0.03]],
        "optional": [],
    },
    {
        "name": "Mango Kefir Smoothie", "category": "Drinks", "description": "Ripe mango blended with kefir, cardamom and a touch of honey.",
        "price": 160, "calories": 240, "protein": 10, "carbs": 38, "fat": 5, "satFat": 3, "fibre": 3, "sugar": 26, "sodium": 110,
        "ingredients": ["Mango", "Kefir", "Honey", "Cardamom"], "allergens": ["Milk"],
        "dietary": ["Vegetarian", "Gluten-free"], "portion": "300 ml", "prep": 4, "image": "🥭", "recipe": [["Mango", 0.12], ["Kefir", 0.12]],
        "optional": [],
    },
    {
        "name": "Sesame Soba Crunch", "category": "Noodles", "description": "Buckwheat noodles, edamame and vegetables with a citrus-sesame sauce.",
        "price": 290, "calories": 470, "protein": 22, "carbs": 64, "fat": 14, "satFat": 2, "fibre": 9, "sugar": 7, "sodium": 650,
        "ingredients": ["Soba noodles", "Edamame", "Carrot", "Cabbage", "Sesame", "Soy"], "allergens": ["Soy", "Sesame", "Wheat may be present"],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free", "High protein"], "portion": "350 g", "prep": 16, "image": "🍜", "recipe": [["Soba noodles", 0.12], ["Edamame", 0.08], ["Cabbage", 0.04]],
        "optional": ["Sesame"],
    },
    {
        "name": "Masala Dosa with Sambar", "category": "Breakfast", "description": "A crisp South Indian dosa filled with gently spiced potato, served with sambar and coconut chutney.",
        "price": 190, "calories": 420, "protein": 12, "carbs": 66, "fat": 11, "satFat": 2, "fibre": 8, "sugar": 6, "sodium": 650,
        "ingredients": ["Dosa batter", "Potato", "Sambar lentils", "Coconut", "Curry leaves", "Mustard seeds"], "allergens": [],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free"], "portion": "2 dosas · 360 g", "prep": 20, "image": "🥞",
        "recipe": [["Dosa batter", 0.18], ["Potato", 0.08], ["Sambar lentils", 0.07], ["Coconut", 0.02]], "optional": [],
    },
    {
        "name": "Idli & Sambar", "category": "Breakfast", "description": "Soft steamed South Indian rice cakes with lentil sambar and fresh coconut chutney.",
        "price": 160, "calories": 300, "protein": 10, "carbs": 62, "fat": 3, "satFat": 1, "fibre": 6, "sugar": 4, "sodium": 560,
        "ingredients": ["Idli batter", "Sambar lentils", "Coconut", "Coriander", "Curry leaves"], "allergens": [],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free"], "portion": "3 idlis · 300 g", "prep": 16, "image": "🍚",
        "recipe": [["Idli batter", 0.2], ["Sambar lentils", 0.07], ["Coconut", 0.02]], "optional": [],
    },
    {
        "name": "Aloo Paratha & Curd", "category": "Breakfast", "description": "North Indian whole-wheat flatbread stuffed with spiced potato, served with cool curd.",
        "price": 210, "calories": 440, "protein": 11, "carbs": 62, "fat": 16, "satFat": 6, "fibre": 7, "sugar": 6, "sodium": 620,
        "ingredients": ["Whole-wheat flour", "Potato", "Yogurt", "Ghee", "Cumin", "Coriander"], "allergens": ["Wheat", "Gluten", "Milk"],
        "dietary": ["Vegetarian"], "portion": "2 parathas · 320 g", "prep": 19, "image": "🫓",
        "recipe": [["Whole-wheat flour", 0.1], ["Potato", 0.1], ["Yogurt", 0.05], ["Ghee", 0.01]], "optional": [],
    },
    {
        "name": "Rajma Chawal", "category": "Lunch", "description": "A comforting North Indian kidney bean curry with steamed rice, tomato and warming spices.",
        "price": 260, "calories": 490, "protein": 18, "carbs": 80, "fat": 12, "satFat": 2, "fibre": 13, "sugar": 6, "sodium": 670,
        "ingredients": ["Kidney beans", "Brown rice", "Tomato", "Onion", "Ginger", "Cumin"], "allergens": [],
        "dietary": ["Vegan", "Vegetarian", "Dairy-free", "High fibre"], "portion": "420 g", "prep": 24, "image": "🍛",
        "recipe": [["Kidney beans", 0.13], ["Brown rice", 0.12], ["Tomato", 0.05]], "optional": [],
    },
    {
        "name": "Paneer Tikka Thali", "category": "Lunch", "description": "Char-grilled North Indian paneer, basmati rice, whole-wheat roti, salad and mint yogurt.",
        "price": 330, "calories": 580, "protein": 29, "carbs": 68, "fat": 22, "satFat": 11, "fibre": 9, "sugar": 10, "sodium": 780,
        "ingredients": ["Paneer", "Basmati rice", "Whole-wheat flour", "Yogurt", "Bell pepper", "Mint"], "allergens": ["Milk", "Wheat", "Gluten"],
        "dietary": ["Vegetarian", "High protein"], "portion": "450 g", "prep": 25, "image": "🍽️",
        "recipe": [["Paneer", 0.13], ["Basmati rice", 0.1], ["Whole-wheat flour", 0.07], ["Yogurt", 0.04]], "optional": [],
    },
    {
        "name": "Vegetable Biryani & Raita", "category": "Lunch", "description": "Fragrant Indian basmati biryani layered with seasonal vegetables and a cooling yogurt raita.",
        "price": 285, "calories": 540, "protein": 14, "carbs": 82, "fat": 15, "satFat": 4, "fibre": 8, "sugar": 9, "sodium": 720,
        "ingredients": ["Basmati rice", "Mixed vegetables", "Yogurt", "Mint", "Ginger", "Whole spices"], "allergens": ["Milk"],
        "dietary": ["Vegetarian"], "portion": "420 g", "prep": 26, "image": "🍲",
        "recipe": [["Basmati rice", 0.14], ["Mixed vegetables", 0.12], ["Yogurt", 0.05]], "optional": [],
    },
    {
        "name": "Palak Paneer with Roti", "category": "Dinner", "description": "North Indian paneer and spinach curry with two soft whole-wheat rotis.",
        "price": 295, "calories": 520, "protein": 27, "carbs": 53, "fat": 21, "satFat": 10, "fibre": 9, "sugar": 8, "sodium": 720,
        "ingredients": ["Paneer", "Spinach", "Whole-wheat flour", "Cream", "Tomato", "Ginger"], "allergens": ["Milk", "Wheat", "Gluten"],
        "dietary": ["Vegetarian", "High protein"], "portion": "420 g", "prep": 24, "image": "🥘",
        "recipe": [["Paneer", 0.12], ["Spinach", 0.08], ["Whole-wheat flour", 0.06], ["Cream", 0.02]], "optional": [],
    },
    {
        "name": "Chicken Tikka Masala & Rice", "category": "Dinner", "description": "Tandoor-style chicken in a gently spiced tomato-yogurt gravy with basmati rice.",
        "price": 365, "calories": 640, "protein": 43, "carbs": 65, "fat": 22, "satFat": 8, "fibre": 5, "sugar": 10, "sodium": 860,
        "ingredients": ["Chicken", "Yogurt", "Basmati rice", "Tomato", "Cream", "Ginger"], "allergens": ["Milk"],
        "dietary": ["High protein"], "portion": "450 g", "prep": 28, "image": "🍗",
        "recipe": [["Chicken", 0.16], ["Yogurt", 0.05], ["Basmati rice", 0.12], ["Tomato", 0.06], ["Cream", 0.02]], "optional": [],
    },
    {
        "name": "Dal Makhani & Jeera Rice", "category": "Dinner", "description": "Slow-simmered North Indian black lentils and kidney beans finished with cream, served with cumin rice.",
        "price": 275, "calories": 590, "protein": 20, "carbs": 82, "fat": 20, "satFat": 9, "fibre": 15, "sugar": 8, "sodium": 760,
        "ingredients": ["Black lentils", "Kidney beans", "Brown rice", "Cream", "Butter", "Tomato", "Cumin"], "allergens": ["Milk"],
        "dietary": ["Vegetarian", "High fibre"], "portion": "430 g", "prep": 30, "image": "🍲",
        "recipe": [["Black lentils", 0.12], ["Kidney beans", 0.04], ["Brown rice", 0.12], ["Cream", 0.02]], "optional": [],
    },
]

INGREDIENT_SEED = [
    ("Paneer", 12.0, "kg", 480, 3, "Green Valley Dairy"),
    ("Brown rice", 16.0, "kg", 130, 4, "Harvest Foods"),
    ("Spinach", 6.0, "kg", 90, 2, "Fresh Basket"),
    ("Chickpeas", 10.0, "kg", 110, 3, "Harvest Foods"),
    ("Mixed greens", 4.0, "kg", 220, 1, "Fresh Basket"),
    ("Tofu", 8.0, "kg", 260, 2, "Green Valley Dairy"),
    ("Whole-wheat flour", 9.0, "kg", 65, 2, "Harvest Foods"),
    ("Cabbage", 7.0, "kg", 45, 2, "Fresh Basket"),
    ("Chicken", 14.0, "kg", 340, 3, "Meadow Poultry"),
    ("Quinoa", 8.0, "kg", 290, 2, "Harvest Foods"),
    ("Zucchini", 5.0, "kg", 100, 1, "Fresh Basket"),
    ("Mushrooms", 4.0, "kg", 210, 1, "Fresh Basket"),
    ("Sourdough", 20.0, "loaves", 90, 4, "Daily Crumb Bakery"),
    ("Avocado", 7.0, "kg", 260, 2, "Fresh Basket"),
    ("Egg", 180.0, "pcs", 8, 24, "Meadow Poultry"),
    ("Oats", 10.0, "kg", 120, 3, "Harvest Foods"),
    ("Berries", 4.0, "kg", 380, 1, "Fresh Basket"),
    ("Dates", 5.0, "kg", 210, 1, "Harvest Foods"),
    ("Almonds", 3.0, "kg", 720, 1, "Harvest Foods"),
    ("Mango", 9.0, "kg", 130, 2, "Fresh Basket"),
    ("Kefir", 5.0, "litre", 180, 1, "Green Valley Dairy"),
    ("Soba noodles", 7.0, "kg", 240, 2, "Harvest Foods"),
    ("Edamame", 5.0, "kg", 270, 1, "Harvest Foods"),
    ("Dosa batter", 12.0, "kg", 85, 2, "South Spice Mill"),
    ("Idli batter", 10.0, "kg", 80, 2, "South Spice Mill"),
    ("Potato", 20.0, "kg", 35, 5, "Fresh Basket"),
    ("Sambar lentils", 8.0, "kg", 125, 2, "Harvest Foods"),
    ("Coconut", 5.0, "kg", 140, 1, "Fresh Basket"),
    ("Yogurt", 10.0, "kg", 90, 2, "Green Valley Dairy"),
    ("Ghee", 4.0, "litre", 590, 1, "Green Valley Dairy"),
    ("Kidney beans", 9.0, "kg", 180, 2, "Harvest Foods"),
    ("Tomato", 10.0, "kg", 55, 3, "Fresh Basket"),
    ("Basmati rice", 20.0, "kg", 190, 5, "Harvest Foods"),
    ("Mixed vegetables", 12.0, "kg", 95, 3, "Fresh Basket"),
    ("Black lentils", 8.0, "kg", 170, 2, "Harvest Foods"),
    ("Cream", 5.0, "litre", 240, 1, "Green Valley Dairy"),
]


def initialize_database() -> None:
    with connect() as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS users (
                id INTEGER PRIMARY KEY,
                email TEXT NOT NULL UNIQUE COLLATE NOCASE,
                password_hash TEXT NOT NULL,
                full_name TEXT NOT NULL,
                role TEXT NOT NULL DEFAULT 'customer',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS external_auth_identities (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                provider TEXT NOT NULL,
                subject TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(provider, subject),
                UNIQUE(provider, user_id)
            );
            CREATE TABLE IF NOT EXISTS menu_items (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                price REAL NOT NULL CHECK(price >= 0),
                nutrition TEXT NOT NULL,
                ingredients TEXT NOT NULL,
                allergens TEXT NOT NULL,
                dietary TEXT NOT NULL,
                portion TEXT NOT NULL,
                prep INTEGER NOT NULL,
                image TEXT NOT NULL,
                available INTEGER NOT NULL DEFAULT 1,
                recipe TEXT NOT NULL DEFAULT '[]',
                optional_ingredients TEXT NOT NULL DEFAULT '[]'
            );
            CREATE TABLE IF NOT EXISTS restaurant_tables (
                id INTEGER PRIMARY KEY,
                label TEXT NOT NULL UNIQUE,
                zone TEXT NOT NULL,
                seats INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS reservations (
                id INTEGER PRIMARY KEY,
                reference TEXT NOT NULL UNIQUE,
                user_id INTEGER REFERENCES users(id),
                name TEXT NOT NULL,
                email TEXT NOT NULL,
                phone TEXT NOT NULL,
                table_id INTEGER NOT NULL REFERENCES restaurant_tables(id),
                guests INTEGER NOT NULL,
                starts_at TEXT NOT NULL,
                ends_at TEXT NOT NULL,
                requests TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'confirmed',
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS orders (
                id INTEGER PRIMARY KEY,
                reference TEXT NOT NULL UNIQUE,
                user_id INTEGER NOT NULL REFERENCES users(id),
                mode TEXT NOT NULL,
                address TEXT NOT NULL DEFAULT '',
                table_id INTEGER REFERENCES restaurant_tables(id),
                status TEXT NOT NULL DEFAULT 'placed',
                subtotal REAL NOT NULL,
                tax REAL NOT NULL,
                discount REAL NOT NULL DEFAULT 0,
                total REAL NOT NULL,
                prep_minutes INTEGER NOT NULL,
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_items (
                id INTEGER PRIMARY KEY,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
                name TEXT NOT NULL,
                quantity INTEGER NOT NULL,
                unit_price REAL NOT NULL,
                instructions TEXT NOT NULL DEFAULT ''
            );
            CREATE TABLE IF NOT EXISTS order_status_history (
                id INTEGER PRIMARY KEY,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                status TEXT NOT NULL,
                changed_at TEXT NOT NULL,
                changed_by INTEGER REFERENCES users(id)
            );
            CREATE TABLE IF NOT EXISTS inventory (
                id INTEGER PRIMARY KEY,
                name TEXT NOT NULL UNIQUE,
                quantity REAL NOT NULL,
                unit TEXT NOT NULL,
                purchase_price REAL NOT NULL,
                min_quantity REAL NOT NULL,
                expires_on TEXT NOT NULL,
                supplier TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS stock_transactions (
                id INTEGER PRIMARY KEY,
                inventory_id INTEGER NOT NULL REFERENCES inventory(id),
                change REAL NOT NULL,
                reason TEXT NOT NULL,
                order_id INTEGER REFERENCES orders(id),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS order_inventory_usage (
                id INTEGER PRIMARY KEY,
                order_id INTEGER NOT NULL REFERENCES orders(id) ON DELETE CASCADE,
                inventory_id INTEGER NOT NULL REFERENCES inventory(id),
                quantity REAL NOT NULL CHECK(quantity > 0)
            );
            CREATE TABLE IF NOT EXISTS meal_plans (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id) ON DELETE CASCADE,
                plan_date TEXT NOT NULL,
                meal_type TEXT NOT NULL,
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
                quantity INTEGER NOT NULL DEFAULT 1,
                UNIQUE(user_id, plan_date, meal_type, menu_item_id)
            );
            CREATE TABLE IF NOT EXISTS reviews (
                id INTEGER PRIMARY KEY,
                user_id INTEGER NOT NULL REFERENCES users(id),
                menu_item_id INTEGER NOT NULL REFERENCES menu_items(id),
                order_id INTEGER NOT NULL REFERENCES orders(id),
                rating INTEGER NOT NULL CHECK(rating BETWEEN 1 AND 5),
                comment TEXT NOT NULL,
                created_at TEXT NOT NULL,
                UNIQUE(user_id, order_id, menu_item_id)
            );
            CREATE TABLE IF NOT EXISTS coupons (
                code TEXT PRIMARY KEY COLLATE NOCASE,
                discount_percent INTEGER NOT NULL,
                active INTEGER NOT NULL DEFAULT 1,
                expires_on TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS employees (
                id INTEGER PRIMARY KEY,
                employee_code TEXT NOT NULL UNIQUE,
                name TEXT NOT NULL,
                role TEXT NOT NULL,
                department TEXT NOT NULL,
                salary REAL NOT NULL DEFAULT 0,
                active INTEGER NOT NULL DEFAULT 1,
                user_id INTEGER UNIQUE REFERENCES users(id),
                email TEXT,
                phone TEXT NOT NULL DEFAULT '',
                joined_on TEXT NOT NULL DEFAULT '',
                employment_type TEXT NOT NULL DEFAULT 'Full-time'
            );
            CREATE TABLE IF NOT EXISTS work_sessions (
                id INTEGER PRIMARY KEY,
                employee_id INTEGER NOT NULL REFERENCES employees(id),
                clock_in TEXT NOT NULL,
                clock_out TEXT,
                minutes_worked INTEGER NOT NULL DEFAULT 0,
                adjustment_note TEXT NOT NULL DEFAULT '',
                adjusted_by INTEGER REFERENCES users(id),
                created_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS employee_salary_history (
                id INTEGER PRIMARY KEY,
                employee_id INTEGER NOT NULL REFERENCES employees(id),
                previous_salary REAL NOT NULL,
                new_salary REAL NOT NULL,
                reason TEXT NOT NULL,
                changed_by INTEGER NOT NULL REFERENCES users(id),
                changed_at TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS shifts (
                id INTEGER PRIMARY KEY,
                employee_id INTEGER NOT NULL REFERENCES employees(id),
                starts_at TEXT NOT NULL,
                ends_at TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'scheduled'
            );
            CREATE TABLE IF NOT EXISTS attendance (
                id INTEGER PRIMARY KEY,
                employee_id INTEGER NOT NULL REFERENCES employees(id),
                work_date TEXT NOT NULL,
                check_in TEXT,
                check_out TEXT,
                status TEXT NOT NULL DEFAULT 'present',
                UNIQUE(employee_id, work_date)
            );
            CREATE TABLE IF NOT EXISTS expenses (
                id INTEGER PRIMARY KEY,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                amount REAL NOT NULL,
                spent_on TEXT NOT NULL,
                created_by INTEGER REFERENCES users(id)
            );
        """)
        employee_columns = {
            row["name"] for row in db.execute("PRAGMA table_info(employees)").fetchall()
        }
        employee_migrations = {
            "user_id": "INTEGER REFERENCES users(id)",
            "email": "TEXT",
            "phone": "TEXT NOT NULL DEFAULT ''",
            "joined_on": "TEXT NOT NULL DEFAULT ''",
            "employment_type": "TEXT NOT NULL DEFAULT 'Full-time'",
        }
        for column, definition in employee_migrations.items():
            if column not in employee_columns:
                db.execute(f"ALTER TABLE employees ADD COLUMN {column} {definition}")
        existing_menu_names = {
            row["name"].casefold()
            for row in db.execute("SELECT name FROM menu_items").fetchall()
        }
        for item in MENU_SEED:
            if item["name"].casefold() in existing_menu_names:
                continue
            db.execute(
                """INSERT INTO menu_items
                (name,category,description,price,nutrition,ingredients,allergens,dietary,portion,prep,image,recipe,optional_ingredients)
                VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                (
                    item["name"], item["category"], item["description"], item["price"],
                    json.dumps({key: item[key] for key in ("calories", "protein", "carbs", "fat", "satFat", "fibre", "sugar", "sodium")}),
                    json.dumps(item["ingredients"]), json.dumps(item["allergens"]), json.dumps(item["dietary"]),
                    item["portion"], item["prep"], item["image"], json.dumps(item["recipe"]), json.dumps(item["optional"]),
                ),
            )
            existing_menu_names.add(item["name"].casefold())
        if db.execute("SELECT COUNT(*) FROM restaurant_tables").fetchone()[0] == 0:
            for label, zone, seats in (
                ("A1", "Garden", 2), ("A2", "Garden", 4), ("A3", "Garden", 4),
                ("B1", "Window", 2), ("B2", "Window", 4), ("C1", "Private nook", 6),
                ("D1", "Terrace", 4), ("D2", "Terrace", 2),
            ):
                db.execute("INSERT INTO restaurant_tables(label,zone,seats) VALUES(?,?,?)", (label, zone, seats))
        expiry = (datetime.now(timezone.utc).date() + timedelta(days=14)).isoformat()
        for name, quantity, unit, price, minimum, supplier in INGREDIENT_SEED:
            db.execute(
                """INSERT OR IGNORE INTO inventory
                (name,quantity,unit,purchase_price,min_quantity,expires_on,supplier) VALUES(?,?,?,?,?,?,?)""",
                (name, quantity, unit, price, minimum, expiry, supplier),
            )
        db.execute(
            "INSERT OR IGNORE INTO coupons(code,discount_percent,expires_on) VALUES('WELCOME10',10,?)",
            ((datetime.now(timezone.utc).date() + timedelta(days=365)).isoformat(),),
        )
        if db.execute("SELECT COUNT(*) FROM employees").fetchone()[0] == 0:
            staff = [
                ("GG-001", "Asha Menon", "chef", "Kitchen", 42000),
                ("GG-002", "Kabir Shah", "waiter", "Service", 26000),
                ("GG-003", "Mira Thomas", "cashier", "Front desk", 28000),
                ("GG-004", "Dev Patel", "inventory_manager", "Operations", 32000),
            ]
            db.executemany("INSERT INTO employees(employee_code,name,role,department,salary) VALUES(?,?,?,?,?)", staff)


@app.on_event("startup")
def startup() -> None:
    initialize_database()


@app.get("/")
def home():
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/api/health")
def health():
    return {"status": "ok", "service": "Gather & Grain", "database": "sqlite"}


class RegisterRequest(BaseModel):
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    full_name: str = Field(min_length=2, max_length=100)

    model_config = ConfigDict(str_strip_whitespace=True)


class LoginRequest(BaseModel):
    email: str
    password: str
    login_as: Literal["customer", "employee", "admin", "owner"] = "customer"


class BootstrapRequest(RegisterRequest):
    bootstrap_key: str = Field(min_length=1, max_length=256)
    role: str = "restaurant_admin"


def insert_account(db: sqlite3.Connection, payload: RegisterRequest, role: str) -> dict:
    email = payload.email.lower().strip()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid email address.")
    try:
        cursor = db.execute(
            "INSERT INTO users(email,password_hash,full_name,role,created_at) VALUES(?,?,?,?,?)",
            (email, hash_password(payload.password), payload.full_name.strip(), role, now_iso()),
        )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "An account with that email already exists.") from exc
    row = db.execute("SELECT id,email,full_name,role FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
    return dict(row)


def create_account(payload: RegisterRequest, role: str) -> dict:
    with connect() as db:
        return insert_account(db, payload, role)


def resolve_google_customer(subject: str, email: str, full_name: str) -> dict:
    subject = subject.strip()
    email = email.strip().lower()
    full_name = full_name.strip()[:100] or "Google customer"
    if not subject or "@" not in email:
        raise HTTPException(401, "Google did not provide a valid verified identity.")

    with transaction() as db:
        identity = db.execute(
            """SELECT u.id,u.email,u.full_name,u.role
            FROM external_auth_identities i JOIN users u ON u.id=i.user_id
            WHERE i.provider='google' AND i.subject=?""",
            (subject,),
        ).fetchone()
        if identity:
            if identity["role"] != "customer":
                raise HTTPException(403, "Google sign-in is available for customer accounts only.")
            return dict(identity)

        user = db.execute(
            "SELECT id,email,full_name,role FROM users WHERE email=? COLLATE NOCASE",
            (email,),
        ).fetchone()
        if user and user["role"] != "customer":
            raise HTTPException(403, "Use your assigned employee, admin, or owner sign-in.")

        if user:
            linked = db.execute(
                "SELECT subject FROM external_auth_identities WHERE provider='google' AND user_id=?",
                (user["id"],),
            ).fetchone()
            if linked and linked["subject"] != subject:
                raise HTTPException(409, "This account is already linked to a different Google account.")
            user_id = user["id"]
        else:
            cursor = db.execute(
                """INSERT INTO users(email,password_hash,full_name,role,created_at)
                VALUES(?,?,?,?,?)""",
                (email, hash_password(secrets.token_urlsafe(48)), full_name, "customer", now_iso()),
            )
            user_id = cursor.lastrowid

        db.execute(
            """INSERT INTO external_auth_identities(user_id,provider,subject,created_at)
            VALUES(?,'google',?,?)""",
            (user_id, subject, now_iso()),
        )
        user = db.execute(
            "SELECT id,email,full_name,role FROM users WHERE id=?",
            (user_id,),
        ).fetchone()
    return dict(user)


@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterRequest, response: Response):
    user = create_account(payload, "customer")
    response.set_cookie(SESSION_COOKIE, sign_session(user["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": user}


@app.get("/api/auth/google")
async def google_login(request: Request):
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET or not GOOGLE_REDIRECT_URI:
        raise HTTPException(503, "Google sign-in is not configured on this server.")
    return await google_oauth.google.authorize_redirect(request, GOOGLE_REDIRECT_URI)


@app.get("/api/auth/google/callback", name="google_callback")
async def google_callback(request: Request):
    if not GOOGLE_CLIENT_ID or not GOOGLE_CLIENT_SECRET or not GOOGLE_REDIRECT_URI:
        raise HTTPException(503, "Google sign-in is not configured on this server.")
    try:
        token = await google_oauth.google.authorize_access_token(request)
    except OAuthError as exc:
        raise HTTPException(401, "Google sign-in could not be completed.") from exc

    claims = token.get("userinfo")
    if (
        not claims
        or claims.get("email_verified") is not True
        or not claims.get("sub")
        or not claims.get("email")
    ):
        raise HTTPException(401, "Google did not return a verified email address.")

    user = resolve_google_customer(
        str(claims["sub"]),
        str(claims["email"]),
        str(claims.get("name") or ""),
    )
    response = RedirectResponse("/", status_code=303)
    response.set_cookie(
        SESSION_COOKIE,
        sign_session(user["id"]),
        httponly=True,
        secure=COOKIE_SECURE,
        samesite="lax",
        max_age=SESSION_LIFETIME,
    )
    return response


@app.post("/api/auth/bootstrap-admin", status_code=201)
def bootstrap_admin(payload: BootstrapRequest, response: Response):
    configured_key = os.getenv("RESTAURANT_ADMIN_BOOTSTRAP_KEY", "")
    if not configured_key or not hmac.compare_digest(payload.bootstrap_key, configured_key):
        raise HTTPException(403, "Admin setup is not enabled or the bootstrap key is invalid.")
    if payload.role not in {"restaurant_admin", "restaurant_manager"}:
        raise HTTPException(422, "Admin setup can only create an administrator account.")
    with transaction() as db:
        exists = db.execute(
            "SELECT 1 FROM users WHERE role IN ('owner','super_admin','restaurant_admin','restaurant_manager') LIMIT 1"
        ).fetchone()
        if exists:
            raise HTTPException(409, "An administrator account has already been created.")
        user = insert_account(db, payload, payload.role)
    response.set_cookie(SESSION_COOKIE, sign_session(user["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": user}


@app.post("/api/auth/bootstrap-owner", status_code=201)
def bootstrap_owner(payload: BootstrapRequest, response: Response):
    configured_key = os.getenv("RESTAURANT_OWNER_BOOTSTRAP_KEY", "")
    if not configured_key or not hmac.compare_digest(payload.bootstrap_key, configured_key):
        raise HTTPException(403, "Owner setup is not enabled or the bootstrap key is invalid.")
    with transaction() as db:
        exists = db.execute("SELECT 1 FROM users WHERE role IN ('owner','super_admin') LIMIT 1").fetchone()
        if exists:
            raise HTTPException(409, "An owner account has already been created.")
        user = insert_account(db, payload, "owner")
    response.set_cookie(SESSION_COOKIE, sign_session(user["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": user}


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (payload.email.strip(),)).fetchone()
    mode_roles = {
        "customer": {"customer"},
        "employee": EMPLOYEE_ROLES,
        "admin": {"restaurant_admin", "restaurant_manager"},
        "owner": {"owner", "super_admin"},
    }
    if (
        not row
        or not verify_password(payload.password, row["password_hash"])
        or row["role"] not in mode_roles[payload.login_as]
    ):
        raise HTTPException(401, "Email, password, or selected login mode is incorrect.")
    response.set_cookie(SESSION_COOKIE, sign_session(row["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": {key: row[key] for key in ("id", "email", "full_name", "role")}}


@app.post("/api/auth/logout")
def logout(response: Response):
    response.delete_cookie(SESSION_COOKIE, httponly=True, secure=COOKIE_SECURE, samesite="lax")
    return {"ok": True}


@app.get("/api/auth/me")
def me(user: Annotated[dict | None, Depends(optional_user)]):
    return {"user": user}


@app.get("/api/menu")
def get_menu(
    q: str = "",
    category: str = "",
    dietary: str = "",
    avoid: str = "",
    sort: str = "",
):
    with connect() as db:
        rows = db.execute("SELECT * FROM menu_items WHERE available=1 ORDER BY name").fetchall()
    items = [item_dict(row) for row in rows]
    query = q.strip().casefold()
    excluded = {part.strip().casefold() for part in avoid.split(",") if part.strip()}
    if query:
        items = [item for item in items if query in " ".join([item["name"], item["description"], item["category"], *item["ingredients"], *item["dietary"]]).casefold()]
    if category:
        items = [item for item in items if item["category"].casefold() == category.casefold()]
    if dietary:
        items = [item for item in items if any(dietary.casefold() == tag.casefold() for tag in item["dietary"])]
    if excluded:
        items = [item for item in items if not has_avoided_allergen(item["allergens"], excluded)]
    sorting = {
        "price-asc": lambda i: i["price"],
        "price-desc": lambda i: -i["price"],
        "calories": lambda i: i["nutrition"]["calories"],
        "protein": lambda i: -i["nutrition"]["protein"],
    }
    if sort in sorting:
        items.sort(key=sorting[sort])
    return {"items": items, "count": len(items), "nutrition_note": "Sample nutrition values are estimates per serving, based on listed recipe ingredients."}


@app.get("/api/menu/categories")
def menu_categories():
    with connect() as db:
        rows = db.execute("SELECT DISTINCT category FROM menu_items WHERE available=1 ORDER BY category").fetchall()
    return {"categories": [row["category"] for row in rows]}


class MenuNutrition(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    calories: float = Field(ge=0)
    protein: float = Field(ge=0)
    carbs: float = Field(ge=0)
    fat: float = Field(ge=0)
    satFat: float = Field(ge=0)
    fibre: float = Field(ge=0)
    sugar: float = Field(ge=0)
    sodium: float = Field(ge=0)


class MenuInput(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)

    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=5, max_length=500)
    price: float = Field(ge=0, le=100000)
    nutrition: MenuNutrition
    ingredients: list[str] = Field(min_length=1)
    allergens: list[str] = Field(default_factory=list)
    dietary: list[str] = Field(default_factory=list)
    portion: str = Field(min_length=1, max_length=50)
    prep: int = Field(ge=1, le=240)
    image: str = Field(default="🍽️", max_length=512)
    available: bool = True
    recipe: list[tuple[str, float]] = Field(min_length=1)
    optional_ingredients: list[str] = Field(default_factory=list)

    @field_validator("recipe")
    @classmethod
    def validate_recipe(cls, recipe: list[tuple[str, float]]) -> list[tuple[str, float]]:
        cleaned = []
        for ingredient, quantity in recipe:
            ingredient = ingredient.strip()
            if not ingredient or not math.isfinite(quantity) or quantity <= 0:
                raise ValueError("Recipe ingredients must have a name and a positive finite quantity.")
            cleaned.append((ingredient, quantity))
        return cleaned


@app.post("/api/admin/menu-image", status_code=201)
def upload_menu_image(
    file: Annotated[UploadFile, File()],
    user: Annotated[dict, Depends(app_admin)],
):
    try:
        image_data = file.file.read(MAX_MENU_IMAGE_BYTES + 1)
    finally:
        file.file.close()
    if not image_data:
        raise HTTPException(422, "Choose an image to upload.")
    if len(image_data) > MAX_MENU_IMAGE_BYTES:
        raise HTTPException(413, "Menu images must be 2 MB or smaller.")

    try:
        with Image.open(BytesIO(image_data)) as image:
            image_format = image.format
            if image.width * image.height > MAX_MENU_IMAGE_PIXELS:
                raise HTTPException(413, "Menu images must be 20 megapixels or smaller.")
            image.verify()
    except HTTPException:
        raise
    except (Image.DecompressionBombError, UnidentifiedImageError, OSError, SyntaxError) as exc:
        raise HTTPException(415, "Upload a valid JPEG, PNG, or WebP image.") from exc
    extensions = {"JPEG": "jpg", "PNG": "png", "WEBP": "webp"}
    extension = extensions.get(image_format or "")
    if not extension:
        raise HTTPException(415, "Upload a valid JPEG, PNG, or WebP image.")

    filename = f"{secrets.token_hex(16)}.{extension}"
    UPLOADS_DIR.mkdir(parents=True, exist_ok=True)
    (UPLOADS_DIR / filename).write_bytes(image_data)
    return {"url": f"/uploads/{filename}"}


def normalize_recipe_inventory(
    db: sqlite3.Connection,
    recipe: list[tuple[str, float]],
) -> list[tuple[str, float]]:
    quantities: dict[str, tuple[str, float]] = {}
    for ingredient, quantity in recipe:
        row = db.execute(
            "SELECT name FROM inventory WHERE name=? COLLATE NOCASE",
            (ingredient,),
        ).fetchone()
        if not row:
            raise HTTPException(422, f"Add {ingredient} to inventory before using it in a menu recipe.")
        name = row["name"]
        key = name.casefold()
        previous = quantities.get(key, (name, 0.0))[1]
        quantities[key] = (name, previous + quantity)
    return list(quantities.values())


@app.post("/api/admin/menu", status_code=201)
def add_menu_item(payload: MenuInput, user: Annotated[dict, Depends(app_admin)]):
    with connect() as db:
        recipe = normalize_recipe_inventory(db, payload.recipe)
        cursor = db.execute(
            """INSERT INTO menu_items(name,category,description,price,nutrition,ingredients,allergens,dietary,portion,prep,image,available,recipe,optional_ingredients)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (payload.name, payload.category, payload.description, payload.price, json.dumps(payload.nutrition.model_dump()),
             json.dumps(payload.ingredients), json.dumps(payload.allergens), json.dumps(payload.dietary),
             payload.portion, payload.prep, payload.image, int(payload.available), json.dumps(recipe), json.dumps(payload.optional_ingredients)),
        )
        row = db.execute("SELECT * FROM menu_items WHERE id=?", (cursor.lastrowid,)).fetchone()
    return {"item": item_dict(row)}


@app.put("/api/admin/menu/{item_id}")
def update_menu_item(item_id: int, payload: MenuInput, user: Annotated[dict, Depends(app_admin)]):
    fields = payload.model_dump()
    with connect() as db:
        fields["recipe"] = normalize_recipe_inventory(db, payload.recipe)
        cursor = db.execute(
            """UPDATE menu_items SET name=?,category=?,description=?,price=?,nutrition=?,ingredients=?,allergens=?,dietary=?,portion=?,prep=?,image=?,available=?,recipe=?,optional_ingredients=? WHERE id=?""",
            (fields["name"], fields["category"], fields["description"], fields["price"], json.dumps(fields["nutrition"]),
             json.dumps(fields["ingredients"]), json.dumps(fields["allergens"]), json.dumps(fields["dietary"]),
             fields["portion"], fields["prep"], fields["image"], int(fields["available"]), json.dumps(fields["recipe"]),
             json.dumps(fields["optional_ingredients"]), item_id),
        )
        if not cursor.rowcount:
            raise HTTPException(404, "Menu item not found.")
        row = db.execute("SELECT * FROM menu_items WHERE id=?", (item_id,)).fetchone()
    return {"item": item_dict(row)}


@app.delete("/api/admin/menu/{item_id}")
def archive_menu_item(item_id: int, user: Annotated[dict, Depends(app_admin)]):
    with connect() as db:
        cursor = db.execute("UPDATE menu_items SET available=0 WHERE id=?", (item_id,))
        if not cursor.rowcount:
            raise HTTPException(404, "Menu item not found.")
    return {"ok": True}


@app.get("/api/tables")
def get_tables(date: str = Query(min_length=10, max_length=10), time: str = Query(default="19:00")):
    try:
        start = datetime.fromisoformat(f"{date}T{time}:00")
    except ValueError as exc:
        raise HTTPException(422, "Enter a valid reservation date and time.") from exc
    end = start + timedelta(minutes=105)
    with connect() as db:
        rows = db.execute("SELECT * FROM restaurant_tables WHERE active=1 ORDER BY id").fetchall()
        reservations = db.execute(
            "SELECT table_id FROM reservations WHERE status IN ('pending','confirmed') AND starts_at < ? AND ends_at > ?",
            (end.isoformat(), start.isoformat()),
        ).fetchall()
    reserved = {row["table_id"] for row in reservations}
    return {"tables": [{"id": row["id"], "label": row["label"], "zone": row["zone"], "seats": row["seats"], "available": row["id"] not in reserved} for row in rows]}


class ReservationInput(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    phone: str = Field(min_length=7, max_length=30)
    table_id: int = Field(gt=0)
    guests: int = Field(ge=1, le=16)
    starts_at: datetime
    requests: str = Field(default="", max_length=500)

    model_config = ConfigDict(str_strip_whitespace=True)


@app.post("/api/reservations", status_code=201)
def create_reservation(payload: ReservationInput, user: Annotated[dict | None, Depends(optional_user)]):
    if payload.starts_at.tzinfo is None:
        starts = payload.starts_at.replace(tzinfo=RESTAURANT_TIMEZONE)
    else:
        starts = payload.starts_at.astimezone(RESTAURANT_TIMEZONE)
    starts = starts.replace(tzinfo=None)
    if starts < restaurant_local_now():
        raise HTTPException(422, "Choose a future reservation time.")
    ends = starts + timedelta(minutes=105)
    with transaction() as db:
        table = db.execute("SELECT * FROM restaurant_tables WHERE id=? AND active=1", (payload.table_id,)).fetchone()
        if not table:
            raise HTTPException(404, "That table is not available for booking.")
        if payload.guests > table["seats"]:
            raise HTTPException(422, f"That table seats up to {table['seats']} guests.")
        conflict = db.execute(
            "SELECT 1 FROM reservations WHERE table_id=? AND status IN ('pending','confirmed') AND starts_at < ? AND ends_at > ? LIMIT 1",
            (payload.table_id, ends.isoformat(), starts.isoformat()),
        ).fetchone()
        if conflict:
            raise HTTPException(409, "This table was just reserved for that time. Please choose another.")
        reference = make_reference("GG")
        cursor = db.execute(
            """INSERT INTO reservations(reference,user_id,name,email,phone,table_id,guests,starts_at,ends_at,requests,status,created_at)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?)""",
            (reference, user["id"] if user else None, payload.name, payload.email, payload.phone,
             payload.table_id, payload.guests, starts.isoformat(), ends.isoformat(), payload.requests, "confirmed", now_iso()),
        )
    return {"id": cursor.lastrowid, "reference": reference, "status": "confirmed", "starts_at": starts.isoformat(), "table": table["label"]}


@app.get("/api/reservations/mine")
def my_reservations(user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        rows = db.execute(
            """SELECT r.*,t.label AS table_label,t.zone FROM reservations r JOIN restaurant_tables t ON t.id=r.table_id
            WHERE r.user_id=? ORDER BY r.starts_at DESC""", (user["id"],)
        ).fetchall()
    return {"reservations": [dict(row) for row in rows]}


@app.patch("/api/reservations/{reservation_id}/cancel")
def cancel_reservation(reservation_id: int, user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        row = db.execute("SELECT * FROM reservations WHERE id=?", (reservation_id,)).fetchone()
        if not row or (row["user_id"] != user["id"] and user["role"] not in ADMIN_ROLES and user["role"] != "receptionist"):
            raise HTTPException(404, "Reservation not found.")
        if row["status"] == "cancelled":
            raise HTTPException(409, "This reservation is already cancelled.")
        db.execute("UPDATE reservations SET status='cancelled' WHERE id=?", (reservation_id,))
    return {"ok": True, "status": "cancelled"}


class OrderLine(BaseModel):
    menu_item_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=20)
    instructions: str = Field(default="", max_length=250)


class OrderInput(BaseModel):
    items: list[OrderLine] = Field(min_length=1, max_length=30)
    mode: Literal["dine-in", "takeaway", "delivery"] = "takeaway"
    address: str = Field(default="", max_length=300)
    table_id: int | None = None
    coupon: str = Field(default="", max_length=30)


@app.post("/api/orders", status_code=201)
def create_order(payload: OrderInput, user: Annotated[dict, Depends(require_user)]):
    if payload.mode == "delivery" and len(payload.address.strip()) < 8:
        raise HTTPException(422, "Add a delivery address before placing your order.")
    if payload.mode == "dine-in" and not payload.table_id:
        raise HTTPException(422, "Choose a table for your dine-in order.")
    line_ids = [line.menu_item_id for line in payload.items]
    if len(line_ids) != len(set(line_ids)):
        raise HTTPException(422, "Combine duplicate dishes into one cart line.")
    with transaction() as db:
        menu = {}
        for item_id in line_ids:
            row = db.execute("SELECT * FROM menu_items WHERE id=? AND available=1", (item_id,)).fetchone()
            if not row:
                raise HTTPException(409, "One of the dishes is no longer available. Refresh your menu.")
            menu[item_id] = item_dict(row)
        if payload.mode == "dine-in":
            table = db.execute("SELECT * FROM restaurant_tables WHERE id=? AND active=1", (payload.table_id,)).fetchone()
            if not table:
                raise HTTPException(422, "Select an active dining table.")
        total_prep = max(menu[line.menu_item_id]["prep"] for line in payload.items)
        ingredient_needs: dict[str, float] = {}
        for line in payload.items:
            for ingredient, amount in menu[line.menu_item_id]["recipe"]:
                ingredient_needs[ingredient] = ingredient_needs.get(ingredient, 0) + amount * line.quantity
        for ingredient, amount_needed in ingredient_needs.items():
            stock = db.execute("SELECT * FROM inventory WHERE name=? COLLATE NOCASE", (ingredient,)).fetchone()
            if stock and stock["quantity"] < amount_needed:
                raise HTTPException(409, f"{ingredient} is temporarily low in stock. Please adjust your order.")
        subtotal = round(sum(menu[line.menu_item_id]["price"] * line.quantity for line in payload.items), 2)
        discount = 0.0
        if payload.coupon.strip():
            coupon = db.execute("SELECT * FROM coupons WHERE code=? COLLATE NOCASE AND active=1", (payload.coupon.strip(),)).fetchone()
            if not coupon or coupon["expires_on"] < datetime.now(timezone.utc).date().isoformat():
                raise HTTPException(422, "That coupon is invalid or expired.")
            discount = round(subtotal * coupon["discount_percent"] / 100, 2)
        delivery_fee = 45 if payload.mode == "delivery" else 0
        taxable = subtotal - discount + delivery_fee
        tax = round(taxable * 0.05, 2)
        total = round(taxable + tax, 2)
        reference = make_reference("ORD")
        cursor = db.execute(
            "INSERT INTO orders(reference,user_id,mode,address,table_id,status,subtotal,tax,discount,total,prep_minutes,created_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (reference, user["id"], payload.mode, payload.address.strip(), payload.table_id, "placed",
             subtotal, tax, discount, total, total_prep, now_iso()),
        )
        order_id = cursor.lastrowid
        for line in payload.items:
            item = menu[line.menu_item_id]
            db.execute(
                "INSERT INTO order_items(order_id,menu_item_id,name,quantity,unit_price,instructions) VALUES(?,?,?,?,?,?)",
                (order_id, line.menu_item_id, item["name"], line.quantity, item["price"], line.instructions.strip()),
            )
            for ingredient, amount in item["recipe"]:
                stock = db.execute("SELECT id FROM inventory WHERE name=? COLLATE NOCASE", (ingredient,)).fetchone()
                if stock:
                    used = amount * line.quantity
                    db.execute("UPDATE inventory SET quantity=quantity-? WHERE id=?", (used, stock["id"]))
                    db.execute(
                        "INSERT INTO order_inventory_usage(order_id,inventory_id,quantity) VALUES(?,?,?)",
                        (order_id, stock["id"], used),
                    )
                    db.execute("INSERT INTO stock_transactions(inventory_id,change,reason,order_id,created_at) VALUES(?,?,?,?,?)",
                               (stock["id"], -used, "Order ingredient usage", order_id, now_iso()))
        db.execute("INSERT INTO order_status_history(order_id,status,changed_at,changed_by) VALUES(?,?,?,?)",
                   (order_id, "placed", now_iso(), user["id"]))
    return {"id": order_id, "reference": reference, "status": "placed", "subtotal": subtotal, "tax": tax, "discount": discount,
            "delivery_fee": delivery_fee, "total": total, "estimated_minutes": total_prep + 5}


def order_response(db: sqlite3.Connection, order: sqlite3.Row) -> dict:
    data = dict(order)
    data["items"] = [dict(row) for row in db.execute("SELECT * FROM order_items WHERE order_id=?", (order["id"],)).fetchall()]
    data["timeline"] = [dict(row) for row in db.execute("SELECT status,changed_at FROM order_status_history WHERE order_id=? ORDER BY id", (order["id"],)).fetchall()]
    return data


@app.get("/api/orders/mine")
def my_orders(user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        rows = db.execute("SELECT * FROM orders WHERE user_id=? ORDER BY id DESC LIMIT 50", (user["id"],)).fetchall()
        return {"orders": [order_response(db, row) for row in rows]}


@app.get("/api/orders/{order_id}")
def get_order(order_id: int, user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        row = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row or (row["user_id"] != user["id"] and user["role"] not in ADMIN_ROLES and user["role"] not in {"chef", "kitchen_staff", "waiter", "cashier"}):
            raise HTTPException(404, "Order not found.")
        return order_response(db, row)


@app.get("/api/orders")
def list_orders(user: Annotated[dict, Depends(require_roles(*ADMIN_ROLES, "chef", "kitchen_staff", "waiter", "cashier"))]):
    with connect() as db:
        rows = db.execute("SELECT * FROM orders WHERE status NOT IN ('completed','cancelled') ORDER BY id").fetchall()
        return {"orders": [order_response(db, row) for row in rows]}


@app.patch("/api/orders/{order_id}/status")
def update_order_status(
    order_id: int,
    status: Literal["confirmed", "preparing", "ready", "served", "out_for_delivery", "completed", "cancelled"],
    user: Annotated[dict, Depends(require_roles(*ADMIN_ROLES, "chef", "kitchen_staff", "waiter", "cashier"))],
):
    allowed = {
        "placed": {"confirmed", "cancelled"},
        "confirmed": {"preparing", "cancelled"},
        "preparing": {"ready"},
        "ready": {"served", "out_for_delivery", "completed"},
        "served": {"completed"},
        "out_for_delivery": {"completed"},
    }
    with transaction() as db:
        order = db.execute("SELECT * FROM orders WHERE id=?", (order_id,)).fetchone()
        if not order:
            raise HTTPException(404, "Order not found.")
        if status not in allowed.get(order["status"], set()):
            raise HTTPException(409, f"Cannot change an order from {order['status']} to {status}.")
        if status == "cancelled":
            usage = db.execute(
                """SELECT inventory_id,SUM(quantity) AS quantity
                FROM order_inventory_usage WHERE order_id=? GROUP BY inventory_id""",
                (order_id,),
            ).fetchall()
            for entry in usage:
                restored = entry["quantity"]
                db.execute("UPDATE inventory SET quantity=quantity+? WHERE id=?", (restored, entry["inventory_id"]))
                db.execute(
                    "INSERT INTO stock_transactions(inventory_id,change,reason,order_id,created_at) VALUES(?,?,?,?,?)",
                    (entry["inventory_id"], restored, "Cancelled order stock restoration", order_id, now_iso()),
                )
        db.execute("UPDATE orders SET status=? WHERE id=?", (status, order_id))
        db.execute("INSERT INTO order_status_history(order_id,status,changed_at,changed_by) VALUES(?,?,?,?)",
                   (order_id, status, now_iso(), user["id"]))
    return {"id": order_id, "status": status}


@app.get("/api/recommendations")
def recommendations(goal: str = "balanced", avoid: str = "", dietary: str = ""):
    with connect() as db:
        rows = db.execute("SELECT * FROM menu_items WHERE available=1").fetchall()
    avoided = {value.strip().casefold() for value in avoid.split(",") if value.strip()}
    ranked = []
    for row in rows:
        item = item_dict(row)
        if has_avoided_allergen(item["allergens"], avoided):
            continue
        if dietary and dietary.casefold() not in {d.casefold() for d in item["dietary"]}:
            continue
        nutrition = item["nutrition"]
        if goal == "protein":
            score = nutrition["protein"]
            reason = f"{nutrition['protein']} g protein per serving"
        elif goal == "fibre":
            score = nutrition["fibre"]
            reason = f"{nutrition['fibre']} g fibre per serving"
        elif goal == "lighter":
            score = -nutrition["calories"]
            reason = f"{nutrition['calories']} estimated kcal per serving"
        else:
            score = nutrition["protein"] + nutrition["fibre"] - abs(nutrition["calories"] - 450) / 80
            reason = "a balanced mix of protein and fibre"
        ranked.append((score, item, reason))
    ranked.sort(key=lambda result: result[0], reverse=True)
    return {"items": [{"item": item, "reason": f"Suggested for you: {reason}."} for _, item, reason in ranked[:4]],
            "note": "General food information only; nutrition values are estimates, not medical advice."}


class MealPlanInput(BaseModel):
    plan_date: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")
    meal_type: Literal["breakfast", "lunch", "dinner", "snack"]
    menu_item_id: int = Field(gt=0)
    quantity: int = Field(ge=1, le=5)


@app.get("/api/meal-plan")
def get_meal_plan(user: Annotated[dict, Depends(require_user)], week: str = ""):
    monday = datetime.now().date()
    if week:
        try:
            monday = datetime.fromisoformat(week).date()
        except ValueError as exc:
            raise HTTPException(422, "Provide a valid week date.") from exc
    monday = monday - timedelta(days=monday.weekday())
    sunday = monday + timedelta(days=6)
    with connect() as db:
        rows = db.execute(
            """SELECT p.*,m.name,m.price,m.nutrition,m.image FROM meal_plans p JOIN menu_items m ON m.id=p.menu_item_id
            WHERE p.user_id=? AND p.plan_date BETWEEN ? AND ? ORDER BY p.plan_date,p.meal_type""",
            (user["id"], monday.isoformat(), sunday.isoformat()),
        ).fetchall()
    plans = []
    for row in rows:
        meal = dict(row)
        meal["nutrition"] = json.loads(meal["nutrition"])
        plans.append(meal)
    return {"week_start": monday.isoformat(), "meals": plans}


@app.post("/api/meal-plan", status_code=201)
def add_meal_plan(payload: MealPlanInput, user: Annotated[dict, Depends(require_user)]):
    try:
        datetime.fromisoformat(payload.plan_date)
    except ValueError as exc:
        raise HTTPException(422, "Choose a valid meal date.") from exc
    with connect() as db:
        if not db.execute("SELECT 1 FROM menu_items WHERE id=? AND available=1", (payload.menu_item_id,)).fetchone():
            raise HTTPException(404, "Menu item not found.")
        db.execute(
            """INSERT INTO meal_plans(user_id,plan_date,meal_type,menu_item_id,quantity) VALUES(?,?,?,?,?)
            ON CONFLICT(user_id,plan_date,meal_type,menu_item_id) DO UPDATE SET quantity=excluded.quantity""",
            (user["id"], payload.plan_date, payload.meal_type, payload.menu_item_id, payload.quantity),
        )
    return {"ok": True}


@app.delete("/api/meal-plan/{meal_id}")
def remove_meal_plan(meal_id: int, user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        cursor = db.execute("DELETE FROM meal_plans WHERE id=? AND user_id=?", (meal_id, user["id"]))
        if not cursor.rowcount:
            raise HTTPException(404, "Meal plan entry not found.")
    return {"ok": True}


class ReviewInput(BaseModel):
    order_id: int = Field(gt=0)
    menu_item_id: int = Field(gt=0)
    rating: int = Field(ge=1, le=5)
    comment: str = Field(default="", max_length=1000)


@app.post("/api/reviews", status_code=201)
def add_review(payload: ReviewInput, user: Annotated[dict, Depends(require_user)]):
    with connect() as db:
        eligible = db.execute(
            """SELECT 1 FROM orders o JOIN order_items i ON i.order_id=o.id
            WHERE o.id=? AND o.user_id=? AND o.status='completed' AND i.menu_item_id=?""",
            (payload.order_id, user["id"], payload.menu_item_id),
        ).fetchone()
        if not eligible:
            raise HTTPException(403, "A review is available after you complete an order containing this dish.")
        try:
            db.execute(
                "INSERT INTO reviews(user_id,menu_item_id,order_id,rating,comment,created_at) VALUES(?,?,?,?,?,?)",
                (user["id"], payload.menu_item_id, payload.order_id, payload.rating, payload.comment.strip(), now_iso()),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "You have already reviewed this dish for that order.") from exc
    return {"ok": True}


@app.get("/api/reviews")
def get_reviews(menu_item_id: int | None = None):
    with connect() as db:
        query = """SELECT r.*,u.full_name,m.name AS item_name FROM reviews r
            JOIN users u ON u.id=r.user_id JOIN menu_items m ON m.id=r.menu_item_id"""
        rows = db.execute(query + (" WHERE r.menu_item_id=?" if menu_item_id else "") + " ORDER BY r.id DESC LIMIT 40",
                          (menu_item_id,) if menu_item_id else ()).fetchall()
    return {"reviews": [dict(row) for row in rows]}


@app.get("/api/inventory")
def inventory_list(user: Annotated[dict, Depends(inventory_access)]):
    with connect() as db:
        rows = db.execute("SELECT * FROM inventory ORDER BY name").fetchall()
    inventory = []
    for row in rows:
        item = dict(row)
        item["low_stock"] = item["quantity"] <= item["min_quantity"]
        item["expiring_soon"] = item["expires_on"] <= (datetime.now(timezone.utc).date() + timedelta(days=5)).isoformat()
        inventory.append(item)
    return {"items": inventory}


class StockAdjustment(BaseModel):
    change: float = Field(gt=-100000, lt=100000)
    reason: str = Field(min_length=3, max_length=200)


@app.patch("/api/inventory/{inventory_id}")
def adjust_inventory(inventory_id: int, payload: StockAdjustment, user: Annotated[dict, Depends(inventory_access)]):
    with transaction() as db:
        row = db.execute("SELECT * FROM inventory WHERE id=?", (inventory_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Ingredient not found.")
        if row["quantity"] + payload.change < 0:
            raise HTTPException(409, "Stock quantity cannot become negative.")
        db.execute("UPDATE inventory SET quantity=quantity+? WHERE id=?", (payload.change, inventory_id))
        db.execute("INSERT INTO stock_transactions(inventory_id,change,reason,created_at) VALUES(?,?,?,?)",
                   (inventory_id, payload.change, payload.reason.strip(), now_iso()))
    return {"ok": True, "quantity": row["quantity"] + payload.change}


@app.get("/api/admin/dashboard")
def admin_dashboard(user: Annotated[dict, Depends(app_admin)]):
    today = datetime.now(timezone.utc).date().isoformat()
    month = today[:7]
    with connect() as db:
        stats = {
            "orders_today": db.execute("SELECT COUNT(*) FROM orders WHERE substr(created_at,1,10)=?", (today,)).fetchone()[0],
            "revenue_today": db.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE substr(created_at,1,10)=? AND status!='cancelled'", (today,)).fetchone()[0],
            "revenue_month": db.execute("SELECT COALESCE(SUM(total),0) FROM orders WHERE substr(created_at,1,7)=? AND status!='cancelled'", (month,)).fetchone()[0],
            "open_orders": db.execute("SELECT COUNT(*) FROM orders WHERE status NOT IN ('completed','cancelled')").fetchone()[0],
            "active_reservations": db.execute(
                "SELECT COUNT(*) FROM reservations WHERE status='confirmed' AND starts_at>=?",
                (restaurant_local_now().isoformat(),),
            ).fetchone()[0],
            "customers": db.execute("SELECT COUNT(*) FROM users WHERE role='customer'").fetchone()[0],
            "employees": db.execute("SELECT COUNT(*) FROM employees WHERE active=1").fetchone()[0],
            "low_stock": db.execute("SELECT COUNT(*) FROM inventory WHERE quantity<=min_quantity").fetchone()[0],
        }
        best_sellers = db.execute(
            """SELECT name,SUM(quantity) AS sold FROM order_items GROUP BY menu_item_id ORDER BY sold DESC LIMIT 5"""
        ).fetchall()
        statuses = db.execute("SELECT status,COUNT(*) AS count FROM orders GROUP BY status ORDER BY count DESC").fetchall()
        recent = db.execute("SELECT reference,status,total,created_at FROM orders ORDER BY id DESC LIMIT 8").fetchall()
    return {"stats": stats, "best_sellers": [dict(row) for row in best_sellers], "order_statuses": [dict(row) for row in statuses],
            "recent_orders": [dict(row) for row in recent]}


@app.get("/api/admin/forecast")
def demand_forecast(user: Annotated[dict, Depends(app_admin)]):
    with connect() as db:
        rows = db.execute(
            """SELECT m.id,m.name,m.prep,COALESCE(SUM(CASE WHEN o.created_at>=? THEN oi.quantity ELSE 0 END),0) AS recent_sold
            FROM menu_items m LEFT JOIN order_items oi ON oi.menu_item_id=m.id LEFT JOIN orders o ON o.id=oi.order_id
            WHERE m.available=1 GROUP BY m.id ORDER BY recent_sold DESC""",
            ((datetime.now(timezone.utc) - timedelta(days=28)).isoformat(),),
        ).fetchall()
        chefs = db.execute("SELECT COUNT(*) FROM employees WHERE active=1 AND role IN ('chef','kitchen_staff')").fetchone()[0]
        pending = db.execute("SELECT COUNT(*) FROM orders WHERE status IN ('placed','confirmed','preparing')").fetchone()[0]
    days = max(1, (datetime.now(timezone.utc) - datetime(2024, 1, 1, tzinfo=timezone.utc)).days)
    forecasts = []
    for row in rows:
        per_day = row["recent_sold"] / 28
        forecasts.append({"item_id": row["id"], "name": row["name"], "sold_last_28_days": row["recent_sold"],
                          "suggested_next_7_days": max(1, round(per_day * 7)), "basis": "28-day average; promotions and seasonality are not yet factored in."})
    avg_prep = sum(row["prep"] for row in rows) / max(1, len(rows))
    wait = max(8, round((pending * avg_prep) / max(1, chefs)))
    return {"demand": forecasts, "waiting_minutes": wait, "pending_orders": pending, "active_kitchen_staff": chefs,
            "note": "A transparent historical average, not a guarantee. Predictions improve as real order history accumulates."}


@app.get("/api/admin/employees")
def list_employees(user: Annotated[dict, Depends(require_roles(*ADMIN_ROLES, "hr_manager"))]):
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with connect() as db:
        employees = [
            dict(row)
            for row in db.execute(
                """SELECT e.id,e.employee_code,e.name,e.email,e.phone,e.role,e.department,e.salary,
                e.joined_on,e.employment_type,e.active,e.user_id,
                ROUND(COALESCE((SELECT SUM(w.minutes_worked) FROM work_sessions w
                    WHERE w.employee_id=e.id AND substr(w.clock_in,1,7)=?),0)/60.0,2) AS hours_this_month
                FROM employees e ORDER BY e.name""",
                (month,),
            ).fetchall()
        ]
    return {"employees": employees}


class EmployeeCreateInput(BaseModel):
    employee_code: str = Field(min_length=2, max_length=30)
    name: str = Field(min_length=2, max_length=100)
    email: str = Field(min_length=5, max_length=254)
    password: str = Field(min_length=10, max_length=128)
    role: Literal[
        "employee", "receptionist", "chef", "kitchen_staff", "waiter",
        "cashier", "inventory_manager", "hr_manager",
    ]
    department: str = Field(min_length=2, max_length=60)
    salary: float = Field(ge=0, le=10000000)
    phone: str = Field(default="", max_length=30)
    employment_type: Literal["Full-time", "Part-time", "Contract"] = "Full-time"


@app.post("/api/admin/employees", status_code=201)
def create_employee(payload: EmployeeCreateInput, user: Annotated[dict, Depends(app_admin)]):
    email = payload.email.strip().lower()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid employee email address.")
    joined_on = datetime.now(timezone.utc).date().isoformat()
    try:
        with transaction() as db:
            account = db.execute(
                "INSERT INTO users(email,password_hash,full_name,role,created_at) VALUES(?,?,?,?,?)",
                (email, hash_password(payload.password), payload.name.strip(), payload.role, now_iso()),
            )
            employee = db.execute(
                """INSERT INTO employees(employee_code,name,role,department,salary,user_id,email,phone,joined_on,employment_type)
                VALUES(?,?,?,?,?,?,?,?,?,?)""",
                (
                    payload.employee_code.strip(), payload.name.strip(), payload.role,
                    payload.department.strip(), payload.salary, account.lastrowid, email,
                    payload.phone.strip(), joined_on, payload.employment_type,
                ),
            )
    except sqlite3.IntegrityError as exc:
        raise HTTPException(409, "That email or employee ID is already in use.") from exc
    return {"id": employee.lastrowid, "user_id": account.lastrowid, "joined_on": joined_on}


@app.get("/api/employees/me")
def employee_profile(user: Annotated[dict, Depends(require_roles(*EMPLOYEE_ROLES))]):
    month = datetime.now(timezone.utc).strftime("%Y-%m")
    with connect() as db:
        row = db.execute(
            """SELECT e.id,e.employee_code,e.name,e.email,e.phone,e.role,e.department,e.salary,
            e.joined_on,e.employment_type,e.active,
            ROUND(COALESCE((SELECT SUM(w.minutes_worked) FROM work_sessions w
                WHERE w.employee_id=e.id AND substr(w.clock_in,1,7)=?),0)/60.0,2) AS hours_this_month
            FROM employees e WHERE e.user_id=?""",
            (month, user["id"]),
        ).fetchone()
    if not row:
        raise HTTPException(404, "Your employee profile is not linked. Please contact an administrator.")
    return {"employee": dict(row)}


@app.get("/api/employees/me/work")
def employee_work_history(user: Annotated[dict, Depends(require_roles(*EMPLOYEE_ROLES))]):
    with connect() as db:
        employee = db.execute("SELECT id FROM employees WHERE user_id=?", (user["id"],)).fetchone()
        if not employee:
            raise HTTPException(404, "Your employee profile is not linked. Please contact an administrator.")
        sessions = [
            dict(row)
            for row in db.execute(
                """SELECT id,clock_in,clock_out,minutes_worked,adjustment_note
                FROM work_sessions WHERE employee_id=? ORDER BY id DESC LIMIT 100""",
                (employee["id"],),
            ).fetchall()
        ]
    active = next((session for session in sessions if session["clock_out"] is None), None)
    hours_total = round(sum(session["minutes_worked"] for session in sessions) / 60, 2)
    return {"sessions": sessions, "active_session": active, "hours_in_recent_sessions": hours_total}


@app.post("/api/employees/me/clock-in", status_code=201)
def employee_clock_in(user: Annotated[dict, Depends(require_roles(*EMPLOYEE_ROLES))]):
    with transaction() as db:
        employee = db.execute(
            "SELECT id,active FROM employees WHERE user_id=?", (user["id"],)
        ).fetchone()
        if not employee or not employee["active"]:
            raise HTTPException(403, "Your active employee profile could not be found.")
        active = db.execute(
            "SELECT id FROM work_sessions WHERE employee_id=? AND clock_out IS NULL LIMIT 1",
            (employee["id"],),
        ).fetchone()
        if active:
            raise HTTPException(409, "You are already clocked in.")
        clock_in = now_iso()
        cursor = db.execute(
            "INSERT INTO work_sessions(employee_id,clock_in,created_at) VALUES(?,?,?)",
            (employee["id"], clock_in, clock_in),
        )
    return {"session_id": cursor.lastrowid, "clock_in": clock_in}


@app.post("/api/employees/me/clock-out")
def employee_clock_out(user: Annotated[dict, Depends(require_roles(*EMPLOYEE_ROLES))]):
    with transaction() as db:
        employee = db.execute(
            "SELECT id FROM employees WHERE user_id=?", (user["id"],)
        ).fetchone()
        if not employee:
            raise HTTPException(404, "Your employee profile is not linked.")
        active = db.execute(
            """SELECT id,clock_in FROM work_sessions
            WHERE employee_id=? AND clock_out IS NULL ORDER BY id DESC LIMIT 1""",
            (employee["id"],),
        ).fetchone()
        if not active:
            raise HTTPException(409, "You are not currently clocked in.")
        clock_out = datetime.now(timezone.utc)
        clock_in = datetime.fromisoformat(active["clock_in"])
        minutes = max(1, int((clock_out - clock_in).total_seconds() // 60))
        db.execute(
            "UPDATE work_sessions SET clock_out=?,minutes_worked=? WHERE id=?",
            (clock_out.isoformat(timespec="seconds"), minutes, active["id"]),
        )
    return {"session_id": active["id"], "clock_out": clock_out.isoformat(timespec="seconds"), "minutes_worked": minutes}


@app.get("/api/admin/work-sessions")
def admin_work_sessions(
    user: Annotated[dict, Depends(app_admin)],
    employee_id: int | None = None,
):
    query = """SELECT w.id,w.employee_id,e.employee_code,e.name,w.clock_in,w.clock_out,
        w.minutes_worked,w.adjustment_note,w.adjusted_by
        FROM work_sessions w JOIN employees e ON e.id=w.employee_id"""
    params: tuple = ()
    if employee_id is not None:
        query += " WHERE w.employee_id=?"
        params = (employee_id,)
    query += " ORDER BY w.id DESC LIMIT 200"
    with connect() as db:
        sessions = [dict(row) for row in db.execute(query, params).fetchall()]
    for session in sessions:
        session["hours_worked"] = round(session["minutes_worked"] / 60, 2)
    return {"sessions": sessions}


class SalaryUpdate(BaseModel):
    salary: float = Field(ge=0, le=10000000)
    reason: str = Field(min_length=3, max_length=250)


@app.patch("/api/admin/employees/{employee_id}/salary")
def update_employee_salary(
    employee_id: int,
    payload: SalaryUpdate,
    user: Annotated[dict, Depends(app_admin)],
):
    with transaction() as db:
        employee = db.execute("SELECT salary FROM employees WHERE id=?", (employee_id,)).fetchone()
        if not employee:
            raise HTTPException(404, "Employee not found.")
        db.execute(
            """INSERT INTO employee_salary_history
            (employee_id,previous_salary,new_salary,reason,changed_by,changed_at)
            VALUES(?,?,?,?,?,?)""",
            (employee_id, employee["salary"], payload.salary, payload.reason.strip(), user["id"], now_iso()),
        )
        db.execute("UPDATE employees SET salary=? WHERE id=?", (payload.salary, employee_id))
    return {"employee_id": employee_id, "salary": payload.salary}


class HoursAdjustment(BaseModel):
    hours: float = Field(gt=0, le=24)
    reason: str = Field(min_length=3, max_length=250)


@app.patch("/api/admin/work-sessions/{session_id}")
def adjust_work_session(
    session_id: int,
    payload: HoursAdjustment,
    user: Annotated[dict, Depends(app_admin)],
):
    minutes = round(payload.hours * 60)
    with transaction() as db:
        session = db.execute(
            "SELECT clock_in,clock_out FROM work_sessions WHERE id=?", (session_id,)
        ).fetchone()
        if not session:
            raise HTTPException(404, "Work session not found.")
        if not session["clock_out"]:
            raise HTTPException(409, "Clock out the employee before adjusting this work session.")
        clock_in = datetime.fromisoformat(session["clock_in"])
        adjusted_clock_out = clock_in + timedelta(minutes=minutes)
        db.execute(
            """UPDATE work_sessions SET clock_out=?,minutes_worked=?,adjustment_note=?,adjusted_by=?
            WHERE id=?""",
            (adjusted_clock_out.isoformat(timespec="seconds"), minutes, payload.reason.strip(), user["id"], session_id),
        )
    return {"session_id": session_id, "hours_worked": round(minutes / 60, 2)}


class ExpenseInput(BaseModel):
    category: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=2, max_length=250)
    amount: float = Field(gt=0, le=10000000)
    spent_on: str = Field(pattern=r"^\d{4}-\d{2}-\d{2}$")


@app.post("/api/admin/expenses", status_code=201)
def add_expense(payload: ExpenseInput, user: Annotated[dict, Depends(app_admin)]):
    with connect() as db:
        cursor = db.execute("INSERT INTO expenses(category,description,amount,spent_on,created_by) VALUES(?,?,?,?,?)",
                            (payload.category, payload.description, payload.amount, payload.spent_on, user["id"]))
    return {"id": cursor.lastrowid, "ok": True}


@app.get("/api/admin/daily-close")
def daily_close(user: Annotated[dict, Depends(app_admin)], day: str = ""):
    target = day or datetime.now(timezone.utc).date().isoformat()
    try:
        datetime.fromisoformat(target)
    except ValueError as exc:
        raise HTTPException(422, "Choose a valid date.") from exc
    with connect() as db:
        totals = db.execute(
            """SELECT COUNT(*) AS order_count,COALESCE(SUM(CASE WHEN status!='cancelled' THEN total ELSE 0 END),0) AS revenue,
            COALESCE(SUM(discount),0) AS discounts,COALESCE(SUM(CASE WHEN status='cancelled' THEN total ELSE 0 END),0) AS cancelled_value
            FROM orders WHERE substr(created_at,1,10)=?""", (target,)
        ).fetchone()
        costs = db.execute("SELECT COALESCE(SUM(amount),0) FROM expenses WHERE spent_on=?", (target,)).fetchone()[0]
        methods = {"online": 0.0, "cash": 0.0}
    return {"date": target, **dict(totals), "recorded_expenses": costs, "payment_breakdown": methods,
            "estimated_operating_surplus": round(totals["revenue"] - costs, 2),
            "note": "Payment breakdown remains empty until a payment provider or cashier recording is configured; surplus excludes food cost and payroll."}


if __name__ == "__main__":
    import uvicorn

    initialize_database()
    uvicorn.run("main_code:app", host="127.0.0.1", port=int(os.getenv("PORT", "8000")), reload=True)
