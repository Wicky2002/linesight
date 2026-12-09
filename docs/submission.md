# Submission answers

> Owner: submission issue (#27). Submit before **Thu 10 Dec, 23:59 (Sri Lanka time)**; aim for 20:00.
> Fields marked **TODO (team)** can only be filled by the team. Check each against the official form.

- **Project name:** LineSight
- **Track:** 4 · Future of Work
- **Public repo:** https://github.com/Wicky2002/linesight
- **Demo video (≤ 3 min):** TODO (team): YouTube unlisted link, checked in a logged-out window
- **Hosted URL (optional):** TODO (team): `https://<project-id>.web.app` after `scripts/deploy.sh`, or leave empty
- **Problem:** In Sri Lankan garment factories, line speed is timed by an engineer with a stopwatch, defects
  are written on paper and found hours later, and every finished garment is measured by hand with a tape.
  Managers learn about a slow line, a bad machine or a late order too late to fix it, and every change to how
  the factory reacts needs a developer.
- **Solution:** LineSight turns a phone into the factory's measuring tool. An engineer films one operator and
  gets the standard minute value (SMV) and a balanced line plan. An inspector photographs a piece and gets the
  defect, where it is and the step that caused it, by voice if their hands are busy. A garment laid on a printed
  marker mat is measured against the buyer's size chart, with an uncertainty on every number, and lots are
  accepted or rejected with ISO 2859-1 AQL sampling. Managers type rules in plain English ("if the same defect
  shows up on 3 pieces in a row, alert maintenance"); LineSight shows what the rule will do, tests it on
  yesterday's data, and runs it. Every risky step waits for a person, and everything is logged.
- **How Google AI is at the core:**
  - **Gemini** watches the time-study video and times every cycle and work element; compares a piece with the
    golden sample and traces the defect to an operation; finds the points of measure on a garment; turns a
    manager's sentence into a checked workflow; and explains line plans in plain words.
  - **ADK** runs the workflows: a coordinator agent and role helpers (supervisor, quality, merchandiser), each
    limited to a small set of tools, with human approval for big actions.
  - **Gemini Live** lets an engineer review a study by voice and an inspector record results hands-free.
  - **Model Armor** screens what managers type before it reaches the model.
  - Around Gemini: a per-style anomaly model screens photos (also offline on the tablet) and zooms Gemini onto
    anything odd; inspector corrections score Gemini and the model so the factory sees which to trust.
- **AI tools used:** Gemini API (google-genai), Agent Development Kit (ADK), Gemini Live API, Model Armor,
  Google AI Studio, Google Antigravity. Also Firebase (Auth, Firestore, Hosting), Cloud Run, Cloud Storage,
  Cloud Scheduler, Gmail / Google Chat, OR-Tools.
- **Antigravity screenshot:** `docs/antigravity/` (TODO (team): one per member, #28)
- **Team:** @Wicky2002, @Aeshan-Rosa, @Lilvamp237, @HasinduNimesh (TODO (team): real names if the form asks)

## Before pressing submit

- [ ] Demo link opens logged out
- [ ] Every number in the video is in `docs/results.md`
- [ ] Antigravity screenshots committed
- [ ] Confirmation saved in the team chat
