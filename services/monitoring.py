from datetime import timedelta
from decimal import Decimal, InvalidOperation

from models import ProgramSettings, db
from services.rules import RuleError, integer

DEFAULT_INTERVAL = 30
DEFAULT_THRESHOLD = Decimal("70.00")
DEFAULT_WARNING_THRESHOLD = Decimal("50.00")
STATUSES = ("Overdue", "Due Today", "Due Soon", "Scheduled")


def settings():
    saved = db.session.get(ProgramSettings, 1)
    if saved:
        return (saved.interval_days, saved.threshold,
                saved.warning_threshold if saved.warning_threshold is not None else DEFAULT_WARNING_THRESHOLD)
    return (DEFAULT_INTERVAL, DEFAULT_THRESHOLD, DEFAULT_WARNING_THRESHOLD)


def interval(value):
    days = integer(value, "Inspection interval", 1)
    if days > 3650:
        raise RuleError("Inspection interval must be between 1 and 3650 days.")
    return days


def threshold(value):
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 <= number <= 100 and number == number.quantize(Decimal("0.01")):
            return number
    except InvalidOperation:
        pass
    raise RuleError("Survival threshold must be from 0 to 100, with at most two decimal places.")


def warning_threshold(value):
    try:
        number = Decimal(str(value))
        if number.is_finite() and 0 <= number <= 100 and number == number.quantize(Decimal("0.01")):
            return number
    except InvalidOperation:
        pass
    raise RuleError("Warning threshold must be from 0 to 100, with at most two decimal places.")


def schedule(batch, default_interval, current_day):
    latest = max((visit.visited_on for visit in batch.visits
                  if batch.planted_on <= visit.visited_on <= current_day), default=None)
    days = batch.inspection_interval_days or default_interval
    due = (latest or batch.planted_on) + timedelta(days=days)
    remaining = (due - current_day).days
    if remaining < 0:
        status = "Overdue"
    elif remaining == 0:
        status = "Due Today"
    elif remaining <= 7:
        status = "Due Soon"
    else:
        status = "Scheduled"
    return dict(due_date=due.isoformat(), due_status=status, interval_days=days)


def low_survival(latest, planted, limit):
    return latest is not None and latest.alive * 100 < limit * planted

