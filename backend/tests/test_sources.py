"""Weather, statistics, the user's own sources, and watched values."""

import json
from datetime import date, timedelta

import pytest
from test_live import ECB, EUROSTAT, PLACES, weather
from test_online import asked, choose, online, use  # noqa: F401
from test_pipeline import PARSED, PLAN, STEP, TODAY, case  # noqa: F401

from myriad.config.countries import EUROPE
from myriad.db.store import CustomSource
from myriad.live.connectors import open_meteo
from myriad.live.connectors.custom import Custom
from myriad.live.connectors.eurostat import Eurostat
from myriad.live.connectors.open_meteo import OpenMeteo, PlaceSearch, UsualWeather
from myriad.planning.schemas import Lookup, Understanding
from myriad.planning.sources import _usual_text, country_in, look_up, options, statistics
from myriad.region import currency_in

STEPS = {"steps": [STEP | {"action": "Book a place", "done_when": "It is booked"}] * 2}
PICNIC = PARSED | {
    "target": "Hold an outdoor party in Paris", "success": ["The party is held"], "numbers": [],
    "deadline": {"kind": "date", "date": "2027-01-08", "amount": None, "unit": None},
}  # fmt: skip
PICKED = {
    "sources": [
        {
            "source": "W1",
            "place": "Paris",
            "country": "France",
            "day": None,
            "reason": "Rain would move it indoors.",
        }
    ]
}


def goal(target, **more):
    values = {"target": target, "success": [], "constraints": [], "deadline": None,
              "currency": None, "stakes": []}  # fmt: skip
    return Understanding(**values | more)


def refs(target, language="en", home="SE", custom=(), **more):
    found = options(goal(target, **more), TODAY, language, home, list(custom))
    return [o.lookup.get("statistic") or o.lookup.get("custom") or "weather" for o in found]


@pytest.fixture
def sources(online, monkeypatch):  # noqa: F811
    for connector in (Eurostat, OpenMeteo, PlaceSearch, UsualWeather, Custom):
        monkeypatch.setattr(connector, "seconds_between", 0)
    use(online, search=None)
    online.web.pages = {
        "https://ec.europa.eu": EUROSTAT, "https://geocoding-api": PLACES,
        "https://api.open-meteo.com": weather(TODAY, 10, precipitation_probability_max=30),
        "https://archive-api": weather(date(2016, 1, 1), 3653),
        "https://www.ecb.europa.eu": ECB, "https://prices.example": '{"price": 80}',
    }  # fmt: skip
    online.script.answers |= {"generate_plan": PLAN | STEPS, "check_numbers": {"checks": []}}
    return online


# Which ones are offered


def test_only_sources_that_the_words_ask_for_are_offered():
    assert refs("Learn to play the guitar", deadline=date(2027, 6, 1)) == []
    assert refs("Köpa ett hus i Uppsala", "sv") == ["house-prices"]
    assert refs("Paint the house before summer") == []  # neither a date nor a purchase
    assert refs("Paint the house", deadline=date(2027, 6, 1)) == ["weather"]
    assert "salary" in refs("Get a job with a better salary")
    assert (
        refs("Save for a trip", deadline=date(2027, 3, 1)) == []
    )  # prices hardly move in that time
    assert refs("Buy a present for my husband", deadline=date(2027, 3, 1)) == []
    assert refs("Byta jobb", "sv", home=None) == []


def test_house_prices_are_not_offered_where_there_are_none():
    assert refs("Buy a house in Japan") == []
    assert refs("Save for a trip around Japan") == ["inflation"]


def test_the_country_is_the_one_in_the_goal_or_the_users_own():
    assert country_in("Buy a flat in the UK", "SE") == "GB"
    assert country_in("Köpa lägenhet i Spanien", "SE") == "ES"
    assert country_in("Buy a flat", "SE") == "SE"
    assert country_in("Hyra en lägenhet i Köpenhamn", "SE") == "DK"
    assert country_in("Move from Malmö to Copenhagen", "SE") is None
    assert country_in("Move from Sweden to Norway", "SE") is None
    assert country_in("Buy a flat", "ZZ") is None


