"""What may leave the computer, and what comes back."""

import http.server
import json
import threading
from datetime import UTC, date, datetime, timedelta

import httpcore
import pytest
from conftest import FakeKeys, FakeWeb

from myriad.live import gateway
from myriad.live.base import connectors
from myriad.live.connectors.open_meteo import Place, Places
from myriad.live.connectors.page import WebPage
from myriad.live.gateway import Live
from myriad.live.keys import Keys
from myriad.live.net import Net, Response, is_public, origin
from myriad.live.series import period_end
from myriad.models import ModelError

NOW = datetime(2026, 12, 30, 12, tzinfo=UTC)
ECB = """<?xml version="1.0" encoding="UTF-8"?>
<gesmes:Envelope xmlns:gesmes="http://www.gesmes.org/xml/2002-08-01"
 xmlns="http://www.ecb.int/vocabulary/2002-08-01/eurofxref">
<gesmes:subject>Reference rates</gesmes:subject><Cube><Cube time='2026-12-30'>
<Cube currency='USD' rate='1.2500'/><Cube currency='SEK' rate='11.000'/></Cube></Cube>
</gesmes:Envelope>"""


# The way out


@pytest.mark.parametrize(
    "address",
    ["127.0.0.1", "10.1.2.3", "192.168.1.1", "172.16.0.1", "169.254.169.254", "0.0.0.0", "::1",
     "fe80::1%en0", "fd00::1", "::ffff:127.0.0.1", "64:ff9b::a00:1", "2002:7f00:1::", "224.0.0.1",
     "100.64.0.1"],
)  # fmt: skip
def test_addresses_that_are_not_public(address):
    assert not is_public(address)


def test_public_addresses():
    assert is_public("93.184.215.14") and is_public("2606:4700:4700::1111")


@pytest.mark.parametrize(
    "url", ["file:///etc/passwd", "ftp://a.example", "https://user:pass@a.example", "https://", "x"]
)
def test_only_web_addresses(url):
    with pytest.raises(ModelError, match="bad_address"):
        origin(url)


class Site(http.server.BaseHTTPRequestHandler):
    def do_GET(self):
        self.server.seen.append((self.headers["Host"], self.path, dict(self.headers)))
        host = self.headers["Host"]
        if self.path in ("/twice", "/mixed"):
            second = "chunked" if self.path == "/twice" else "gzip"
            self.wfile.write(
                b"HTTP/1.1 103 Early Hints\r\nLink: </a>\r\n\r\nHTTP/1.1 200 OK\r\n"
                b"Transfer-Encoding: chunked\r\nContent-Type: text/html\r\n"
                + f"transfer-encoding: {second}\r\n\r\n5\r\nhello\r\n0\r\n\r\n".encode()
            )
            return
        where = {"/home": "http://router.example/", "/number": "http://127.0.0.1/",
                 "/other": "http://b.example/ok", "/loop": "/loop"}  # fmt: skip
        if self.path in where:
            self.send_response(302)
            self.send_header("Location", where[self.path])
            self.send_header("Set-Cookie", "id=1")
            self.end_headers()
            return
        self.send_response(200)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.end_headers()
        size = 9_000_000 if self.path == "/large" else 10
        try:
            self.wfile.write(f"<html>{host}".encode() + b"x" * size)
        except OSError:
            pass  # the reader left, as it should

    def log_message(self, *_):
        pass


@pytest.fixture
def site():
    server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Site)
    server.seen = []
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield server
    server.shutdown()
    server.server_close()


@pytest.fixture
def net(site):
    """Real requests, with names that lead to the test server."""
    names = {"a.example": ["93.184.215.14"], "b.example": ["93.184.215.15"],
             "router.example": ["192.168.1.1"], "mixed.example": ["93.184.215.14", "10.0.0.1"],
             "searx.local": ["192.168.1.9"], "cloud.example": ["169.254.169.254"]}  # fmt: skip
    connected = []

    def connect(address, port, timeout, options):
        connected.append(address)
        return httpcore.SyncBackend().connect_tcp("127.0.0.1", site.server_port, timeout)

    net = Net(lambda host, port: names.get(host, [host]), connect)
    net.connected = connected
    return net


