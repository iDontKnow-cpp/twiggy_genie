from pathlib import Path
import json

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "datasets"
RESTAURANT_FILE = DATA_DIR / "restaurants.json"
DISHES_FILE = DATA_DIR / "dishes.json"


def load_restaurants():
    with open(RESTAURANT_FILE, "r", encoding="utf-8") as f:
        content = f.read()
        if not content.strip():
            return []
        return json.loads(content)


def load_dishes():
    with open(DISHES_FILE, "r", encoding="utf-8") as f:
        content = f.read()
        if not content.strip():
            return []
        return json.loads(content)