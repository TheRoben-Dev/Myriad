"""What an amount means. The numbers are from a real run where the texts got them wrong."""

import pytest

from myriad.planning.calculate import BadFormula, numeric_values
from myriad.planning.compare import belongs_to, calculated, compared, misnamed
from myriad.planning.schemas import Fact, ProposedAmount, ProposedComparison
from myriad.planning.verdict import budget_of


def fact(number, label, value):
    return Fact(
        number=number, source="answer", status="known", label=label, input="number", unit="SEK", value=value
    )  # fmt: skip


FACTS = [
    fact(1, "What is the current market value of the sealed film camera?", 11500),
    fact(2, "What is the current market value of the camera if it is opened?", 7200),
    fact(5, "Do you have a target amount you need to consider the profit significant?", 9000),
    fact(7, "What is the maximum amount you are willing to lose to try a film camera?", 1500),
    fact(8, "What was the original purchase price of the camera?", 4100),
    fact(9, "What is the resale value if you sell it used after trying it?", 7900),
]
VALUES = numeric_values(FACTS, None)


def add(name, formula):
    return calculated(ProposedAmount(name=name, formula=formula), VALUES, FACTS)


def against(aim, formula, option="Sell it", kind="at_least"):
    proposed = ProposedComparison(option=option, aim=aim, kind=kind, name="result", formula=formula)
    return compared(proposed, option, VALUES, FACTS)


@pytest.mark.parametrize(
    ("name", "formula", "why"),
    [
        ("loss if you try the camera and sell it used", "F8 - F9", "negative is a gain"),
        ("loss if you try it", "F9 - F8", "a profit and not a loss"),
        ("profit if you sell", "F1 - F2", "not a profit"),
        ("money left", "F1 - F5", "in no sum"),
    ],
)
def test_a_name_must_fit_the_sum(name, formula, why):
    with pytest.raises(BadFormula, match=why):
        add(name, formula)


def test_right_names_are_kept():
    assert add("profit if you sell sealed", "F1 - F8").value == 7400
    assert add("loss if you open it", "F1 - F2").value == 4300


def test_code_decides_if_a_target_is_reached():
    profit = against("F5", "F1 - F8")
    assert (profit.value, profit.wanted, profit.met) == (7400, 9000, False)
    # "At least" would be wrong for the most someone wants to lose, so the question decides.
    loss = against("F7", "F1 - F2", "Open it")
    assert (loss.kind, loss.value, loss.met) == ("at_most", 4300, False)
    with pytest.raises(BadFormula, match="what was paid must be subtracted"):
        against("F5", "F1")
    with pytest.raises(BadFormula, match="about a loss"):
        against("F7", "F9 - F8")


AMOUNTS = [add("profit if you sell sealed", "F1 - F8"), add("loss if you open it", "F1 - F2"),
           add("profit if you try it and sell it used", "F9 - F8")]  # fmt: skip
COMPARED = [against("F5", "F1 - F8"), against("F7", "F1 - F2", "Open it")]


@pytest.mark.parametrize(
    "text",
    [
        "Trying the camera results in a 3800 SEK loss, which exceeds your 1500 SEK limit.",
        "You avoid a loss of 3 800 kr",
        "Du slipper en förlust på 3800 kr",
        "You reach your target of 9000 SEK if you consider the total value of the asset",
        "Selling it allows you to reach your profit target.",
        "Du når ditt mål på 9 000 kr",
        "You get a profit of 11500 SEK",
        "It gives a 11500 SEK profit",
    ],
)
def test_a_sentence_must_mean_what_was_calculated(text):
    assert misnamed(text, AMOUNTS, COMPARED, FACTS)


@pytest.mark.parametrize(
    "text",
    [
        "Selling the camera gives a 7400 SEK profit.",
        "Opening it loses 4300 SEK, which breaks your 1500 SEK limit.",
        "A profit of 7400 SEK does not reach your 9000 SEK profit target.",
        "The profit is 1600 SEK short of your target of 9000 SEK.",
        "You receive 11500 SEK.",
        "Vinsten är 7 400 kr, men når inte ditt mål på 9 000 kr.",
    ],
)
def test_true_sentences_are_kept(text):
    assert misnamed(text, AMOUNTS, COMPARED, FACTS) == []