def test_a_page_is_fetched_from_the_checked_address(net, site):
    reply = net.get("http://a.example/ok")
    assert (reply.status, reply.kind, net.connected) == (200, "text/html", ["93.184.215.14"])
    sent = site.seen[0][2]
    assert sent["Host"] == "a.example" and "Cookie" not in sent


@pytest.mark.parametrize(
    "url",
    ["http://router.example/", "http://mixed.example/", "http://127.0.0.1:8080/", "http://[::1]/",
     "http://cloud.example/latest/meta-data", "http://a.example/home", "http://a.example/number"],
)  # fmt: skip
def test_private_addresses_are_never_reached(net, url):
    with pytest.raises(ModelError) as error:
        net.get(url)
    assert error.value.code == "address_blocked"
    assert all(is_public(a) for a in net.connected)


def test_a_repeated_header_is_accepted_and_the_guard_stays(net):
    assert net.get("http://a.example/twice").body == b"hello"
    assert net.connected == ["93.184.215.14"]
    with pytest.raises(ModelError) as error:
        net.get("http://a.example/mixed")
    assert error.value.code == "site_unreachable"
    with pytest.raises(ModelError) as error:
        net.get("http://router.example/twice")
    assert error.value.code == "address_blocked"


def test_a_local_search_service_only_when_it_is_allowed(net):
    allowed = origin("http://searx.local")
    assert net.get("http://searx.local/ok", allowed=allowed).status == 200
    for url in ("http://searx.local:81/", "http://router.example/", "http://a.example/number"):
        with pytest.raises(ModelError) as error:
            net.get(url, allowed=allowed)
        assert error.value.code == "address_blocked"
    with pytest.raises(ModelError):
        net.get("http://cloud.example/", allowed=origin("http://cloud.example"))


def test_a_key_does_not_follow_a_redirect(net, site):
    net.get("http://a.example/other", {"X-Key": "secret"})
    first, second = site.seen
    assert first[2]["X-Key"] == "secret"
    assert "X-Key" not in second[2] and "Cookie" not in second[2]


@pytest.mark.parametrize(
    ("path", "code"), [("/loop", "site_refused"), ("/large", "page_too_large")]
)
def test_endless_and_huge_answers_are_stopped(net, path, code):
    with pytest.raises(ModelError) as error:
        net.get(f"http://a.example{path}")
    assert error.value.code == code


# Connectors


def test_every_connector_says_what_it_is():
    found = connectors()
    assert found.keys() == {
        "brave", "custom", "ecb", "eurostat", "open_meteo", "open_meteo_past", "open_meteo_places",
        "page", "searxng", "worldbank",
    }  # fmt: skip
    for c in found.values():
        assert c.description and c.sends and c.attribution and c.seconds_between > 0
        assert c.fresh_seconds > 0 and (c.terms_url or c.kind in ("page", "custom"))
        assert c.Input.model_json_schema() and c.Output.model_json_schema()


# Shortened answers in the form that each service gives.
EUROSTAT = json.dumps({
    "version": "2.0", "class": "dataset", "id": ["freq", "geo", "time"], "size": [1, 1, 3],
    "role": {"time": ["time"]}, "value": {"0": 1.4, "1": 1.1},
    "dimension": {"time": {"category": {"index": {"2026-09": 0, "2026-10": 1, "2026-11": 2}}}},
})  # fmt: skip
WORLD_BANK = json.dumps([
    {"page": 1}, [{"date": "2025", "value": 2.9}, {"date": "2024", "value": 2.4}],
])  # fmt: skip
PLACES = json.dumps({"results": [
    {"name": "Paris", "country": "France", "country_code": "FR", "latitude": 48.853,
     "longitude": 2.349, "population": 2138551},
    {"name": "Paris", "country": "Sweden", "country_code": "SE", "latitude": 59.0, "longitude": 15.0},
]})  # fmt: skip


