from pathlib import Path
import json

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = BASE_DIR / 'datasets'
RESTAURANT_FILE = DATA_DIR / 'restaurants.json'
DISHES_FILE = DATA_DIR / 'dishes.json'

def _load_json(path: Path) -> list[dict]:
    if not path.exists():
        raise FileNotFoundError(f"Dataset file not found: {path}")
    with path.open("r", encoding="utf-8") as f:
        content = f.read()
        return json.loads(content) if content.strip() else []

def load_restaurants():
    with open(RESTAURANT_FILE, 'r') as f:
        content = f.read()
        if content.strip():
            return json.loads(content)
    return []

def load_dishes():
    with open(DISHES_FILE, 'r') as f:
        content = f.read()
        if content.strip():
            return json.loads(content)
    return []