"""What an amount means: a gain or a loss, and if it reaches a target or stays within a limit.

The model names amounts and writes sentences about them. Every number in them can be right while the
sentence is wrong, such as "a loss of 3800" for a gain, so the meaning is checked here as well.
"""

import re

from .calculate import BadFormula, run_amount, total_in
from .numbers import numbers_in
from .schemas import CalculatedAmount, Comparison, Fact, ProposedAmount, ProposedComparison
from .units import Amount

GAIN = re.compile(r"\b(?:profit|gain|vinst)", re.IGNORECASE)
LOSS = re.compile(r"\b(?:loss|lose|losing|lost|förlust|förlor|värdeminskning)", re.IGNORECASE)
_PAID = re.compile(
    r"\b(?:pay|paid|cost|price you|bought|buy|purchase|betal|kost|köp|inköp)", re.IGNORECASE
)
_AT_MOST = re.compile(
    r"\b(?:limit|willing|maximum|max|at most|most you|gräns|högst|som mest)", re.IGNORECASE
)
_AT_LEAST = re.compile(r"\b(?:target|at least|minimum|minst|mål|målbelopp)\b", re.IGNORECASE)

_NUMBER = r"\d(?:[\d., \u00a0]*\d)?"
_UNIT = r"(?:\s?(?:[A-Z]{3}|kr|kronor)\b)?"
# Not "the profit is 500 short", and not only the first digits of a number.
_NO_GAP = rf"(?![\d., \u00a0]*\d)(?!{_UNIT}\s+(?:short|below|under|less|lower|för lite|kort))"
_AIM = r"(?!\w*\s+(?:target|goal|limit|mål|gräns))"


def _said(word: str) -> re.Pattern:
    """The number in "a profit of SEK 500", "lose 500" and "a 500 SEK profit"."""
    return re.compile(
        rf"\b(?:{word})(?!\w*(?:mål|gräns))\w*:?\s+(?:(?:of|at|is|på|är|om)\s+)?(?:[A-Z]{{3}}\s)?({_NUMBER}){_NO_GAP}"
        rf"|({_NUMBER}){_UNIT}\s+(?:i\s+)?(?:{word}){_AIM}(?!\w*(?:mål|gräns))",
        re.IGNORECASE,
    )


_SAID_GAIN = _said("profit|gain|vinst")
_SAID_LOSS = _said("loss|lose|losing|förlust|förlor")
_REACHED = re.compile(
    r"\b(?:reach|meet|hit|achiev|attain|satisf|exceed|när|når|nå\b|nått|uppnå|uppfyll)",
    re.IGNORECASE,
)
_MORE = re.compile(
    r"\b(?:higher|more|greater|larger|bigger|better|lower|less|smaller|högre|mer|större|lägre|mindre)"
    r"\s+(?:than|än)\b|\b(?:exceeds|överstiger)\b",
    re.IGNORECASE,
)
_NOT = re.compile(
    r"\b(?:not|never|cannot|without|fail\w*|miss\w*|short|inte|aldrig|utan|missa\w*)\b|n't\b",
    re.IGNORECASE,
)
_WITHOUT = re.compile(r"\b(?:give up|giving up|forgo|lose|avstå|går miste)", re.IGNORECASE)
_TARGET = re.compile(r"\b(?:target|goal|mål|målet|vinstmål\w*|målbelopp\w*)\b", re.IGNORECASE)


_ACCEPTS = re.compile(
    r"\b(?:accept\w*|afford|prepared to|ready to|(?:okay|ok|fine|comfortable) (?:with|losing|to lose|if you los[et])|tolera\w*|live with|put up with|"
    r"would you risk|too much to lose|the most|(?:no|not|never|n['’]t) (?:\w+ ){0,3}more than|allowed|villig\w*|beredd\w*|tänka (?:dig|er)|råd (?:att|med)|tåla|"
    r"okej (?:med|att förlora|om du förlorar)|leva med|klara\w* av|får (?:du|ni|den|det) (?:\w+ )?förlora|får förlusten|skulle du riskera|"
    r"för mycket att förlora|(?:inte|aldrig) (?:\w+ ){0,3}mer än)\b",
    re.IGNORECASE,
)


