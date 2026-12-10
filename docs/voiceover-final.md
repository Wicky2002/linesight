# Final voice-over (10 Dec 2026, real numbers)

Read at a calm pace, about 2.5 words a second. About 320 words, 2:50. Every number below is in
`docs/results.md`. Lines in *italics* are what is on screen; captions are the text to put on screen.

---

**0:00 Problem** (*b-roll: stopwatch recording, tape measure on a shirt, hands folding*)
> In a Sri Lankan garment factory, line speed is timed with a stopwatch, defects are written on paper, and
> every garment is measured by hand. Problems show up hours late.

**0:15 Time study** (*`/time-study` as engineer: upload `fold.mp4`, cycle list appears, cycle 4 flagged, ignore it, SMV updates*)
> An engineer films one operator on a phone. Gemini finds the cycles and the standard minute value in
> about thirty seconds. When a cycle looks wrong, it says so, and a person decides.

Caption: `Cycles found in ~30 s · matched cycles within 2 s of hand timing · unsure cycles flagged`

**0:45 Line planning** (*`/line-planning` as engineer: ST-1042 on L1, before/after, accept*)
> Those minutes feed the line plan. LineSight finds the bottleneck and rebalances the line.

Caption: read the efficiency and pieces-per-hour before and after **off the screen**.

**1:05 Inline quality** (*`/quality` as inspector: golden sample `golden-2.jpg`, piece `stain-1.jpg`, FAIL with two boxes on the stains*)
> A quality checker snaps a photo next to the golden sample. Gemini finds the stains, draws a box on each,
> and says how serious they are. A small model trained on good pieces screens every piece first. On a
> public dataset of real sewing stitches, it caught up to nine in ten defects.

Caption: `2 stains found · real stitch dataset: up to 92% caught (StitchingNet)`

**1:35 Final measurement** (*`/measurement` as inspector: shirt photo on the mat, measurements drawn, then batch B-104 "check 18 more"*)
> At final check, one photo on the mat gives every measurement. On five real shirts it was within half a
> centimetre of a tape measure on average, in about twenty-five seconds. LineSight also tells the
> inspector how many more garments to check before the lot is accepted.

Caption: `0.5 cm average error vs tape · ~25 s per garment`

**2:05 Workflow** (*`/workflows` as manager: type the rule, show the summary, test on yesterday, activate; then the run in the audit log*)
> The manager writes a rule in plain English. LineSight shows what it will do, tests it on yesterday's
> data, and runs it every minute.

Caption: read "would have fired N times yesterday" **off the screen**.

**2:30 Approvals** (*`/approvals` as manager: approve; `/dashboard`*)
> Every risky step waits for a person, and every action is in the audit log.

**2:45 Close** (*architecture slide, logo, repo URL*)
> Built with Gemini, the Agent Development Kit and Firebase. LineSight.

---

## Don't say
- "millimetre accuracy" or "always right": say "about half a centimetre on average".
- "Gemini catches every defect": on real stitches it caught 35 of 60; the small model is what reaches 9 in 10.
- Any number not in `docs/results.md`.
