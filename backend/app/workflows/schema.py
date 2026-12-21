"""Workflow JSON: what a manager's plain-language request turns into.

A workflow is: a trigger (a time of day, or an event on the line), the data it reads,
conditions on a small set of metrics, and actions from a FIXED tool list. Anything else
is rejected. Actions marked `big` always need a person to approve them (issue #14 runs them).
"""

from __future__ import annotations

import re
from typing import Literal

from pydantic import BaseModel, Field, model_validator

Role = Literal["manager", "supervisor", "inspector", "engineer", "merchandiser", "maintenance"]
EventName = Literal["inspection.completed", "batch.measured", "output.logged", "style.started"]
Metric = Literal["defect_rate", "batch_pass_rate", "batch_status", "output_vs_target", "repeat_defect"]
Comparator = Literal[">", ">=", "<", "<=", "==", "!="]
BatchStatus = Literal["pass", "fail", "check_by_hand"]
DataSource = Literal["inspections", "batches", "line_plans", "time_studies", "output_logs", "orders", "operations"]
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ToolName = Literal[
    "send_report",
    "send_alert",
    "send_email",
    "hold_batch",
    "create_ticket",
    "find_cause",
    "rebalance_line",
    "check_shipments",
    "schedule_time_studies",
]

ROLES: tuple[str, ...] = Role.__args__
EVENTS: tuple[str, ...] = EventName.__args__
METRICS: tuple[str, ...] = Metric.__args__
COMPARATORS: tuple[str, ...] = Comparator.__args__
BATCH_STATUSES: tuple[str, ...] = BatchStatus.__args__
DATA_SOURCES: tuple[str, ...] = DataSource.__args__
DAYS: tuple[str, ...] = Day.__args__

# The only things a workflow may do. `big` = changes production or leaves the factory,
# so a person must approve it before it runs.
TOOLS: dict[str, dict] = {
    "send_report": {"big": False, "description": "Send a summary of the day's lines (defect rate, batches) to a role."},
    "send_alert": {"big": False, "description": "Send a short alert to a role by Google Chat or email."},
    "send_email": {"big": True, "description": "Send an email to a role, e.g. the merchandiser about a batch."},
    "hold_batch": {"big": True, "description": "Put the batch that triggered the workflow on hold (no shipping)."},
    "create_ticket": {
        "big": False,
        "description": "Open a maintenance ticket for the step that likely caused defects.",
    },
    "find_cause": {
        "big": False,
        "description": "Find WHY a step makes defects: link the failed pieces to that step's time study (rushed, "
        "slow or uneven?), its load in the line plan and open maintenance tickets, then send the likely causes "
        "with their numbers and a suggestion to a role.",
    },
    "rebalance_line": {
        "big": True,
        "description": "Draft a new line plan for the line with OR-Tools, using the SMVs measured in recent time "
        "studies, and ask a manager to approve it. Approving makes it the line's plan.",
    },
    "check_shipments": {
        "big": False,
        "description": "Forecast each open order's finish date from counted output and the final-check pass-rate "
        "trend, and alert a role about orders that will be late or have a day or less to spare.",
    },
    "schedule_time_studies": {
        "big": False,
        "description": "When a line starts a new style, create a time study task for each step with no recent "
        "study, due within `days` working days, and tell a role (usually the engineer).",
    },
}
assert set(TOOLS) == set(ToolName.__args__)

# Which metrics make sense for which event. Scheduled workflows may use any metric.
EVENT_METRICS: dict[str, set[str]] = {
    "inspection.completed": {"defect_rate", "repeat_defect"},
    "batch.measured": {"batch_pass_rate", "batch_status"},
    "output.logged": {"output_vs_target"},
    "style.started": set(),
}
NUMERIC_METRICS = {"defect_rate", "batch_pass_rate", "output_vs_target", "repeat_defect"}
# Metrics that may look back over the last `hours` hours instead of the whole day so far.
WINDOWED_METRICS = {"defect_rate", "output_vs_target"}
# Tools that decide for themselves what to say, so a workflow with no conditions may use them on an
# event: find_cause only looks at failed pieces, check_shipments only reports orders at risk.
SELF_FILTERING = {"find_cause", "check_shipments", "schedule_time_studies"}
# Which events each tool works on (scheduled workflows may use any tool listed with "schedule").
TOOL_TRIGGERS: dict[str, set[str]] = {
    "hold_batch": {"batch.measured"},
    "rebalance_line": {"output.logged", "schedule"},
    "schedule_time_studies": {"style.started"},
    "find_cause": {"inspection.completed", "schedule"},
}

