"""Routes for the interview and the plan."""

from datetime import date
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from ..config.live import LINKS_MAX
from ..db.plans import PlanStore
from ..files.shelf import Shelf
from ..live.gateway import Live
from ..live.net import origin
from ..models import ModelError
from ..planning.numbers import numbers_in
from ..planning.planner import Planner
from ..planning.schemas import Fact, Lookup, SavedPlan, Understanding
from ..planning.sources import first_request
from ..planning.verdict import blocker
from ..planning.watching import Watcher


class Run(BaseModel):
    kind: Literal["understand", "questions", "plan"]
    language: Literal["en", "sv"]
    go_on: bool = False
    look_up: Literal["yes", "again", "no"] = "yes"


class GivenAnswer(BaseModel):
    number: int
    # None means "I don't know".
    value: str | float | None = Field(default=None)


class NewFile(BaseModel):
    path: str = Field(max_length=4096)


class LookupChoice(BaseModel):
    number: int
    approve: bool
    # The user's own words, if they have changed the query.
    query: str | None = Field(default=None, max_length=300)


class LeftOut(BaseModel):
    """A forecast that is not about the goal."""

    key: str = Field(max_length=2000)
    leave_out: bool


class NewLink(BaseModel):
    url: str = Field(max_length=2000)


class NewSource(BaseModel):
    custom: str = Field(max_length=32)


class Decision(BaseModel):
    """What the user says about something found in a file or online. `use` replaces the value it conflicts
    with, `both` keeps the two as different things, and `skip` leaves it out."""

    number: int
    choice: Literal["use", "both", "skip"]


def _decide(facts: dict[int, Fact], decision: Decision) -> list[Fact]:
    fact = facts[decision.number]
    settled = {"conflicts_with": None, "left_out": None}
    if fact.status == "unused" and decision.choice != "skip":
        # Myriad picked another one, and the user changes that.
        changed = [fact.model_copy(update=settled | {"status": "known"})]
        other = facts.get(fact.conflicts_with or 0)
        if other and decision.choice == "use":
            if other.source == "goal":
                raise ModelError("change_goal_instead", other.label)
            left = {"status": "unused", "conflicts_with": fact.number, "left_out": "you"}
            changed.append(other.model_copy(update=left))
        return changed
    if decision.choice == "skip":
        if fact.why and fact.conflicts_with is None:
            # A question that the file tried to answer. The user is asked instead.
            back = {"status": "asked", "source": "answer", "value": None, "evidence": None}
            return [fact.model_copy(update=back)]
        return [fact.model_copy(update={"status": "unused"})]
    changed = [fact.model_copy(update={"status": "known"})]
    other = facts.get(fact.conflicts_with or 0)
    if other and decision.choice == "use":
        if other.source == "goal":
            # The goal's own words would still say something else.
            raise ModelError("change_goal_instead", other.label)
        changed.append(other.model_copy(update={"status": "unused"}))
    return changed


def _checked(fact: Fact, value: str | float | None) -> Fact:
    if isinstance(value, str):
        value = value.strip()[:2000]
    # From now on it is the user's own answer, also if it came from a file.
    own = {"source": "goal" if fact.source == "goal" else "answer", "evidence": None}
    if value in (None, ""):
        return fact.model_copy(update=own | {"status": "unknown", "value": None})
    try:
        if fact.input == "number":
            value = float(value)
            if not abs(value) < 1e15:
                raise ValueError
        elif fact.input == "date":
            value = date.fromisoformat(str(value)).isoformat()
        elif not isinstance(value, str):
            raise ValueError
    except ValueError as error:
        raise ModelError("wrong_answer", fact.label) from error
    return fact.model_copy(update=own | {"status": "known", "value": value})


