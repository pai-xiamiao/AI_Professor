# /// script
# requires-python = ">=3.12,<3.13"
# dependencies = [
#     "SQLAlchemy>=2.0,<2.1",
#     "psycopg[binary]>=3,<4",
# ]
# ///

import os

from sqlalchemy import Engine, URL, create_engine, text


def create_probe_engine() -> Engine:
    database_url = URL.create(
        "postgresql+psycopg",
        username="postgres",
        password=os.environ["I01_DB_PASSWORD"],
        host="127.0.0.1",
        port=55432,
        database="ai_professor_probe",
    )
    return create_engine(database_url, connect_args={"connect_timeout": 5})


def main() -> None:
    engine = create_probe_engine()
    with engine.connect() as connection:
        version = connection.execute(text("SHOW server_version;")).scalar_one()
    print(f"PostgreSQL {version}")


if __name__ == "__main__":
    main()
