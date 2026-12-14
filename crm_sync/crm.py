import httpx

from .http import get_with_retry

_PAGE_SIZE = 200


class CrmError(RuntimeError):
    pass


class Crm:
    def __init__(self, base_url: str, token: str, client: httpx.Client | None = None):
        self._base = base_url
        self._client = client or httpx.Client(timeout=20)
        self._headers = {"Authorization": f"Bearer {token}"}

    def accounts(self, **filters) -> list[dict]:
        return self._list("accounts", filters)

    def contacts(self) -> list[dict]:
        return self._list("contacts", {})

    def account(self, account_id: str) -> dict:
        return self._get(f"accounts/{account_id}")

    def update_account(self, account_id: str, fields: dict) -> None:
        self._write("PATCH", f"accounts/{account_id}", fields)

    def create_account(self, fields: dict) -> str:
        body = self._write("POST", "accounts", fields)
        record = body.get("data", body)
        account_id = record.get("account_id") if isinstance(record, dict) else None
        if not account_id:
            raise CrmError(f"CRM did not return an account_id for the new account: {body}")
        return account_id

    def _list(self, resource: str, filters: dict) -> list[dict]:
        rows: list[dict] = []
        page = 1
        while True:
            body = self._get(resource, params={**filters, "page": page, "page_size": _PAGE_SIZE})
            rows += body["data"]
            if len(rows) >= body["total"] or not body["data"]:
                return rows
            page += 1

    def _get(self, path: str, **kwargs) -> dict:
        try:
            return get_with_retry(self._client, f"{self._base}/{path}", headers=self._headers, **kwargs).json()
        except httpx.HTTPError as error:
            raise CrmError(f"Could not read {path} from the CRM: {error}") from error

    def _write(self, method: str, path: str, fields: dict) -> dict:
        # no retry here, a POST that timed out may still have created the account
        try:
            response = self._client.request(method, f"{self._base}/{path}", headers=self._headers, json=fields)
        except httpx.HTTPError as error:
            raise CrmError(f"{method} {path} did not complete: {error}") from error
        if response.is_error:
            raise CrmError(f"{method} {path} was refused ({response.status_code}): {response.text[:300]}")
        return response.json()
