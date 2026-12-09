"""Send one test message through each alert channel set up in .env (issue #16).

    python backend/scripts/send_test_alert.py            # every channel that is set up
    python backend/scripts/send_test_alert.py --chat     # Google Chat only
    python backend/scripts/send_test_alert.py --email    # Gmail only

Uses the same code as the scheduler, so a message here means alerts will arrive. See
docs/alerts.md for setting up the webhook and the Gmail app password.
"""

from __future__ import annotations

import argparse
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.alerts.channels import AlertError  # noqa: E402
from app.alerts.deliver import Channels  # noqa: E402
from app.db import FACTORY_TZ  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--chat", action="store_true", help="Google Chat only")
    parser.add_argument("--email", action="store_true", help="Gmail only")
    args = parser.parse_args()
    both = not (args.chat or args.email)

    channels = Channels.from_settings()
    when = datetime.now(FACTORY_TZ).strftime("%H:%M on %d %b")
    text = f"LineSight test alert, sent at {when} factory time. If you can read this, alerts work."
    ok, sent = True, 0

    if both or args.chat:
        if not channels.chat:
            print("Google Chat: off (set GOOGLE_CHAT_WEBHOOK_URL in .env)")
        else:
            try:
                channels.chat.send(f"*LineSight* · test\n{text}")
                print("Google Chat: sent")
                sent += 1
            except AlertError as exc:
                print(f"Google Chat: FAILED: {exc}")
                ok = False

    if both or args.email:
        to = channels.email_to
        if not channels.email or not to:
            print("Gmail: off (set SMTP_USER, SMTP_PASSWORD and ALERT_EMAIL_TO in .env)")
        else:
            try:
                channels.email.send(to, "LineSight: test alert", text)
                print(f"Gmail: sent to {to}")
                sent += 1
            except AlertError as exc:
                print(f"Gmail: FAILED: {exc}")
                ok = False
    return 0 if ok and sent else 1


if __name__ == "__main__":
    raise SystemExit(main())
