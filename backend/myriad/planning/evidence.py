"""Finds facts in the user's files. The model points, and code checks what it points at."""

import math
import re
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from functools import cache

from ..config.files import SEARCH_CALLS, SEARCH_SIZE
from ..config.forecast import DATES_MAX
from ..config.live import PAGE_OLD_DAYS
from ..db.files import Passage, StoredFile
from ..files.tables import BadQuery, literal, quoted
from ..live.connectors.page import Page
from ..models import ModelError
from . import prompts
from .numbers import clock_time, is_end_of_range, numbers_in, unsupported, unsupported_words
from .schemas import (
    Evidence,
    Fact,
    FoundFact,
    FoundFacts,
    FoundQueries,
    FoundQuery,
    Online,
    SearchWords,
    Understanding,
)
from .series import Series, find
from .units import amount, with_period

_KRONA = {"no": "NOK", "dk": "DKK", "is": "ISK"}
Query = Callable[[str], tuple[list[str], list[tuple]]]


@dataclass
class Source:
    """One file with what is needed to search it."""

    file: StoredFile
    passages: list[Passage]
    query: Query


@dataclass
class Found:
    """A checked fact, before it is compared with what is known."""

    label: str
    input: str
    value: str | float
    unit: str | None
    answers: str | None
    evidence: Evidence


def _plain(text: str) -> str:
    text = re.sub(r"[‘’´`]", "'", re.sub(r"[“”„«»]", '"', text)).replace("\u00ad", "")
    return " ".join(text.split()).casefold()


# Choosing what to read


def batches(passages: list[Passage], words: set[str], calls: int) -> list[list[Passage]]:
    """The passages that fit in the calls: all of them, or those with the most of the words. They
    are read in their own order."""
    size = sum(len(p.text) for p in passages)
    if size > calls * SEARCH_SIZE:

        def score(passage: Passage) -> float:
            text = passage.text.casefold()
            return sum(min(text.count(w), 3) for w in words if len(w) > 2)

        ranked = sorted(range(len(passages)), key=lambda n: (-score(passages[n]), n))
        chosen, room = {0}, calls * SEARCH_SIZE - len(passages[0].text)
        for n in ranked:
            if n not in chosen and len(passages[n].text) <= room:
                chosen.add(n)
                room -= len(passages[n].text)
        passages = [passages[n] for n in sorted(chosen)]
    groups: list[list[Passage]] = []
    room = 0
    for passage in passages:
        if len(passage.text) > room:
            groups.append([])
            room = SEARCH_SIZE
        groups[-1].append(passage)
        room -= len(passage.text)
    return groups


# Checking what the model points at


def _currency(unit: str | None, currency: str | None) -> str | None:
    """Files say `kr`, and the calculations need to know which one."""
    if not unit:
        return None
    unit = re.sub(r"(?i)\bkr(?:onor)?\b\.?|:-", currency or "SEK", unit)
    return unit.replace("€", "EUR").strip() or None


def _doubt(text: str | None, allowed: set[float]) -> str | None:
    """Left out if it names a number that nobody has checked."""
    text = (text or "").strip()
    return None if not text or unsupported(text, allowed) else text


_MONTHS = (
    r"jan", r"feb", r"mar(?:ch|s)?\b", r"apr", r"ma[yj]\b", r"jun", r"jul", r"aug", r"sep",
    r"o[ck]t", r"nov", r"dec",
)  # fmt: skip
_TWO_WAYS = {
    "en": "I do not know if this means hours and minutes or a decimal number.",
    "sv": "Jag vet inte om det här är timmar och minuter eller ett decimaltal.",
}


# Nothing but a price, such as "Ordinarie pris 36 500 kr". Not "free delivery over 500 kr".
_PRICE = re.compile(
    r"(?:(?:ordinarie|nuvarande|regular|current|full)\s+)?(?:pris(?:et)?|price)?\s*(?:är|is)?\s*:?\s*"
    r"(\d{1,3}(?:\s\d{3})+|\d+)\s*(kr|kronor|sek|eur|euro|usd|gbp|nok|dkk)\.?$",
    re.IGNORECASE,
)