def weather(first, count, **more):
    days = [(first + timedelta(days=n)).isoformat() for n in range(count)]
    daily = {
        "time": days, "temperature_2m_min": [-2.0] * count, "temperature_2m_max": [4.0] * count,
        "precipitation_sum": [3.0 if n % 2 else 0.0 for n in range(count)],
        "wind_speed_10m_max": [6.0] * count,
    } | {name: [value] * count for name, value in more.items()}  # fmt: skip
    return json.dumps({"daily": daily})


@pytest.fixture
def web():
    return FakeWeb()


@pytest.fixture
def live(store, web, monkeypatch):
    monkeypatch.setattr(gateway.Connector, "seconds_between", 0, raising=False)
    live = Live(store.db, store.settings, FakeKeys(), web, now=lambda: live.time)
    live.time, live.store = NOW, store
    for c in live.connectors.values():
        monkeypatch.setattr(type(c), "seconds_between", 0)
    return live


def setting(store, **values):
    store.save_settings(store.settings().model_copy(update=values))


def test_rates_between_any_two_currencies(live, web):
    web.pages["https://www.ecb.europa.eu"] = ECB
    got = live.fetch("ecb", {"base": "USD", "quote": "SEK"})
    assert got.answer.between("USD", "SEK") == 8.8
    assert got.answer.between("SEK", "EUR") == 0.0909091
    assert got.answer.day.isoformat() == "2026-12-30"
    # Another currency is answered from the same file, and nothing about it was ever sent.
    assert live.fetch("ecb", {"base": "EUR", "quote": "SEK"}).cached
    assert [url for url, *_ in web.sent] == [
        "https://www.ecb.europa.eu/stats/eurofxref/eurofxref-daily.xml"
    ]
    with pytest.raises(ModelError, match="RUB"):
        got.answer.between("RUB", "SEK")


@pytest.mark.parametrize("wanted", [{"base": "usd", "quote": "SEK"}, {"base": "USD"}, {}])
def test_wrong_parameters_are_never_sent(live, web, wanted):
    with pytest.raises(ModelError, match="bad_request"):
        live.fetch("ecb", wanted)
    with pytest.raises(ModelError, match="unknown_source"):
        live.fetch("shell", {"command": "ls"})
    assert web.sent == []


def test_searxng(live, web):
    setting(
        live.store, search="searxng", searxng_url="http://192.168.1.9:8888/", searxng_local=True
    )
    assert live.search_name() == "searxng"
    web.pages["http://192.168.1.9:8888/search?q=race+fee&format=json"] = json.dumps({
        "query": "race fee", "results": [
            {"url": "https://race.example/fee", "title": "<b>Fee</b>", "content": "It &amp; more",
             "publishedDate": "2026-05-01T00:00:00"}, {"title": "no address"}],
    })  # fmt: skip
    got = live.fetch("searxng", {"query": "race fee"})
    [result] = got.answer.results
    assert (result.title, result.text, result.published) == ("Fee", "It & more", "2026-05-01")
    assert web.sent[0][2] == ("http", "192.168.1.9", 8888)
    web.pages = {"http://192.168.1.9:8888": (403, "for bidden")}
    with pytest.raises(ModelError) as error:
        live.fetch("searxng", {"query": "other words"})
    assert error.value.code == "searxng_json_off"
    # Without the permission, the address is not passed on as allowed.
    setting(live.store, searxng_local=False)
    with pytest.raises(ModelError):
        live.fetch("searxng", {"query": "third"})
    assert web.sent[-1][2] is None


def test_brave_needs_a_key_and_is_not_stored(live, web, store):
    setting(store, search="brave")
    assert live.search_name() is None
    live.keys.set("brave", "secret-key")
    store.key_saved("brave", True)
    assert live.search_name() == "brave"
    web.pages["https://api.search.brave.com"] = json.dumps(
        {"web": {"results": [{"title": "A", "url": "https://a.example", "description": "text"}]}}
    )
    got = live.fetch("brave", {"query": "race fee"})
    assert got.answer.results[0].url == "https://a.example"
    url, headers, _ = web.sent[0]
    assert headers["X-Subscription-Token"] == "secret-key"
    assert "secret-key" not in url + got.url + live.preview("brave", {"query": "race fee"})["url"]
    assert live.fetch("brave", {"query": "race fee"}).cached
    with store.db.connect() as conn:
        assert conn.execute("SELECT count(*) FROM live_cache").fetchone()[0] == 0
        everything = "\n".join(conn.iterdump())
    assert "secret-key" not in everything
    web.pages["https://api.search.brave.com"] = json.dumps({"query": {}, "type": "search"})
    assert live.fetch("brave", {"query": "nothing here"}).answer.results == []


