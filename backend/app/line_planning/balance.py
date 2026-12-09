"""Line balancing with OR-Tools CP-SAT (issue #3).

A line has `workers` people. Operations are grouped into stations, and every operation is
done at exactly one station. A station is either one person doing one or more
operations, or several people sharing work on one machine type (two operators on placket
set, or two flatlock operators doing both hems). People never share jobs on different
machines, because each of them would need every machine.
A station's load is its operations' SMV divided by its workers, and the line can only go
as fast as its slowest station:

    cycle time (min/piece) = max over stations of (sum of SMV ÷ workers)
    pieces per hour        = 60 ÷ cycle time
    efficiency             = total SMV ÷ (workers × cycle time)   (1.0 = perfectly balanced)

`balance()` minimises the cycle time. Among the plans that reach it, it then keeps as many
operations as possible where they already are, because every move means retraining an
operator and moving a machine. Precedence pairs `(before, after)` keep the line in order:
`before` must be at the same station as `after` or earlier.

Pure maths, no Gemini or database calls; app/line_planning/explain.py writes the words.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from ortools.sat.python import cp_model

# SMV is solved in thousandths of a minute, so CP-SAT can use integers.
SCALE = 1000
SOLVE_SECONDS = 10.0


class LinePlanError(ValueError):
    """The request cannot be planned (bad input, impossible precedence, or no solution in time)."""


@dataclass(frozen=True)
class Operation:
    id: str
    name: str
    smv: float
    sequence: int = 0
    machine: str | None = None  # operations on the same machine type can be shared by several people

    @property
    def machine_key(self) -> str:
        # An operation without a machine type can only be shared on its own.
        return self.machine.strip().lower() if self.machine and self.machine.strip() else f"op:{self.id}"


@dataclass(frozen=True)
class Station:
    """Operations done together, by `workers` people. Stations are numbered from 1 in line order."""

    station: int
    operation_ids: tuple[str, ...]
    workers: int
    smv: float  # sum of the operations' SMV
    load_min: float  # smv ÷ workers: minutes each piece spends at this station


@dataclass(frozen=True)
class Plan:
    assignments: tuple[Station, ...]
    bottleneck_station: int
    bottleneck_operation_id: str
    cycle_time_min: float
    efficiency: float
    pieces_per_hour: float


@dataclass(frozen=True)
class BalanceResult:
    workers: int
    total_smv: float
    target_per_hour: int | None
    before: Plan
    after: Plan
    before_source: str  # "given" (the line's current layout) or "simple" (one station per operation)
    moved_operation_ids: tuple[str, ...]
    meets_target: bool | None
    optimal: bool  # False if the solver ran out of time with a good but unproven plan


def balance(
    operations: Sequence[Operation],
    workers: int,
    *,
    target_per_hour: int | None = None,
    precedence: Sequence[tuple[str, str]] = (),
    current: Sequence[Sequence[str]] | None = None,
    current_workers: Sequence[int] | None = None,
    time_limit_s: float = SOLVE_SECONDS,
) -> BalanceResult:
    """Balance `operations` across `workers` people. `current` is today's layout, if known."""
    ops = _check_operations(operations)
    if workers < 1:
        raise LinePlanError("A line needs at least 1 worker")
    if target_per_hour is not None and target_per_hour < 1:
        raise LinePlanError("target_per_hour must be at least 1")
    by_id = {op.id: op for op in ops}
    precedence = _check_precedence(precedence, by_id)

    if current is not None:
        before_groups = [list(group) for group in current]
        before_workers = list(current_workers) if current_workers is not None else [1] * len(before_groups)
        _check_layout(before_groups, before_workers, by_id, workers, precedence)
        before_source = "given"
    else:
        before_groups, before_workers = simple_layout(ops, workers)
        before_source = "simple"
    before = evaluate(before_groups, before_workers, by_id)

    groups, staff, moved, optimal = _solve(ops, workers, precedence, before_groups, time_limit_s)
    after = evaluate(groups, staff, by_id)

    total = sum(op.smv for op in ops)
    return BalanceResult(
        workers=workers,
        total_smv=round(total, 3),
        target_per_hour=target_per_hour,
        before=before,
        after=after,
        before_source=before_source,
        moved_operation_ids=tuple(op.id for op in ops if op.id in moved),
        meets_target=None if target_per_hour is None else 60 / _cycle(groups, staff, by_id) >= target_per_hour,
        optimal=optimal,
    )