def _follow_goal(facts: list[Fact], before: Understanding, after: Understanding) -> list[Fact]:
    """Keeps the numbers from the goal in step with its text when the user corrects it."""

    def numbers(goal: Understanding) -> set[float]:
        return numbers_in(" \n ".join([goal.target, *goal.success, *goal.constraints]))

    old, new = numbers(before), numbers(after)
    gone = [f for f in facts if f.source == "goal" and f.value in old - new]
    added = new - old
    if len(gone) == len(added) == 1:
        return [gone[0].model_copy(update={"value": added.pop()})]
    # It is not clear which number replaced which, so none of them is used.
    return [f.model_copy(update={"status": "unknown", "value": None}) for f in gone]


def _shown(item: Lookup, live: Live, watcher: Watcher) -> dict:
    """With exactly what would be sent, as long as it has not been."""
    request = None
    if item.status in ("proposed", "approved"):
        try:
            wanted = first_request(item, live)
            request = live.preview(*wanted) if wanted else None
        except ModelError:
            request = None
    # What it takes to watch the value, for sources that can be asked again.
    every = watcher.every(item) if item.key and item.status == "done" else None
    return item.model_dump(mode="json") | {"request": request, "key": item.key, "every": every}


def plan_routes(plans: PlanStore, planner: Planner, shelf: Shelf, watcher: Watcher) -> APIRouter:
    routes = APIRouter(prefix="/projects/{project_id}")

    def must_exist(project_id: str) -> None:
        if plans.goal(project_id) is None:
            raise HTTPException(404, "No such project")

    def must_be_still(project_id: str) -> None:
        """Facts must not change while a plan is made from them."""
        must_exist(project_id)
        if planner.running_project == project_id:
            raise ModelError("already_planning")
        planner.dismiss(project_id)

    @routes.get("")
    def project(project_id: str) -> dict:
        must_exist(project_id)
        # The job is read first. If it ends in between, the next poll shows the result.
        job = planner.job(project_id)
        versions = plans.versions(project_id)
        latest = plans.plan(project_id, versions[0]["version"]) if versions else None
        understanding = plans.understanding(project_id)
        found = planner.blockers.get(project_id)
        early = found[0] if found else None
        if not early and understanding:
            # A date that has passed needs no model, so the user is told at once.
            early = blocker(understanding, [], date.today())
        return {
            "id": project_id,
            "goal": plans.goal(project_id),
            "stage": plans.stage(project_id),
            "understanding": understanding,
            "outdated": plans.outdated(project_id),
            "facts": plans.facts(project_id),
            "files": shelf.store.files(project_id),
            "lookups": [_shown(item, planner.live, watcher) for item in plans.lookups(project_id)],
            "watches": [watcher.view(w) for w in watcher.watches(project_id)],
            "online": {
                "mode": planner.live.mode,
                "search": planner.live.search_name(),
                "custom": [{"id": s.id, "name": s.name} for s in planner.live.custom],
            },
            "job": job,
            "blocker": early,
            "blocker_checks": found[1] if found else [],
            "versions": versions,
            "latest": latest,
            "not_forecast": plans.left_out(project_id),
            "track": planner.tracks.view(project_id, planner.today()),
        }

    @routes.post("/run", status_code=202)
    def run(project_id: str, choice: Run) -> None:
        must_exist(project_id)
        planner.start(
            project_id, choice.kind, choice.language, go_on=choice.go_on, look_up=choice.look_up
        )

    @routes.post("/cancel", status_code=202)
    def cancel(project_id: str) -> None:
        planner.cancel(project_id)

    @routes.put("/understanding", status_code=204)
    def correct(project_id: str, understanding: Understanding) -> None:
        must_be_still(project_id)
        before = plans.understanding(project_id)
        if before:
            facts = _follow_goal(plans.facts(project_id), before, understanding)
            plans.save_facts(project_id, facts)
        plans.save_understanding(project_id, understanding)
        planner.blockers.pop(project_id, None)

    @routes.put("/answers", status_code=204)
    def answer(project_id: str, answers: list[GivenAnswer]) -> None:
        must_be_still(project_id)
        facts = {f.number: f for f in plans.facts(project_id)}
        if any(a.number not in facts for a in answers):
            raise HTTPException(404, "No such question")
        plans.save_facts(project_id, [_checked(facts[a.number], a.value) for a in answers])
        planner.blockers.pop(project_id, None)

    @routes.put("/found", status_code=204)
    def decide(project_id: str, decisions: list[Decision]) -> None:
        must_be_still(project_id)
        for decision in decisions:
            facts = {f.number: f for f in plans.facts(project_id)}
            if decision.number not in facts or facts[decision.number].source not in (
                "file",
                "web",
            ):
                raise HTTPException(404, "Nothing found with this number")
            plans.save_facts(project_id, _decide(facts, decision))
        planner.blockers.pop(project_id, None)

    @routes.put("/forecasts", status_code=204)
    def leave_out(project_id: str, choice: LeftOut) -> None:
        """Counts from the next plan. The one that is made keeps what it was made from."""
        must_be_still(project_id)
        plans.leave_out(project_id, choice.key, choice.leave_out)

    @routes.put("/lookups", status_code=204)
    def approve(project_id: str, choices: list[LookupChoice]) -> None:
        must_be_still(project_id)
        waiting = {
            item.number: item
            for item in plans.lookups(project_id)
            if item.status in ("proposed", "approved")
        }
        if any(c.number not in waiting for c in choices):
            raise HTTPException(404, "Nothing to look up with this number")
        changed = []
        for choice in choices:
            item = waiting[choice.number]
            new = {"status": "approved" if choice.approve else "skipped"}
            query = " ".join((choice.query or "").split())
            if item.kind == "search" and len(query) >= 2:
                new["query"] = query
            changed.append(item.model_copy(update=new))
        plans.save_lookups(project_id, changed)

    @routes.post("/links", status_code=201)
    def add_link(project_id: str, new: NewLink) -> dict:
        """A web page that the user wants Myriad to read. Adding it is the approval."""
        must_be_still(project_id)
        url = new.url.strip()
        if "://" not in url:
            url = f"https://{url}"
        origin(url)
        lookups = plans.lookups(project_id)
        links = [item for item in lookups if item.kind == "page"]
        if any(item.url == url and item.status in ("proposed", "approved") for item in links):
            raise ModelError("link_added_already")
        if len(links) >= LINKS_MAX:
            raise ModelError("too_many_links")
        number = max((item.number for item in lookups), default=0) + 1
        plans.save_lookups(
            project_id, [Lookup(number=number, kind="page", status="approved", url=url)]
        )
        return {"number": number}

    @routes.post("/sources", status_code=201)
    def add_source(project_id: str, new: NewSource) -> dict:
        """One of the user's own sources. Adding it is the approval, as with a page."""
        must_be_still(project_id)
        source = next((s for s in planner.live.custom if s.id == new.custom), None)
        if not source:
            raise ModelError("source_removed")
        lookups = plans.lookups(project_id)
        same = [i for i in lookups if i.custom == source.id]
        if any(i.status in ("proposed", "approved") for i in same):
            raise ModelError("source_added_already")
        number = max((item.number for item in lookups), default=0) + 1
        item = Lookup(
            number=number, kind="custom", status="approved", custom=source.id, name=source.name
        )
        plans.save_lookups(project_id, [item])
        return {"number": number}

    @routes.delete("/lookups/{number}", status_code=204)
    def remove_lookup(project_id: str, number: int) -> None:
        must_be_still(project_id)
        if not plans.drop_lookup(project_id, number):
            raise HTTPException(404, "Nothing to remove")

    @routes.post("/files", status_code=201)
    def add_file(project_id: str, new: NewFile) -> dict:
        must_exist(project_id)
        return {"id": shelf.add(project_id, Path(new.path)).id}

    @routes.delete("/files/{file_id}", status_code=204)
    def remove_file(project_id: str, file_id: str) -> None:
        must_be_still(project_id)
        if not shelf.remove(project_id, file_id):
            raise HTTPException(404, "No such file")
        plans.drop_file(project_id, file_id)
        planner.blockers.pop(project_id, None)

    @routes.get("/plans/{version}")
    def plan(project_id: str, version: int) -> SavedPlan:
        found = plans.plan(project_id, version)
        if not found:
            raise HTTPException(404, "No such plan")
        return found

    return routes
