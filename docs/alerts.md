# Alerts: Google Chat, Gmail and timed workflows (#16)

Workflows never send anything themselves. The agent's `send_alert` tool and approved
`send_email` requests write a `messages` document with status `queued`. The alerts module
(`backend/app/alerts/`) sends queued messages and runs timed workflows. Both happen in
`POST /workflows/run-due`, which something calls every minute or so.

```
workflow runs ─► messages (queued) ─► run-due ─► Google Chat space / Gmail ─► sent · failed
```

## 1. Google Chat (simplest)

1. In Google Chat, open the team's space, then **Apps & integrations → Webhooks → Add webhook**.
2. Name it `LineSight` and copy the URL.
3. Put it in `.env` (never in code or a commit, since anyone with the URL can post to the space):
   ```
   GOOGLE_CHAT_WEBHOOK_URL=https://chat.googleapis.com/v1/spaces/...
   ```

Every Chat alert goes to that one space and starts with the person it is for, e.g.
"*LineSight* · for Kasun Silva (supervisor)".

## 2. Gmail

1. On the Google account that sends the alerts, turn on 2-Step Verification.
2. Create an app password at <https://myaccount.google.com/apppasswords>.
3. In `.env`:
   ```
   SMTP_USER=the.sending.address@gmail.com
   SMTP_PASSWORD=the 16-character app password
   ALERT_EMAIL_TO=team.inbox@example.com   # optional: every email alert goes here (demo)
   ```

Without `ALERT_EMAIL_TO`, each email goes to the person's `email` in the `users` collection.
`SMTP_HOST` and `SMTP_PORT` default to Gmail (`smtp.gmail.com`, 587); any SMTP server works.

## 3. Check it

```bash
python backend/scripts/send_test_alert.py
```

It sends one test message on every channel that is set up and prints `sent` or why not.

## 4. The timer

Pick one:

- **Local demo:** `SCHEDULER_INTERVAL_S=60` in `.env`. The API checks every minute by itself.
  Only for a single API process: several would each run it.
- **Deployed (Cloud Scheduler):** set `SCHEDULER_TOKEN` to a long random string in the API's
  environment, then:
  ```bash
  gcloud scheduler jobs create http linesight-run-due \
    --schedule="* * * * *" --time-zone="Asia/Colombo" \
    --uri="https://YOUR-API/workflows/run-due" --http-method=POST \
    --headers="X-Scheduler-Token=YOUR_TOKEN"
  ```

A manager can also press it: `POST /workflows/run-due` with their sign-in.

## Rules

- A scheduled workflow runs **once a day** at its time (factory time, Asia/Colombo), on its days,
  and looks at the previous day's data. A run missed while the API was down is made up later
  the same day, never on another day. A workflow switched on after today's time first runs tomorrow.
- A channel that is not set up is off: its messages stay `queued` and go out once it is set up.
- A passing error (Chat busy, network down) is tried again on the next check, up to 3 times.
  A lasting one (wrong webhook, wrong password, no email address) marks the message `failed`
  with the reason in `error`.
- Every sent and failed message, and every run-due call, is in the audit log.
