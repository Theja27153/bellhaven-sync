import argparse
import sys
import webbrowser

import httpx

from .config import load_config
from .crm import Crm, CrmError
from .pipeline import run
from .scraper import ScrapeError
from .store import Store


def main() -> None:
    parser = argparse.ArgumentParser(prog="crm-sync", description="Keep facility ownership in the CRM in step with the operator's website.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("run", help="scrape, compare and queue proposals (reads only)")
    review = commands.add_parser("review", help="open the review app")
    review.add_argument("--port", type=int, default=8010)
    review.add_argument("--no-browser", action="store_true")
    args = parser.parse_args()

    config = load_config()
    store = Store(config.db_path)
    crm = Crm(config.crm_api_url, config.crm_token)

    if args.command == "run":
        try:
            with httpx.Client(timeout=20) as client:
                stats = run(config, store, crm, client)
        except (ScrapeError, CrmError, httpx.HTTPError, ValueError) as error:
            sys.exit(f"Run stopped, nothing was queued: {error}")
        print(
            f"{stats['locations']} communities on the website, {stats['matched']} already correct. "
            f"{stats['new']} new proposals, {stats['pending']} still waiting, "
            f"{stats['already_decided']} already decided, {stats['closed']} no longer needed."
        )
        return

    import uvicorn

    from .web.app import create_app

    store.release_interrupted()
    url = f"http://127.0.0.1:{args.port}"
    print(f"Review app: {url}")
    if not args.no_browser:
        webbrowser.open(url)
    uvicorn.run(create_app(store, crm), host="127.0.0.1", port=args.port, log_level="warning")


if __name__ == "__main__":
    main()
