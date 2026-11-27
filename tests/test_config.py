"""Settings that live in two places must agree, so a change in one can't silently break the other."""
import json
import re
from datetime import date

import config

from .conftest import ROOT


def wrangler():
    text = (ROOT / "cloudflare" / "wrangler.jsonc").read_text(encoding="utf-8")
    return json.loads(re.sub(r"^\s*//.*$", "", text, flags=re.M))


def test_the_worker_uses_the_kv_namespace_and_database_in_config():
    w = wrangler()
    assert w["kv_namespaces"][0]["id"] == config.KV_NAMESPACE_ID
    assert w["d1_databases"][0]["database_id"] == config.D1_DATABASE_ID


def test_the_site_calls_the_worker_in_config():
    assert f'"{config.WORKER_URL}"' in (ROOT / "frontend" / "config.js").read_text(encoding="utf-8")
    assert config.WORKER_URL.startswith(f"https://{wrangler()['name']}.")


def test_the_worker_bundle_lists_files_that_exist():
    import importlib.util

    spec = importlib.util.spec_from_file_location("cf_build", ROOT / "cloudflare" / "build.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert all((ROOT / item).exists() for item in build.CODE)


def test_laurier_pages_have_unique_ids_and_https_links_or_calendar_titles():
    ids = [p["id"] for p in config.LAURIER_PAGES]
    assert len(ids) == len(set(ids))
    for p in config.LAURIER_PAGES:
        if "calendar" in p:  # looked up in the edition covering today, which sets the url and publisher
            assert "url" not in p and "publisher" not in p and p["title"] and all(isinstance(t, str) and t for t in p["calendar"]), p["id"]
            p["title"].format(start=2026, end=2027), [t.format(start=2026, end=2027) for t in p["calendar"]]
        else:
            assert p["url"].startswith("https://") and p["publisher"], p["id"]


def test_term_starts():
    assert config.term_start(date(2026, 11, 20)) == date(2026, 9, 1)
    assert config.term_start(date(2027, 1, 1)) == date(2027, 1, 1)
    assert config.term_start(date(2027, 4, 30)) == date(2027, 1, 1)
    assert config.term_start(date(2027, 5, 1)) == date(2027, 5, 1)
