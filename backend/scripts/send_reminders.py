"""Sends overdue maintenance reminders. Run once a day:

    cd backend && python -m scripts.send_reminders

On Render this can be a Cron Job with that command (daily, e.g. 06:00 UTC).
"""

import logging

import models  # noqa: F401  registers every table
from database.database import SessionLocal
from services.notification_service import send_due_maintenance_reminders


def main() -> int:
    logging.basicConfig(level=logging.INFO)
    with SessionLocal() as db:
        sent = send_due_maintenance_reminders(db)
    logging.getLogger(__name__).info("Sent %d maintenance reminder(s)", sent)
    return sent


if __name__ == "__main__":
    main()
