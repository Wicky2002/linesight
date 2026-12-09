# API examples

Sample responses for every endpoint the frontend calls. The frontend falls back to
these when an endpoint isn't available yet (and shows a "Sample data" badge), so
screens and backend can be built in parallel.

**Backend owners:** these are the proposed contracts. Change the JSON here in the
same PR that changes your endpoint, and the screens keep working.

`time-study.json`, `line-plan.json` and `style-operations.json` come from the real endpoints
(#4). After changing one of those responses, regenerate them with
`python backend/scripts/make_api_examples.py`.
