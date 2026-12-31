"""Which offers are for the same thing."""

import pytest

from myriad.planning.offers import dearer
from myriad.planning.schemas import Evidence, Fact

NOW = "2026-12-30T12:00:00Z"


def offer(number, label, value, site):
    evidence = Evidence(
        file_id="", file=site, place="page", where="", quote=None, sql=None, scanned=False, certain=True,
        file_changed_at=NOW, found_at=NOW,
    )  # fmt: skip
    return Fact(
        number=number, source="web", status="known", label=label, input="number", unit="SEK",
        value=value, evidence=evidence,
    )  # fmt: skip


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        # From a real run, where nothing was said.
        ("total kostnad för byte (firm-one.example)",
         "kostnad för byte med arbete och material (firm-two.example)", True),
        ("Total price for the pump", "Price for the heat pump including installation and parts", True),
        ("Price", "Price", True),
        ("Price", "Price for the pump", False),
        ("Kostnad för byte", "Kostnad för material", False),
        ("Total kostnad för bytet av pump", "Kostnad för material till pump", False),
        ("Price for a new roof", "Price for a pump", False),
    ],
)  # fmt: skip
def test_the_same_thing_has_many_names(one, other, same):
    facts = [offer(1, one, 12500, "firm-one.example"), offer(2, other, 9800, "firm-two.example")]
    found = dearer("F1", facts, {"F1", "F2"})
    assert (found and (found.other, found.other_price)) == (
        ("firm-two.example", 9800) if same else None
    )
    assert dearer("F2", facts, {"F1", "F2"}) is None


def test_an_accessory_is_not_a_cheaper_offer():
    facts = [offer(1, "Price for a camera", 9000, "a.example"),
             offer(2, "Price for a leather camera bag", 400, "b.example")]  # fmt: skip
    assert dearer("F1", facts, {"F1", "F2"}) is None