def written_out(day: date, quote: str, written: set[float]) -> bool:
    """Whether the quote gives the day and the month. A year alone is not the first of January."""
    if day.strftime("%Y%m%d") in quote or day.strftime("%y%m%d") in quote:
        return True
    month = re.search(rf"\b{_MONTHS[day.month - 1]}", quote, re.IGNORECASE)
    if month:
        return day.day in written
    numbers = [float(n) for n in re.findall(r"\d+", quote)]
    if day.day == day.month:
        return numbers.count(day.day) >= 2
    return {day.day, day.month} <= set(numbers)


def _checked(
    found: FoundFact,
    passages: list[Passage],
    file: StoredFile,
    currency: str | None,
    language: str = "en",
) -> Found | str:
    """The fact, or what is wrong with it."""
    quote = _plain(found.quote).strip("\"'. ")
    where = next((p for p in passages if quote and quote in _plain(p.text)), None)
    if not where:
        return f'The quote "{found.quote[:80]}" is not in the file word for word'
    if found.kind == "text" and (price := _PRICE.match((found.text or "").strip())):
        # As a number it can be compared with the price on another page.
        digits = re.sub(r"\s", "", price[1])
        found = found.model_copy(
            update={"kind": "number", "number": float(digits), "unit": price[2]}
        )
    written = numbers_in(found.quote)
    certain, value = found.certain and not where.scanned, None
    doubt = _doubt(found.doubt, written)
    if found.kind == "number":
        # The first part of the unit decides, so 5:30 minutes per km is a time too.
        first = re.split(r"\s*/\s*|\s+per\s+", (found.unit or "").strip())[0]
        one = amount(1, first)
        clock = None
        if found.number is not None and one.dimensions == {"hours": 1}:
            clock = clock_time(found.number, one.value < 1, found.quote)
        if clock:
            value, sure = clock
            value = round(math.copysign(value, found.number), 4)
            if not sure:
                certain, doubt = False, doubt or _TWO_WAYS[language]
        elif found.number is None or abs(found.number) not in {abs(n) for n in written}:
            return f'"{found.label}": the number must be written in the quote'
        elif is_end_of_range(found.number, found.quote):
            return (
                f'"{found.label}": the quote gives a range, so one number is wrong. '
                'Use kind "text" with both ends'
            )
        else:
            value = found.number
    elif found.kind == "date":
        try:
            day = date.fromisoformat(found.date or "")
        except ValueError:
            return f'"{found.label}": date must be a real date as YYYY-MM-DD'
        if not written_out(day, found.quote, written):
            return f'"{found.label}": the quote gives no day and month. Use kind "text" instead'
        # A year that is not written out was guessed.
        certain, value = certain and day.year in written, day.isoformat()
    else:
        value = (found.text or "").strip()
        if not value:
            return f'"{found.label}": text is missing'
        if made_up := unsupported(value, written) + unsupported_words(value, written):
            return f'"{found.label}": the number {made_up[0]} is not in the quote'
    return Found(
        label=found.label,
        input=found.kind,
        value=value,
        unit=_currency(found.unit, currency) if found.kind == "number" else None,
        answers=found.answers,
        evidence=Evidence(
            file_id=file.id,
            file=file.name,
            place=where.place,
            where=where.where,
            quote=" ".join(found.quote.split()),
            doubt=doubt,
            scanned=where.scanned,
            certain=certain,
            file_changed_at=file.changed_at,
            found_at=datetime.now(UTC).isoformat(),
        ),
    )


# What someone has now, and what is said about now.
_HAS = re.compile(
    r"(?i)\b(?:saldo\w*|balance|saved|savings?|sparat|sparade|sparkapital|sparande\w*|sparkonto\w*|besparing\w*|so far|hittills)\b"
)
_EACH = re.compile(
    r"(?i)\b(?:per|each|every|monthly|weekly|average|varje|genomsnitt\w*|snitt\w*|månads\w+|månatlig\w*)\b"
)
_NOW = re.compile(
    r"(?i)\b(?:current(?:ly)?|now(?:adays)?|at the moment|nu|just nu|nuvarande|för närvarande|idag|i dag)\b"
)
_RECENT_DAYS = 183
# "How much can you save each month?" asks about what comes, which a table does not show.
_ABLE = re.compile(
    r"(?i)\b(?:how (?:much|many)|what|hur (?:mycket|många)|vad)\b.*"
    r"\b(?:can|could|able|willing|plan to|want to|kan|kunna|skulle|vill|tänker|planerar)\b"
)
_SAME_AVERAGE = 0.05  # two ways to count the same average differ less than this
MOVED = 0.15  # an average that has changed by more than this share
_BALANCE = re.compile(
    r"(?i)\b(?:saldo\w*|balance|på (?:ditt |mitt )?konto\w*|in (?:your|my) account|savings?|sparat|sparande\w*|sparkonto\w*)\b"
)
_PERIODS = {
    "en": {"dag": "day", "vecka": "week", "månad": "month", "år": "year"},
    "sv": {"day": "dag", "week": "vecka", "month": "månad", "year": "år"},
}