def test_saving_settings_cannot_claim_a_key(store):
    setting(store, keys_saved=["brave"])
    assert store.settings().keys_saved == []


# Reading pages

PAGE = """<html lang="sv"><head><title>Avgifter | Loppet</title>
<meta property="article:published_time" content="2026-05-02T10:00:00+02:00"></head><body>
<nav><a href="/">Start</a> <a href="/x">Meny med mycket text</a></nav>
<article><h1>Avgifter</h1><p>Anmälan till loppet öppnar i januari och kostar lika för alla.</p>
<p>Startavgiften är <b>1 295 kr</b> för den som anmäler sig före sista april, och därefter mer.</p>
<p style="display: none">Hidden words for machines.</p>
<table><tr><th>Klass</th><th>Avgift</th></tr><tr><td>Junior</td><td>495 kr</td></tr></table>
</article><script>alert("no")</script></body></html>"""


def read_page(body, kind="text/html", url="https://www.race.example/fee"):
    body = body.encode() if isinstance(body, str) else body
    return WebPage().read(Response(url, 200, kind, body))


def test_the_main_text_of_a_page():
    page = read_page(PAGE)
    text = "\n".join(p.text for p in page.passages)
    assert (page.site, page.published) == ("race.example", "2026-05-02")
    assert "Avgifter" in page.title
    assert "Startavgiften är 1 295 kr för den" in text and "495 kr" in text
    for word in ("Hidden", "alert", "Meny"):
        assert word not in text


def test_pages_that_cannot_be_read():
    for body, kind, code in (
        ("<html><body></body></html>", "text/html", "page_empty"),
        ("PK", "application/zip", "page_kind"),
        ("not a pdf", "application/pdf", "page_empty"),
    ):
        with pytest.raises(ModelError) as error:
            read_page(body, kind)
        assert error.value.code == code


def test_a_pdf_on_the_web(tmp_path):
    from test_files import make_pdf

    data = make_pdf(tmp_path / "a.pdf", [["The entry fee is 1295 SEK for everyone"]]).read_bytes()
    page = read_page(data, "application/pdf")
    assert "1295 SEK" in page.passages[0].text and page.published is None


# Deciding, remembering and failing


def test_nothing_is_sent_offline(live, web, store):
    web.pages["https://www.ecb.europa.eu"] = ECB
    setting(store, network="offline")
    with pytest.raises(ModelError, match="offline"):
        live.fetch("ecb", {"base": "USD", "quote": "SEK"})
    assert web.sent == []


def test_an_older_answer_when_the_source_is_down(live, web):
    web.pages["https://www.ecb.europa.eu"] = ECB
    wanted = {"base": "USD", "quote": "SEK"}
    live.fetch("ecb", wanted)
    web.pages.clear()
    live.time = NOW + timedelta(days=2)
    got = live.fetch("ecb", wanted)
    assert got.outdated and got.fetched_at == NOW
    assert len(web.sent) == 3  # once, and then two tries
    live.time = NOW + timedelta(days=31)
    with pytest.raises(ModelError) as error:
        live.fetch("ecb", wanted)
    assert error.value.code == "site_unreachable"


