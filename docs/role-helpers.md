# Role helpers and the coordinator (#15)

One defect flows across roles: **defect → maintenance ticket → supervisor alert → buyer update**.

```
POST /quality/check ─► coordinator ─► inspector helper ─┬─► ticket + maintenance alert
                                                       └─► supervisor helper ─► supervisor alert
POST /agents/events {line.output}  ─► supervisor helper ─► "behind target, slowest step is …"
POST /agents/events {buyer_update} ─► merchandiser helper ─► buyer-update draft (never sent)
```

- **Coordinator** (`backend/app/agents/coordinator.py`): a Google ADK agent with three helper
  sub-agents. It only routes; each helper calls its own tools. After the agent, the plain helpers
  run anyway and fill in anything it skipped. Their writes are idempotent, so nothing happens
  twice, and if Gemini is down the plain helpers do it all. `AGENT_ENGINE=direct` skips the agent.
- **Helpers** (`backend/app/agents/helpers.py`) are built on the workflow runtime's guarded tools:
  each may only message its own roles, at most 5 messages an event, and every call is in the
  audit log. They name steps, machines and lines, never people.
  - Inspector: 2 failed pieces at the same step on one line in a day open a maintenance ticket.
  - Supervisor: repeat-defect alerts, and "behind target" when a line makes more than 10% fewer
    pieces an hour than its approved plan (naming the plan's slowest step).
  - Merchandiser: a plain buyer update from the day's checks, batches and tickets. It is a draft,
    and with Gmail set up ([alerts.md](alerts.md)) it also lands in the Drafts folder.

## Demo

`POST /agents/demo` (manager) plants a morning on Line 1: 22 pieces pass, then 2 fail for skipped
stitches at Collar attach. It runs the chain and returns the ticket, the two alerts (maintenance,
Line 1's supervisor) and the buyer-update draft. All of it is in `GET /audit`. Running it again
changes nothing.
