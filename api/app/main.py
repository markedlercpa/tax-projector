"""FastAPI application."""

import logging

from fastapi import FastAPI

from app.routers import (
    assets,
    assistant,
    books,
    client_auth,
    deals,
    finance,
    firm,
    mcp,
    plan,
    portal,
    qbo,
    records,
    returns,
    workspace,
)

logging.basicConfig(level=logging.INFO)


def create_app() -> FastAPI:
    app = FastAPI(title="Edler Zain Gameplan API", docs_url=None, redoc_url=None, openapi_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:
        return {"status": "ok"}

    app.include_router(firm.router)
    app.include_router(qbo.router)
    app.include_router(workspace.router)
    app.include_router(books.router)
    app.include_router(plan.router)
    app.include_router(assistant.router)
    app.include_router(assistant.record_router)
    app.include_router(assets.router)
    app.include_router(finance.router)
    app.include_router(records.router)
    app.include_router(deals.router)
    app.include_router(returns.router)
    app.include_router(mcp.router)
    app.include_router(client_auth.router)
    app.include_router(portal.router)
    app.include_router(portal.firm_router)
    return app


app = create_app()