def test_the_list_of_statistics_is_whole():
    for statistic in statistics().values():
        for texts in (statistic.label, statistic.about):
            assert texts.keys() == {"en", "sv"}
        # A number in a label would be taken for a fact.
        assert not any(c.isdigit() for text in statistic.label.values() for c in text)
        assert "{country}" in statistic.label["en"] and "{country}" in statistic.label["sv"]
        for table in statistic.sources:
            assert table.page.startswith("https://")
    for code in EUROPE:
        assert currency_in(code), code


# In a plan


def test_the_weather_is_asked_about_shown_and_used(sources):
    sources.script.answers |= {"parse_goal": PICNIC, "choose_sources": PICKED}
    sources.run("understand")
    seen = sources.run("plan")
    assert (seen["stage"], sources.web.sent) == ("lookups", [])
    [lookup] = seen["lookups"]
    assert (lookup["kind"], lookup["place"], lookup["until"]) == ("weather", "Paris", "2027-01-08")
    assert "name=Paris" in lookup["request"]["url"]
    choose(sources, {"number": lookup["number"], "approve": True})
    seen = sources.run("plan")
    assert seen["stage"] == "planned"
    fact = next(f for f in seen["facts"] if f["source"] == "web")
    assert fact["label"] == "weather forecast for Paris, France"
    assert "30 Dec: -2 to 4 °C, rain or snow 0 mm (30 %)" in fact["value"]
    assert len(fact["evidence"]["online"]["days"]) == 10
    # It is not asked about again as long as it is new.
    assert sources.run("plan", look_up="again")["stage"] == "planned"
    assert sources.script.count("choose_sources") == 1


def test_far_ahead_it_is_the_usual_weather(sources):
    later = {"kind": "date", "date": "2027-06-20", "amount": None, "unit": None}
    sources.script.answers |= {
        "parse_goal": PICNIC | {"deadline": later}, "choose_sources": PICKED,
    }  # fmt: skip
    use(sources, network="automatic")
    sources.run("understand")
    seen = sources.run("plan")
    fact = next(f for f in seen["facts"] if f["source"] == "web")
    assert fact["label"] == "usual weather in Paris, France"
    assert fact["value"].startswith("17 Jun to 23 Jun, in 2016 to 2025: mostly -2 to 4 °C")


@pytest.mark.parametrize("place", ["London", None, "12 Main Street"])
def test_a_place_that_the_user_has_not_named_is_left_out(sources, place):
    wrong = {
        "sources": [
            {"source": "W1", "place": place, "country": None, "day": None, "reason": "It helps."}
        ]
    }
    sources.script.answers |= {"parse_goal": PICNIC, "choose_sources": wrong}
    sources.run("understand")
    seen = sources.run("plan")
    assert (seen["stage"], seen["lookups"], sources.web.sent) == ("planned", [], [])


def test_code_and_not_the_model_says_what_a_statistic_means(sources):
    picked = {
        "sources": [
            {"source": "S1", "place": None, "country": None, "day": None, "reason": "Prices rise."}
        ]
    }
    later = {"kind": "none", "date": None, "amount": None, "unit": None}
    sources.script.answers |= {
        "parse_goal": PARSED | {"deadline": later, "numbers": PARSED["numbers"][:1]},
        "choose_sources": picked,
    }  # fmt: skip
    use(sources, network="automatic")
    sources.run("understand")
    seen = sources.run("plan")
    fact = next(f for f in seen["facts"] if f["source"] == "web")
    assert (fact["label"], fact["value"], fact["unit"]) == ("inflation in Sweden", 1.1, "%")
    about = fact["evidence"]["online"]
    assert (about["observed"], about["span"]) == ("2026-10-31", "month")
    assert about["url"].endswith("/prc_hicp_minr/default/table")
    # It is no chance of success.
    assert seen["latest"]["plan"]["rates"] == []


