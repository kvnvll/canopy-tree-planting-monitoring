import argparse
import os
from datetime import date, timedelta

from werkzeug.security import generate_password_hash

from app import create_app
from models import Batch, SeedBatch, Site, User, Visit, db
from services.rules import today

SPECIES = (("Narra", "Pterocarpus indicus"), ("Molave", "Vitex parviflora"),
           ("Banaba", "Lagerstroemia speciosa"), ("Bitaog", "Calophyllum inophyllum"))


def seed_batch(key, index, site, planted_on):
    species, scientific_name = SPECIES[(index-1) % len(SPECIES)]
    planted = 60 + index * 3
    identity = dict(site_id=site.id, species=species, planted_on=planted_on, planted=planted)
    # Existing installations predate the registry. Adopt an unambiguous original
    # batch by its seed attributes, even if the user edited its remarks.
    candidates = db.session.scalars(db.select(Batch).filter_by(**identity).limit(2)).all()
    if len(candidates) > 1:
        raise SystemExit(f"Cannot identify seeded batch {index:02}: multiple batches match its original fields.")
    if candidates:
        db.session.add(SeedBatch(key=key, batch_id=candidates[0].id))
        return None
    if db.session.scalar(db.select(Batch.id).where(Batch.site_id == site.id).limit(1)) is not None:
        raise SystemExit(f"Cannot identify seeded batch {index:02}: an existing grove has no matching original batch.")

    batch = Batch(**identity, scientific_name=scientific_name, remarks=f"Fictional demo planting {index:02}")
    db.session.add(batch)
    db.session.flush()
    db.session.add(SeedBatch(key=key, batch_id=batch.id))
    return batch


def seed():
    passwords = {role: os.getenv(f"DEMO_{role.upper()}_PASSWORD") for role in ("admin", "monitor")}
    if any(not password or len(password) < 12 for password in passwords.values()):
        raise SystemExit("Set DEMO_ADMIN_PASSWORD and DEMO_MONITOR_PASSWORD (at least 12 characters each).")
    planted_on = date(2025, 1, 15)
    for index in range(1, 21):
        for role, password in passwords.items():
            username = f"{role}{index:02}"
            user = db.session.scalar(db.select(User).filter_by(username=username))
            if user is None:
                user = User(username=username, role=role, password_hash=generate_password_hash(password))
                db.session.add(user)
                db.session.flush()
        key = f"cs26-demo-batch-{index:02}"
        if db.session.get(SeedBatch, key) is not None:
            continue
        name = f"Demo Grove {index:02}"
        site = db.session.scalar(db.select(Site).filter_by(name=name))
        if site is None:
            site = Site(name=name, municipality=("Lingayen", "Binmaley", "Bugallon")[index % 3],
                        barangay=f"Training Zone {(index-1)//4+1}", monitor_id=user.id)
            db.session.add(site)
            db.session.flush()
        batch = seed_batch(key, index, site, planted_on)
        if batch is None:
            continue
        for offset in (15, 50) if index < 20 else ():
            visited_on = planted_on + timedelta(days=offset)
            if visited_on > today() or visited_on < batch.planted_on:
                continue
            stress = min(batch.planted, (index % 5)**2 + offset // 10)
            db.session.add(Visit(batch_id=batch.id, visited_on=visited_on, alive=batch.planted-stress,
                                 dead=stress//2, reporter_id=user.id, notes="Fictional inspection"))
    if not db.session.scalar(db.select(Site.id).filter_by(name="Standalone Demo Site")):
        db.session.add(Site(name="Standalone Demo Site", municipality="Lingayen", barangay="Training Zone 1"))
    db.session.commit()
    print("Seed complete. Demo accounts: admin01–admin20 and monitor01–monitor20.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Seed fictional tree planting records.")
    parser.add_argument("--if-empty", action="store_true", help="Leave an initialized database alone.")
    args = parser.parse_args()
    with create_app().app_context():
        if not args.if_empty or db.session.scalar(db.select(User.id).limit(1)) is None:
            seed()