def asks_loss_limit(text: str) -> bool:
    """The most the user would accept to lose. "How much would you lose?" is the loss itself."""
    return bool(LOSS.search(text) and (_AT_MOST.search(text) or _ACCEPTS.search(text)))


def is_aim(fact: Fact) -> bool:
    """A target or a limit. It is compared with, and never a part of a sum."""
    return bool(_AT_MOST.search(fact.label) or _AT_LEAST.search(fact.label) or is_loss_limit(fact))


_AFTER = re.compile(
    r"\b(?<!before )(?<!before you )(?<!innan du )(?<!innan den )(?:open(?:ed|ing|s)?(?! market)|us(?:ed?|ing)|"
    r"(?:seal|package|box) (?:is|has been|was) broken|broken seal|second-?hand|after|begagna\w*|öppna\w*|"
    r"använ[dt]\w*|brut(?:en|et|it|na) (?:försegling\w*|förpackning\w*)|"
    r"(?:försegling\w*|förpackning\w*) (?:är |har |blir )?(?:brut\w*|bryt\w*)|efter)\b",
    re.IGNORECASE,
)
_KEPT = re.compile(
    r"\b(?:within|inside|below|under|less than|exceed\w*|above|over|more than|inom|mindre än|överskrid\w*|"
    r"överstig\w*|över|mer än)\b",
    re.IGNORECASE,
)


def is_loss_limit(fact: Fact) -> bool:
    return asks_loss_limit(fact.label)


_TO_USE = re.compile(
    r"\b(?:experience|try(?:ing)?|us(?:e|ing)|upplevelse\w*|prova|testa|använda)\b", re.IGNORECASE
)


# What is bought beside the thing is not lost on it.
_BESIDE = re.compile(
    r"\b(?:accessor\w*|equipment|supplies|extras?|lens(?:es)?|lessons?|courses?|maintenance|upkeep|repairs?|service|"
    r"film (?:and|or|rolls?|for)|rolls? of|develop\w*|(?:per|each|every|a) (?:week|month|year)|"
    r"spend on (?!(?:the experience|trying|using|it|this|that)\b)|"
    r"tillbehör|utrustning|objektiv|lektioner|kurs\w*|underhåll|reparation\w*|film(?:rullar)? (?:och|eller)|framkalla\w*|"
    r"(?:per|varje|i) (?:vecka|månad|år)n?)\b",
    re.IGNORECASE,
)


def asks_loss_again(question: str, facts: list[Fact]) -> bool:
    """The most to pay for trying a thing is what may be lost on it, in other words."""
    return bool(
        any(is_loss_limit(f) for f in facts)
        and (
            asks_loss_limit(question)
            or (
                _AT_MOST.search(question)
                and _TO_USE.search(question)
                and not _BESIDE.search(question)
            )
        )
    )


def asks_loss_known(question: str, facts: list[Fact]) -> bool:
    """Code calculates the loss from the values before and after use."""
    return bool(LOSS.search(question)) and not asks_loss_limit(question) and loss_is_known(facts)


_WORTH = re.compile(
    r"\b(?:sell|sold|worth|value|price|sälja|säljas|såld|värd\w*|värde\w*|pris\w*|få för)\b",
    re.IGNORECASE,
)
_WISH = re.compile(
    r"\b(?:want|need|good|big|enough|happy|satisf\w*|consider\w*|hope|vill|behöver|stor|bra|nöjd|räcker|hoppas|"
    r"important|matters?|make you|viktig\w*|betyder|krävs|få dig)\b",
    re.IGNORECASE,
)
# "How much would you value the experience of using it?" is not about money, and often decides.
_FEELS = re.compile(
    r"\b(?:experience\w*|enjoy\w*|(?:you|personally) value|important|matters?|upplevelse\w*|njut\w*|glädje|"
    r"värdera\w*|värdesätt\w*|viktig\w*|betyder)\b",
    re.IGNORECASE,
)


def asks_worth_used_again(question: str, facts: list[Fact]) -> bool:
    """Gemma asked what it is worth after use, and then what it could be sold for after use."""

    def about_it(text: str) -> bool:
        return bool(_AFTER.search(text) and _WORTH.search(text)) and not (
            _PAID.search(text) or LOSS.search(text) or _AT_MOST.search(text) or _FEELS.search(text)
        )

    return about_it(question) and any(f.input == "number" and about_it(f.label) for f in facts)


