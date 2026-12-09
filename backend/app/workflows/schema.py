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
EventName = Literal["inspection.completed", "batch.measured"]
Metric = Literal["defect_rate", "batch_pass_rate", "batch_status"]
Comparator = Literal[">", ">=", "<", "<=", "==", "!="]
BatchStatus = Literal["pass", "fail", "check_by_hand"]
DataSource = Literal["inspections", "batches", "line_plans", "time_studies"]
Day = Literal["mon", "tue", "wed", "thu", "fri", "sat", "sun"]
ToolName = Literal["send_report", "send_alert", "send_email", "hold_batch", "create_ticket"]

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
}
assert set(TOOLS) == set(ToolName.__args__)

# Which metrics make sense for which event. Scheduled workflows may use any metric.
EVENT_METRICS: dict[str, set[str]] = {
    "inspection.completed": {"defect_rate"},
    "batch.measured": {"batch_pass_rate", "batch_status"},
}
NUMERIC_METRICS = {"defect_rate", "batch_pass_rate"}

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
    value: float | None = Field(None, description="Numeric metrics; percentages are 0-100")
    status: BatchStatus | None = Field(None, description="batch_status only")
    line_id: str | None = Field(None, description="Limit to one line; empty means every line")

    @model_validator(mode="after")
    def _check(self) -> Condition:
        if self.metric in NUMERIC_METRICS:
            if self.value is None:
                raise ValueError(f"{self.metric} needs a numeric value")
            if not 0 <= self.value <= 100:
                raise ValueError(f"{self.metric} is a percentage between 0 and 100")
            self.status = None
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

    @model_validator(mode="after")
    def _check(self) -> Action:
        if self.tool in ("send_report", "send_alert", "send_email") and not self.to_role:
            raise ValueError(f"{self.tool} needs to_role")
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
        if any(a.tool == "hold_batch" for a in self.actions) and self.trigger.event != "batch.measured":
            raise ValueError("hold_batch only works on the batch.measured event")
        # Big actions always need a person. The model cannot switch this off.
        if any(TOOLS[a.tool]["big"] for a in self.actions):
            self.needs_approval = True
        # Data the workflow touches, so the manager sees it in the review.
        needed = set(self.reads)
        for c in self.conditions:
            needed.add("inspections" if c.metric == "defect_rate" else "batches")
        if self.trigger.event == "inspection.completed":
            needed.add("inspections")
        if self.trigger.event == "batch.measured":
            needed.add("batches")
        if any(a.tool == "send_report" for a in self.actions):
            needed.update(("inspections", "batches"))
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