def in_language(unit: str | None, language: str) -> str | None:
    """`SEK per month` or `SEK per månad`. The calculations understand both."""
    words = _PERIODS[language]
    return unit and re.sub(
        rf"(?i)(?<=per )(?:{'|'.join(words)})\b", lambda m: words[m[0].lower()], unit
    )


def is_history(fact: Fact) -> bool:
    """What a table shows per month or week. It says how it has been, and is no limit for what the user can
    do from now on."""
    found = fact.source == "file" and fact.evidence and fact.evidence.sql
    return bool(found) and _per_time(fact.unit)


def asks_what_is_possible(question: str) -> bool:
    return bool(_ABLE.search(question))


def _per_time(unit: str | None) -> bool:
    return amount(1, unit).dimensions.get("days", 0) < 0


def _reads(sql: str) -> set[str]:
    """The columns and the texts that a query names, without dates and formats."""
    names = re.findall(r"""(?:"([^"]+)"|'([^']+)')""", sql)
    return {n.casefold() for pair in names for n in pair if n and not re.search(r"%|^\d{4}-", n)}


def same_average(fact: Fact, value, unit: str | None, evidence: Evidence) -> bool:
    """Two averages of the same rows, only counted in slightly different ways."""
    if not is_history(fact) or fact.status not in ("known", "unsure") or not evidence.sql:
        return False
    if not isinstance(value, int | float) or fact.evidence.file_id != evidence.file_id:
        return False
    a, b = amount(fact.value, fact.unit), amount(value, unit)
    return (
        a.dimensions == b.dimensions
        and abs(a.value - b.value) <= _SAME_AVERAGE * max(abs(a.value), abs(b.value))
        and _reads(fact.evidence.sql) == _reads(evidence.sql)
    )


def _names(sql: str, column: str) -> bool:
    return bool(re.search(rf"(?<!\w){re.escape(column)}(?!\w)", sql, re.IGNORECASE))


def _has_moved(series: Series, start: date) -> bool:
    """The newest numbers are clearly others than the usual ones, so an average of all misleads. Payments
    of several kinds say nothing about that."""
    if series.signed or series.groups:
        return False
    [(recent,)] = series.query(
        f"SELECT avg(v) FROM (SELECT {series.day} AS d, {quoted(series.values)} AS v FROM "
        f"{quoted(series.table)}) WHERE d >= {literal(start)}"
    )
    return recent is not None and abs(recent - series.average) > MOVED * abs(series.average)


def _limited(sql: str) -> bool:
    """The query leaves out older rows."""
    return bool(
        re.search(
            r"(?i)\blimit\s+\d|\b(?:where|having|qualify)\b.*(?:\d{4}|interval)", sql, re.DOTALL
        )
    )