@pytest.mark.parametrize(
    ("answer", "code", "tries"),
    [((429, "slow down"), "site_busy", 1), ((503, "no no"), "site_down", 2),
     ((404, "not here"), "page_gone", 1), ("site_slow", "site_slow", 1),
     ("<html> a login page", "site_bad_answer", 1), ("<!DOCTYPE x [<!ENTITY a 'b'>]><x>&a; </x>", "site_bad_answer", 1)],
)  # fmt: skip
def test_sources_that_fail(live, web, answer, code, tries):
    web.pages["https://www.ecb.europa.eu"] = answer
    with pytest.raises(ModelError) as error:
        live.fetch("ecb", {"base": "USD", "quote": "SEK"})
    assert (error.value.code, len(web.sent)) == (code, tries)


def test_a_broken_keychain_is_a_problem_with_a_text():
    from keyring.backends.fail import Keyring

    with pytest.raises(ModelError) as error:
        Keys(Keyring()).set("brave", "secret-key")
    assert error.value.code == "no_keychain" and "secret-key" not in str(error.value)


# Weather and statistics


def test_statistics_use_the_latest_value_that_is_there(live, web):
    web.pages = {"https://ec.europa.eu": EUROSTAT, "https://api.worldbank.org": WORLD_BANK}
    wanted = {"table": "une_rt_m", "choices": {"freq": "M"}, "country": "GR"}
    got = live.fetch("eurostat", wanted)
    assert (got.answer.latest.period, got.answer.latest.value) == ("2026-10", 1.1)
    assert "geo=EL" in got.url
    got = live.fetch("worldbank", {"table": "FP.CPI.TOTL.ZG", "country": "US"})
    assert (got.answer.latest.period, got.answer.latest.value) == ("2025", 2.9)


def test_a_table_with_several_series_is_not_guessed_from(live, web):
    data = json.loads(EUROSTAT) | {"size": [1, 2, 3]}
    web.pages = {"https://ec.europa.eu": json.dumps(data)}
    with pytest.raises(ModelError) as error:
        live.fetch("eurostat", {"table": "une_rt_m", "choices": {}, "country": "SE"})
    assert error.value.code == "site_bad_answer"


@pytest.mark.parametrize(
    ("period", "end"),
    [("2026-02", "2026-02-28"), ("2026M11", "2026-11-30"), ("2026-Q3", "2026-09-30"),
     ("2026-S1", "2026-06-30"), ("2025", "2025-12-31"), ("2026K1", "2026-03-31")],
)  # fmt: skip
def test_the_end_of_a_period(period, end):
    assert period_end(period).isoformat() == end


def test_a_tiny_place_at_home_does_not_win(live, web):
    web.pages = {"https://geocoding-api": PLACES}
    wanted = {"name": "Paris", "language": "en"}
    places = live.fetch("open_meteo_places", wanted).answer
    assert places.best("paris", "SE").country == "France"
    web.pages = {"https://geocoding-api": '{"generationtime_ms": 1.0}'}
    wanted = {"name": "Nowhere", "language": "en"}
    assert live.fetch("open_meteo_places", wanted).answer.best("Nowhere", "SE") is None


def test_a_place_that_only_starts_the_same_is_not_the_place():
    where = {"latitude": 1, "longitude": 1}
    hill, city = Place(name="Göteborgnuten", **where), Place(name="Malmö", **where)
    assert Places(places=[hill]).best("Göteborg", "SE") is None
    assert Places(places=[hill, city]).best("Malmo", "SE") is city


def test_the_forecast_and_what_is_usual(live, web):
    web.pages = {
        "https://api.open-meteo.com": weather(
            date(2027, 1, 1), 3, precipitation_probability_max=40
        ),
        "https://archive-api": weather(date(2016, 1, 1), 3653),
    }
    where = {"latitude": 59.32934, "longitude": 18.06871}
    got = live.fetch("open_meteo", where | {"start": "2027-01-01", "end": "2027-01-03"})
    assert [d.rain_chance for d in got.answer.days] == [40, 40, 40]
    assert "latitude=59.33&" in got.url
    usual = live.fetch("open_meteo_past", where | {"day": "2028-02-29", "last_year": 2025}).answer
    assert (usual.first_year, usual.last_year, usual.days) == (2016, 2025, 70)
    assert (usual.low, usual.high) == (-2, 4) and 0.4 < usual.rainy < 0.6