def _cycle(groups: Sequence[Sequence[str]], staff: Sequence[int], by_id: dict[str, Operation]) -> float:
    return max(sum(by_id[o].smv for o in group) / people for group, people in zip(groups, staff, strict=True))


def simple_layout(ops: Sequence[Operation], workers: int) -> tuple[list[list[str]], list[int]]:
    """The obvious layout: operations in sequence, split into equal-count groups, one per person.

    With more people than operations, each operation gets its own station and the spare
    people go one at a time to whichever station is slowest.
    """
    ordered = sorted(ops, key=lambda op: op.sequence)
    stations = min(len(ordered), workers)
    size, extra = divmod(len(ordered), stations)
    groups, i = [], 0
    for s in range(stations):
        take = size + (1 if s < extra else 0)
        groups.append([op.id for op in ordered[i : i + take]])
        i += take
    staff = [1] * stations
    smv = {op.id: op.smv for op in ordered}
    for _ in range(workers - stations):
        slowest = max(range(stations), key=lambda s: sum(smv[o] for o in groups[s]) / staff[s])
        staff[slowest] += 1
    return groups, staff


def evaluate(groups: Sequence[Sequence[str]], staff: Sequence[int], by_id: dict[str, Operation]) -> Plan:
    """Cycle time, bottleneck and efficiency of a layout."""
    stations = []
    for number, (group, people) in enumerate(zip(groups, staff, strict=True), start=1):
        smv = sum(by_id[o].smv for o in group)
        stations.append(
            Station(
                station=number,
                operation_ids=tuple(group),
                workers=people,
                smv=round(smv, 3),
                load_min=round(smv / people, 3),
            )
        )
    # Compare unrounded loads, so the reported bottleneck is the true one.
    loads = [sum(by_id[o].smv for o in s.operation_ids) / s.workers for s in stations]
    worst = max(range(len(stations)), key=lambda i: loads[i])
    cycle = loads[worst]
    bottleneck = stations[worst]
    total = sum(op.smv for op in by_id.values())
    people = sum(staff)
    return Plan(
        assignments=tuple(stations),
        bottleneck_station=bottleneck.station,
        bottleneck_operation_id=max(bottleneck.operation_ids, key=lambda o: by_id[o].smv),
        cycle_time_min=round(cycle, 3),
        efficiency=round(total / (people * cycle), 3),
        pieces_per_hour=round(60 / cycle, 1),
    )


