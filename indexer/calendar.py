"""Finding the Academic Calendar pages of the edition that covers today.

Each year's edition of the Undergraduate Calendar gives every page new ids (`y=`, `s=`, `sp=` and
`t=` in its links), but keeps the pages' titles. So config.py names a Calendar page by the titles of
the links that lead to it, and the build looks the links up:

1. The Calendar's home page lists its editions ("2026/2027 Undergraduate Calendar"). An edition
   runs from September 1 to August 31, and the one used is the latest that has started. So a new
   edition published in the spring waits until September, and if it isn't out by September the
   previous one stays (the status page then says it has ended, and the daily build tries again).
2. From the edition's front page, a page is found by following links by their exact text, such as
   "University Undergraduate Regulations", then "Examinations". In titles, {start} and {end} are
   the edition's years: "Fall Term {start} - 12-week courses" is "Fall Term 2026 - 12-week courses"
   in 2026/2027.

The links found are saved in the manifest, and looked up again once a term, when the edition has
ended, when a page's titles in config.py change, or with --refresh-laurier.
"""
import re
from datetime import date
from urllib.parse import parse_qs, urljoin, urlparse

from bs4 import BeautifulSoup

import config

from .web_sections import squash

EDITION = re.compile(r"(\d{4})/(\d{4}) Undergraduate Calendar")


def links(html, base):
    """[(text, absolute url)] for every link on the page."""
    soup = BeautifulSoup(html, "html.parser")
    return [(squash(a.get_text(" ")), urljoin(base, a["href"])) for a in soup.find_all("a", href=True)]


def editions(html, base):
    """[{"start": 2026, "url": ...}] for each Undergraduate Calendar listed on the home page."""
    out = {}
    for text, url in links(html, base):
        if (m := EDITION.fullmatch(text)) and int(m.group(2)) == int(m.group(1)) + 1:
            out[int(m.group(1))] = url
    return [{"start": start, "url": url} for start, url in out.items()]


def pick_edition(found, today):
    """The latest edition that has started by today, or None."""
    return max((e for e in found if date(e["start"], 9, 1) <= today), key=lambda e: e["start"], default=None)


def edition_of(url):
    """The query values that say which Calendar and edition a link belongs to: {"cal": "1", "y": "93"}."""
    query = parse_qs(urlparse(url).query)
    return {k: query.get(k, [""])[0] for k in ("cal", "y")}


def follow(html, base, title, edition_url):
    """The link titled `title` on the page, which must stay in the edition (Laurier's site sends an
    id from another edition to a different Calendar instead of failing)."""
    urls = {url for text, url in links(html, base) if text == title and edition_of(url) == edition_of(edition_url)}
    if len(urls) != 1:
        raise RuntimeError(f'{"no" if not urls else len(urls)} links titled "{title}" on {base}')
    return urls.pop()


def fill(text, start):
    return text.format(start=start, end=start + 1)


def look_up(pages, today, fetch):
    """The edition covering today and the link to each page: {"year", "ends", "url", "checked",
    "pages": {id: {"nav", "url"}}}. A page whose titles aren't found is left out of "pages" and
    its error is returned: (calendar, {id: error})."""
    home = config.CALENDAR_HOME
    edition = pick_edition(editions(fetch(home), home), today)
    if not edition:
        raise RuntimeError(f"{home} lists no Undergraduate Calendar that has started")
    start, seen = edition["start"], {}
    found, errors = {}, {}
    for page in pages:
        url = edition["url"]
        try:
            for title in page["calendar"]:
                if url not in seen:
                    seen[url] = fetch(url)
                url = follow(seen[url], url, fill(title, start), edition["url"])
        except Exception as e:
            errors[page["id"]] = str(e)
        else:
            found[page["id"]] = {"nav": page["calendar"], "url": url}
    calendar = {"year": f"{start}/{str(start + 1)[2:]}", "ends": date(start + 1, 8, 31).isoformat(), "url": edition["url"], "checked": today.isoformat(), "pages": found}
    return calendar, errors


def calendar_pages(pages, saved, today, refresh, fetch, warnings):
    """(calendar, pages): the Calendar to record in the manifest, and `pages` with each Calendar
    page (one with a "calendar" list of link titles) given its url, title and publisher. A page
    that couldn't be looked up gets an "error" instead of a url, and keeps its previous copy."""
    wanted = [p for p in pages if "calendar" in p]
    if not wanted:
        return saved, pages
    saved = saved if saved and "pages" in saved else None  # indexes from before the lookup saved no links
    errors = {}
    fresh = (
        saved
        and not refresh
        and date.fromisoformat(saved["checked"]) >= config.term_start(today)
        and today <= date.fromisoformat(saved["ends"])
        and all(saved["pages"].get(p["id"], {}).get("nav") == p["calendar"] for p in wanted)
    )
    if not fresh:
        try:
            saved, errors = look_up(wanted, today, fetch)
        except Exception as e:
            when = f"; its pages keep the links found on {saved['checked']}" if saved else ""
            warnings.append(f"The Academic Calendar's pages couldn't be looked up ({e}){when}.")
    start = int(saved["year"][:4]) if saved else None
    out = []
    for page in pages:
        if "calendar" not in page:
            out.append(page)
            continue
        page = {k: v for k, v in page.items() if k != "calendar"}
        link = (saved or {}).get("pages", {}).get(page["id"])
        if link:
            page.update(url=link["url"], title=fill(page["title"], start), publisher=f"Undergraduate Academic Calendar {saved['year']}")
        else:
            page["error"] = errors.get(page["id"], "the Academic Calendar couldn't be looked up")
        out.append(page)
    return saved, out
