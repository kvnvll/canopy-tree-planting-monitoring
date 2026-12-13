import csv
from collections import defaultdict
from io import StringIO

from sqlalchemy.orm import joinedload

from models import Batch, Site, User, db
from services.monitoring import low_survival, schedule, settings
from services.rules import day, find, integer, today, visible

PANGASINAN_LOCALITIES = frozenset(name.strip() for name in """Agno|Aguilar|Alaminos City|Alcala|Anda|Asingan|Balungao|Bani|Basista|Bautista|
Bayambang|Binalonan|Binmaley|Bolinao|Bugallon|Burgos|Calasiao|Dagupan City|Dasol|Infanta|Labrador|Laoac|
Lingayen|Mabini|Malasiqui|Manaoag|Mangaldan|Mangatarem|Mapandan|Natividad|Pozorrubio|Rosales|San Carlos City|
San Fabian|San Jacinto|San Manuel|San Nicolas|San Quintin|Santa Barbara|Santa Maria|Santo Tomas|Sison|Sual|
Tayug|Umingan|Urbiztondo|Urdaneta City|Villasis""".split("|"))
PANGASINAN_LOCALITY_ALIASES = {"alaminos": "Alaminos City", "dagupan": "Dagupan City",
                               "san carlos": "San Carlos City", "urdaneta": "Urdaneta City",
                               "sta barbara": "Santa Barbara", "sta. barbara": "Santa Barbara",
                               "sto tomas": "Santo Tomas", "sto. tomas": "Santo Tomas"}


def percentage(alive, planted):
    return alive * 100 / planted if planted else None


def species_names(names):
    choices = {}
    for name in sorted(set(names), key=lambda name: (name.casefold(), name)):
        choices.setdefault(name.casefold(), name)
    return choices


def totals(node):
    if isinstance(node, list):
        monitored = [row for row in node if row["alive"] is not None]
        return (len(node), len(monitored), sum(r["alive"] for r in monitored),
                sum(r["planted"] for r in monitored))
    children = [totals(child) for child in node.values()]
    return tuple(sum(child[index] for child in children) for index in range(4))


def summary(values):
    batches, monitored, alive, planted = values
    return dict(batches=batches, monitored=monitored, unmonitored=batches-monitored,
                alive=alive, monitored_planted=planted, rate=percentage(alive, planted),
                coverage=percentage(monitored, batches))


def survival_trend(events):
    latest = {}
    alive = planted = 0
    points = []
    for day in sorted(events):
        for batch, visit in events[day]:
            if batch.id in latest:
                alive -= latest[batch.id]
            else:
                planted += batch.planted
            latest[batch.id] = visit.alive
            alive += visit.alive
        points.append(dict(date=day.isoformat(), rate=percentage(alive, planted)))
    return points[-12:]


def generate(actor, filters):
    current_day = today()
    as_of = day(filters["as_of"], "Report date") if filters.get("as_of") else current_day
    interval_days, limit, _ = settings()
    query = visible(Batch, actor).where(Batch.planted_on <= as_of)
    if filters.get("site_id"):
        site = find(Site, integer(filters["site_id"], "Site ID", 1), actor)
        query = query.where(Batch.site_id == site.id)
    species = filters.get("species", "").strip().casefold()
    rows, tree = [], {}
    by_site, by_species, events = defaultdict(list), defaultdict(list), defaultdict(list)
    site_names, recent = {}, []
    # Read batch counts and visits in one statement so concurrent edits cannot mix snapshots.
    query = query.options(joinedload(Batch.visits), joinedload(Batch.site),
                          joinedload(Batch.schedule_override)).order_by(Batch.id)
    for batch in db.session.scalars(query).unique():
        if species and batch.species.casefold() != species:
            continue
        site = batch.site
        eligible = [visit for visit in batch.visits if visit.visited_on <= as_of]
        latest = max(eligible, key=lambda visit: visit.visited_on, default=None)
        for visit in eligible:
            events[visit.visited_on].append((batch, visit))
            recent.append(dict(id=visit.id, batch_id=batch.id, site=site.name, species=batch.species,
                               date=visit.visited_on.isoformat(), alive=visit.alive, dead=visit.dead))
        row = dict(batch_id=batch.id, site_id=site.id, site=site.name, species=batch.species, planted=batch.planted,
                   visited_on=latest.visited_on.isoformat() if latest else None,
                   alive=latest.alive if latest else None, dead=latest.dead if latest else None,
                   unaccounted=latest.unaccounted if latest else None,
                   rate=percentage(latest.alive, batch.planted) if latest else None,
                   low_survival=low_survival(latest, batch.planted, limit),
                   **schedule(batch, interval_days, current_day))
        rows.append(row)
        by_site[site.id].append(row)
        site_names[site.id] = site.name
        by_species[batch.species.casefold()].append(row)
        tree.setdefault(site.municipality, {}).setdefault(site.barangay, {}).setdefault(site.id, []).append(row)
    metrics = summary(totals(tree))
    metrics.update(sites=len(by_site), planted=sum(row["planted"] for row in rows),
                   dead=sum(row["dead"] or 0 for row in rows),
                   unaccounted=sum(row["unaccounted"] or 0 for row in rows))
    names = species_names(row["species"] for row in rows)
    return dict(as_of=as_of.isoformat(), rows=rows, summary=metrics, survival_threshold=float(limit),
                municipalities={name: summary(totals(branch)) for name, branch in tree.items()},
                sites=[dict(id=key, name=site_names[key], **summary(totals(group)))
                       for key, group in sorted(by_site.items(), key=lambda pair: (site_names[pair[0]], pair[0]))],
                species=[dict(name=name, **summary(totals(by_species[key]))) for key, name in names.items()],
                trend=survival_trend(events),
                recent=sorted(recent, key=lambda visit: (visit["date"], visit["id"]), reverse=True)[:5],
                awaiting=[row for row in rows if row["visited_on"] is None])