def test_a_target_is_reached_by_the_option_that_reaches_it():
    met = COMPARED[0].model_copy(update={"wanted": 6000, "met": True})
    facts = [FACTS[2].model_copy(update={"value": 6000})]
    text = "You reach your target of 6000 SEK"
    assert misnamed(text, AMOUNTS, [met], facts, "Sell it") == []
    assert misnamed(text, AMOUNTS, [met], facts, "Keep it")


OPTIONS = ["Store the camera unopened", "Use the camera to try film", "Sell the camera"]


@pytest.mark.parametrize(
    ("name", "option"),
    [
        ("profit if you sell sealed", "Sell the camera"),
        ("profit from selling the camera", "Sell the camera"),
        ("loss if you try it", "Use the camera to try film"),
        ("value of the camera", None),
        ("profit if you sell unopened", "Sell the camera"),
        ("value if you store it unopened", "Store the camera unopened"),
        ("loss if you use it and sell it", None),  # about both
    ],
)
def test_the_option_an_amount_is_about(name, option):
    assert belongs_to(name, OPTIONS) == option


def test_only_selling_gives_the_profit_from_selling():
    text = "You achieve a profit of 7400 SEK"
    assert misnamed(text, AMOUNTS[:1], [], FACTS, "Store the camera unopened", OPTIONS)
    assert not misnamed(text, AMOUNTS[:1], [], FACTS, "Sell the camera", OPTIONS)
    text = "You maximize your profit at 7400 SEK"
    assert misnamed(text, AMOUNTS[:1], [], FACTS, "Store the camera unopened", OPTIONS)
    text = "You do not realize the 7400 SEK profit"
    assert not misnamed(text, AMOUNTS[:1], [], FACTS, "Store the camera unopened", OPTIONS)


def test_a_profit_is_not_compared_with_a_price():
    text = "The profit of 7400 SEK is higher than the 7900 SEK resale value if you use it."
    assert misnamed(text, AMOUNTS[:1], [], FACTS)
    fine = "The profit of 7400 SEK is less than your target of 9000 SEK."
    assert not misnamed(fine, AMOUNTS[:1], COMPARED, FACTS)


def test_the_most_to_lose_is_not_a_budget():
    limit = FACTS[3].model_copy(update={"role": "spending_limit"})
    assert budget_of([limit]) is None
    assert budget_of([limit.model_copy(update={"label": "The most you can spend"})]) == 1500


def test_the_loss_itself_is_never_a_limit():
    """From a real run: "How much would you lose?" got 2 300, and a loss of 4 300 then "exceeds your limit"."""
    fact = {"source": "answer", "input": "number", "unit": "SEK", "status": "known"}
    facts = [
        Fact(number=1, label="What is it worth unopened?", value=11500, **fact),
        Fact(number=2, label="What is it worth once it is opened?", value=7200, **fact),
        Fact(number=3, label="How much would you lose if you opened it?", value=2300, **fact),
        Fact(number=4, label="How much can you afford to lose?", value=5000, **fact),
    ]
    values = numeric_values(facts, None)
    proposed = ProposedComparison(
        option="Use it", name="loss if you use it", formula="F1 - F2", aim="F3", kind="at_most"
    )
    with pytest.raises(BadFormula, match="no limit"):
        compared(proposed, "Use it", values, facts)
    proposed.aim, proposed.kind = "F4", "at_least"
    found = compared(proposed, "Use it", values, facts)
    assert found.met and found.kind == "at_most"
    assert "not a limit" in misnamed("The loss exceeds your limit of 2300 SEK.", [], [], facts)[0]
    assert misnamed("The loss is within your limit of 5000 SEK.", [], [found], facts) == []
