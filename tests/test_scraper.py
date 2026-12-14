import pytest

from crm_sync.scraper import ScrapeError, parse_detail, scrape

from .conftest import URL
from .fake_server import FIXTURES


def test_finds_every_community_including_the_one_missing_from_the_directory(world):
    site = scrape(URL, world.http)
    assert len(site.locations) == 35
    hidden = [loc for loc in site.locations if not loc.in_directory]
    assert [loc.name for loc in hidden] == ["Bellhaven Meadows of Findlay"]
    assert (hidden[0].street, hidden[0].city, hidden[0].state, hidden[0].zip) == ("1800 N Blanchard St", "Findlay", "OH", "45840")
    assert hidden[0].care_offerings == ("Assisted Living", "Memory Support")


def test_short_directory_stops_the_run(world, monkeypatch):
    import crm_sync.scraper as scraper
    monkeypatch.setattr(scraper, "_MAX_PAGES", 2)
    with pytest.raises(ScrapeError, match="34 communities but 32"):
        scrape(URL, world.http)


def test_incomplete_page_is_an_error():
    html = (FIXTURES / "site" / "community_amberly-manor.html").read_text().replace("Hudson, OH 44236", "")
    with pytest.raises(ScrapeError, match="full address"):
        parse_detail(html, "amberly-manor", "/communities/amberly-manor", True)
