from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Annotated, Literal

from fastapi import Cookie, Depends, FastAPI, Header, HTTPException, Query, Response
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field


BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"
DATABASE_PATH = Path(os.getenv("RESTAURANT_DB_PATH", BASE_DIR / "restaurant.db"))
SESSION_SECRET = os.getenv("RESTAURANT_SESSION_SECRET", "change-this-development-secret")
COOKIE_SECURE = os.getenv("COOKIE_SECURE", "false").lower() == "true"
SESSION_COOKIE = "restaurant_session"
SESSION_LIFETIME = 60 * 60 * 24 * 7

ROLES = {
    "super_admin", "restaurant_admin", "restaurant_manager", "receptionist",
    "chef", "kitchen_staff", "waiter", "cashier", "inventory_manager",
    "hr_manager", "customer",
}

app = FastAPI(title="Gather & Grain Restaurant", version="1.0.0")
app.mount("/assets", StaticFiles(directory=STATIC_DIR), name="assets")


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


ADMIN_ROLES = ("super_admin", "restaurant_admin", "restaurant_manager")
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
                active INTEGER NOT NULL DEFAULT 1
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


class BootstrapRequest(RegisterRequest):
    bootstrap_key: str = Field(min_length=1, max_length=256)
    role: str = "restaurant_admin"


def create_account(payload: RegisterRequest, role: str) -> dict:
    email = payload.email.lower().strip()
    if "@" not in email:
        raise HTTPException(422, "Enter a valid email address.")
    with connect() as db:
        try:
            cursor = db.execute(
                "INSERT INTO users(email,password_hash,full_name,role,created_at) VALUES(?,?,?,?,?)",
                (email, hash_password(payload.password), payload.full_name.strip(), role, now_iso()),
            )
        except sqlite3.IntegrityError as exc:
            raise HTTPException(409, "An account with that email already exists.") from exc
        row = db.execute("SELECT id,email,full_name,role FROM users WHERE id=?", (cursor.lastrowid,)).fetchone()
    return dict(row)


@app.post("/api/auth/register", status_code=201)
def register(payload: RegisterRequest, response: Response):
    user = create_account(payload, "customer")
    response.set_cookie(SESSION_COOKIE, sign_session(user["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": user}


@app.post("/api/auth/bootstrap-admin", status_code=201)
def bootstrap_admin(payload: BootstrapRequest, response: Response):
    configured_key = os.getenv("RESTAURANT_ADMIN_BOOTSTRAP_KEY", "")
    if not configured_key or not hmac.compare_digest(payload.bootstrap_key, configured_key):
        raise HTTPException(403, "Admin setup is not enabled or the bootstrap key is invalid.")
    if payload.role not in ROLES - {"customer"}:
        raise HTTPException(422, "Select a valid staff role.")
    with connect() as db:
        exists = db.execute("SELECT 1 FROM users WHERE role IN ('super_admin','restaurant_admin') LIMIT 1").fetchone()
    if exists:
        raise HTTPException(409, "An administrator account has already been created.")
    user = create_account(payload, payload.role)
    response.set_cookie(SESSION_COOKIE, sign_session(user["id"]), httponly=True, secure=COOKIE_SECURE, samesite="lax", max_age=SESSION_LIFETIME)
    return {"user": user}


@app.post("/api/auth/login")
def login(payload: LoginRequest, response: Response):
    with connect() as db:
        row = db.execute("SELECT * FROM users WHERE email = ? COLLATE NOCASE", (payload.email.strip(),)).fetchone()
    if not row or not verify_password(payload.password, row["password_hash"]):
        raise HTTPException(401, "Email or password is incorrect.")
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


class MenuInput(BaseModel):
    name: str = Field(min_length=2, max_length=100)
    category: str = Field(min_length=2, max_length=60)
    description: str = Field(min_length=5, max_length=500)
    price: float = Field(ge=0, le=100000)
    nutrition: dict[str, float]
    ingredients: list[str]
    allergens: list[str] = []
    dietary: list[str] = []
    portion: str = Field(min_length=1, max_length=50)
    prep: int = Field(ge=1, le=240)
    image: str = Field(default="🍽️", max_length=500)
    available: bool = True
    recipe: list[tuple[str, float]] = []
    optional_ingredients: list[str] = []


@app.post("/api/admin/menu", status_code=201)
def add_menu_item(payload: MenuInput, user: Annotated[dict, Depends(app_admin)]):
    required_nutrients = {"calories", "protein", "carbs", "fat", "satFat", "fibre", "sugar", "sodium"}
    if not required_nutrients.issubset(payload.nutrition):
        raise HTTPException(422, "Nutrition data must include all required nutrient fields.")
    with connect() as db:
        cursor = db.execute(
            """INSERT INTO menu_items(name,category,description,price,nutrition,ingredients,allergens,dietary,portion,prep,image,available,recipe,optional_ingredients)
            VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?,?)""",
            (payload.name, payload.category, payload.description, payload.price, json.dumps(payload.nutrition),
             json.dumps(payload.ingredients), json.dumps(payload.allergens), json.dumps(payload.dietary),
             payload.portion, payload.prep, payload.image, int(payload.available), json.dumps(payload.recipe), json.dumps(payload.optional_ingredients)),
        )
        row = db.execute("SELECT * FROM menu_items WHERE id=?", (cursor.lastrowid,)).fetchone()
    return {"item": item_dict(row)}


@app.put("/api/admin/menu/{item_id}")
def update_menu_item(item_id: int, payload: MenuInput, user: Annotated[dict, Depends(app_admin)]):
    fields = payload.model_dump()
    with connect() as db:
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
    starts = payload.starts_at.replace(tzinfo=None)
    if starts < datetime.now():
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
            stock = db.execute("SELECT * FROM inventory WHERE name=?", (ingredient,)).fetchone()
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
                stock = db.execute("SELECT id FROM inventory WHERE name=?", (ingredient,)).fetchone()
                if stock:
                    used = amount * line.quantity
                    db.execute("UPDATE inventory SET quantity=quantity-? WHERE id=?", (used, stock["id"]))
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
            for line in db.execute("SELECT * FROM order_items WHERE order_id=?", (order_id,)).fetchall():
                item = db.execute("SELECT recipe FROM menu_items WHERE id=?", (line["menu_item_id"],)).fetchone()
                for ingredient, amount in json.loads(item["recipe"]):
                    stock = db.execute("SELECT id FROM inventory WHERE name=?", (ingredient,)).fetchone()
                    if stock:
                        restored = amount * line["quantity"]
                        db.execute("UPDATE inventory SET quantity=quantity+? WHERE id=?", (restored, stock["id"]))
                        db.execute("INSERT INTO stock_transactions(inventory_id,change,reason,order_id,created_at) VALUES(?,?,?,?,?)",
                                   (stock["id"], restored, "Cancelled order stock restoration", order_id, now_iso()))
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
            "active_reservations": db.execute("SELECT COUNT(*) FROM reservations WHERE status='confirmed' AND starts_at>=?", (now_iso(),)).fetchone()[0],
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
    with connect() as db:
        employees = [dict(row) for row in db.execute("SELECT id,employee_code,name,role,department,active FROM employees ORDER BY name").fetchall()]
    return {"employees": employees}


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
