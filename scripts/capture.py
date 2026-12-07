"""Capture and verify the refreshed UI using a disposable local database."""
import csv
import os
import shutil
import tempfile
from pathlib import Path
from threading import Thread

from dotenv import load_dotenv
from playwright.sync_api import expect, sync_playwright
from werkzeug.serving import make_server

def main():
    root = Path(__file__).resolve().parents[1]
    evidence = root / "static/evidence"
    output = evidence / "redesign"
    output.mkdir(exist_ok=True)
    load_dotenv(root / ".env")
    with tempfile.TemporaryDirectory(dir=root / ".runtime" if (root / ".runtime").exists() else root) as folder:
        os.environ["DATABASE_URL"] = "sqlite:///" + Path(folder, "browser.sqlite").as_posix()
        os.environ["SESSION_COOKIE_SECURE"] = "0"
        from app import create_app
        from models import User, db
        from pipeline.run import import_visits
        from scripts.seed import seed
        app = create_app()
        with app.app_context():
            seed()
            admin = db.session.scalar(db.select(User).filter_by(username="admin01"))
            with (root / "data/raw/monitoring.csv").open("rb") as sample:
                import_visits(sample, admin)
        server = make_server("127.0.0.1", 0, app, threaded=True)
        worker = Thread(target=server.serve_forever, daemon=True)
        worker.start()
        base = f"http://127.0.0.1:{server.server_port}"
        try:
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome")
                for label, width, height in [("desktop", 1440, 1000), ("phone", 390, 844)]:
                    page = browser.new_page(viewport={"width":width,"height":height},accept_downloads=True,
                                            reduced_motion="reduce" if label == "phone" else "no-preference")
                    page.bring_to_front()
                    page.set_default_timeout(12000)
                    errors = []
                    page.on("pageerror",lambda error: errors.append(str(error)))
                    page.on("console", lambda message: errors.append(message.text)
                            if message.type == "error" and "Content Security Policy" in message.text else None)

                    def fit():
                        assert page.evaluate("document.documentElement.scrollWidth <= innerWidth"), page.url

                    def shot(name):
                        fit()
                        page.locator("img:visible").evaluate_all("(nodes) => Promise.all(nodes.map(img => img.decode()))")
                        page.screenshot(path=output/f"{name}-{label}.png")
                        if name in ("dashboard","inspection"):
                            shutil.copyfile(output/f"{name}-{label}.png", evidence/f"after-{name}-{label}.png")

                    def login(username, role):
                        page.goto(base+"/login")
                        page.get_by_label("Username").fill(username)
                        page.get_by_label("Password").fill(os.environ[f"DEMO_{role}_PASSWORD"])
                        page.get_by_role("button",name="Sign in").click()
                        expect(page.get_by_role("heading",name="Program dashboard" if role == "ADMIN" else "Field dashboard")).to_be_visible()

                    page.goto(base+"/login")
                    page.keyboard.press("Tab")
                    expect(page.get_by_role("link",name="Skip to content")).to_be_focused()
                    page.keyboard.press("Tab")
                    page.locator("h1").scroll_into_view_if_needed()
                    shot("login")
                    login("admin01","ADMIN")
                    expect(page.locator("#rate")).to_have_text("62.84%")
                    expect(page.locator("#dead")).to_have_text("100")
                    shot("dashboard")
                    assert page.locator(".trend li").count() == 3
                    if label == "phone":
                        menu = page.get_by_role("button",name="Menu")
                        menu.focus()
                        page.keyboard.press("Enter")
                        expect(menu).to_have_attribute("aria-expanded", "true")
                        page.keyboard.press("Tab")
                        expect(page.get_by_role("link",name="Canopy dashboard")).to_be_focused()
                        page.keyboard.press("Tab")
                        expect(page.get_by_role("link",name="Dashboard",exact=True)).to_be_focused()
                        page.keyboard.press("Escape")
                        expect(page.get_by_role("button",name="Menu")).to_be_focused()

                    page.goto(base+"/records/sites")
                    page.get_by_role("searchbox",name="Search records").fill("Demo Grove 01")
                    expect(page.locator("#record-rows tr")).to_have_count(1)
                    page.get_by_role("link",name="Demo Grove 01",exact=True).click()
                    shot("site")
                    page.goto(base+"/batches/1")
                    shot("batch")
                    page.goto(base+"/records/users")
                    page.locator("#record-filter").select_option("monitor")
                    expect(page.locator("#record-status")).to_have_text("20 of 40 records")
                    page.get_by_role("searchbox",name="Search records").fill("monitor02")
                    expect(page.locator("#record-rows tr")).to_have_count(1)

                    if label == "desktop":
                        headers = {"X-CSRF-Token": page.locator('meta[name="csrf-token"]').get_attribute("content")}
                        site = page.request.post(base + "/api/sites", headers=headers, data={
                            "name": "Demo Grove 01", "municipality": "Test town", "barangay": "Test zone"
                        })
                        assert site.status == 201
                        site_id = site.json()["id"]
                        batch = page.request.post(base + "/api/batches", headers=headers, data={
                            "site_id": site_id, "planted_on": "2025-01-15", "planted": 20, "species": "Test Narra"
                        })
                        assert batch.status == 201
                        page.goto(base + "/records/batches")
                        page.locator("#record-filter").select_option(str(site_id))
                        expect(page.locator("#record-rows tr")).to_have_count(1)
                        expect(page.locator("#record-rows")).to_contain_text("Test Narra")
                        page.get_by_role("button", name="Edit", exact=True).click()
                        scientific_name = page.get_by_label("Scientific name", exact=True)
                        scientific_name.fill("Pterocarpus")
                        page.route("**/api/species?*", lambda route: route.fulfill(json={"results": [{
                            "gbif_id": 42, "scientific_name": "Pterocarpus indicus", "status": "ACCEPTED"
                        }]}))
                        page.get_by_role("button", name="Search GBIF by scientific name").click()
                        page.get_by_role("button", name="Pterocarpus indicus · ACCEPTED · 42").click()
                        expect(page.get_by_label("GBIF identifier")).to_have_value("42")
                        scientific_name.fill("Another valid name")
                        expect(page.get_by_label("GBIF identifier")).to_have_value("")
                        page.get_by_role("button", name="Cancel").click()
                        assert page.request.delete(base + f'/api/batches/{batch.json()["id"]}', headers=headers).status == 204
                        assert page.request.delete(base + f"/api/sites/{site_id}", headers=headers).status == 204

                    page.goto(base+"/records/visits?new=1&batch_id=1")
                    expect(page.locator("#visit-context")).to_contain_text("63 originally planted")
                    page.get_by_label("Visit date").fill("2025-06-10")
                    page.get_by_label("Alive seedlings").fill("63")
                    page.get_by_label("Dead seedlings").fill("1")
                    page.get_by_role("button",name="Save",exact=True).click()
                    expect(page.locator("#inline-field-error")).to_have_text("Alive plus dead cannot exceed the original batch size.")
                    shot("inspection")

                    page.goto(base+"/reports")
                    page.get_by_label("As of").fill("2025-02-01")
                    page.locator('#report-filters select[name="site_id"]').select_option("1")
                    page.get_by_role("button",name="Apply filters").click()
                    expect(page.locator(".active-filters")).to_contain_text("Demo Grove 01")
                    expect(page.locator("#report-caption")).to_contain_text("1 of 1 batches monitored")
                    with page.expect_download() as download:
                        page.get_by_role("link",name="Download CSV").click()
                    with Path(download.value.path()).open(encoding="utf-8",newline="") as file:
                        [row] = list(csv.DictReader(file))
                    assert row["survival_percent"] == page.locator("#rate").inner_text().removesuffix("%")
                    assert row["alive"] == "61" and row["dead"] == "1" and row["unaccounted"] == "1"
                    shot("report")
                    page.evaluate("window.print = () => { window.canopyPrintRequested = true; }")
                    page.get_by_role("button", name="Print", exact=True).click()
                    assert page.evaluate("window.canopyPrintRequested")
                    page.emulate_media(media="print")
                    expect(page.locator(".active-filters")).to_be_visible()
                    expect(page.locator(".sidebar")).not_to_be_visible()
                    page.emulate_media(media="screen")

                    for route in ("/pipeline","/architecture","/compare"):
                        assert page.goto(base+route).ok
                        fit()
                    if label == "desktop":
                        page.goto(base+"/sites/1")
                        photo = root / "static/images/site.webp"
                        page.get_by_label("Choose or replace photo").set_input_files(photo)
                        expect(page.locator(".field-figure figcaption")).to_contain_text("Preview")
                        page.get_by_label("Caption").fill("Temporary browser verification image")
                        page.get_by_role("button",name="Save photo").click()
                        expect(page.locator(".photo-status")).to_have_text("Photo saved.")
                        page.get_by_label("Choose or replace photo").set_input_files(root/"static/images/batch.webp")
                        page.get_by_role("button",name="Save photo").click()
                        expect(page.locator(".photo-status")).to_have_text("Photo saved.")
                        page.once("dialog",lambda dialog:dialog.accept())
                        page.get_by_role("button",name="Remove photo").click()
                        expect(page.locator(".photo-status")).to_have_text("Photo removed.")
                        expect(page.locator(".field-figure figcaption")).to_contain_text("Illustrative photo")
                    login("monitor02","MONITOR")
                    assert page.request.get(base+"/sites/1").status == 404
                    assert page.request.get(base+"/api/sites/1/photo").status == 404
                    expect(page.locator("#sites")).to_have_text("1")
                    page.goto(base+"/records/visits?new=1&batch_id=2")
                    page.get_by_label("Visit date").fill("2025-07-1"+("0" if label=="desktop" else "1"))
                    page.get_by_label("Alive seedlings").fill("60")
                    page.get_by_label("Dead seedlings").fill("4")
                    expect(page.locator("#visit-preview")).to_contain_text("2 unaccounted")
                    page.get_by_label("Optional inspection photo").set_input_files(root/"static/images/batch.webp")
                    page.get_by_role("button",name="Save",exact=True).click()
                    expect(page.get_by_role("link",name="Open batch history")).to_be_visible()
                    page.get_by_role("link",name="Open batch history").click()
                    expect(page.locator("details[open] .field-figure figcaption")).to_have_text("Uploaded field photo")
                    visit_id = page.locator("details[open]").get_attribute("id").removeprefix("visit-")
                    login("admin01", "ADMIN")
                    token = page.locator('meta[name="csrf-token"]').get_attribute("content")
                    assert page.request.delete(base + "/api/visits/" + visit_id, headers={"X-CSRF-Token": token}).status == 204
                    if label == "phone":
                        page.get_by_role("button", name="Menu").click()
                    page.get_by_role("button", name="Sign out").click()
                    expect(page.get_by_role("button", name="Sign in")).to_be_visible()
                    assert page.request.get(base + "/api/sites").status == 401
                    assert not errors, errors
                    page.close()
                    print(f"{label} {width}x{height}: browser checks passed", flush=True)

                page = browser.new_page(viewport={"width":1440,"height":1150})
                result = (root/"docs/test-results.txt").read_text(encoding="utf-8-sig")
                page.set_content("<title>Unittest results</title><h1>Production unittest results</h1><pre></pre>")
                page.locator("pre").evaluate("(node, text) => node.textContent = text", result)
                page.screenshot(path=evidence/"test-results.png",full_page=True)
                browser.close()
        finally:
            server.shutdown()
            worker.join()
            server.server_close()
            with app.app_context():
                db.engine.dispose()



if __name__ == "__main__":
    main()
