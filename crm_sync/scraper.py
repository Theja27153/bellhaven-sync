"""Scrapes the communities from the Bellhaven website.

Findlay is linked from the home page but is not in the directory, so both are crawled.
"""

import re
from dataclasses import asdict, dataclass

import httpx
from bs4 import BeautifulSoup

from .http import get_with_retry

_LINK = re.compile(r"^/communities/([a-z0-9-]+)$")
_LISTED = re.compile(r"(\d+)\s+communities listed")
_CITY_LINE = re.compile(r"^(?P<city>.+),\s*(?P<state>[A-Z]{2})\s+(?P<zip>\d{5})(?:-\d{4})?$")
_MAX_PAGES = 100


class ScrapeError(RuntimeError):
    pass


@dataclass(frozen=True)
class Location:
    slug: str
    url: str
    name: str
    street: str
    city: str
    state: str
    zip: str
    care_offerings: tuple[str, ...]
    administrator: str
    phone: str
    in_directory: bool

    def as_dict(self) -> dict:
        return asdict(self)


@dataclass(frozen=True)
class Site:
    locations: tuple[Location, ...]
    about_text: str


def _links(soup: BeautifulSoup) -> list[str]:
    slugs = (_LINK.match(a["href"]) for a in soup.select("a[href]"))
    return list(dict.fromkeys(m.group(1) for m in slugs if m))


def parse_detail(html: str, slug: str, url: str, in_directory: bool) -> Location:
    soup = BeautifulSoup(html, "html.parser")
    heading = soup.find("h1")
    fields = {
        dt.get_text(strip=True).lower(): dt.find_next_sibling("dd")
        for dt in soup.select("dl.detail dt")
    }

    def text(label: str) -> str:
        node = fields.get(label)
        return node.get_text(" ", strip=True) if node else ""

    address = fields.get("address")
    lines = [line.strip() for line in address.get_text("\n").split("\n") if line.strip()] if address else []
    city_line = _CITY_LINE.match(lines[-1]) if len(lines) >= 2 else None
    care_node = fields.get("care offerings")
    care = tuple(b.get_text(strip=True) for b in care_node.select(".badge")) if care_node else ()

    if not heading or not city_line or not care:
        raise ScrapeError(f"{url} is missing a name, a full address or care offerings")

    return Location(
        slug=slug,
        url=url,
        name=heading.get_text(strip=True),
        street=", ".join(lines[:-1]),
        city=city_line["city"],
        state=city_line["state"],
        zip=city_line["zip"],
        care_offerings=care,
        administrator=text("administrator"),
        phone=text("phone"),
        in_directory=in_directory,
    )


def scrape(base_url: str, client: httpx.Client) -> Site:
    def page(path: str) -> str:
        return get_with_retry(client, f"{base_url}{path}").text

    listed: list[str] = []
    stated_total = None
    for number in range(1, _MAX_PAGES + 1):
        html = page(f"/communities?page={number}")
        soup = BeautifulSoup(html, "html.parser")
        listed += [slug for slug in _links(soup) if slug not in listed]
        if found := _LISTED.search(soup.get_text(" ")):
            stated_total = int(found.group(1))
        if not any("Next" in a.get_text() for a in soup.select(".pager a")):
            break

    # If we missed some, stop. Otherwise they would be flagged as gone from the site.
    if stated_total is None or len(listed) != stated_total:
        raise ScrapeError(f"Directory says {stated_total} communities but {len(listed)} were found")

    featured = [s for s in _links(BeautifulSoup(page("/"), "html.parser")) if s not in listed]
    locations = []
    for slug in listed + featured:
        path = f"/communities/{slug}"
        locations.append(parse_detail(page(path), slug, f"{base_url}{path}", slug in listed))

    about = BeautifulSoup(page("/about"), "html.parser")
    about_text = " ".join(p.get_text(" ", strip=True) for p in about.select(".wrap p"))
    return Site(tuple(locations), about_text)