def _misread(
    sql: str,
    found: FoundQuery,
    question: str | None,
    query: Query,
    file: StoredFile,
    listed: Callable[[], list[Series]] = list,
) -> str | None:
    """What is wrong with a query that runs but does not say what it seems to. `listed` are the numbers
    over time in the file."""
    if not any(re.search(rf"(?i)\b{re.escape(t['name'])}\b", sql) for t in file.tables):
        return "the query must read one of the tables, not numbers you wrote yourself"

    def is_signed(table: dict, column: dict) -> bool:
        if column["type"] in ("DATE", "TIMESTAMP", "VARCHAR", "BOOLEAN"):
            return False
        name = column["name"].replace('"', '""')
        try:
            _, [(low, high)] = query(f'SELECT min("{name}"), max("{name}") FROM "{table["name"]}"')
            return low is not None and float(low) < 0 < float(high)
        except (BadQuery, TypeError, ValueError):
            return False

    signed = any(is_signed(t, c) for t in file.tables for c in t["columns"])
    if signed and "abs(" not in sql.lower() and re.search(r"(?i)\)\s*-\s*\(*\s*sum\s*\(", sql):
        return "costs are negative in this table already, so add the sums instead of subtracting"
    columns = " ".join(c["name"] for t in file.tables for c in t["columns"])
    about = f"{found.label} {found.how} {question or ''}"
    if (
        re.search(r"(?i)\bsum\s*\(", sql)
        and _BALANCE.search(about)
        and not _BALANCE.search(columns)
        and not _EACH.search(f"{found.label} {found.unit or ''}")
    ):
        return "payments added up are not a balance. Leave this out, the user is asked instead"
    used = [s for s in listed() if _names(sql, s.values)]
    # The label can be "the latest month" and the question about what there is today.
    what = f"{found.label} {question or ''}"
    has = _HAS.search(what) and not _EACH.search(f"{what} {found.unit or ''}")
    if has and any(s.apart for s in used) and not re.search(r"(?i)\bavg\s*\(", sql):
        return (
            "each row is an amount of its own, such as what one month gave, so this does not show how much "
            "there is now. Give the average per period instead, or leave it out"
        )
    usual = re.search(r"(?i)\b(?:avg|sum|median)\s*\(", sql) and _EACH.search(about)
    if used and usual and not _limited(sql):
        one = used[0]
        start = one.last - timedelta(days=_RECENT_DAYS)
        long = one.first < start - timedelta(days=_RECENT_DAYS)
        if long and (_NOW.search(question or "") or _has_moved(one, start)):
            return (
                f"the rows go back to {one.first}, and what counts is how it is now. Use only the rows "
                f'from {start.strftime("%Y-%m")} on, by "{one.dates}", and say so in how'
            )
    monthly = re.search(r"(?i)\b(?:month|månad)", found.unit or "")
    if monthly and re.search(r"(?i)\bavg\s*\(", sql) and "group by" not in sql.lower():
        for table in file.tables:
            for column in (
                c["name"] for c in table["columns"] if c["type"] in ("DATE", "TIMESTAMP")
            ):
                name = column.replace('"', '""')
                _, [(rows, months)] = query(
                    f"""SELECT count(*), count(DISTINCT strftime("{name}", '%Y-%m'))
                    FROM "{table["name"]}" """
                )
                if rows > months:
                    return (
                        "avg gives the average per row, and there are several rows per month. Divide "
                        f"the sum by count(DISTINCT strftime(\"{column}\", '%Y-%m'))"
                    )
    return None


def _calculated(
    found: FoundQuery,
    query: Query,
    file: StoredFile,
    currency: str | None,
    question: str | None = None,
    listed: Callable[[], list[Series]] = list,
) -> Found | str:
    sql = found.sql.strip().rstrip(";")
    try:
        _, rows = query(sql)
    except BadQuery as error:
        return f'"{found.label}": {error}'
    if len(rows) != 1 or len(rows[0]) != 1:
        return f'"{found.label}": the query must return exactly one row with one column'
    if wrong := _misread(sql, found, question, query, file, listed):
        return f'"{found.label}": {wrong}'
    if made_up := unsupported(found.how, numbers_in(sql)):
        return f'"{found.label}": how may not name the number {made_up[0]}'
    value = rows[0][0]
    if value is None or value == "":
        return f'"{found.label}": the result is empty'
    kind = "text"
    if isinstance(value, bool):
        value = str(value).lower()
    elif isinstance(value, int | float):
        kind, value = "number", round(float(value), 2)
    elif re.fullmatch(r"\d{4}-\d\d-\d\d(?: 00:00:00)?", value):
        kind, value = "date", value[:10]
    return Found(
        label=found.label,
        input=kind,
        value=value,
        unit=_currency(found.unit, currency) if kind == "number" else None,
        answers=found.answers,
        evidence=Evidence(
            file_id=file.id,
            file=file.name,
            place="table",
            where="",
            sql=sql,
            how=found.how.strip(),
            doubt=_doubt(found.doubt, numbers_in(sql)),
            scanned=False,
            # Code can check the sum but not that it is the right sum, so the user always confirms.
            certain=False,
            file_changed_at=file.changed_at,
            found_at=datetime.now(UTC).isoformat(),
        ),
    )