def _solve(
    ops: Sequence[Operation],
    workers: int,
    precedence: Sequence[tuple[str, str]],
    hint_groups: Sequence[Sequence[str]],
    time_limit_s: float,
) -> tuple[list[list[str]], list[int], set[str], bool]:
    """(stations' operation ids, people per station, ids of operations that move, optimal?)"""
    n_stations = min(len(ops), workers)
    smv = [round(op.smv * SCALE) for op in ops]
    index = {op.id: i for i, op in enumerate(ops)}
    stations = range(n_stations)
    machines = sorted({op.machine_key for op in ops})

    m = cp_model.CpModel()
    x = {(o, s): m.new_bool_var(f"x_{o}_{s}") for o in range(len(ops)) for s in stations}
    used = [m.new_bool_var(f"used_{s}") for s in stations]
    staff = [m.new_int_var(0, workers, f"staff_{s}") for s in stations]
    cycle = m.new_int_var(1, sum(smv), "cycle")
    capacity = [m.new_int_var(0, sum(smv) * workers, f"capacity_{s}") for s in stations]

    for o in range(len(ops)):
        m.add_exactly_one(x[o, s] for s in stations)
    for s in stations:
        ops_here = [x[o, s] for o in range(len(ops))]
        # A station is used exactly when it has operations, and then it has people.
        m.add_max_equality(used[s], ops_here)
        m.add(staff[s] >= 1).only_enforce_if(used[s])
        m.add(staff[s] == 0).only_enforce_if(~used[s])
        # Several people at a station share operations on one machine type only.
        shared = m.new_bool_var(f"shared_{s}")
        m.add(staff[s] >= 2).only_enforce_if(shared)
        m.add(staff[s] <= 1).only_enforce_if(~shared)
        machine_here = {k: m.new_bool_var(f"machine_{s}_{k}") for k in machines}
        for o in range(len(ops)):
            m.add_implication(x[o, s], machine_here[ops[o].machine_key])
        m.add(sum(machine_here.values()) <= 1).only_enforce_if(shared)
        # Station load ÷ people ≤ cycle, written as load ≤ cycle × people.
        m.add_multiplication_equality(capacity[s], [cycle, staff[s]])
        m.add(sum(smv[o] * x[o, s] for o in range(len(ops))) <= capacity[s])
    m.add(sum(staff) == workers)
    for s in range(1, n_stations):
        m.add_implication(used[s], used[s - 1])  # used stations come first, numbered in line order

    if not precedence:
        # Stations are interchangeable, so only look at one labelling of each plan: operation
        # number o can only open station o or earlier (numbers are fixed again after solving).
        for o in range(len(ops)):
            for s in stations:
                if s > o:
                    m.add(x[o, s] == 0)

    position = {o: sum(s * x[o, s] for s in stations) for o in {index[a] for pair in precedence for a in pair}}
    for before_id, after_id in precedence:
        m.add(position[index[before_id]] <= position[index[after_id]])

    for s, group in enumerate(hint_groups[:n_stations]):
        for op_id in group:
            m.add_hint(x[index[op_id], s], True)

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = time_limit_s
    # Several threads, interleaved in a fixed order: fast, and the same request always gets the same plan.
    solver.parameters.num_workers = 8
    solver.parameters.interleave_search = True

    # 1. The fastest line.
    m.minimize(cycle)
    status = solver.solve(m)
    if status == cp_model.INFEASIBLE:
        raise LinePlanError("No layout satisfies the precedence rules (is there a loop?)")
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        raise LinePlanError("The solver found no plan in time; try fewer operations or a longer time limit")
    optimal = status == cp_model.OPTIMAL
    best_cycle = solver.value(cycle)
    first = {var: solver.value(var) for var in [*x.values(), *used, *staff]}

    # 2. At that speed, move as few operations as possible from the current layout. Each old
    # station is matched to at most one new one (its machines stay put, its number may change),
    # and an operation stays if it is at the station its old station was matched to.
    m.add(cycle <= best_cycle)
    old = range(len(hint_groups))
    match = {(b, s): m.new_bool_var(f"match_{b}_{s}") for b in old for s in stations}
    for b in old:
        m.add_at_most_one(match[b, s] for s in stations)
    for s in stations:
        m.add_at_most_one(match[b, s] for b in old)
    stays = {}
    for b, group in enumerate(hint_groups):
        for op_id in group:
            o = index[op_id]
            for s in stations:
                stays[op_id, s] = m.new_bool_var(f"stays_{o}_{s}")
                m.add_implication(stays[op_id, s], x[o, s])
                m.add_implication(stays[op_id, s], match[b, s])
    m.maximize(sum(stays.values()))
    m.clear_hints()
    for o in range(len(ops)):
        for s in stations:
            m.add_hint(x[o, s], bool(first[x[o, s]]))
    solver.parameters.max_time_in_seconds = max(1.0, time_limit_s - solver.wall_time)
    status = solver.solve(m)

    if status in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        value = solver.value
        kept = {op_id for (op_id, _), var in stays.items() if value(var)}
        old_number = {s: b for (b, s), var in match.items() if value(var)}
    else:  # out of time: keep the fastest plan, matching stations by number
        value = first.__getitem__
        kept = {
            op_id
            for b, group in enumerate(hint_groups)
            for op_id in group
            if b < n_stations and value(x[index[op_id], b])
        }
        old_number = {s: s for s in stations if s < len(hint_groups)}

    order = [s for s in stations if value(used[s])]
    if not precedence:
        # Free to renumber: give each station its old number where it has one, then line order.
        sequence = {op.id: op.sequence for op in ops}
        start = {s: min(sequence[ops[o].id] for o in range(len(ops)) if value(x[o, s])) for s in order}
        order.sort(key=lambda s: (s not in old_number, old_number.get(s, 0), start[s]))
    return (
        [[ops[o].id for o in range(len(ops)) if value(x[o, s])] for s in order],
        [value(staff[s]) for s in order],
        {op.id for op in ops} - kept,
        optimal,
    )


