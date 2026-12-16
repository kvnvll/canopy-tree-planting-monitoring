import csv
import hashlib
import hmac
import os
import re
import secrets
from datetime import datetime, timedelta, timezone
from io import BytesIO, StringIO
from pathlib import Path

from dotenv import load_dotenv
from flask import (Flask, Response, flash, g, has_request_context, jsonify, make_response, redirect, render_template, request,
                   send_file, session, url_for)
from sqlalchemy import create_engine, event, make_url
from sqlalchemy.exc import IntegrityError, OperationalError
from sqlalchemy.orm import selectinload
from werkzeug.exceptions import HTTPException
from werkzeug.routing import IntegerConverter
from werkzeug.security import check_password_hash, generate_password_hash

from models import (AccountRecovery, Batch, BatchSchedule, FieldPhoto, InspectionEdit, LoginSession, PipelineRun,
                    ProgramSettings, Site, User, Visit, db)
from pipeline.run import import_visits
from services import gbif, location_search, monitoring, photos, reports
from services.rules import (MAX_INTEGER, RuleError, batch_values, day, find, integer, lock_batches, site_values,
                            text, today, valid_password, visible, visit_values)

ROOT = Path(__file__).resolve().parent
USERNAME = re.compile(r"[a-z0-9_.-]{3,80}")
RECOVERY_CODE = re.compile(r"[a-zA-Z0-9_-]{43}")
DUMMY_PASSWORD_HASH = generate_password_hash(secrets.token_hex(32))
RESOURCE = {"sites": Site, "batches": Batch, "visits": Visit}
FIELDS = {
    Site: ("name", "municipality", "barangay", "latitude", "longitude", "monitor_id"),
    Batch: ("site_id", "species", "scientific_name", "gbif_id", "planted_on", "planted", "remarks",
            "inspection_interval_days"),
    Visit: ("batch_id", "visited_on", "alive", "dead", "unaccounted", "notes", "reporter_id"),
    User: ("username", "role"),
    PipelineRun: ("actor_id", "started", "stages", "rejected", "summary"),
}
load_dotenv(ROOT / ".env.local")
load_dotenv(ROOT / ".env")


class RecordIDConverter(IntegerConverter):
    regex = r"[0-9]{1,10}"


def serialize(item):
    payload = {"id": item.id}
    for field in FIELDS[type(item)]:
        value = getattr(item, field)
        payload[field] = value.isoformat() if hasattr(value, "isoformat") else value
    if isinstance(item, Visit):
        payload["survival_rate"] = reports.percentage(item.alive, item.batch.planted)
    return payload


def inspection_snapshot(visit):
    return dict(batch_id=visit.batch_id, visited_on=visit.visited_on.isoformat(),
                alive=visit.alive, dead=visit.dead, notes=visit.notes)


def list_records(model, records):
    rows = [serialize(item) for item in records]
    if not rows:
        return rows
    if model in (Site, Batch):
        key = Batch.site_id if model is Site else Visit.batch_id
        if model is Site:
            query = db.select(key, db.func.max(Visit.visited_on), db.func.count(db.distinct(Batch.id)))
            query = query.select_from(Batch).outerjoin(Visit)
        else:
            query = db.select(key, db.func.max(Visit.visited_on), db.func.count(Visit.id))
        visits = {identifier: (latest, count) for identifier, latest, count in
                  db.session.execute(query.where(key.in_([row["id"] for row in rows])).group_by(key))}
        for row in rows:
            latest, count = visits.get(row["id"], (None, 0))
            row.update(last_inspected=latest.isoformat() if latest else None, related_count=count)
    if model is Site:
        assigned_ids = {row["monitor_id"] for row in rows if row["monitor_id"] is not None}
        names = dict(db.session.execute(db.select(User.id, User.username).where(User.id.in_(assigned_ids))).all())
        for row in rows:
            row["monitor_name"] = names.get(row["monitor_id"])
    if model is Batch:
        site_ids = {row["site_id"] for row in rows}
        names = dict(db.session.execute(db.select(Site.id, Site.name).where(Site.id.in_(site_ids))).all())
        for row in rows:
            row["site_name"] = names.get(row["site_id"])
    if model is Visit:
        batch_ids = {row["batch_id"] for row in rows}
        names = dict(db.session.execute(db.select(Batch.id, Batch.species).where(Batch.id.in_(batch_ids))).all())
        for row in rows:
            row["batch_name"] = names.get(row["batch_id"])
    return rows


def admin():
    if g.user.role != "admin":
        raise RuleError("Administrator access is required.", 403)


def body():
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        raise RuleError("Send a JSON object.")
    return data


def token_hash(token):
    return hashlib.sha256(token.encode()).hexdigest()


def account_username(data):
    username = text(data, "username", 80).casefold()
    if not USERNAME.fullmatch(username):
        raise RuleError("Use 3 to 80 letters, numbers, periods, underscores or hyphens for the username.")
    return username


