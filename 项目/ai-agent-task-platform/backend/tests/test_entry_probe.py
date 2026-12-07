from fastapi.testclient import TestClient
from sqlalchemy import text

from spikes.entry_probe.app import create_app, prepare_probe_table
from spikes.entry_probe.check_db import create_probe_engine


def test_create_probe_persists() -> None:
    engine = create_probe_engine()
    title = "验证任务写入"
    lookup = text("SELECT title FROM i01_probe_tasks WHERE id = :task_id")

    try:
        prepare_probe_table(engine)
        with TestClient(create_app(engine)) as client:
            response = client.post("/tasks", json={"title": title})
        assert response.status_code == 201, response.text
        task_id = response.json()["id"]
        assert isinstance(task_id, str) and task_id
        params = {"task_id": task_id}

        try:
            with engine.connect() as connection:
                stored_title = connection.execute(lookup, params).scalar_one_or_none()
            assert stored_title == title
        finally:
            with engine.begin() as connection:
                connection.execute(
                    text("DELETE FROM i01_probe_tasks WHERE id = :task_id"),
                    params,
                )

        with engine.connect() as connection:
            assert connection.execute(lookup, params).scalar_one_or_none() is None
    finally:
        engine.dispose()
