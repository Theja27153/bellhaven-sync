import httpx
import pytest

from crm_sync.crm import Crm, CrmError


@pytest.mark.parametrize("second_page", [[{"account_id": "one"}], []])
def test_incomplete_or_repeated_page_is_refused(second_page):
    def handler(request):
        page = int(request.url.params["page"])
        batch = [{"account_id": "one"}] if page == 1 else second_page
        return httpx.Response(200, json={"data": batch, "total": 2})

    with httpx.Client(transport=httpx.MockTransport(handler)) as client:
        crm = Crm("https://api.example", "example-token", client)
        with pytest.raises(CrmError, match="repeated|Incomplete"):
            crm.accounts()
