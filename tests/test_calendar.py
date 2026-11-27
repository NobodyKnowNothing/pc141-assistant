"""Finding the Academic Calendar's pages by their titles, in the edition that covers today."""
import json
from datetime import date

from indexer.calendar import calendar_pages
from rag import Corpus

from .conftest import CAL, CALENDAR_HTML, EXAMS_URL, LOOKUP, PAGES, REGS, Fetcher, FakeModels, run

DATES = [
    {"id": "dates-fall", "title": "Dates: Fall Term {start}", "calendar": ["All Dates", "Fall Term {start} - 12-week courses"]},
    {"id": "dates-winter", "title": "Dates: Winter Term {end}", "calendar": ["All Dates", "Winter Term {end} - 12-week courses"]},
]


def look_up(today, pages=DATES, saved=None, refresh=False, fetch=None):
    warnings = []
    calendar, out = calendar_pages(pages, saved, today, refresh, fetch or Fetcher(CALENDAR_HTML), warnings)
    return calendar, {p["id"]: p for p in out}, warnings


def test_the_edition_covering_today_is_used_not_next_years_published_early():
    calendar, pages, warnings = look_up(date(2026, 11, 20))
    assert (calendar["year"], calendar["ends"], calendar["url"]) == ("2026/27", "2027-08-31", f"{CAL}index_old.php?cal=1&y=93")
    assert pages["dates-fall"] == {"id": "dates-fall", "title": "Dates: Fall Term 2026", "publisher": "Undergraduate Academic Calendar 2026/27", "url": f"{CAL}dates.php?cal=1&t=462&y=93"}
    assert pages["dates-winter"]["title"] == "Dates: Winter Term 2027" and pages["dates-winter"]["url"] == f"{CAL}dates.php?cal=1&t=463&y=93"
    assert warnings == []


def test_september_switches_to_the_new_edition_and_its_new_links():
    assert look_up(date(2027, 8, 31))[0]["year"] == "2026/27"
    calendar, pages, _ = look_up(date(2027, 9, 1))
    assert calendar["year"] == "2027/28" and calendar["ends"] == "2028-08-31"
    assert pages["dates-fall"]["title"] == "Dates: Fall Term 2027" and pages["dates-fall"]["url"] == f"{CAL}dates.php?cal=1&t=470&y=95"


def test_without_a_new_edition_by_september_the_old_one_stays():
    html = dict(CALENDAR_HTML)
    html[CAL] = html[CAL].split("<h2>2026/2027")[1]
    calendar, pages, warnings = look_up(date(2027, 9, 2), fetch=Fetcher(html))
    assert calendar["year"] == "2026/27" and pages["dates-fall"]["url"] == f"{CAL}dates.php?cal=1&t=462&y=93" and warnings == []


def test_same_titled_links_into_another_calendar_or_edition_are_ignored():
    # The fixture's front pages also link "University Undergraduate Regulations" to the Graduate Calendar.
    _, pages, _ = look_up(date(2026, 11, 20), pages=PAGES)
    assert pages["exams"]["url"] == EXAMS_URL


def test_the_lookup_is_reused_within_a_term_and_redone_when_needed():
    saved, _, _ = look_up(date(2026, 9, 2))
    fetch = Fetcher(CALENDAR_HTML)
    calendar, pages, _ = look_up(date(2026, 12, 31), saved=saved, fetch=fetch)
    assert fetch.fetched == [] and calendar == saved and pages["dates-fall"]["url"] == f"{CAL}dates.php?cal=1&t=462&y=93"
    for kw in [{"today": date(2027, 1, 2)}, {"today": date(2026, 12, 31), "refresh": True}, {"today": date(2026, 12, 31), "pages": [dict(DATES[0], calendar=["All Dates", "Fall Term {start} - 6-week courses"])]}]:
        fetch = Fetcher(CALENDAR_HTML)
        look_up(**{"saved": saved, "fetch": fetch, **kw})
        assert fetch.fetched, kw


def test_an_unreachable_calendar_keeps_the_saved_links():
    saved, _, _ = look_up(date(2026, 9, 2))
    calendar, pages, warnings = look_up(date(2027, 1, 2), saved=saved, fetch=Fetcher({}))
    assert calendar == saved and pages["dates-fall"]["url"] == f"{CAL}dates.php?cal=1&t=462&y=93"
    assert len(warnings) == 1 and "couldn't be looked up" in warnings[0] and "2026-09-02" in warnings[0]


def test_a_title_that_disappears_keeps_the_pages_previous_copy(tmp_path, course_files, built):
    from indexer.build import build

    files, _ = course_files
    _, _, store = built
    html = {**Fetcher().html, LOOKUP[2]: Fetcher().html[LOOKUP[2]].replace(">Examinations<", ">Exams<")}
    m = run(build(FakeModels(), store, out_dir=tmp_path / "index", files_dir=files, today=date(2027, 1, 2), fetch=Fetcher(html), pages=PAGES))
    [warning] = [w for w in m["warnings"] if "exams" in w]
    assert 'no links titled "Examinations"' in warning and "copy from 2026-11-20 is still used" in warning
    assert "deferred exam within five days" in json.dumps(Corpus(tmp_path / "index").chunks)
    assert "exams" not in m["calendar"]["pages"]  # so the next build looks it up again


def test_the_first_build_records_the_calendar_in_the_manifest(built):
    m = Corpus(built[0]).manifest
    assert m["calendar"] == {"year": "2026/27", "ends": "2027-08-31", "url": f"{CAL}index_old.php?cal=1&y=93", "checked": "2026-11-20", "pages": {"exams": {"nav": [REGS, "Examinations"], "url": EXAMS_URL}}}
    assert [p["url"] for p in m["laurier"]][0] == EXAMS_URL
    assert {c["publisher"] for c in Corpus(built[0]).chunks if c["id"].startswith("exams#")} == {"Undergraduate Academic Calendar 2026/27"}