_TIME_RE = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")


class Trigger(BaseModel):
    type: Literal["schedule", "event"]
    time: str | None = Field(None, description="Schedule only: 24-hour HH:MM, factory local time")
    days: list[Day] = Field(default_factory=lambda: list(DAYS), description="Schedule only: days it runs")
    event: EventName | None = None

    @model_validator(mode="after")
    def _check(self) -> Trigger:
        if self.type == "schedule":
            if not self.time or not _TIME_RE.match(self.time):
                raise ValueError("a scheduled trigger needs time as HH:MM (24-hour)")
            if not self.days:
                self.days = list(DAYS)
            self.event = None
        else:
            if not self.event:
                raise ValueError(f"an event trigger needs event: one of {', '.join(EVENTS)}")
            self.time = None
            self.days = []
        return self


class Condition(BaseModel):
    metric: Metric
    op: Comparator
    value: float | None = Field(
        None, description="Numeric metrics; percentages are 0-100; repeat_defect is a count of failed pieces (2-20)"
    )
    status: BatchStatus | None = Field(None, description="batch_status only")
    line_id: str | None = Field(None, description="Limit to one line; empty means every line")
    hours: int | None = Field(
        None,
        ge=1,
        le=8,
        description="output_vs_target: hours averaged (default 1); defect_rate: look at the last N hours only "
        "(empty = the whole day so far)",
    )

    @model_validator(mode="after")
    def _check(self) -> Condition:
        if self.metric in NUMERIC_METRICS:
            if self.value is None:
                raise ValueError(f"{self.metric} needs a numeric value")
            if self.metric == "repeat_defect":
                if not 2 <= self.value <= 20 or self.value != int(self.value):
                    raise ValueError("repeat_defect is a whole number of failed pieces between 2 and 20")
                if self.op not in (">=", "=="):
                    self.op = ">="
            else:
                top = 200 if self.metric == "output_vs_target" else 100
                if not 0 <= self.value <= top:
                    raise ValueError(f"{self.metric} is a percentage between 0 and {top}")
            self.status = None
            if self.metric == "output_vs_target":
                self.hours = self.hours or 1
            elif self.metric not in WINDOWED_METRICS:
                self.hours = None
        else:
            if self.status is None:
                raise ValueError("batch_status needs status: pass, fail or check_by_hand")
            if self.op not in ("==", "!="):
                raise ValueError("batch_status can only be compared with == or !=")
            self.value = None
        return self


class Action(BaseModel):
    tool: ToolName
    to_role: Role | None = None
    channel: Literal["chat", "email"] | None = None
    message: str | None = Field(None, max_length=500)
    days: int | None = Field(None, ge=1, le=14, description="schedule_time_studies only: working days to do them in")

    @model_validator(mode="after")
    def _check(self) -> Action:
        if self.tool in ("send_report", "send_alert", "send_email") and not self.to_role:
            raise ValueError(f"{self.tool} needs to_role")
        defaults = {"find_cause": "supervisor", "check_shipments": "merchandiser", "schedule_time_studies": "engineer"}
        if self.tool in defaults and not self.to_role:
            self.to_role = defaults[self.tool]
        if self.tool == "schedule_time_studies":
            self.days = self.days or 2
        else:
            self.days = None
        if self.tool == "send_email":
            self.channel = "email"
        if self.tool == "create_ticket" and not self.to_role:
            self.to_role = "maintenance"
        return self


