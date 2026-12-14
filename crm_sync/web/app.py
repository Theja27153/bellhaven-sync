from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates

from ..crm import Crm, CrmError
from ..executor import ApplyError, apply
from ..matcher import FIELD_LABELS
from ..store import APPLIED, APPLYING, PENDING, REJECTED, Store

HERE = Path(__file__).parent

# Ownership first, some duplicates need the parent fixed before they can be closed.
GROUPS = (
    ("Ownership", ("reparent", "chow_create", "chow_link")),
    ("No CRM account", ("create",)),
    ("Not on the website", ("needs_review",)),
    ("Duplicates", ("duplicate",)),
    ("Outdated details", ("update",)),
)
KINDS = {
    "reparent": "Change parent",
    "chow_create": "CHOW: new account",
    "chow_link": "CHOW: link accounts",
    "create": "New account",
    "needs_review": "Flag for review",
    "duplicate": "Duplicate",
    "update": "Fix details",
}
TABS = ((PENDING, "To review"), (APPLIED, "Approved"), (REJECTED, "Rejected"))


def create_app(store: Store, crm: Crm) -> FastAPI:
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")
    templates = Jinja2Templates(directory=HERE / "templates")
    templates.env.filters["when"] = _when
    templates.env.filters["by_target"] = _by_target
    templates.env.globals.update(kinds=KINDS, field_labels=FIELD_LABELS)

    @app.middleware("http")
    async def same_origin_writes(request: Request, call_next):
        # block approvals posted from other sites
        origin = request.headers.get("origin")
        if request.method == "POST" and origin and urlsplit(origin).netloc != request.headers.get("host"):
            return HTMLResponse("Cross-site request refused.", status_code=403)
        return await call_next(request)

    def render(request: Request, template: str, **context) -> HTMLResponse:
        counts = store.counts()
        tabs = [{"status": s, "label": label, "count": counts.get(s, 0)} for s, label in TABS]
        return templates.TemplateResponse(
            request, template, {"tabs": tabs, "last_run": store.latest_run(), "flash": request.query_params.get("flash"), **context}
        )

    def queue(status: str) -> list[dict]:
        items = store.items(status)
        return [
            {"label": label, "items": members}
            for label, group in GROUPS if (members := [i for i in items if i["kind"] in group])
        ]

    @app.get("/")
    def index(request: Request, status: str = PENDING, flash: str = ""):
        if status not in dict(TABS):
            raise HTTPException(404)
        groups = queue(status)
        if groups:
            return _go(f"/items/{groups[0]['items'][0]['key']}", flash)
        return render(request, "empty.html", active=status)

    @app.get("/items/{key}")
    def show(request: Request, key: str):
        item = _find(store, key)
        status = PENDING if item["status"] == APPLYING else item["status"]
        return render(request, "item.html", active=status, groups=queue(status), item=item)

    @app.get("/locations")
    def locations(request: Request):
        return render(request, "locations.html", active="locations", run=store.latest_run(successful=True))

    @app.post("/items/{key}/approve")
    def approve(key: str):
        item = _find(store, key)
        following = _next_key(queue(PENDING), key)
        if not store.claim(key):
            return _go(f"/items/{key}", "This one was already decided.")
        try:
            apply(item, crm, lambda progress: store.save_progress(key, progress))
        except (ApplyError, CrmError) as error:
            store.release(key, str(error))
            return _go(f"/items/{key}")
        except BaseException:
            store.release(key, "Something went wrong while writing this. Approving again picks up where it left off.")
            raise
        store.mark_applied(key)
        return _go(f"/items/{following}" if following else "/", f"Approved and written to the CRM: {item['title']}")

    @app.post("/items/{key}/reject")
    def reject(key: str, reason: str = Form("")):
        item = _find(store, key)
        following = _next_key(queue(PENDING), key)
        if not store.reject(key, reason.strip()):
            return _go(f"/items/{key}", "This one was already decided.")
        return _go(f"/items/{following}" if following else "/", f"Rejected, nothing written: {item['title']}")

    @app.post("/items/{key}/reopen")
    def reopen(key: str):
        _find(store, key)
        store.reopen(key)
        return _go(f"/items/{key}", "Back in the queue.")

    return app


def _find(store: Store, key: str) -> dict:
    item = store.item(key)
    if not item:
        raise HTTPException(404, "No such proposal")
    return item


def _next_key(groups: list[dict], key: str) -> str | None:
    keys = [item["key"] for group in groups for item in group["items"]]
    rest = keys[keys.index(key) + 1:] + keys[:keys.index(key)] if key in keys else keys
    return rest[0] if rest else None


def _go(path: str, flash: str = "") -> RedirectResponse:
    return RedirectResponse(str(httpx.URL(path, params={"flash": flash})) if flash else path, status_code=303)


def _by_target(changes: list[dict]) -> list[tuple[str, list[dict]]]:
    grouped: dict[str, list[dict]] = {}
    for row in changes:
        grouped.setdefault(row["target"], []).append(row)
    return list(grouped.items())


def _when(stamp: str) -> str:
    return f"{datetime.fromisoformat(stamp).astimezone():%-d %b %Y, %H:%M}"
