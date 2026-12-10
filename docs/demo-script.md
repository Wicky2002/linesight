# Demo script (3:00 max)

> Owner: @Wicky2002 · Backup: @Aeshan-Rosa · Issue #26
>
> Each number in `{BRACES}` must come from `docs/results.md`. Don't record a beat until its number is in that file. If a number never arrives, cut the beat's claim and keep only the screen.

## Running order

| Time | Beat | Screen (route, demo role) | Voice-over (aim for ~2.5 words a second) | Number on screen |
|---|---|---|---|---|
| 0:00 | **Problem** | Real floor footage: stopwatch, paper defect log, tape measure | "In a Sri Lankan garment factory, line speed is timed with a stopwatch, defects are written on paper, and every garment is measured by hand. Problems show up hours late." | — |
| 0:15 | **Time study** | `/time-study`, engineer. Upload the phone clip of op-08 (label attach) and the cycle list appears. Ignore one bad cycle and the SMV updates. | "An engineer films one operator on a phone. Gemini finds every cycle and the standard minute value." | Stopwatch {TS_STOPWATCH_MIN} min vs LineSight {TS_LINESIGHT_MIN} min · average error {TS_ERR_S} s per cycle |
| 0:45 | **Line planning** | `/line-planning`, engineer. Pick ST-1042 on L1 and the before/after plan appears. Accept the plan. | "Those minutes feed the line plan. The bottleneck moves and the line balances." | Efficiency {LP_BEFORE}% → {LP_AFTER}% · pieces per hour {PPH_BEFORE} → {PPH_AFTER} |
| 1:10 | **Inline quality** | `/quality`, inspector. Phone photo of the piece with the planted defect: the heatmap lights up, the box sits on the defect, with the reason and the operation that caused it. Quick cut: the inspector says "fail, stain on the pocket" and the result is logged. | "A quality checker snaps a photo. A small model trained on good pieces spots anything odd, and Gemini zooms in, names the defect and the step that caused it. Hands busy? Just say it." | Caught {QC_CAUGHT} of {QC_PLANTED} planted defects |
| 1:35 | **Final measurement** | `/measurement`, inspector. Garment on the mat, rulers with ± drawn on the photo, pass/fail per point. Show batch B-104: "AQL: check 18 more". Then hold batch B-102. | "At final check, one photo on the mat gives every measurement, with how sure it is. LineSight tells the inspector how many garments to check before the lot is accepted." | Average error {MS_ERR_CM} cm vs tape · {MS_SEC} s per garment vs {MS_TAPE_SEC} s by hand |
| 2:00 | **Workflow → real alert** | `/workflows`, manager. Type the rule ("If Line 1 defects go above 3% over the last hour, alert the supervisor and ask me before stopping the line"; alternative: "if the same defect comes from the same step on 3 pieces in a row, alert maintenance"). Show its plain-language summary, test it on yesterday, activate it. **Cut to a phone** getting the alert. | "The manager writes a rule in plain English. LineSight shows what it will do, tests it on yesterday's data, and runs it." | "Would have fired {WF_FIRES} times yesterday" |
| 2:30 | **Role handoff** | `/approvals` as manager → approve. Quick cuts: maintenance ticket, merchandiser view of the batch. `/dashboard` shows defect rate dropping. | "Every risky step waits for a person. Maintenance gets the ticket, the buyer gets the update, and everything is logged." | Defect rate {DASH_DEFECT_BEFORE}% → {DASH_DEFECT_AFTER}% |
| 2:50 | **Close** | Architecture slide (Gemini + ADK + Firebase), then logo and repo URL | "Built with Gemini and the Agent Development Kit. People approve the decisions, and every action is in the audit log. LineSight." | — |

Total voice-over: about 330 words. Over 3:00 means trimming words, not speeding up the voice.

## Shots to capture

- **Phone (vertical is fine, crop later):** a 20–30 s clip of op-08, the golden sample photo, the defect piece photo, the garment on the mat, and the alert arriving on the phone.
- **Screen (1920×1080, browser at 110% zoom, demo login):** one take per beat. Turn off `VITE_USE_MOCKS`: every screen should show **no "Sample data" badge**. If one appears, the backend for that beat isn't ready, so use a different take.
- **Floor b-roll:** 3–4 s each for the stopwatch, paper log and tape measure.

## Before recording

- [ ] `docs/results.md` filled in for every `{NUMBER}` above
- [ ] Backend on real Gemini with the demo seed loaded and the yesterday data present for the workflow test
- [ ] Alert channel set up and the phone in shot
- [ ] Demo users: engineer, inspector, manager (from the login screen)
- [ ] Browser: clean profile, no bookmarks bar, notifications off

## After recording

- [ ] Captions on every number (people watch with the sound off)
- [ ] Length ≤ 3:00 (check the exported file, not the editor timeline)
- [ ] Upload as YouTube unlisted (or Drive "anyone with the link") and **open it in a logged-out window**
- [ ] Link it in `README.md` and `docs/submission.md`

## Seed facts to use on screen

- Line plan: the approved L1 plan has one worker on placket set (1.10 min), so it makes about **54 pieces an
  hour**; the new plan shares collar and placket between two operators.
- Batch **B-104** (L2, lot 280): AQL code letter G, sample 32; 14 measured, 1 major and 1 minor, "check 18 more".
- Anomaly model numbers in `docs/results/anomaly.md` are **synthetic**: do not quote them as factory accuracy.
- On real fabric (`docs/results/anomaly-real-fabric.md`) the anomaly model catches 7-34% of defects with 0 false alarms, so it only screens; Gemini checks every piece. Don't claim the model finds defects by itself.

## If something isn't ready

| Missing | Fallback |
|---|---|
| Real alert delivery | Show the run in `/workflows` and the audit log entry, and say "sends to the supervisor" without the phone cut |
| Measurement accuracy number | Show the screen, drop the error claim, keep time per garment |
| Maintenance / merchandiser views | Show only the approvals and audit log, and say who gets notified |
