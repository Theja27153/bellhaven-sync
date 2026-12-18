from datetime import date

import pytest
from fastapi.testclient import TestClient
from bs4 import BeautifulSoup

from crm_sync.config import Config
from crm_sync.crm import Crm
from crm_sync.matcher import reconcile
from crm_sync.pipeline import run
from crm_sync.scraper import scrape
from crm_sync.store import Store
from crm_sync.web.app import create_app

from .fake_server import build

URL = "http://testserver"
OPERATOR = "Bellhaven Senior Living"


class World:
    def __init__(self, tmp_path):
        self.server = build()
        self.accounts = self.server.state.accounts
        self.writes = self.server.state.writes
        self.http = TestClient(self.server)
        self.config = Config("token", URL, f"{URL}/api/v1", OPERATOR, tmp_path / "ledger.db")
        self.crm = Crm(self.config.crm_api_url, "token", self.http)
        self.store = Store(self.config.db_path)
        self.ui = TestClient(create_app(self.store, self.crm), base_url="http://127.0.0.1")

    def account(self, name: str, parent: str | None = None) -> dict:
        found = [a for a in self.crm.accounts() if a["name"] == name and (parent is None or a["parent_name"].startswith(parent))]
        assert len(found) == 1, f"{len(found)} accounts named {name}"
        return found[0]

    def reconcile(self, rejected=frozenset()):
        return reconcile(
            scrape(URL, self.http), self.crm.accounts(), self.crm.contacts(), OPERATOR, date(2026, 12, 14), rejected
        )

    def check(self) -> None:
        run(self.config, self.store, self.crm, self.http)

    def pending(self) -> list[dict]:
        return self.store.items("pending")

    def find(self, kind: str, title: str) -> dict:
        return next(i for i in self.pending() if (i["kind"], i["title"]) == (kind, title))

    def form_token(self, path: str) -> str:
        page = self.ui.get(path.rsplit("/", 1)[0])
        soup = BeautifulSoup(page.text, "html.parser")
        field = soup.select_one('input[name="form_token"]')
        if field:
            self._form_token = field["value"]
        return self._form_token

    def post(self, path: str, data: dict | None = None):
        return self.ui.post(path, data={**(data or {}), "form_token": self.form_token(path)})

    def approve(self, item: dict) -> None:
        self.post(f"/items/{item['key']}/approve")

    def approve_all(self) -> None:
        while groups := self.pending():
            page = self.ui.get("/")
            key = str(page.url).split("/items/")[1].split("?")[0]
            self.approve(self.store.item(key))
            after = self.store.item(key)
            assert after["status"] == "applied", f"{after['title']}: {after['error']}"
            assert len(self.pending()) < len(groups)


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)
