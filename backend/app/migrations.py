from sqlalchemy import Engine, inspect, text


def ensure_compatibility_columns(engine: Engine) -> None:
    """Add fields introduced after databases may already have been created."""
    expected_columns = {
        "users": {
            "default_city": "VARCHAR(100)",
            "default_pincode": "VARCHAR(6)",
            "diet_preference": "VARCHAR(20) NOT NULL DEFAULT 'any'",
            "allergens": "JSON NOT NULL DEFAULT '[]'",
            "default_budget": "NUMERIC(10, 2) NOT NULL DEFAULT 2000.00",
        },
        "orders": {
            "status_updated_at": "TIMESTAMP",
        },
    }

    inspector = inspect(engine)
    with engine.begin() as connection:
        for table_name, columns in expected_columns.items():
            present = {column["name"] for column in inspector.get_columns(table_name)}
            for column_name, column_ddl in columns.items():
                if column_name not in present:
                    connection.execute(
                        text(
                            f"ALTER TABLE {table_name} "
                            f"ADD COLUMN {column_name} {column_ddl}"
                        )
                    )

        connection.execute(
            text(
                "UPDATE orders SET status_updated_at = created_at "
                "WHERE status_updated_at IS NULL"
            )
        )
