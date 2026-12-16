import csv
from collections import defaultdict
from datetime import date
from io import BytesIO, StringIO

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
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
STATUS_LABELS = {"healthy": "Healthy / Alive", "moderate": "Warning / At Risk",
                 "danger": "Dead / Critical", "no_data": "Unmonitored / No Data"}
EXPORT_HEADERS = ["Batch ID", "Site", "Species", "Seedlings planted", "Latest inspection date",
                  "Seedlings alive", "Seedlings dead", "Seedlings unaccounted",
                  "Survival rate (%)", "Monitoring status", "Low-survival alert"]


def percentage(alive, planted):
    return alive * 100 / planted if planted else None


def survival_status(rate, healthy_threshold, warning_threshold):
    if rate is None:
        return "no_data"
    if rate >= float(healthy_threshold):
        return "healthy"
    return "moderate" if rate >= float(warning_threshold) else "danger"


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


def species_period_trends(events, species_labels):
    monthly_batches, yearly_batches = defaultdict(dict), defaultdict(dict)
    for visit_day in sorted(events):
        month = visit_day.strftime("%Y-%m")
        year = str(visit_day.year)
        for batch, visit in events[visit_day]:
            monthly_batches[month][batch.id] = (batch, visit)
            yearly_batches[year][batch.id] = (batch, visit)

    def summarize(periods, monthly=False):
        result = []
        for period in sorted(periods, reverse=True):
            counts = defaultdict(lambda: [0, 0])
            for batch, visit in periods[period].values():
                species = batch.species.casefold()
                counts[species][0] += visit.alive
                counts[species][1] += visit.dead
            alive_max = max((value[0] for value in counts.values()), default=0)
            dead_max = max((value[1] for value in counts.values()), default=0)
            result.append(dict(
                period=period,
                label=(date.fromisoformat(period + "-01").strftime("%b %Y") if monthly else period),
                top_alive_species=sorted(
                    species_labels[key] for key, value in counts.items()
                    if alive_max and value[0] == alive_max
                ),
                alive_count=alive_max,
                top_dead_species=sorted(
                    species_labels[key] for key, value in counts.items()
                    if dead_max and value[1] == dead_max
                ),
                dead_count=dead_max,
            ))
        return result

    months = summarize(monthly_batches, monthly=True)
    years = summarize(yearly_batches)
    return dict(monthly=months[:12], yearly=years)