# Comparing with what is known


def agree(fact: Fact, found: Found) -> bool | None:
    """Whether two values say the same. None if they cannot be about the same thing."""
    numbers = isinstance(fact.value, int | float), isinstance(found.value, int | float)
    if numbers == (True, True):
        a, b = amount(fact.value, fact.unit), amount(found.value, found.unit)
        if a.dimensions != b.dimensions:
            return None
        return abs(a.value - b.value) <= 0.01 * max(abs(a.value), abs(b.value), 1e-9)
    if any(numbers):
        return None
    return _plain(str(fact.value)) == _plain(str(found.value))


_OFFICIAL = {"rate", "statistic"}


def _day_of(evidence: Evidence) -> date | None:
    """When it was true, as far as the source says."""
    if evidence.online:
        return evidence.online.observed
    try:
        return date.fromisoformat(evidence.file_changed_at[:10])
    except ValueError:
        return None


def pick(fact: Fact, found: Found, source: str, today: date) -> tuple[bool, str]:
    """Which of two different answers to use. True if it is the found one, and why."""
    if fact.source in ("goal", "answer") or not fact.evidence:
        return False, "own_words"
    if fact.source != source:
        return source == "file", "own_file"
    before, new = fact.evidence, found.evidence
    if (before.place in _OFFICIAL) != (new.place in _OFFICIAL):
        return new.place in _OFFICIAL, "official"
    old = [bool(e.online and e.online.old_after <= today) for e in (before, new)]
    if old[0] != old[1]:
        return old[0], "newer"
    if before.certain != new.certain:
        return new.certain, "clearer"
    days = _day_of(before), _day_of(new)
    if all(days) and days[0] != days[1]:
        return days[1] > days[0], "newer"
    # The results of a search are read with the best one first.
    return False, "first"


_LIMIT = re.compile(
    r"\b(?:max\w*|at most|limit\w*|budget\w*|afford|willing to pay|högst\w*|gräns\w*|råd med)\b",
    re.IGNORECASE,
)
_PRICE_WORD = re.compile(
    r"\b(?:\w*pris(?:et|er)?|\w*prices?|costs?|kostar|\w*kostnad(?:en|er)?)\b", re.IGNORECASE
)
_ABOUT_USER = re.compile(
    r"\b(?:you|your|yours|yourself|(?-i:I)|my|du|dig|din|ditt|dina|ni|er|jag|min|mitt|mina)\b",
    re.IGNORECASE,
)
_SITE = re.compile(r"\b[\w-]+(?:\.[\w-]+)*\.[a-z]{2,}\b", re.IGNORECASE)


def _is_limit(fact: Fact) -> bool:
    """What the user can pay at most. A price is compared with it, and never says something else."""
    return fact.role == "spending_limit" or bool(_LIMIT.search(f"{fact.label} {fact.name or ''}"))


def asks_for_limit(question: str) -> bool:
    """Not only what something costs."""
    return bool(_LIMIT.search(question)) or not _PRICE_WORD.search(question)


def shop_price(label: str, evidence: Evidence | None) -> str | None:
    """The website, if this is a price on one. Two shops can have different prices, and both are true."""
    online = evidence and evidence.online
    return (
        evidence.file if online and online.source == "page" and _PRICE_WORD.search(label) else None
    )


def _names_site(text: str, site: str) -> bool:
    return max(site.split(".")[:-1] or [site], key=len).casefold() in text.casefold()


def page_may_answer(question: Fact, site: str) -> bool:
    """A question about the world, such as the price in a shop. What is true for the user, only they know."""
    text = f"{question.label} {question.name or ''}"
    if _ABOUT_USER.search(text) or _is_limit(question):
        return False
    return not _SITE.search(text) or _names_site(text, site)