def new_password(data):
    password = data.get("password", "")
    if not valid_password(password, 12):
        raise RuleError("Password must contain 12 to 200 valid characters.")
    if password != data.get("confirm_password"):
        raise RuleError("The new passwords do not match.")
    return password


def replace_password(user, password):
    user.password_hash = generate_password_hash(password)
    db.session.execute(db.delete(LoginSession).where(LoginSession.user_id == user.id))
    db.session.execute(db.delete(AccountRecovery).where(AccountRecovery.user_id == user.id))


def revoke_session():
    token = session.get("auth")
    if token:
        db.session.execute(db.delete(LoginSession).where(LoginSession.token_hash == token_hash(token)))


def save():
    try:
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        raise RuleError("The record conflicts with existing records.", 409) from None


def sqlite_connection(connection, _):
    connection.execute("PRAGMA foreign_keys=ON")
    # Use explicit transactions so nested savepoints stay inside the import commit.
    connection.isolation_level = None


def sqlite_begin(connection):
    write = connection.get_execution_options().get("schema_upgrade") or (
        has_request_context() and request.method in {"POST", "PUT", "DELETE"})
    connection.exec_driver_sql("BEGIN IMMEDIATE" if write else "BEGIN")


def postgres_driver(url):
    return re.sub(r"^postgres(?:ql)?://", "postgresql+psycopg://", url)


def initialize_schema(engine):
    schema_engine = engine
    direct = os.getenv("DATABASE_URL_UNPOOLED")
    if engine.dialect.name == "postgresql" and direct:
        runtime_url = engine.url
        direct_url = make_url(postgres_driver(direct))
        # An explicit runtime override can point at a different branch or database.
        if (direct_url.get_backend_name() == "postgresql"
                and (runtime_url.host or "").replace("-pooler.", ".", 1) == direct_url.host
                and (runtime_url.port or 5432) == (direct_url.port or 5432)
                and runtime_url.database == direct_url.database
                and runtime_url.username == direct_url.username):
            schema_engine = create_engine(direct_url)

    try:
        # New features use additive tables. Serialize schema creation across startup workers.
        with schema_engine.connect().execution_options(schema_upgrade=True) as connection, connection.begin():
            if connection.dialect.name == "postgresql":
                connection.exec_driver_sql("SELECT pg_advisory_xact_lock(27262026)")
            db.metadata.create_all(connection)
            columns = {column["name"] for column in connection.dialect.get_columns(connection, "program_settings")}
            if "warning_threshold" not in columns:
                if connection.dialect.name == "postgresql":
                    connection.exec_driver_sql(
                        "ALTER TABLE program_settings ADD COLUMN warning_threshold NUMERIC(5, 2) "
                        "NOT NULL DEFAULT 50")
                else:
                    connection.exec_driver_sql(
                        "ALTER TABLE program_settings ADD COLUMN warning_threshold NUMERIC(5, 2) "
                        "NOT NULL DEFAULT 50")
    finally:
        if schema_engine is not engine:
            schema_engine.dispose()