def own(case):  # noqa: F811
    source = CustomSource(id="abcdef0123", name="Oil price", url="https://prices.example/oil",
                          path=["price"], unit="points")  # fmt: skip
    case.store.save_custom([source])
    return source


def test_a_source_of_the_users_own_is_added_by_hand(sources):
    own(sources)
    sources.script.answers["choose_sources"] = {"sources": []}
    sources.run("understand")
    url = f"/projects/{sources.id}/sources"
    assert sources.http.post(url, json={"custom": "abcdef0123"}).status_code == 201
    again = sources.http.post(url, json={"custom": "abcdef0123"}).json()
    assert again["error"]["code"] == "source_added_already"
    seen = sources.run("plan")
    fact = next(f for f in seen["facts"] if f["source"] == "web")
    assert (fact["label"], fact["value"], fact["unit"]) == ("Oil price", 80, "points")


# Watched values


@pytest.fixture
def watched(sources):
    test_a_source_of_the_users_own_is_added_by_hand(sources)
    return sources


def watch(case, status=201, **more):  # noqa: F811
    fact = next(f for f in case.read()["facts"] if f["source"] == "web")
    body = {"fact": fact["number"], "side": "above", "threshold": 90} | more
    reply = case.http.post(f"/projects/{case.id}/watches", json=body)
    assert reply.status_code == status, reply.text
    return reply.json().get("id") or reply.json()["error"]["code"]


def price(case, value):  # noqa: F811
    """The source says something new, and it is time to ask it."""
    case.web.pages["https://prices.example"] = json.dumps({"price": value})
    now = case.watcher._now() + timedelta(hours=1)
    case.watcher._now = lambda: now
    case.watcher.check_due()
    return case.read()["watches"][0]


def test_a_crossed_limit_flags_the_plan_and_changes_nothing(watched):
    watch(watched)
    before = watched.read()
    assert price(watched, 89)["state"] == "watching"
    assert not watched.store.projects()[0].flagged
    now = price(watched, 91)
    assert (now["state"], now["value"], now["planned"]) == ("crossed", 91, 80)
    assert watched.store.projects()[0].flagged
    seen = watched.read()
    assert (seen["latest"], seen["facts"]) == (before["latest"], before["facts"])

    # Kept as it is: quiet until it has gone back and come again.
    url = f"/projects/{watched.id}/watches/keep"
    assert watched.http.post(url).status_code == 204
    assert price(watched, 95)["state"] == "kept"
    assert price(watched, 85)["state"] == "watching"
    assert price(watched, 90)["state"] == "crossed"


def test_the_plan_is_made_again_with_the_new_value(watched):
    watch(watched)
    price(watched, 91)
    url = f"/projects/{watched.id}/watches/use"
    assert watched.http.post(url, json={"language": "en"}).status_code == 202
    watched.planner.wait(5)
    seen = watched.read()
    assert [v["version"] for v in seen["versions"]] == [2, 1]
    [fact] = [f for f in seen["latest"]["plan"]["facts"] if f["source"] == "web"]
    assert fact["value"] == 91
    # Now the other way is news.
    [now] = seen["watches"]
    assert (now["state"], now["side"], now["planned"]) == ("watching", "below", 91)


def test_a_source_that_fails_is_tried_again_later(watched):
    watch(watched)
    watched.web.pages["https://prices.example"] = (500, "{ }")
    now = watched.watcher._now() + timedelta(hours=1)
    watched.watcher._now = lambda: now
    watched.watcher.check_due()
    assert watched.read()["watches"][0]["error"] == "site_down"
    sent = len(watched.web.sent)
    watched.watcher.check_due()
    assert len(watched.web.sent) == sent
    assert price(watched, 99)["state"] == "crossed"


