"""Chooses which plan to recommend, with fixed rules:

1. The best chance to keep to time, budget and the risks that would stop it. Chances that are close
   count as equal, because they rest on rough estimates.
2. The fewest risks that are serious, not unlikely, and cannot be undone.
3. The least money and time together, each compared with the cheapest and the fastest plan.
4. The order the model gave them, which starts with what suits the user best.
"""

from ..config.estimates import CLOSE_CHANCE
from .schemas import Variant


def lasting(plan: Variant) -> int:
    return sum(
        r.impact == "high" and r.reversible == "no" and r.likelihood != "low" for r in plan.risks
    )


def pick(plans: list[Variant]) -> tuple[int, list[str]]:
    """The place of the best plan, and why."""
    if len(plans) < 2:
        return 0, []
    chances = [p.chance.middle if p.chance else None for p in plans]
    left = [*range(len(plans))]
    why: list[str] = []
    if None not in chances:
        best = max(chances)
        # When nothing is likely, even a small difference decides.
        near = [n for n in left if chances[n] >= best - min(CLOSE_CHANCE, best / 2)]
        if len(near) < len(left):
            why.append("likelier")
        left = near
    fewest = min(lasting(plans[n]) for n in left)
    if any(lasting(plans[n]) > fewest for n in left):
        left = [n for n in left if lasting(plans[n]) == fewest]
        why.append("less_lasting")
    if len(left) == 1:
        return left[0], why

    days = {n: plans[n].total_days.typical for n in left}
    cost = {n: plans[n].total_cost.typical for n in left}

    def burden(n: int) -> float:
        # A hundred and zero cannot be compared by ratio, so the dearest is the measure.
        return days[n] / (max(days.values()) or 1) + cost[n] / (max(cost.values()) or 1)

    lowest = min(burden(n) for n in left)
    # Rough numbers again: only a clear difference decides.
    chosen = next(n for n in left if burden(n) <= lowest + 0.2)
    rest = [n for n in left if n != chosen]
    if all(cost[chosen] < 0.8 * cost[n] for n in rest):
        why.append("cheaper")
    if all(days[chosen] < 0.8 * days[n] for n in rest):
        why.append("faster")
    return chosen, why or ["close"]