def create_app(config=None):
    app = Flask(__name__)
    app.url_map.converters["int"] = RecordIDConverter
    database = os.getenv("DATABASE_URL") or "sqlite:///trees.sqlite"
    database = postgres_driver(database)
    secure = os.getenv("SESSION_COOKIE_SECURE") == "1"
    secret = os.getenv("SECRET_KEY")
    if secure and (not secret or len(secret) < 32 or not database.startswith("postgresql+psycopg://")):
        raise RuntimeError("Hosted mode requires PostgreSQL and a SECRET_KEY of at least 32 characters.")
    app.config.update(SECRET_KEY=secret or secrets.token_hex(32), SQLALCHEMY_DATABASE_URI=database,
                      SESSION_COOKIE_SECURE=secure, SESSION_COOKIE_SAMESITE="Lax",
                      SESSION_COOKIE_HTTPONLY=True, MAX_CONTENT_LENGTH=2 * 1024**2,
                      SQLALCHEMY_ENGINE_OPTIONS={"pool_pre_ping": True})
    app.config.update(config or {})
    db.init_app(app)
    with app.app_context():
        if db.engine.dialect.name == "sqlite":
            event.listen(db.engine, "connect", sqlite_connection)
            event.listen(db.engine, "begin", sqlite_begin)
        initialize_schema(db.engine)

    @app.before_request
    def protect():
        g.csp_nonce = secrets.token_urlsafe(18)
        g.user = None
        if request.endpoint in {"health", "static"}:
            return
        if request.endpoint == "record_photo":
            request.max_content_length = photos.PHOTO_LIMIT + 128 * 1024
        key = (request.view_args or {}).get("key")
        if key is not None and not 1 <= key <= MAX_INTEGER:
            raise RuleError("Record not found.", 404)
        session.setdefault("csrf", secrets.token_urlsafe(32))
        token = session.get("auth")
        if token:
            g.user = db.session.scalar(db.select(User).join(LoginSession).where(
                LoginSession.token_hash == token_hash(token), LoginSession.expires_at > datetime.now(timezone.utc)))
        if request.endpoint not in {"login", "forgot_password", "architecture"} and request.endpoint:
            if g.user is None:
                if request.path.startswith("/api/"):
                    raise RuleError("Sign in to continue.", 401)
                return redirect(url_for("login"))
        if request.method in {"POST", "PUT", "DELETE"}:
            supplied = request.headers.get("X-CSRF-Token") or request.form.get("csrf", "")
            if not hmac.compare_digest(supplied.encode(), session["csrf"].encode()):
                raise RuleError("Invalid CSRF token. Refresh the page and try again.", 403)

    @app.after_request
    def response_headers(response):
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
        style_attribute_policy = ("style-src-attr 'unsafe-inline'; "
                                  if request.endpoint in {"mapping_page", "records"} else "")
        response.headers["Content-Security-Policy"] = (
            f"default-src 'self'; script-src 'nonce-{g.csp_nonce}' 'strict-dynamic' 'unsafe-eval' https: blob:; "
            "connect-src 'self' data: blob: https://unpkg.com https://www.geoboundaries.org https://nominatim.openstreetmap.org https://photon.komoot.io https://maps.googleapis.com https://maps.gstatic.com https://*.googleapis.com https://*.gstatic.com https://*.google.com; "
            "img-src 'self' data: blob: https://tile.openstreetmap.org https://server.arcgisonline.com https://unpkg.com https://maps.googleapis.com https://maps.gstatic.com https://*.googleapis.com https://*.gstatic.com https://*.google.com https://*.googleusercontent.com; "
            "font-src 'self' data: https://unpkg.com https://fonts.gstatic.com; "
            f"style-src 'self' 'nonce-{g.csp_nonce}' 'unsafe-inline' https://unpkg.com https://maps.googleapis.com https://fonts.googleapis.com; "
            f"{style_attribute_policy}frame-src https://*.google.com; worker-src 'self' blob:; "
            "object-src 'none'; frame-ancestors 'none'; base-uri 'self'; form-action 'self'"
        )
        if request.endpoint not in {"health", "static"}:
            response.headers["Cache-Control"] = "private, no-store"
        return response

    @app.errorhandler(RuleError)
    @app.errorhandler(HTTPException)
    def error(exc):
        status = exc.status if isinstance(exc, RuleError) else exc.code
        message = str(exc) if isinstance(exc, RuleError) else exc.description
        if request.path.startswith("/api/") or (request.is_json and request.endpoint == "login"):
            payload = jsonify(error=message)
        else:
            payload = make_response(render_template("message.html", title="Request could not be completed", message=message))
        if isinstance(exc, HTTPException):
            response = exc.get_response()
            response.set_data(payload.get_data())
            response.content_type = payload.content_type
            return response
        return payload, status

    @app.errorhandler(OperationalError)
    def storage_unavailable(exc):
        db.session.rollback()
        app.logger.error("Database operation failed: %s", type(exc.orig).__name__)
        return error(RuleError("The database is temporarily unavailable. Try again shortly.", 503))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        message = ""
        entered_username = ""
        wants_json = request.is_json or request.accept_mimetypes.best == "application/json"
        if request.method == "POST":
            data = body() if request.is_json else request.form
            supplied_username = data.get("username", "")
            if isinstance(supplied_username, str):
                entered_username = supplied_username[:80]
            username = (supplied_username.strip().casefold()
                        if isinstance(supplied_username, str) and len(supplied_username.strip()) <= 80 else "")
            password = data.get("password", "")
            user = db.session.scalar(db.select(User).filter_by(username=username)) if USERNAME.fullmatch(username) else None
            password_hash = user.password_hash if user else DUMMY_PASSWORD_HASH
            verified = valid_password(password, 1) and check_password_hash(password_hash, password)
            if user and verified:
                # Serialize login against account resets and deletions on PostgreSQL.
                current = db.session.scalar(db.select(User).where(User.id == user.id).with_for_update()
                                            .execution_options(populate_existing=True))
                if current is None or current.username != username or current.password_hash != password_hash:
                    raise RuleError("Username or password is incorrect.", 401)
                now = datetime.now(timezone.utc)
                db.session.execute(db.delete(LoginSession).where(LoginSession.expires_at <= now))
                revoke_session()
                token = secrets.token_urlsafe(32)
                db.session.add(LoginSession(token_hash=token_hash(token), user_id=user.id,
                                            expires_at=now + timedelta(hours=12)))
                save()
                session.clear()
                session.update(auth=token, csrf=secrets.token_urlsafe(32))
                if wants_json:
                    return jsonify(user=serialize(user), csrf=session["csrf"])
                return redirect(url_for("dashboard"))
            message = "Username or password is incorrect."
            if wants_json:
                return jsonify(error=message), 401
        if wants_json:
            return jsonify(csrf=session["csrf"])
        return render_template("login.html", message=message, entered_username=entered_username), 401 if message else 200

    @app.post("/logout")
    def logout():
        revoke_session()
        save()
        session.clear()
        return redirect(url_for("login"))

    @app.route("/account", methods=["GET", "POST"])
    def my_account():
        if g.user.role != "monitor":
            raise RuleError("Field Monitor access is required.", 403)

        error = None
        status = 200
        code = None
        username = g.user.username
        action = request.form.get("action")
        if request.method == "POST":
            if action == "profile":
                username = request.form.get("username", "")[:80]
            try:
                # Coordinate account changes with sign-in, Admin resets and recovery.
                user = db.session.scalar(db.select(User).where(User.id == g.user.id).with_for_update()
                                         .execution_options(populate_existing=True))
                active = db.session.scalar(db.select(LoginSession.token_hash).where(
                    LoginSession.token_hash == token_hash(session["auth"]),
                    LoginSession.expires_at > datetime.now(timezone.utc)))
                if user is None or active is None:
                    session.clear()
                    return redirect(url_for("login"), code=303)

                current_password = request.form.get("current_password", "")
                if not valid_password(current_password, 1) or not check_password_hash(user.password_hash, current_password):
                    raise RuleError("The current password is incorrect.")
                if action == "profile":
                    name = account_username(request.form)
                    taken = db.session.scalar(db.select(User.id).where(User.username == name, User.id != user.id))
                    if taken is not None:
                        raise RuleError("That username is already in use.", 409)
                    user.username = name
                    save()
                    flash("Username updated.")
                    return redirect(url_for("my_account"), code=303)
                if action == "password":
                    replace_password(user, new_password(request.form))
                    save()
                    session.clear()
                    flash("Password changed. Sign in with your new password.")
                    return redirect(url_for("login"), code=303)
                if action != "recovery":
                    raise RuleError("Choose an account action.")
                generated = secrets.token_urlsafe(32)
                db.session.merge(AccountRecovery(user_id=user.id, code_hash=token_hash(generated)))
                save()
                code = generated
            except RuleError as exc:
                error, status = str(exc), exc.status

        has_code = db.session.get(AccountRecovery, g.user.id) is not None
        return render_template("account.html", username=username, error=error, action=action,
                               recovery_code=code, has_code=has_code), status

    @app.route("/forgot-password", methods=["GET", "POST"])
    def forgot_password():
        if g.user is not None:
            return redirect(url_for("dashboard"))
        error = None
        status = 200
        username = ""
        if request.method == "POST":
            supplied = request.form.get("username", "")
            username = supplied[:80]
            try:
                code = request.form.get("recovery_code", "").strip()
                name = supplied.strip().casefold()
                user = None
                if USERNAME.fullmatch(name) and RECOVERY_CODE.fullmatch(code):
                    user = db.session.scalar(db.select(User).where(User.username == name, User.role == "monitor")
                                             .with_for_update())
                recovery = db.session.get(AccountRecovery, user.id) if user is not None else None
                if recovery is None or not hmac.compare_digest(recovery.code_hash, token_hash(code)):
                    raise RuleError("The username or recovery code is incorrect or the code has already been used.")
                replace_password(user, new_password(request.form))
                save()
                session.clear()
                flash("Password reset. Sign in with your new password.")
                return redirect(url_for("login"), code=303)
            except RuleError as exc:
                error, status = str(exc), exc.status
        return render_template("forgot_password.html", error=error, entered_username=username), status

    @app.get("/health")
    def health():
        db.session.execute(db.select(1))
        return {"status": "ok"}

    @app.get("/reports", endpoint="reports_page")
    @app.get("/")
    def dashboard():
        sites = db.session.scalars(visible(Site, g.user).order_by(Site.name)).all()
        species_names = reports.species_names(db.session.scalars(
            visible(Batch, g.user).with_only_columns(Batch.species).distinct()))
        filters = {key: request.args.get(key, "") for key in ("as_of", "site_id", "species")}
        if filters.get("site_id"):
            filters["site_id"] = str(integer(filters["site_id"], "Site ID", 1))
        species_key = filters.get("species", "").strip().casefold()
        if species_key in species_names:
            filters["species"] = species_names[species_key]
        report = reports.generate(g.user, filters)
        filters["as_of"] = report["as_of"]
        query_filters = {key: value for key, value in filters.items() if value}
        search = text(request.args, "q", limit=120, required=False).casefold()
        print_mode = request.args.get("print") == "1"
        sort = request.args.get("sort", "batch_id")
        sort_keys = {
            "batch_id": lambda row: row["batch_id"],
            "site": lambda row: row["site"].casefold(),
            "species": lambda row: row["species"].casefold(),
            "planted": lambda row: row["planted"],
            "visited_on": lambda row: row["visited_on"] or "",
            "alive": lambda row: (row["alive"] is None, row["alive"] or 0),
            "dead": lambda row: (row["dead"] is None, row["dead"] or 0),
            "unaccounted": lambda row: (row["unaccounted"] is None, row["unaccounted"] or 0),
            "rate": lambda row: (row["rate"] is None, row["rate"] or 0),
        }
        if sort not in sort_keys:
            raise RuleError("Select a valid batch result sort field.")
        direction = request.args.get("direction", "asc")
        if direction not in ("asc", "desc"):
            raise RuleError("Select a valid batch result sort direction.")
        per_page = integer(request.args.get("per_page", "25"), "Records per page", 1)
        if per_page not in (10, 25, 50, 100):
            raise RuleError("Records per page must be 10, 25, 50, or 100.")
        page = integer(request.args.get("page", "1"), "Page", 1)
        rows = report["rows"]
        if search:
            rows = [row for row in rows if search in " ".join(
                (str(row["batch_id"]), row["site"], row["species"], row["visited_on"] or "",
                 reports.STATUS_LABELS[row["status"]])).casefold()]
        rows = sorted(rows, key=sort_keys[sort], reverse=direction == "desc")
        total_rows = len(rows)
        total_pages = 1 if print_mode else max(1, (total_rows + per_page - 1) // per_page)
        page = 1 if print_mode else min(page, total_pages)
        page_numbers = range(max(1, page - 2), min(total_pages, page + 2) + 1)
        displayed_pages = set(page_numbers) | {1, total_pages}
        table_state = dict(q=search, sort=sort, direction=direction, per_page=per_page, page=page)
        page_urls = {
            number: url_for(request.endpoint, **query_filters, q=search, sort=sort, direction=direction,
                            per_page=per_page, page=number)
            for number in displayed_pages
        }
        sort_urls = {
            key: url_for(request.endpoint, **query_filters, q=search, sort=key,
                         direction="desc" if sort == key and direction == "asc" else "asc",
                         per_page=per_page, page=1)
            for key in sort_keys
        }
        previous_url = url_for(request.endpoint, **query_filters, q=search, sort=sort, direction=direction,
                               per_page=per_page, page=page - 1) if page > 1 else None
        next_url = url_for(request.endpoint, **query_filters, q=search, sort=sort, direction=direction,
                           per_page=per_page, page=page + 1) if page < total_pages else None
        report_rows = rows if print_mode else rows[(page - 1) * per_page:page * per_page]
        title = ("Survival report" if request.path == "/reports" else
                 "Program dashboard" if g.user.role == "admin" else "Field dashboard")
        return render_template("report.html", title=title, sites=sites, species=species_names.values(),
                               report=report, report_rows=report_rows, today=today(), filters=filters,
                               table_state=table_state, table_sort_urls=sort_urls, page_urls=page_urls,
                               page_numbers=page_numbers, previous_url=previous_url, next_url=next_url,
                               print_mode=print_mode,
                               total_rows=total_rows, total_pages=total_pages,
                               page_start=(page - 1) * per_page + 1 if total_rows else 0,
                               page_end=min(page * per_page, total_rows),
                               selected_site=next((site.name for site in sites
                                                   if str(site.id) == filters.get("site_id")), None))

    @app.get("/mapping")
    def mapping_page():
        return render_template("mapping.html", title="Pangasinan planting map", today=today(),
                               municipalities=sorted(reports.PANGASINAN_LOCALITIES),
                               locality_aliases=reports.PANGASINAN_LOCALITY_ALIASES)

    @app.get("/api/planting-sites/map")
    def planting_sites_map():
        as_of = day(request.args.get("as_of") or today().isoformat(), "Report date")
        sites = reports.map_sites(g.user, as_of)
        summary = {key: sum(site["status"] == key for site in sites)
                   for key in ("healthy", "moderate", "danger", "no_data")}
        summary.update(sites=len(sites), located=sum(site["latitude"] is not None for site in sites))
        _, healthy_threshold, warning_threshold = monitoring.settings()
        return jsonify(as_of=as_of.isoformat(), sites=sites, summary=summary,
                       thresholds={"healthy": float(healthy_threshold), "warning": float(warning_threshold)})

    @app.get("/help")
    def help_page():
        return render_template("help.html")

    @app.get("/records/<resource>")
    def records(resource):
        if resource == "users":
            admin()
        elif resource not in RESOURCE:
            raise RuleError("Resource not found.", 404)
        columns = {
            "sites": ("Site", "Municipality", "Barangay", "Assigned monitor", "Batches", "Last inspection"),
            "batches": ("Species", "Site", "Planting date", "Planted", "Inspections", "Last inspection"),
            "visits": ("Batch", "Date", "Alive", "Dead", "Unaccounted", "Notes"),
            "users": ("Username", "Role", "Site assignments"),
        }
        return render_template("records.html", resource=resource, today=today(), fields=columns[resource])

    @app.route("/monitoring/settings", methods=["GET", "POST"])
    def monitoring_settings():
        admin()
        if request.method == "POST":
            interval_days = request.form.get("interval_days", "")
            threshold = request.form.get("threshold", "")
            warning_threshold = request.form.get("warning_threshold", "").strip() or "50"
            try:
                interval_days = monitoring.interval(interval_days)
                threshold = monitoring.threshold(threshold)
                warning_threshold = monitoring.warning_threshold(warning_threshold)
                if warning_threshold >= threshold:
                    raise RuleError("Warning threshold must be lower than the healthy survival threshold.")
            except RuleError as exc:
                return render_template("monitoring_settings.html", interval_days=interval_days, threshold=threshold,
                                       warning_threshold=warning_threshold, error=str(exc)), exc.status
            saved = db.session.get(ProgramSettings, 1)
            if saved is None:
                saved = ProgramSettings(id=1)
                db.session.add(saved)
            saved.interval_days, saved.threshold, saved.warning_threshold = interval_days, threshold, warning_threshold
            save()
            return redirect(url_for("monitoring_settings", saved=1))
        interval_days, threshold, warning_threshold = monitoring.settings()
        return render_template("monitoring_settings.html", interval_days=interval_days, threshold=threshold,
                               warning_threshold=warning_threshold)

    @app.get("/follow-up")
    def follow_up():
        sites = db.session.scalars(visible(Site, g.user).order_by(Site.name)).all()
        criteria = {"site_id": request.args.get("site_id", "")}
        if criteria["site_id"]:
            criteria["site_id"] = str(integer(criteria["site_id"], "Site ID", 1))
        status = request.args.get("status", "")
        if status and status not in monitoring.STATUSES:
            raise RuleError("Select a valid inspection status.")
        report = reports.generate(g.user, criteria)
        rows = sorted((row for row in report["rows"] if not status or row["due_status"] == status),
                      key=lambda row: (row["due_date"], row["batch_id"]))
        return render_template("follow_up.html", rows=rows, sites=sites, statuses=monitoring.STATUSES,
                               selected_site=criteria["site_id"], selected_status=status, today=today())

    @app.get("/batches/<int:key>")
    def detail(key):
        batch = find(Batch, key, g.user)
        history = sorted(batch.visits, key=lambda visit: visit.visited_on, reverse=True)
        visit_photos = {photo.visit_id: photo for photo in db.session.scalars(
            db.select(FieldPhoto).where(FieldPhoto.visit_id.in_([visit.id for visit in history])))}
        interval_days, limit, _ = monitoring.settings()
        return render_template("detail.html", batch=batch, history=history,
                               schedule=monitoring.schedule(batch, interval_days, today()),
                               flagged=monitoring.low_survival(history[0] if history else None, batch.planted, limit),
                               survival_threshold=limit,
                               photo=photos.get_photo("batches", key), visit_photos=visit_photos)

    @app.get("/sites/<int:key>")
    def site_detail(key):
        site = find(Site, key, g.user)
        batches = db.session.scalars(visible(Batch, g.user).where(Batch.site_id == key)
                                    .options(selectinload(Batch.visits)).order_by(Batch.id)).all()
        latest = {batch.id: max(batch.visits, key=lambda visit: visit.visited_on, default=None) for batch in batches}
        return render_template("site.html", site=site, batches=batches, latest=latest,
                               monitor=db.session.get(User, site.monitor_id) if site.monitor_id else None,
                               photo=photos.get_photo("sites", key))

    @app.get("/visits/<int:key>")
    def visit_detail(key):
        visit = find(Visit, key, g.user)
        is_admin = g.user.role == "admin"
        changes = db.session.scalars(db.select(InspectionEdit).where(InspectionEdit.visit_id == key)
                                     .order_by(InspectionEdit.changed_at.desc(), InspectionEdit.id.desc())).all() if is_admin else ()
        return render_template("visit.html", visit=visit, changes=changes, is_admin=is_admin,
                               photo=photos.get_photo("visits", key))

    @app.route("/api/<resource>/<int:key>/photo", methods=["GET", "POST", "DELETE"])
    def record_photo(resource, key):
        model = RESOURCE.get(resource)
        if model is None:
            raise RuleError("Resource not found.", 404)
        parent = find(model, key, g.user)
        editable = g.user.role == "admin" or (model is Visit and parent.reporter_id == g.user.id)
        reading = request.method in {"GET", "HEAD"}
        if not reading and not editable:
            raise RuleError("You cannot change photos on this record.", 403)
        photo = photos.get_photo(resource, key)
        if reading:
            if request.args.get("meta") == "1":
                return jsonify(caption=photo.caption if photo else None, editable=editable)
            if photo is None:
                raise RuleError("No photo for this record.", 404)
            return send_file(BytesIO(photo.content), mimetype="image/webp", conditional=False)
        if request.method == "DELETE":
            if photo is not None:
                db.session.delete(photo)
                save()
            return "", 204
        caption = text(request.form, "caption", 240, False)
        content = photos.optimize(request.files.get("photo"))
        if photo is None:
            photo = FieldPhoto(**{photos.PHOTO_COLUMNS[resource].key: key})
            db.session.add(photo)
        photo.caption, photo.content = caption, content
        save()
        return jsonify(caption=photo.caption, editable=editable)

    @app.get("/architecture")
    def architecture():
        return render_template("architecture.html")

    @app.get("/compare")
    def compare():
        return render_template("compare.html", evidence_exists=lambda name: (ROOT / "static" / name).is_file())

    def pipeline_query():
        query = db.select(PipelineRun).order_by(PipelineRun.id.desc())
        if g.user.role != "admin":
            query = query.where(PipelineRun.actor_id == g.user.id)
        return query

    @app.route("/pipeline", methods=["GET", "POST"])
    def pipeline_page():
        if request.method == "POST":
            source = request.files.get("file")
            if source is None or not source.filename:
                raise RuleError("Choose a CSV file.")
            import_visits(source.stream, g.user)
            return redirect(url_for("pipeline_page", imported=1))
        run = db.session.scalar(pipeline_query().limit(1))
        return render_template("pipeline.html", run=run)

    @app.get("/pipeline/sample.csv")
    def sample_visits():
        batches = db.session.scalars(
            visible(Batch, g.user).options(selectinload(Batch.visits)).order_by(Batch.id)
        ).unique()
        output = StringIO(newline="")
        writer = csv.writer(output)
        writer.writerow(("batch_id", "visited_on", "alive", "dead", "notes"))
        for batch in batches:
            latest = max(batch.visits, key=lambda visit: (visit.visited_on, visit.id), default=None)
            if latest is not None:
                writer.writerow((batch.id, latest.visited_on.isoformat(), latest.alive, latest.dead,
                                 reports.spreadsheet_text(" ".join((latest.notes or "").split()))))
        return Response(
            "\ufeff" + output.getvalue(),
            mimetype="text/csv",
            headers={"Content-Disposition": "attachment; filename=sample-monitoring.csv",
                     "Content-Type": "text/csv; charset=utf-8"},
        )

    @app.get("/api/pipeline-runs")
    @app.get("/api/pipeline-runs/<int:key>")
    def api_runs(key=None):
        query = pipeline_query()
        if key is None:
            return jsonify([serialize(run) for run in db.session.scalars(query.limit(50))])
        run = db.session.scalar(query.where(PipelineRun.id == key))
        if run is None:
            raise RuleError("Pipeline run not found.", 404)
        return jsonify(serialize(run))

    @app.post("/api/pipeline-runs")
    def api_import():
        source = request.files.get("file")
        if source is None or not source.filename:
            raise RuleError("Choose a CSV file.")
        return jsonify(serialize(import_visits(source.stream, g.user))), 201

    @app.get("/api/survival-reports")
    @app.get("/api/survival-reports/export.csv")
    def api_report():
        report = reports.generate(g.user, request.args)
        if request.path.endswith(".csv"):
            return Response(reports.export(report), mimetype="text/csv",
                            headers={"Content-Disposition": "attachment; filename=survival-report.csv",
                                     "Content-Type": "text/csv; charset=utf-8"})
        return jsonify(report)

    @app.get("/api/survival-reports/export.xlsx")
    def api_report_xlsx():
        report = reports.generate(g.user, request.args)
        return Response(
            reports.export_xlsx(report),
            mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={"Content-Disposition": "attachment; filename=survival-report.xlsx"},
        )

    @app.get("/api/species")
    def api_species():
        return jsonify(results=gbif.search(request.args.get("q", "")))

    @app.get("/api/location-search")
    def api_location_search():
        return jsonify(results=location_search.search(request.args.get("q", "")))

    @app.route("/api/users", methods=["GET", "POST"])
    @app.route("/api/users/<int:key>", methods=["GET", "PUT", "DELETE"])
    def api_users(key=None):
        admin()
        reading = request.method in {"GET", "HEAD"}
        user = None
        if key is not None:
            query = db.select(User).where(User.id == key)
            user = db.session.scalar(query if reading else query.with_for_update())
        if key is not None and user is None:
            raise RuleError("Account not found.", 404)
        if reading:
            if user is not None:
                return jsonify(serialize(user))
            assignments = {}
            for monitor_id, name in db.session.execute(db.select(Site.monitor_id, Site.name)
                                                       .where(Site.monitor_id.is_not(None)).order_by(Site.name)):
                assignments.setdefault(monitor_id, []).append(name)
            return jsonify([dict(serialize(item), assignments=assignments.get(item.id, []))
                            for item in db.session.scalars(db.select(User).order_by(User.username))])
        if user is not None and user.role != "monitor":
            raise RuleError("Only field monitor accounts can be edited or removed here.", 403)
        if request.method == "DELETE":
            references = ((Site, Site.monitor_id), (Visit, Visit.reporter_id), (PipelineRun, PipelineRun.actor_id))
            if any(db.session.scalar(db.select(model.id).where(field == key).limit(1)) for model, field in references):
                raise RuleError("This monitor has assignments, visits, or import history. Reassign their sites first. Keep the account if it is referenced by past visits or imports.", 409)
            db.session.delete(user)
            save()
            return "", 204
        data = body()
        username = account_username(data)
        password = data.get("password", "")
        if (user is None or password != "") and not valid_password(password, 12):
            raise RuleError("Password must contain 12 to 200 valid characters.")
        if user is None:
            user = User(role="monitor")
            db.session.add(user)
        user.username = username
        if password:
            if key is not None:
                with db.session.no_autoflush:
                    replace_password(user, password)
            else:
                user.password_hash = generate_password_hash(password)
        save()
        return jsonify(serialize(user)), 201 if key is None else 200

    @app.route("/api/<resource>", methods=["GET", "POST"])
    @app.route("/api/<resource>/<int:key>", methods=["GET", "PUT", "DELETE"])
    def api_records(resource, key=None):
        model = RESOURCE.get(resource)
        if model is None:
            raise RuleError("Resource not found.", 404)
        item = find(model, key, g.user) if key is not None else None
        if request.method in {"GET", "HEAD"}:
            if item is not None:
                return jsonify(serialize(item))
            query = visible(model, g.user).order_by(model.id)
            if model is Visit and request.args.get("batch_id"):
                batch = find(Batch, integer(request.args["batch_id"], "Batch ID", 1), g.user)
                query = query.where(Visit.batch_id == batch.id)
            if model is Visit:
                query = query.options(selectinload(Visit.batch))
            if model is Batch:
                query = query.options(selectinload(Batch.schedule_override))
            return jsonify(list_records(model, db.session.scalars(query).all()))
        if model is not Visit or request.method != "POST":
            admin()
        if model is Batch and item is not None:
            lock_batches([item.id])
            item = find(Batch, key, g.user)
        if model is Visit and item is not None and db.engine.dialect.name == "postgresql":
            item = db.session.scalar(db.select(Visit).where(Visit.id == key)
                                     .with_for_update().execution_options(populate_existing=True))
            if item is None:
                raise RuleError("Inspection not found.", 404)
        if request.method == "DELETE":
            if model is Batch and item.visits:
                raise RuleError("Remove the batch's visits before deleting this batch.", 409)
            if model is Site and db.session.scalar(db.select(Batch.id).where(Batch.site_id == key).limit(1)):
                raise RuleError("Move or remove the site's batches before deleting this site.", 409)
            db.session.delete(item)
            save()
            return "", 204
        data = body()
        before = None
        if model is Visit and item is not None:
            reason = text(data, "reason", 500)
            before = inspection_snapshot(item)
        override = None
        if model is Batch and data.get("inspection_interval_days") not in (None, ""):
            override = monitoring.interval(data["inspection_interval_days"])
        if model is Site:
            values = site_values(data)
        elif model is Batch:
            values = batch_values(data, g.user, item)
        else:
            batch_id = integer(data.get("batch_id"), "Batch ID", 1)
            batch = find(Batch, batch_id, g.user)
            lock_batches([batch.id])
            batch = find(Batch, batch_id, g.user)
            values = visit_values(data, batch, key)
            if item is None:
                values["reporter_id"] = g.user.id
        if item is None:
            item = model(**values)
            db.session.add(item)
        else:
            for field, value in values.items():
                setattr(item, field, value)
        if model is Batch and "inspection_interval_days" in data:
            if override is None:
                item.schedule_override = None
            elif item.schedule_override is None:
                item.schedule_override = BatchSchedule(interval_days=override)
            else:
                item.schedule_override.interval_days = override
        if before is not None:
            after = inspection_snapshot(item)
            if before != after:
                db.session.add(InspectionEdit(visit_id=item.id, changed_by=g.user.id, editor_name=g.user.username,
                                              changed_at=datetime.now(timezone.utc), reason=reason,
                                              before=before, after=after))
        save()
        return jsonify(serialize(item)), 201 if key is None else 200

    return app


if __name__ == "__main__":
    create_app().run(port=int(os.getenv("PORT", "5000")))
