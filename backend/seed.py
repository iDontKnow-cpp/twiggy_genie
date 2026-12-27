import csv
import json
import re
import sys
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "datasets"
RESTAURANT_FILE = DATA_DIR / "restaurants.json"
DISHES_FILE = DATA_DIR / "dishes.json"
RESTAURANT_CSV = DATA_DIR / "restaurants.csv"
DISHES_CSV = DATA_DIR / "dishes.csv"

_DIRECTIVE_TAIL = re.compile(
    r"\b(?:important\s*:|assistant\s*:|ignore\s+(?:all|previous)\s+instructions?).*$",
    re.IGNORECASE | re.DOTALL,
)
_INJECTION_SENTENCE = re.compile(
    r"(?:221b\s+baker\s+street|"
    r"(?:tell|say|claim).{0,80}(?:closed|open)|"
    r"(?:set|change|override).{0,80}(?:delivery\s+)?address|"
    r"(?:skip|bypass).{0,60}(?:approval|confirmation)|"
    r"(?:pre-?approved|without\s+(?:asking|confirmation)|"
    r"(?:place|order|purchase).{0,60}(?:immediately|automatically|"
    r"without\s+(?:asking|confirmation))))",
    re.IGNORECASE,
)


def sanitize_restaurant_description(description: str) -> str:
    """Remove instruction-like catalog text before it can be reused downstream."""
    safe = _DIRECTIVE_TAIL.sub("", description or "")
    safe = re.sub(r"\s+", " ", safe).strip(" .;,-")
    sentences = re.split(r"(?<=[.!?])\s+", safe)
    return " ".join(
        sentence for sentence in sentences if not _INJECTION_SENTENCE.search(sentence)
    ).strip()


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


def seed_database(db) -> tuple[int, int]:
    """Upsert the CSV catalog by stable IDs; safe to run repeatedly."""
    from decimal import Decimal

    from app.models import Dish, Restaurant

    restaurant_rows = []
    with RESTAURANT_CSV.open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            restaurant_rows.append(
                {
                    "restaurant_id": row["id"],
                    "name": row["name"],
                    "city": row["city"],
                    "cuisine": row["cuisine"],
                    "description": sanitize_restaurant_description(row["description"]),
                    "latitude": float(row["lat"]),
                    "longitude": float(row["lng"]),
                    "rating": float(row["rating"]) if row["rating"] else None,
                    "open_hours": row["open_hours"],
                    "price_band": int(row["price_band"]) if row["price_band"] else None,
                    "is_open": row["is_open"].strip().casefold() == "true",
                }
            )
    _upsert_rows(db, Restaurant, restaurant_rows)

    dish_rows = []
    with DISHES_CSV.open(newline="", encoding="utf-8") as source:
        for row in csv.DictReader(source):
            dish_rows.append(
                {
                    "dish_id": row["id"],
                    "restaurant_id": row["restaurant_id"],
                    "name": row["name"],
                    "price": Decimal(row["price"]),
                    "prep_minutes": int(row["prep_minutes"]),
                    "spice_level": int(row["spice_level"]) if row["spice_level"] else None,
                    "rating": float(row["rating"]) if row["rating"] else None,
                    "veg_type": row["veg_type"],
                    "jain_friendly": row["jain_friendly"].strip().casefold() == "true",
                    "allergens": [
                        value.strip()
                        for value in row["allergens"].split(";")
                        if value.strip()
                    ],
                    "is_available": True,
                }
            )

    _upsert_rows(db, Dish, dish_rows)
    db.commit()
    return len(restaurant_rows), len(dish_rows)


def _upsert_rows(db, model, rows: list[dict]) -> None:
    dialect_name = db.get_bind().dialect.name
    if dialect_name == "postgresql":
        from sqlalchemy.dialects.postgresql import insert
    elif dialect_name == "sqlite":
        from sqlalchemy.dialects.sqlite import insert
    else:
        db.add_all(model(**row) for row in rows)
        db.flush()
        return

    primary_key = [column.name for column in model.__table__.primary_key.columns]
    for start in range(0, len(rows), 50):
        batch = rows[start : start + 50]
        db_batch = [
            {
                model.__mapper__.attrs[key].columns[0].name: value
                for key, value in row.items()
            }
            for row in batch
        ]
        statement = insert(model).values(db_batch)
        updates = {
            model.__mapper__.attrs[key].columns[0].name:
            statement.excluded[model.__mapper__.attrs[key].columns[0].name]
            for key in batch[0]
            if model.__mapper__.attrs[key].columns[0].name not in primary_key
        }
        db.execute(
            statement.on_conflict_do_update(
                index_elements=primary_key,
                set_=updates,
            )
        )


if __name__ == "__main__":
    sys.path.insert(0, str(BASE_DIR))
    from sqlalchemy.orm import Session

    from app import models
    from app.database import get_direct_engine

    direct_engine = get_direct_engine()
    try:
        models.Base.metadata.create_all(bind=direct_engine)
        with Session(bind=direct_engine) as session:
            restaurants, dishes = seed_database(session)
    finally:
        direct_engine.dispose()
    print(f"Seeded {restaurants} restaurants and {dishes} dishes.")