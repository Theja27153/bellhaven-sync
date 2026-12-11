"""Tiny CRM API client. Token comes from the environment (.env), never hard-coded."""
import os

import requests
from dotenv import load_dotenv

load_dotenv()

BASE = os.environ.get("CRM_BASE", "https://analyst-assessment-production.up.railway.app")
API = BASE + "/api/v1"


def _headers():
    token = os.environ.get("CRM_TOKEN")
    if not token:
        raise RuntimeError("CRM_TOKEN is not set. Copy .env.example to .env and fill it in.")
    return {"Authorization": f"Bearer {token}"}


def _check(resp):
    if not resp.ok:
        raise RuntimeError(f"{resp.request.method} {resp.url} -> {resp.status_code}: {resp.text}")
    return resp.json()


def me():
    return _check(requests.get(f"{API}/me", headers=_headers(), timeout=30))


def get_all_accounts(page_size=500):
    """Pull every account, following pages until we have them all."""
    accounts, page = [], 1
    while True:
        r = requests.get(f"{API}/accounts", headers=_headers(),
                         params={"page": page, "page_size": page_size}, timeout=30)
        body = _check(r)
        accounts.extend(body["data"])
        if len(accounts) >= body["total"] or not body["data"]:
            return accounts
        page += 1


def get_account(account_id):
    return _check(requests.get(f"{API}/accounts/{account_id}", headers=_headers(), timeout=30))


def create_account(fields):
    return _check(requests.post(f"{API}/accounts", headers=_headers(), json=fields, timeout=30))


def update_account(account_id, fields):
    return _check(requests.patch(f"{API}/accounts/{account_id}", headers=_headers(), json=fields, timeout=30))


def get_all_contacts(page_size=500):
    contacts, page = [], 1
    while True:
        r = requests.get(f"{API}/contacts", headers=_headers(),
                         params={"page": page, "page_size": page_size}, timeout=30)
        body = _check(r)
        contacts.extend(body["data"])
        if len(contacts) >= body["total"] or not body["data"]:
            return contacts
        page += 1


def update_contact(contact_id, fields):
    return _check(requests.patch(f"{API}/contacts/{contact_id}", headers=_headers(), json=fields, timeout=30))