class Workflow(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = Field("", max_length=300)
    trigger: Trigger
    reads: list[DataSource] = Field(default_factory=list)
    conditions: list[Condition] = Field(default_factory=list)
    match: Literal["all", "any"] = "all"
    actions: list[Action] = Field(..., min_length=1)
    needs_approval: bool = False

    @model_validator(mode="after")
    def _check(self) -> Workflow:
        if self.trigger.type == "event":
            allowed = EVENT_METRICS[self.trigger.event]
            for c in self.conditions:
                if c.metric not in allowed:
                    raise ValueError(f"{c.metric} cannot be checked on {self.trigger.event}; use {sorted(allowed)}")
        when = self.trigger.event if self.trigger.type == "event" else "schedule"
        for a in self.actions:
            allowed_on = TOOL_TRIGGERS.get(a.tool)
            if allowed_on and when not in allowed_on:
                places = " or ".join(sorted(e if e == "schedule" else f"the {e} event" for e in allowed_on))
                raise ValueError(f"{a.tool} only works on {places}")
        if any(a.tool == "rebalance_line" for a in self.actions) and not any(
            c.metric == "output_vs_target" for c in self.conditions
        ):
            raise ValueError("rebalance_line needs an output_vs_target condition (e.g. below 80% for 2 hours)")
        # Big actions always need a person. The model cannot switch this off.
        if any(TOOLS[a.tool]["big"] for a in self.actions):
            self.needs_approval = True
        # Data the workflow touches, so the manager sees it in the review.
        needed = set(self.reads)
        for c in self.conditions:
            needed.add(
                {"defect_rate": "inspections", "repeat_defect": "inspections", "output_vs_target": "output_logs"}.get(
                    c.metric, "batches"
                )
            )
        if self.trigger.event == "inspection.completed":
            needed.add("inspections")
        if self.trigger.event == "batch.measured":
            needed.add("batches")
        if any(a.tool == "send_report" for a in self.actions):
            needed.update(("inspections", "batches"))
        tool_reads = {
            "find_cause": ("inspections", "time_studies", "line_plans"),
            "rebalance_line": ("line_plans", "time_studies", "operations"),
            "check_shipments": ("orders", "batches", "output_logs"),
            "schedule_time_studies": ("operations", "time_studies"),
        }
        for a in self.actions:
            needed.update(tool_reads.get(a.tool, ()))
        if self.trigger.event == "output.logged":
            needed.add("output_logs")
        self.reads = [s for s in DATA_SOURCES if s in needed]
        return self


# JSON schema Gemini must follow (hand-written: no $ref, enums from the lists above).
def gemini_schema() -> dict:
    s = {"type": "string"}
    return {
        "type": "object",
        "properties": {
            "workflow": {
                "type": "object",
                "properties": {
                    "name": s,
                    "description": s,
                    "trigger": {
                        "type": "object",
                        "properties": {
                            "type": {"type": "string", "enum": ["schedule", "event"]},
                            "time": {"type": "string", "description": "HH:MM 24-hour, schedule only"},
                            "days": {"type": "array", "items": {"type": "string", "enum": list(DAYS)}},
                            "event": {"type": "string", "enum": list(EVENTS)},
                        },
                        "required": ["type"],
                    },
                    "reads": {"type": "array", "items": {"type": "string", "enum": list(DATA_SOURCES)}},
                    "conditions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "metric": {"type": "string", "enum": list(METRICS)},
                                "op": {"type": "string", "enum": list(COMPARATORS)},
                                "value": {"type": "number"},
                                "status": {"type": "string", "enum": list(BATCH_STATUSES)},
                                "line_id": s,
                                "hours": {
                                    "type": "integer",
                                    "description": "A whole number of hours from 1 to 8 ('an hour' = 1). "
                                    "output_vs_target: hours averaged; defect_rate: last N hours",
                                },
                            },
                            "required": ["metric", "op"],
                        },
                    },
                    "match": {"type": "string", "enum": ["all", "any"]},
                    "actions": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "tool": {"type": "string", "enum": list(TOOLS)},
                                "to_role": {"type": "string", "enum": list(ROLES)},
                                "channel": {"type": "string", "enum": ["chat", "email"]},
                                "message": s,
                                "days": {"type": "integer", "description": "schedule_time_studies: working days"},
                            },
                            "required": ["tool"],
                        },
                    },
                    "needs_approval": {"type": "boolean"},
                },
                "required": ["name", "trigger", "conditions", "actions", "needs_approval"],
            },
            "unsupported": {
                "type": "array",
                "items": s,
                "description": "Parts of the request the fixed tools cannot do, in a few words each",
            },
        },
        "required": ["workflow", "unsupported"],
    }