def _meant(item: Found, facts: Iterable[Fact], source: str) -> Fact | None:
    """The fact that a found one is about. The model often points at the budget when it has read a price."""
    facts = list(facts)
    target = next((f for f in facts if f.ref == item.answers), None)
    if target and _is_limit(target) and (source == "web" or not _LIMIT.search(item.label)):
        target = None
    site = shop_price(item.label, item.evidence)
    if target and site and target.value is not None:
        other = shop_price(target.label, target.evidence)
        if other and other != site:
            target = None  # the price in another shop
    if target or not site:
        return target
    one = amount(1, item.unit) if item.input == "number" else None
    return next(
        (
            f
            for f in facts
            if one
            and f.status in ("asked", "unknown")
            and f.input == "number"
            and amount(1, f.unit).dimensions == one.dimensions
            and page_may_answer(f, site)
            and _PRICE_WORD.search(f"{f.label} {f.name or ''}")
            and (_names_site(f"{f.label} {f.name or ''}", site) or _similar(f.label, item.label))
        ),
        None,
    )


def merge(
    facts: list[Fact], found: list[Found], source: str = "file", today: date | None = None
) -> list[Fact]:
    """New and changed facts. When two sources differ, code picks one. The other is kept with the reason, so
    that the user can change it. One that keeps the number of the fact is always the one in use."""
    all_facts = {f.number: f for f in facts}
    changed: dict[int, Fact] = {}

    def save(fact: Fact) -> None:
        all_facts[fact.number] = changed[fact.number] = fact

    for item in found:
        sure = item.evidence.certain
        # An uncertain fact from a file is about the user, so only they know. One from a page is left out.
        status = "known" if sure else "unsure" if source == "file" else "unused"
        reason = "unsure" if status == "unused" else None
        target = _meant(item, all_facts.values(), source)
        site = shop_price(item.label, item.evidence)
        conflict = None
        if target and target.status in ("asked", "unknown") and (sure or source == "file"):
            fits = target.input == item.input or target.input == "text"
            if target.input == "choice":
                fits = item.value in target.options
            if target.input == "number" and fits:
                asked, given = amount(1, target.unit), amount(1, item.unit)
                fits = asked.dimensions == given.dimensions
            if fits:
                save(
                    target.model_copy(
                        update={
                            "source": source,
                            "status": status,
                            "value": str(item.value) if target.input == "text" else item.value,
                            "unit": item.unit if target.input == "number" else target.unit,
                            "evidence": item.evidence,
                        }
                    )
                )
                continue
        elif target and target.value is not None:
            same = agree(target, item)
            if same:
                continue
            if same is False:
                wins, reason = pick(target, item, source, today or date.today())
                conflict, status = target.number, "unused"
                if wins:
                    # They change places, so that all that points at the number gets the better one.
                    used = {
                        "source": source, "status": "known", "value": item.value,
                        "unit": item.unit, "evidence": item.evidence,
                    }  # fmt: skip
                    save(target.model_copy(update=used))
                    item = Found(
                        target.label, target.input, target.value, target.unit, None, target.evidence
                    )
        if conflict is None and any(
            same_average(f, item.value, item.unit, item.evidence) for f in all_facts.values()
        ):
            continue
        # The model does not always say that it is a fact that is known.
        if conflict is None and any(
            f.value is not None
            and (not site or shop_price(f.label, f.evidence) in (None, site))
            and agree(f, item)
            and (_similar(f.label, item.label) or _same_online(f, item))
            for f in all_facts.values()
        ):
            continue
        # With several shops it must show which one it is.
        label = (
            f"{item.label} ({site})" if site and not _names_site(item.label, site) else item.label
        )
        save(
            Fact(
                number=max(all_facts, default=0) + 1,
                source="web" if item.evidence.online else "file",
                status=status,
                label=label,
                input=item.input,
                unit=item.unit,
                value=item.value,
                evidence=item.evidence,
                conflicts_with=conflict,
                left_out=reason,
            )
        )
    return list(changed.values())


def _same_online(fact: Fact, found: Found) -> bool:
    """Two websites use different words for the same thing. The same value and one word in common are
    enough, but only between two pages: one page can give the same price for two things."""
    one, other = fact.evidence and fact.evidence.online, found.evidence.online
    if not one or not other or one.url == other.url or found.input == "text":
        return False

    def stems(label: str) -> set[str]:
        return {w[:5] for w in re.findall(r"[^\W\d_]{4,}", label.lower())}

    return bool(stems(fact.label) & stems(found.label))