def asks_profit_known(question: str, facts: list[Fact]) -> bool:
    """Code calculates the profit from what was paid and what it sells for. What the user wants is asked."""
    if not GAIN.search(question) or _WISH.search(question) or _AT_LEAST.search(question):
        return False
    known = [f.label for f in facts if f.status == "known" and isinstance(f.value, int | float)]
    paid = [label for label in known if _PAID.search(label)]
    return bool(paid) and any(_WORTH.search(label) for label in known if label not in paid)


def loss_is_known(facts: list[Fact]) -> bool:
    """What a thing is worth both before and after it is used, so that the loss can be calculated."""
    values = [
        f
        for f in facts
        if f.status == "known"
        and isinstance(f.value, int | float)
        and f.unit
        and not is_aim(f)
        and not _PAID.search(f.label)
    ]
    after = [f for f in values if _AFTER.search(f.label)]
    return bool(after) and any(f not in after and f.unit == after[0].unit for f in values)


_LIMIT_WORD = re.compile(
    r"\b(?:your|you|din|du)\b.*\b(?:limits?|willing|accept\w*|gräns\w*|villig|acceptera\w*)\b",
    re.IGNORECASE,
)


def _subtracts_paid(formula: str, facts: list[Fact]) -> bool:
    minus = set(re.findall(r"-\s*\(*\s*(F\d+)", formula))
    return any(_PAID.search(f"{f.label} {f.name or ''}") for f in facts if f.ref in minus)


def calculated(
    proposed: ProposedAmount, values: dict[str, Amount], facts: list[Fact]
) -> CalculatedAmount:
    """Raises BadFormula with what is wrong if the name says something else than the sum."""
    used = set(re.findall(r"F\d+", proposed.formula))
    if any(is_aim(f) for f in facts if f.ref in used):
        raise BadFormula("a target or a limit is not money that changes hands, so it is in no sum")
    found = run_amount(proposed, values)
    if found.value < 0:
        turned = "a loss that is negative is a gain" if LOSS.search(found.name) else "it is below 0"
        raise BadFormula(f"{turned}. Swap the facts and name what the result then is")
    paid = _subtracts_paid(proposed.formula, facts)
    if GAIN.search(found.name) and not paid:
        raise BadFormula(
            "it is not a profit when what was paid is not subtracted. Call it what it is"
        )
    if LOSS.search(found.name) and paid:
        raise BadFormula("more is received than was paid, so it is a profit and not a loss")
    return found


def compared(
    proposed: ProposedComparison, option: str, values: dict[str, Amount], facts: list[Fact]
) -> Comparison:
    """Code decides if a target is reached, and by how much it is missed."""
    aim = next((f for f in facts if f.ref == proposed.aim), None)
    if not aim or aim.ref not in values:
        raise BadFormula("aim must be the name of a fact with a number")
    if aim.ref in re.findall(r"F\d+", proposed.formula):
        raise BadFormula("the formula must not contain the target or limit itself")
    value, unit = total_in(proposed.formula, values)
    wanted, wanted_unit = total_in(aim.ref, values)
    if unit != wanted_unit:
        raise BadFormula("the two have different units, so they cannot be compared")
    paid = _subtracts_paid(proposed.formula, facts)
    if GAIN.search(aim.label) and not paid:
        raise BadFormula(
            f"{aim.ref} is about a profit, so what was paid must be subtracted. "
            "Leave it out if that is not known"
        )
    if LOSS.search(aim.label) and not is_loss_limit(aim):
        raise BadFormula(f"{aim.ref} is the loss itself and no limit, so leave the comparison out")
    if LOSS.search(aim.label) and (paid or "-" not in proposed.formula):
        raise BadFormula(f"{aim.ref} is about a loss, so subtract what is left from what it was")
    if value < 0:
        raise BadFormula("the result is below 0. Swap the facts, or leave it out")
    at_most = proposed.kind == "at_most" or is_loss_limit(aim)
    if bool(_AT_MOST.search(aim.label)) != bool(_AT_LEAST.search(aim.label)):
        at_most = bool(_AT_MOST.search(aim.label))
    return Comparison(
        option=option,
        name=proposed.name,
        value=value,
        formula=proposed.formula,
        aim=aim.ref,
        wanted=wanted,
        kind="at_most" if at_most else "at_least",
        unit=unit,
        met=value <= wanted if at_most else value >= wanted,
    )