def test_nothing_is_asked_offline(watched):
    number = watch(watched)
    use(watched, network="offline")
    sent = len(watched.web.sent)
    assert price(watched, 99)["state"] == "watching"
    answer = watched.http.post(f"/projects/{watched.id}/watches/{number}/check").json()
    assert (answer["error"]["code"], len(watched.web.sent)) == ("offline", sent)


def test_limits_that_make_no_sense_are_refused(watched):
    assert watch(watched, 409, threshold=70) == "watch_already"
    assert watch(watched, 409, metric="rain") == "watch_not_possible"
    assert watch(watched, 409, fact=99) == "watch_not_possible"


def test_a_removed_watch_stays_removed(watched):
    number = watch(watched)
    [held] = watched.watcher.watches()
    watched.http.delete(f"/projects/{watched.id}/watches/{number}")
    assert watched.watcher.check(held) is None
    assert watched.read()["watches"] == []


def test_the_forecast_is_watched_until_the_day(sources):
    use(sources, network="automatic")
    sources.script.answers |= {"parse_goal": PICNIC, "choose_sources": PICKED}
    sources.run("understand")
    sources.run("plan")
    watch(sources, metric="rain", threshold=10)
    [held] = sources.watcher.watches()
    sources.web.pages["https://api.open-meteo.com"] = weather(TODAY, 10, precipitation_sum=12.0)
    assert sources.watcher.check(held).state == "crossed"
    sources.watcher._today = lambda: date(2027, 1, 9)
    assert sources.watcher.check(held).state == "ended"


def test_the_country_is_named_in_the_language_of_the_plan(sources):
    swedish = PLACES.replace('"Paris"', '"Göteborg"').replace('"Sweden"', '"Sverige"')
    swedish = swedish.replace('"longitude": 15.0', '"longitude": 15.0, "population": 600000')
    start = "https://geocoding-api.open-meteo.com/v1/search?name=G%C3%B6teborg&count=10&language="
    others = {k: v for k, v in sources.web.pages.items() if k != "https://geocoding-api"}
    sources.web.pages = {f"{start}en": "{} ", f"{start}sv": swedish} | others
    lookup = Lookup(
        number=1, kind="weather", status="approved", place="Göteborg", until=date(2027, 1, 5)
    )
    fact = look_up(lookup, sources.live.fetch, 1, "en", TODAY, "SE", [])
    assert fact.label == "weather forecast for Göteborg, Sweden"


@pytest.mark.parametrize(("rainy", "words"), [(0.5, True), (0.2, False), (0.8, False)])
def test_an_even_chance_of_rain_is_said_in_words(rainy, words):
    usual = open_meteo.Usual(
        low=10, high=20, rainy=rainy, first_year=2016, last_year=2025, days=150
    )
    text = _usual_text(usual, date(2027, 6, 19), "en")
    assert ("about every other day" in text) == words


@pytest.mark.parametrize(
    ("goal", "place", "country", "expected"),
    [("Rent a flat in Skagen", "Skagen", "Denmark", "Denmark"),
     ("Rent a flat in Skagen", "Skagen", None, None),
     ("Rent a flat in Skagen", None, "Denmark", None),
     ("Rent a flat in Skagen", "Skagen", "Atlantis", None),
     ("Rent a flat in Skagen", "Copenhagen", "Denmark", None),
     ("Rent a flat in Berlin", "Berlin", "Germany", "Germany"),
     ("Rent a flat in Berlin", None, None, "Germany"),
     ("Rent a flat in Berlin", "Berlin", "Poland", None),
     ("Rent a flat", None, None, "Sweden"), ("Rent a flat", None, "Sweden", "Sweden")],
)  # fmt: skip
def test_a_statistic_is_for_the_country_where_it_happens(sources, goal, place, country, expected):
    none = {"kind": "none", "date": None, "amount": None, "unit": None}
    picked = {
        "source": "S1",
        "place": place,
        "country": country,
        "day": None,
        "reason": "It decides the cost.",
    }
    sources.script.answers |= {
        "parse_goal": PARSED | {"target": goal, "success": ["Done"], "deadline": none, "numbers": []},
        "choose_sources": {"sources": [picked]},
    }  # fmt: skip
    sources.run("understand")
    found = [i["name"] for i in sources.run("plan")["lookups"]]
    assert [bool(expected) and expected in n for n in found] == ([True] if expected else []), found


