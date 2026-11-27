"""app.py, the local server: who a request counts against."""
from types import SimpleNamespace

import app


def request(host, forwarded=None):
    return SimpleNamespace(client=SimpleNamespace(host=host), headers={"x-forwarded-for": forwarded} if forwarded else {})


def context(req):
    server = SimpleNamespace(corpus=None, models=None, db=None, own=None, github=None)
    return app.Server.context(server, req)


def test_a_visitor_behind_the_proxy_is_counted_by_the_address_the_proxy_saw():
    c = context(request("127.0.0.1", "203.0.113.9"))
    assert c.ip == "203.0.113.9" and not c.exempt
    # A visitor can send their own X-Forwarded-For; the proxy appends the real address after it.
    for forged in ["1.1.1.1", "2.2.2.2, 3.3.3.3"]:
        assert context(request("127.0.0.1", f"{forged}, 203.0.113.9")).ip == "203.0.113.9"


def test_only_this_machine_itself_is_exempt():
    assert context(request("127.0.0.1")).exempt and context(request("::1")).exempt
    c = context(request("198.51.100.7"))
    assert c.ip == "198.51.100.7" and not c.exempt
