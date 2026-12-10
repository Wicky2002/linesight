# Time study on our own clips (folding and hand sewing)

Measured 10 Dec 2026. Two phone clips filmed at home, one person repeating a task: folding T-shirts
(2:11, 8 cycles) and hand sewing a short seam (1:44, 5 cycles). Cycle start and end were read off the video
player by hand (`samples/videos/stopwatch.csv`). The app's time study (`app/time_study/gemini.py`, 2 fps)
timed each clip once with `gemini-3.5-flash-lite` (the main model was out of daily quota). The clips show
a face, so they are not in the repo.

| Clip | Cycles by hand | Cycles the app found | Matched one-to-one | Mean start/end error on matched cycles | App time |
|---|---:|---:|---:|---:|---:|
| Folding | 8 | 5 | 4 | 0.6 s | 33 s |
| Hand sewing | 5 | 4 | 3 | 1.9 s | 28 s |

In both clips the app ran several short cycles together into one long one: folding cycles 4-7 (0:59-1:50)
became one 57.5 s cycle, sewing cycles 4-5 (1:04-1:41) one 41.5 s cycle. Both times the app flagged it
itself ("Cycle 4 is 3.4x / 1.9x a normal cycle: two cycles may have been counted as one") and marked the
study "check by hand", so the merged cycle is not silently averaged into the standard time. An engineer
splits or ignores it on the screen before saving.

So: 7 of 13 cycles timed within about 2 s each in about 30 s per clip; the misses were flagged, not hidden.
Small sample, lite model, home clips: treat this as a demonstration, not a benchmark.
