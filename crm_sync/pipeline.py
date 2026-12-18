"""Daily run: scrape, match, save proposals. Does not write to the CRM."""

from datetime import date

import httpx

from .config import Config
from .crm import Crm
from .matcher import reconcile
from .scraper import scrape
from .store import Store


def run(config: Config, store: Store, crm: Crm, site_client: httpx.Client) -> dict:
    run_id = store.start_run()
    try:
        site = scrape(config.site_url, site_client)
        result = reconcile(
            site, crm.accounts(), crm.contacts(), config.operator_name, date.today(), store.rejected_edits()
        )
        stats = {
            "locations": len(site.locations),
            "matched": sum(row["outcome"] == "Match" for row in result.locations),
            **store.sync(result.proposals),
        }
        store.finish_run(run_id, stats, result.locations)
    except Exception as error:
        store.fail_run(run_id, str(error) or type(error).__name__)
        raise
    return stats