def generate(actor, filters):
    current_day = today()
    as_of = day(filters["as_of"], "Report date") if filters.get("as_of") else current_day
    interval_days, limit, warning_threshold = settings()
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
        row["status"] = survival_status(row["rate"], limit, warning_threshold)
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
    period_trends = species_period_trends(events, names)
    sites_report = [dict(id=key, name=site_names[key], **summary(totals(group)))
                    for key, group in sorted(by_site.items(), key=lambda pair: (site_names[pair[0]], pair[0]))]
    species_report = [dict(name=name, **summary(totals(by_species[key]))) for key, name in names.items()]
    for group in sites_report + species_report:
        group["status"] = survival_status(group["rate"], limit, warning_threshold)
    return dict(as_of=as_of.isoformat(), rows=rows, summary=metrics, survival_threshold=float(limit),
                healthy_threshold=float(limit), warning_threshold=float(warning_threshold),
                status_labels=STATUS_LABELS,
                municipalities={name: summary(totals(branch)) for name, branch in tree.items()},
                sites=sites_report, species=species_report,
                trend=survival_trend(events),
                monthly_trends=period_trends["monthly"], yearly_trends=period_trends["yearly"],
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
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    padding = [""] * (len(EXPORT_HEADERS) - 1)
    writer.writerow(["Survival Report", *padding])
    writer.writerow(["Report date", report["as_of"], *padding[1:]])
    writer.writerow([""] * len(EXPORT_HEADERS))
    writer.writerow(EXPORT_HEADERS)
    for row in report["rows"]:
        labels = [spreadsheet_text(value) for value in (row["site"], row["species"])]
        writer.writerow([row["batch_id"], *labels, row["planted"], row["visited_on"] or "",
                         row["alive"] if row["alive"] is not None else "",
                         row["dead"] if row["dead"] is not None else "",
                         row["unaccounted"] if row["unaccounted"] is not None else "",
                         f'{row["rate"]:.2f}' if row["rate"] is not None else "",
                         STATUS_LABELS[row["status"]],
                         ("Yes" if row["low_survival"] else "No") if row["visited_on"] else ""])
    return "\ufeff" + buffer.getvalue()


def spreadsheet_text(value):
    value = str(value)
    if value.startswith(("\t", "\r", "\n")) or value.lstrip().startswith(
            ("=", "+", "-", "@", "＝", "＋", "－", "＠")):
        return "'" + value
    return value


def export_xlsx(report):
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "Survival Report"
    sheet.sheet_view.showGridLines = False
    sheet.merge_cells("A1:K1")
    title = sheet["A1"]
    title.value = "Canopy Tree Planting Program — Survival Report"
    title.font = Font(name="Aptos Display", size=18, bold=True, color="183E30")
    title.alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[1].height = 32
    sheet.merge_cells("A2:K2")
    sheet["A2"] = "Seedling survival and monitoring results"
    sheet["A2"].font = Font(name="Aptos", size=11, italic=True, color="54645B")
    sheet["A2"].alignment = Alignment(horizontal="center", vertical="center")
    sheet.row_dimensions[2].height = 22
    sheet["A3"] = "Report date"
    sheet["A3"].font = Font(name="Aptos", bold=True, color="183E30")
    sheet["B3"] = date.fromisoformat(report["as_of"])
    sheet["B3"].number_format = "yyyy-mm-dd"
    sheet["B3"].font = Font(name="Aptos", color="222B26")

    header_row = 5
    header_fill = PatternFill("solid", fgColor="183E30")
    header_font = Font(name="Aptos", bold=True, color="FFFFFF")
    header_alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
    header_border = Border(bottom=Side(style="medium", color="285B45"))
    for column, heading in enumerate(EXPORT_HEADERS, 1):
        cell = sheet.cell(header_row, column, heading)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = header_alignment
        cell.border = header_border
    sheet.row_dimensions[header_row].height = 34

    status_fills = {
        "healthy": "E8F3E8",
        "moderate": "FFF2DC",
        "danger": "FAE9E7",
        "no_data": "EDF0EE",
    }
    status_fonts = {
        "healthy": "227A3A",
        "moderate": "A96300",
        "danger": "B8322B",
        "no_data": "68736C",
    }
    for row_number, row in enumerate(report["rows"], header_row + 1):
        values = [
            row["batch_id"], spreadsheet_text(row["site"]), spreadsheet_text(row["species"]),
            row["planted"], date.fromisoformat(row["visited_on"]) if row["visited_on"] else None,
            row["alive"], row["dead"], row["unaccounted"],
            row["rate"] / 100 if row["rate"] is not None else None,
            STATUS_LABELS[row["status"]],
            ("Yes" if row["low_survival"] else "No") if row["visited_on"] else "",
        ]
        for column, value in enumerate(values, 1):
            cell = sheet.cell(row_number, column, value)
            cell.font = Font(name="Aptos", size=10, color="222B26")
            cell.alignment = Alignment(vertical="top", wrap_text=column in (2, 3, 10, 11))
        sheet.cell(row_number, 5).number_format = "yyyy-mm-dd"
        sheet.cell(row_number, 9).number_format = "0.00%"
        status_cell = sheet.cell(row_number, 10)
        status_cell.fill = PatternFill("solid", fgColor=status_fills[row["status"]])
        status_cell.font = Font(name="Aptos", size=10, bold=True, color=status_fonts[row["status"]])
        sheet.row_dimensions[row_number].height = 30

    widths = [12, 28, 30, 20, 23, 18, 17, 24, 20, 25, 22]
    for column, width in enumerate(widths, 1):
        sheet.column_dimensions[get_column_letter(column)].width = width
    last_row = header_row + len(report["rows"])
    sheet.freeze_panes = "A6"
    sheet.auto_filter.ref = f"A{header_row}:K{last_row}"
    sheet.print_title_rows = f"1:{header_row}"
    sheet.print_area = f"A1:K{last_row}"
    sheet.page_setup.orientation = "landscape"
    sheet.page_setup.paperSize = sheet.PAPERSIZE_A4
    sheet.page_setup.fitToWidth = 1
    sheet.page_setup.fitToHeight = 0
    sheet.sheet_properties.pageSetUpPr.fitToPage = True
    sheet.page_margins.left = 0.3
    sheet.page_margins.right = 0.3
    sheet.page_margins.top = 0.55
    sheet.page_margins.bottom = 0.55
    workbook.properties.title = "Canopy Tree Planting Program Survival Report"
    workbook.properties.subject = f"Survival and monitoring results as of {report['as_of']}"
    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
