"""Fake website and CRM for the tests, loaded from a snapshot of the real ones.

To try the review app without touching the real CRM:
  uv run uvicorn tests.fake_server:app --port 8099
  CRM_TOKEN=test SITE_URL=http://127.0.0.1:8099 CRM_API_URL=http://127.0.0.1:8099/api/v1 DB_PATH=/tmp/demo.db uv run crm-sync review
"""

import json
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import HTMLResponse

FIXTURES = Path(__file__).parent / "fixtures"
STATUSES = ("Active", "Inactive", "Needs Review")


def build() -> FastAPI:
    app = FastAPI()
    accounts = {a["account_id"]: a for a in json.loads((FIXTURES / "accounts.json").read_text())}
    contacts = json.loads((FIXTURES / "contacts.json").read_text())
    app.state.accounts = accounts
    app.state.writes = []

    def html(name: str) -> HTMLResponse:
        path = FIXTURES / "site" / f"{name}.html"
        if not path.exists():
            raise HTTPException(404)
        return HTMLResponse(path.read_text())

    @app.get("/")
    def home():
        return html("home")

    @app.get("/about")
    def about():
        return html("about")

    @app.get("/communities")
    def directory(page: int = 1):
        return html(f"directory_{page}")

    @app.get("/communities/{slug}")
    def community(slug: str):
        return html(f"community_{slug}")

    def present(account: dict) -> dict:
        parent = accounts.get(account["parent_id"])
        return {**account, "parent_name": parent["name"] if parent else ""}

    def paged(rows: list, page: int, page_size: int) -> dict:
        return {"data": rows[(page - 1) * page_size:page * page_size], "page": page, "page_size": page_size, "total": len(rows)}

    @app.get("/api/v1/accounts")
    def list_accounts(zip: str = "", page: int = 1, page_size: int = 50):
        return paged([present(a) for a in accounts.values() if not zip or a["billing_zip"] == zip], page, page_size)

    @app.get("/api/v1/contacts")
    def list_contacts(page: int = 1, page_size: int = 50):
        return paged(contacts, page, page_size)

    @app.get("/api/v1/accounts/{account_id}")
    def get_account(account_id: str):
        if account_id not in accounts:
            raise HTTPException(404, "Account not found")
        return present(accounts[account_id])

    async def read_write(request: Request) -> dict:
        fields = await request.json()
        if fields.get("status", "Active") not in STATUSES:
            raise HTTPException(422, f"status must be one of {list(STATUSES)}")
        return fields

    @app.patch("/api/v1/accounts/{account_id}")
    async def update_account(account_id: str, request: Request):
        fields = await read_write(request)
        app.state.writes.append(("PATCH", account_id, fields))
        accounts[account_id].update(fields)
        return present(accounts[account_id])

    @app.post("/api/v1/accounts", status_code=201)
    async def create_account(request: Request):
        fields = await read_write(request)
        account_id = f"001NEW{len(accounts):012d}"
        app.state.writes.append(("POST", account_id, fields))
        accounts[account_id] = {
            "account_id": account_id, "parent_id": "", "lifetime_revenue": 0, "outstanding_ar": 0,
            "chow_current_account": "", "duplicate_of_account": "", "note": "", **fields, "created_by_candidate": True,
        }
        return present(accounts[account_id])

    return app


app = build()