def _similar(a: str, b: str) -> bool:
    one, other = (set(re.findall(r"\w+", text.lower())) for text in (a, b))
    return len(one & other) >= 0.5 * min(len(one), len(other))


# Searching


class Search:
    """`ask` is the pipeline's way to call the model."""

    def __init__(self, ask: Callable, understanding: Understanding, today: date, language: str):
        self._ask, self._understanding, self._today = ask, understanding, today
        self._language = language

    def __call__(
        self, source: Source, facts: list[Fact], questions: list[Fact] | None = None
    ) -> tuple[list[Fact], dict]:
        """Changed facts, and how much was read. With `questions`, only answers to them."""
        found: list[Found] = []
        read = {"parts": len(source.passages), "read": 0}
        if source.passages:
            calls = 1 if questions else SEARCH_CALLS
            groups = batches(source.passages, self._words(source, questions, calls), calls)
            read["read"] = sum(map(len, groups))
            for group in groups:
                found += self._in_text(source.file, group, facts, questions)
        # A sum cannot answer an open question in words.
        fitting = [q for q in questions or [] if q.input != "text"]
        if source.file.tables and (fitting or not questions):
            found += self._in_tables(source, facts, fitting)
        if questions:
            wanted = {q.ref for q in questions}
            found = [f for f in found if f.answers in wanted]
        changed = merge(facts, found, today=self._today)
        if questions:
            # What does not fit the question is no answer. The file has been read for other facts already.
            changed = [f for f in changed if f.ref in wanted]
        return changed, read

    def on_page(
        self, page: Page, address: str, wanted: str | None, facts: list[Fact], now
    ) -> list[Fact]:
        """Facts from a web page. They are not about the user, so they never answer a question about
        the user without being confirmed. A question about a price in a shop they can answer."""
        words = {w.casefold() for text in (wanted, self._understanding.target) if text
                 for w in re.findall(r"\w+", text)}  # fmt: skip
        groups = batches(page.passages, words, 1)
        if not groups:
            return []
        observed = date.fromisoformat(page.published) if page.published else None
        file = StoredFile(
            id="", name=page.site, size=0, changed_at=page.published or "", added_at="",
            status="ready",
        )  # fmt: skip
        online = Online(
            source="page", url=address, title=page.title, observed=observed,
            fetched_at=now.isoformat(),
            old_after=(observed or now.date()) + timedelta(days=PAGE_OLD_DAYS),
        )  # fmt: skip
        found = self._in_text(file, groups[0], facts, None, page=page, wanted=wanted)
        for item in found:
            evidence = item.evidence
            evidence.online = online
            if wanted is None and item.input == "number" and not evidence.doubt:
                # The user gave this page, and the number stands on it. The model has no doubt to name.
                evidence.certain = True
                target = next((f for f in facts if f.ref == item.answers), None)
                if target and target.value is None and not page_may_answer(target, page.site):
                    item.answers = None  # it is no answer to that question, but true in itself
            if item.answers:
                target = next((f for f in facts if f.ref == item.answers), None)
                if (
                    target
                    and target.status in ("asked", "unknown")
                    and not _is_limit(target)
                    and not page_may_answer(target, page.site)
                ):
                    evidence.certain = False
        return merge(facts, found, "web", self._today)

    def _words(self, source: Source, questions: list[Fact] | None, calls: int) -> set[str]:
        """Words to look for, in the language of the file. Only needed when it is long."""
        if sum(len(p.text) for p in source.passages) <= calls * SEARCH_SIZE:
            return set()
        wanted = [q.label for q in questions or []] or [
            self._understanding.target,
            *self._understanding.success,
            *self._understanding.constraints,
        ]
        try:
            answer = self._ask(
                "read_files",
                prompts.words_in(source.file.name, source.passages[0].text[:1500], wanted),
                prompts.SEARCH_WORDS,
                SearchWords,
            )
            words = answer.words
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            words = []
        return {w.casefold() for text in [*words, *wanted] for w in re.findall(r"\w+", text)}

    def _in_text(
        self, file, passages, facts, questions, *, page: Page | None = None, wanted=None
    ) -> list[Found]:
        results: list[Found] = []
        # A Norwegian shop means its own kroner.
        currency = _KRONA.get(page.site.rpartition(".")[2]) if page else None
        currency = currency or ("SEK" if page else self._understanding.currency)

        # Shops and products have numbers in their names, and the label may say which one it is.
        named = (
            [page.url, self._understanding.target, *(q.label for q in questions or [])]
            if page
            else []
        )
        in_names = numbers_in(" ".join(named))

        def checked(f: FoundFact) -> Found | str:
            result = _checked(f, passages, file, currency, self._language)
            if page and isinstance(result, Found):
                # The label goes into later prompts, so it must not say more than the page does.
                said = numbers_in(f.quote) | in_names
                if made_up := unsupported(f.label, said) + unsupported_words(f.label, said):
                    return f'"{f.label}": the number {made_up[0]} is not in the quote'
                if isinstance(result.value, str) and len(result.value) > 200:
                    return f'"{f.label}": text must be one short sentence'
            return result

        def check(answer: FoundFacts) -> list[str]:
            results.clear()
            for f in answer.facts:
                f.unit = in_language(f.unit, self._language)
            found = [checked(f) for f in answer.facts]
            results.extend(f for f in found if isinstance(f, Found))
            return [problem for problem in found if isinstance(problem, str)]

        def drop_wrong(answer: FoundFacts) -> None:
            answer.facts = [f for f in answer.facts if isinstance(checked(f), Found)]

        return self._run(
            prompts.page_text(page, passages, wanted)
            if page
            else prompts.file_text(file.name, passages),
            prompts.FIND_ON_PAGE if page else prompts.FIND_FACTS,
            FoundFacts,
            facts,
            questions,
            results,
            check=check,
            without=drop_wrong,
        )

    def _in_tables(self, source: Source, facts, questions) -> list[Found]:
        results: list[Found] = []
        currency = self._understanding.currency

        # Also the open questions that a new fact may answer.
        asked = {f.ref: f.label for f in [*facts, *(questions or [])]}

        @cache
        def listed() -> list[Series]:
            def every(sql: str) -> list[tuple]:
                return source.query(sql, rows_max=DATES_MAX)[1]

            return find([(source.file, every)], self._today)

        def calculated(q: FoundQuery) -> Found | str:
            if (
                q.unit
                and re.search(r"(?i)\b(?:avg|sum|median)\s*\(", q.sql)
                and _EACH.search(q.label)
            ):
                # "Average monthly savings" in kr is kr per month.
                label = re.sub(r"(?i)\bmånad(?:s|lig)\w*", "per månad", q.label)
                q.unit = in_language(with_period(q.unit, label), self._language)
            question = asked.get(q.answers)
            if question and asks_what_is_possible(question) and _per_time(q.unit):
                if questions:
                    return (
                        f'"{q.label}": this shows how it has been, and the question is what the user can do '
                        "from now on. Leave it out, the user is asked"
                    )
                q.answers = question = None  # true in itself, but no answer to that
            return _calculated(q, source.query, source.file, currency, question, listed)

        def check(answer: FoundQueries) -> list[str]:
            results.clear()
            for q in answer.queries:
                q.unit = in_language(q.unit, self._language)
            checked = [calculated(q) for q in answer.queries]
            results.extend(f for f in checked if isinstance(f, Found))
            return [problem for problem in checked if isinstance(problem, str)]

        def drop_wrong(answer: FoundQueries) -> None:
            answer.queries = [q for q in answer.queries if isinstance(calculated(q), Found)]

        return self._run(
            prompts.tables_text(source.file.name, source.file.tables),
            prompts.FIND_IN_TABLES,
            FoundQueries,
            facts,
            questions,
            results,
            check=check,
            without=drop_wrong,
        )

    def _run(self, content, instructions, shape, facts, questions, results, **options):
        user = prompts.situation(self._understanding, facts, self._today) + "\n" + content
        instructions += prompts.FIND_ANSWERS if questions else prompts.FIND_NEW
        instructions += prompts.FIND_LANGUAGE.format(language=prompts.LANGUAGES[self._language])
        if questions:
            user += "\n" + prompts.open_questions(questions)
        try:
            self._ask(
                "read_files", user, instructions, shape, self._understanding.stakes, **options
            )
        except ModelError as error:
            if error.code != "bad_answer":
                raise
            # The file is no use to the model, but the plan can still be made.
            return []
        return results
