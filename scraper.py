"""Scrape every Bellhaven community from the website -> data/locations.json.

We crawl every page on the site (not only the directory), because the homepage
links to a new community that the directory doesn't list.
"""
import json
import re
from datetime import date
from pathlib import Path
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

SITE = "https://analyst-assessment-production.up.railway.app"
OUT = Path(__file__).parent / "data" / "locations.json"


def fetch(url):
    r = requests.get(url, timeout=30)
    r.raise_for_status()
    return BeautifulSoup(r.text, "html.parser")


def is_site_page(url):
    """Same host, and not the API or CRM UI."""
    p = urlparse(url)
    return p.netloc == urlparse(SITE).netloc and not p.path.startswith(("/api", "/crm", "/welcome"))


def is_detail_page(url):
    return re.fullmatch(r"/communities/[\w-]+", urlparse(url).path) is not None


def crawl():
    """Visit every page reachable from the homepage. Return the set of community detail URLs."""
    to_visit, seen, details = [SITE + "/"], set(), set()
    while to_visit:
        url = to_visit.pop()
        if url in seen:
            continue
        seen.add(url)
        soup = fetch(url)
        for a in soup.find_all("a", href=True):
            link = urljoin(url, a["href"]).split("#")[0]
            if not is_site_page(link):
                continue
            if is_detail_page(link):
                details.add(link)
            elif link not in seen:
                to_visit.append(link)
    return sorted(details)


def parse_detail(url):
    soup = fetch(url)
    fields = {}
    for dt in soup.select("dl.detail dt"):
        fields[dt.get_text(strip=True)] = dt.find_next_sibling("dd")

    # Address is "street<br>City, ST ZIP"
    lines = list(fields["Address"].stripped_strings)
    street, city_line = lines[0], lines[-1]
    m = re.match(r"(.+),\s*([A-Z]{2})\s+(\d{5})", city_line)
    city, state, zip_code = m.groups()

    return {
        "slug": urlparse(url).path.rsplit("/", 1)[-1],
        "name": soup.h1.get_text(strip=True),
        "street": street,
        "city": city.strip(),
        "state": state,
        "zip": zip_code,
        "care_offerings": [b.get_text(strip=True) for b in fields["Care Offerings"].select(".badge")],
        "administrator": fields["Administrator"].get_text(strip=True) if "Administrator" in fields else "",
        "phone": fields["Phone"].get_text(strip=True) if "Phone" in fields else "",
        "source_url": url,
        "scraped_on": date.today().isoformat(),
    }


def scrape():
    locations = [parse_detail(u) for u in crawl()]
    OUT.parent.mkdir(exist_ok=True)
    OUT.write_text(json.dumps(locations, indent=2))
    return locations


if __name__ == "__main__":
    locs = scrape()
    print(f"Scraped {len(locs)} communities -> {OUT}")
