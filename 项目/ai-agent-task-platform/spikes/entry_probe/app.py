from uuid import uuid4

from fastapi import FastAPI
from pydantic import BaseModel
from sqlalchemy import Engine, text


class TaskCreate(BaseModel):
    title: str


def prepare_probe_table(engine: Engine) -> None:
    with engine.begin() as connection:
        connection.execute(
            text(
                """
                CREATE TABLE IF NOT EXISTS i01_probe_tasks (
                    id TEXT PRIMARY KEY,
                    title TEXT NOT NULL
                )
                """
            )
        )


def create_app(engine: Engine) -> FastAPI:
    app = FastAPI()

    @app.post("/tasks", status_code=201)
    def create_task(task: TaskCreate) -> dict[str, str]:
        task_id = str(uuid4())
        with engine.begin() as connection:
            connection.execute(
                text("INSERT INTO i01_probe_tasks (id, title) VALUES (:id, :title)"),
                {"id": task_id, "title": task.title},
            )
        return {"id": task_id}

    return app
