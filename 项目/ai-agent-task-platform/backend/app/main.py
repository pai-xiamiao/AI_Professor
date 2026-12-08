from fastapi import FastAPI


def create_app() -> FastAPI:
    app = FastAPI(title="AI Agent Task Platform")

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    return app