def _check_operations(operations: Sequence[Operation]) -> list[Operation]:
    ops = list(operations)
    if not ops:
        raise LinePlanError("Add at least one operation")
    ids = [op.id for op in ops]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        raise LinePlanError(f"Operation ids must be unique: {duplicates}")
    bad = [op.id for op in ops if not op.smv > 0]
    if bad:
        raise LinePlanError(f"Every operation needs an SMV above 0: {bad}")
    if any(round(op.smv * SCALE) == 0 for op in ops):
        raise LinePlanError(f"SMV below {1 / SCALE} min is too small to plan with")
    return ops


def _check_precedence(precedence: Sequence[tuple[str, str]], by_id: dict[str, Operation]) -> list[tuple[str, str]]:
    pairs = [tuple(pair) for pair in precedence]
    unknown = sorted({op_id for pair in pairs for op_id in pair if op_id not in by_id})
    if unknown:
        raise LinePlanError(f"Precedence names unknown operations: {unknown}")
    if any(len(pair) != 2 or pair[0] == pair[1] for pair in pairs):
        raise LinePlanError("Each precedence rule is (before, after) with two different operations")
    return pairs  # type: ignore[return-value]


def _check_layout(
    groups: Sequence[Sequence[str]],
    staff: Sequence[int],
    by_id: dict[str, Operation],
    workers: int,
    precedence: Sequence[tuple[str, str]],
) -> None:
    """The current layout must follow the same rules as a plan, or before and after don't compare."""
    placed = [op_id for group in groups for op_id in group]
    if sorted(placed) != sorted(by_id) or any(not group for group in groups):
        raise LinePlanError("The current layout must place every operation exactly once, with no empty station")
    if len(staff) != len(groups) or any(p < 1 for p in staff):
        raise LinePlanError("The current layout needs at least 1 worker at every station")
    if sum(staff) != workers:
        raise LinePlanError(f"The current layout has {sum(staff)} workers, but the line has {workers}")
    mixed = [
        n
        for n, (group, people) in enumerate(zip(groups, staff, strict=True), start=1)
        if people > 1 and len({by_id[o].machine_key for o in group}) > 1
    ]
    if mixed:
        raise LinePlanError(
            f"Station(s) {mixed} in the current layout share jobs on different machines between several people; "
            "list them as separate stations"
        )
    station = {op_id: n for n, group in enumerate(groups) for op_id in group}
    broken = [f"{a} → {b}" for a, b in precedence if station[a] > station[b]]
    if broken:
        raise LinePlanError(f"The current layout breaks the precedence rules: {', '.join(broken)}")
