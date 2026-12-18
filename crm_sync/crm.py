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
        seen: set[str] = set()
        id_field = "account_id" if resource == "accounts" else "contact_id"
        expected_total = None
        page = 1
        while True:
            body = self._get(resource, params={**filters, "page": page, "page_size": _PAGE_SIZE})
            total, batch = body.get("total"), body.get("data")
            if not isinstance(total, int) or total < 0 or not isinstance(batch, list):
                raise CrmError(f"Invalid {resource} pagination response at page {page}.")
            if expected_total is None:
                expected_total = total
            if total != expected_total or len(rows) + len(batch) > total:
                raise CrmError(f"The {resource} total changed during pagination. Run the check again.")
            for row in batch:
                record_id = row.get(id_field) if isinstance(row, dict) else None
                if not isinstance(record_id, str) or not record_id or record_id in seen:
                    raise CrmError(f"Missing or repeated {resource} ID at page {page}. Run the check again.")
                seen.add(record_id)
            rows.extend(batch)
            if len(rows) == total:
                return rows
            if not batch:
                raise CrmError(f"Incomplete {resource} pagination: expected {total}, received {len(rows)}.")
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