def belongs_to(name: str, options: list[str]) -> str | None:
    """The only option that "profit if you sell sealed" can be about, by the words in it that no other
    option has. Only the start of a word is compared, because "sell" can be "selling"."""

    def starts(text: str) -> set[str]:
        return {w[:4] for w in re.findall(r"\w{3,}", text.lower())}

    own = {o: starts(o) - set().union(*(starts(x) for x in options if x != o)) for o in options}
    found = [o for o in options if own[o] & starts(name)]
    if len(found) > 1:
        # "Profit if you sell unopened" also has a word from "Store it unopened". What is done decides.
        found = [o for o in found if starts(o.split()[0]) & own[o] & starts(name)]
    return found[0] if len(found) == 1 else None


def _numbers(pattern: re.Pattern, text: str) -> list[float]:
    return [n for m in pattern.finditer(text) for n in numbers_in(next(filter(None, m.groups())))]


def misnamed(
    text: str,
    amounts: list[CalculatedAmount],
    comparisons: list[Comparison],
    facts: list[Fact],
    option: str | None = None,
    options: list[str] | None = None,
) -> list[str]:
    """What a sentence says about an amount that the calculations do not say."""
    known = [*amounts, *comparisons]
    gains = {round(a.value) for a in known if GAIN.search(a.name)}
    losses = {round(a.value) for a in known if LOSS.search(a.name)}
    problems = [
        f"{n:g} is not a profit. What was paid is not subtracted. Say what it is."
        for n in _numbers(_SAID_GAIN, text)
        if round(n) not in gains
    ]
    problems += [
        f"{n:g} is a profit and not a loss."
        for n in _numbers(_SAID_LOSS, text)
        if round(n) in gains - losses
    ]
    numbers = numbers_in(text)
    if option and GAIN.search(text) and not _NOT.search(text) and not _WITHOUT.search(text):
        for a in known:
            owner = belongs_to(a.name, options or [])
            if owner not in (None, option) and GAIN.search(a.name) and round(a.value) in numbers:
                problems.append(f'The profit {a.value:g} belongs to "{owner}", not to "{option}".')
                break
    aims = {f.value for f in facts if is_aim(f)}
    prices = {
        f.value
        for f in facts
        if isinstance(f.value, int | float) and f.unit and "per" not in f.unit
    }
    if _MORE.search(text) and any(round(n) in gains for n in _numbers(_SAID_GAIN, text)):
        problems += [
            f"A profit cannot be compared with the price {n:g}. Compare two profits or two prices."
            for n in sorted((numbers & prices) - aims)
            if round(n) not in gains | losses
        ]
    problems += [
        f"{f.ref} is what would be lost and not a limit that the user has. Do not call it a limit."
        for f in facts
        if f.status == "known"
        and LOSS.search(f.label)
        and not is_loss_limit(f)
        and f.value in numbers
        and _LIMIT_WORD.search(text)
    ]
    for limit in facts:
        if (
            is_loss_limit(limit)
            and limit.status == "known"
            and not any(c.aim == limit.ref for c in comparisons)
            and _KEPT.search(text)
            and (limit.value in numbers or (LOSS.search(text) and _AT_MOST.search(text)))
        ):
            problems.append(
                f"It is not known how much would be lost, so do not say if it is within {limit.ref}. Say "
                "that it is unknown, or leave it out."
            )
    targets = [
        f for f in facts
        if f.status == "known" and isinstance(f.value, int | float) and _AT_LEAST.search(f.label)
    ]  # fmt: skip
    if not targets or not _REACHED.search(text) or _NOT.search(text) or not _TARGET.search(text):
        return problems
    meant = [f for f in targets if f.value in numbers] or (targets if len(targets) == 1 else [])
    for fact in meant:
        about = [c for c in comparisons if c.aim == fact.ref and option in (None, c.option)]
        if not any(c.met for c in about):
            short = next((f"It is {c.wanted - c.value:g} {c.unit} short" for c in about), None)
            why = short or "Nothing calculated shows it"
            problems.append(f"Do not write that the target {fact.value:g} is reached. {why}.")
    return problems