def map_sites(actor, as_of):
    """Return visible sites with their latest per-batch inspection at the cutoff."""
    sites = db.session.scalars(visible(Site, actor).order_by(Site.name, Site.id)).all()
    allowed = {name.casefold() for name in PANGASINAN_LOCALITIES}
    aliases = {name.casefold(): value.casefold() for name, value in PANGASINAN_LOCALITY_ALIASES.items()}
    sites = [site for site in sites
             if aliases.get(site.municipality.strip().casefold(), site.municipality.strip().casefold()) in allowed]
    if not sites:
        return []
    site_ids = [site.id for site in sites]
    batches = db.session.scalars(
        visible(Batch, actor).where(Batch.site_id.in_(site_ids), Batch.planted_on <= as_of)
        .options(joinedload(Batch.visits)).order_by(Batch.id)
    ).unique().all()
    grouped = {site_id: [] for site_id in site_ids}
    for batch in batches:
        latest = max((visit for visit in batch.visits if visit.visited_on <= as_of),
                     key=lambda visit: visit.visited_on, default=None)
        grouped[batch.site_id].append((batch, latest))
    monitor_ids = {site.monitor_id for site in sites if site.monitor_id is not None}
    monitors = dict(db.session.execute(db.select(User.id, User.username).where(User.id.in_(monitor_ids))).all())
    _, healthy_threshold, warning_threshold = settings()
    result = []
    for site in sites:
        rows = grouped[site.id]
        planted = sum(batch.planted for batch, _ in rows)
        monitored = [(batch, visit) for batch, visit in rows if visit is not None]
        inspected_planted = sum(batch.planted for batch, _ in monitored)
        alive = sum(visit.alive for _, visit in monitored)
        dead = sum(visit.dead for _, visit in monitored)
        latest_visit = max((visit for _, visit in monitored), key=lambda visit: visit.visited_on,
                           default=None)
        rate = percentage(alive, planted) if latest_visit else None
        status = ("no_data" if rate is None else "healthy" if rate >= float(healthy_threshold)
                  else "moderate" if rate >= float(warning_threshold) else "danger")
        batch_ids = [batch.id for batch, _ in rows]
        batch_names = [batch.species for batch, _ in rows]
        result.append(dict(
            id=site.id, name=site.name, municipality=site.municipality, barangay=site.barangay,
            province="Pangasinan", latitude=site.latitude, longitude=site.longitude,
            planted=planted, monitored_planted=inspected_planted,
            alive=alive if latest_visit else None, dead=dead if latest_visit else None,
            unaccounted=inspected_planted - alive - dead if latest_visit else None,
            survival_rate=rate, status=status,
            batches=batch_ids, batch_names=batch_names,
            latest_inspection=latest_visit.visited_on.isoformat() if latest_visit else None,
            field_monitor=monitors.get(site.monitor_id),
        ))
    return result


def export(report):
    buffer = StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["as_of", "batch_id", "site", "species", "planted", "visited_on",
                     "alive", "dead", "unaccounted", "survival_percent", "status", "low_survival"])
    for row in report["rows"]:
        labels = ["'" + value if value.startswith(("\t", "\r", "\n"))
                  or value.lstrip().startswith(("=", "+", "-", "@", "＝", "＋", "－", "＠")) else value
                  for value in (row["site"], row["species"])]
        writer.writerow([report["as_of"], row["batch_id"], *labels, row["planted"],
                         row["visited_on"], row["alive"], row["dead"], row["unaccounted"],
                         f'{row["rate"]:.2f}' if row["rate"] is not None else "",
                         "Monitored" if row["visited_on"] else "Not yet monitored",
                         ("Yes" if row["low_survival"] else "No") if row["visited_on"] else ""])
    return buffer.getvalue()
