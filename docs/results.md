# Time study accuracy (#5)

**Not measured yet.** This page is replaced by `backend/scripts/eval_time_study.py` once the real
clips have been timed. Until then, quote no accuracy numbers.

## How to measure

1. Film 1-2 minutes of one operation per clip (phone held still, no faces) and put the clips in
   `samples/videos/` as `<style>-<operation>.mp4`.
2. Time every complete cycle by hand with a stopwatch, using the video player's time, and add one
   row per cycle to `samples/videos/stopwatch.csv`. Note how long that took you.
3. With `GEMINI_API_KEY` in `.env`, run:
   ```bash
   python backend/scripts/eval_time_study.py --fps 2 5 --manual-minutes 25
   ```
   It times every clip at 2 and 5 fps, saves Gemini's answers in `samples/videos/results/`,
   and writes this page. It includes:
   - the average cycle error in seconds;
   - the SMV difference in percent;
   - LineSight's time against the stopwatch's;
   - which fps worked better.
4. Saved answers are reused on the next run, so changing the stopwatch file or the report costs
   nothing. Add `--retime` to time the clips again, or `--from-saved` to be sure Gemini is not called.

A dry run on the generated clips (`--truth samples/videos/synthetic-truth.csv`) checks the setup.
Its numbers say how well Gemini times the synthetic workbench, not a real operator.