def test_words_with_another_meaning_offer_nothing():
    later = date(2027, 6, 1)
    assert refs("Win the race for the student council in Uppsala", deadline=later) == []
    assert refs("Boka tak över huvudet i Paris", "sv", deadline=later) == []
    assert refs("Ha en utomhusfest i Göteborg", "sv", deadline=later) == ["weather"]
    assert refs("Lägga nytt tak", "sv", deadline=later) == ["weather"]
    assert refs("Pay off my credit card in two years", deadline=later) == []


@pytest.mark.parametrize(
    ("target", "sure"),
    [("Charge the car cheaply with the price of electricity in Stockholm", [True]),
     ("Rent a flat in Stockholm", [False]), ("Compare the price of two cars", [False]),
     ("Learn to play the guitar", [])],
)  # fmt: skip
def test_the_users_own_source_for_just_this_is_always_proposed(sources, target, sure):
    source = CustomSource(id="abcdef0123", name="Electricity price Stockholm", url="https://a.example",
                          path=["price"], unit="SEK")  # fmt: skip
    sources.store.save_custom([source])
    found = options(goal(target), TODAY, "en", "SE", [source])
    assert [o.sure for o in found if o.lookup["kind"] == "custom"] == sure
    none = {"kind": "none", "date": None, "amount": None, "unit": None}
    sources.script.answers |= {
        "parse_goal": PARSED | {"target": target, "success": ["Done"], "deadline": none, "numbers": []},
        "choose_sources": {"sources": []},
    }  # fmt: skip
    sources.run("understand")
    assert [i["kind"] for i in sources.run("plan")["lookups"]] == ["custom"] * (sure == [True])


@pytest.mark.parametrize(
    ("day", "until"),
    [("2027-01-03", "2027-01-03"), ("2027-01-04", "2027-01-08"), ("soon", "2027-01-08"),
     (None, "2027-01-08")],
)  # fmt: skip
def test_the_weather_is_for_the_day_it_happens(sources, day, until):
    target = "Buy a camera. Hold an outdoor photo walk in Paris on 2027-01-03"
    sources.script.answers |= {
        "parse_goal": PICNIC | {"target": target},
        "choose_sources": {"sources": [PICKED["sources"][0] | {"day": day}]},
    }
    # The date stands in the goal, so it is no made-up number.
    with sources.store.db.connect() as conn:
        conn.execute("UPDATE projects SET goal = ?", (target,))
    sources.run("understand")
    [lookup] = sources.run("plan")["lookups"]
    assert lookup["until"] == until


def test_the_goal_in_the_users_own_words_counts_too():
    source = CustomSource(id="abcdef0123", name="Elpris Stockholm", url="https://a.example",
                          path=["price"], unit="SEK")  # fmt: skip
    written = "Ladda elbilen så billigt som möjligt i Köpenhamn, utifrån dagens elpris"
    found = options(goal("Ladda bilen billigt"), TODAY, "sv", "SE", [source], (), written)
    assert [(o.lookup["kind"], o.sure) for o in found] == [("statistic", False), ("custom", True)]
    assert found[0].lookup["country"] == "DK"
    # A place that the user has corrected in the description counts, and not the old one.
    found = options(goal("Ladda bilen i Oslo"), TODAY, "sv", "SE", [], (), written)
    assert found[0].lookup["country"] == "NO"
