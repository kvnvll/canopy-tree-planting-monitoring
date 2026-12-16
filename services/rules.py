import re
from datetime import date, datetime
from zoneinfo import ZoneInfo

from models import Batch, Site, User, Visit, db

MAX_INTEGER = 2147483647
SURROGATE = re.compile(r"[\ud800-\udfff]")


class RuleError(ValueError):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.status = status


def today():
    return datetime.now(ZoneInfo("Asia/Manila")).date()


def integer(value, label, minimum=0):
    if type(value) is str and value.strip().isascii() and value.strip().isdigit() and len(value.strip()) <= 10:
        value = int(value)
    if type(value) is not int or not minimum <= value <= MAX_INTEGER:
        raise RuleError(f"{label} must be a whole number from {minimum:,} to {MAX_INTEGER:,}.")
    return value


def text(data, key, limit=120, required=True):
    value = data.get(key, "")
    if value is None and not required:
        return ""
    if not isinstance(value, str) or len(value.strip()) > limit or "\x00" in value or SURROGATE.search(value):
        raise RuleError(f"{key} must be text no longer than {limit} characters.")
    value = value.strip()
    if required and not value:
        raise RuleError(f"{key} is required.")
    return value


def valid_password(password, minimum):
    return isinstance(password, str) and minimum <= len(password) <= 200 and not SURROGATE.search(password)


def day(value, label):
    try:
        parsed = date.fromisoformat(value)
    except (ValueError, TypeError):
        raise RuleError(f"{label} must be a valid date (YYYY-MM-DD).") from None
    if value != parsed.isoformat() or parsed > today():
        raise RuleError(f"{label} must be in YYYY-MM-DD format and cannot be in the future.")
    return parsed


def visible(model, actor):
    query = db.select(model)
    if actor.role == "admin":
        return query
    if model is Site:
        return query.where(Site.monitor_id == actor.id)
    if model is Batch:
        return query.join(Batch.site).where(Site.monitor_id == actor.id)
    if model is Visit:
        return query.join(Visit.batch).join(Batch.site).where(Site.monitor_id == actor.id)
    raise RuleError("Access denied.", 403)


def find(model, key, actor):
    item = db.session.scalar(visible(model, actor).where(model.id == key))
    if item is None:
        raise RuleError("Record not found in your accessible sites.", 404)
    return item


def lock_batches(batch_ids):
    if db.engine.dialect.name == "postgresql" and batch_ids:
        query = db.select(Batch).where(Batch.id.in_(batch_ids)).order_by(Batch.id).with_for_update()
        db.session.scalars(query.execution_options(populate_existing=True)).all()


def counts(alive, dead, planted):
    alive = integer(alive, "Alive count")
    dead = integer(dead, "Dead count")
    if alive + dead > planted:
        raise RuleError("Alive plus dead cannot exceed the original batch size.")
    return alive, dead


def visit_values(data, batch, current_id=None, allow_existing=False):
    visited_on = day(data.get("visited_on"), "Visit date")
    if visited_on < batch.planted_on:
        raise RuleError("Visit date cannot precede planting.")
    alive, dead = counts(data.get("alive"), data.get("dead"), batch.planted)
    if not allow_existing:
        duplicate = db.select(Visit.id).where(Visit.batch_id == batch.id, Visit.visited_on == visited_on)
        if current_id is not None:
            duplicate = duplicate.where(Visit.id != current_id)
        if db.session.scalar(duplicate) is not None:
            raise RuleError("This batch already has a visit on that date.", 409)
    return dict(batch_id=batch.id, visited_on=visited_on, alive=alive, dead=dead,
                notes=text(data, "notes", 2000, False))


def coordinate(value, bound, label):
    if value in ("", None):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        number = float("nan")
    if isinstance(value, bool) or not -bound <= number <= bound:
        raise RuleError(f"{label} must be between {-bound} and {bound}.")
    return number


def site_values(data):
    monitor_id = data.get("monitor_id")
    if monitor_id not in ("", None):
        monitor_id = integer(monitor_id, "Monitor ID", 1)
        monitor = db.session.get(User, monitor_id)
        if monitor is None or monitor.role != "monitor":
            raise RuleError("Select an existing field monitor.")
    else:
        monitor_id = None
    latitude = coordinate(data.get("latitude"), 90, "Latitude")
    longitude = coordinate(data.get("longitude"), 180, "Longitude")
    if (latitude is None) != (longitude is None):
        raise RuleError("Enter both latitude and longitude, or leave both blank.")
    return dict(name=text(data, "name"), municipality=text(data, "municipality"),
                barangay=text(data, "barangay"), monitor_id=monitor_id,
                latitude=latitude, longitude=longitude)


def batch_values(data, actor, batch=None):
    site = find(Site, integer(data.get("site_id"), "Site ID", 1), actor)
    planted = integer(data.get("planted"), "Seedlings planted", 1)
    planted_on = day(data.get("planted_on"), "Planting date")
    if batch and any(v.alive + v.dead > planted or v.visited_on < planted_on for v in batch.visits):
        raise RuleError("That planting date or count would invalidate existing visits.", 409)
    gbif_id = data.get("gbif_id")
    return dict(site_id=site.id, planted=planted, planted_on=planted_on,
                species=text(data, "species"), scientific_name=text(data, "scientific_name", 200, False),
                gbif_id=None if gbif_id in (None, "") else integer(gbif_id, "GBIF ID", 1),
                remarks=text(data, "remarks", 2000, False))
