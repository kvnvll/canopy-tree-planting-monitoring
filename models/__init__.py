from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()


class User(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    username = db.Column(db.String(80), unique=True, nullable=False)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(12), nullable=False)


class LoginSession(db.Model):
    token_hash = db.Column(db.String(64), primary_key=True)
    user_id = db.Column(db.ForeignKey(User.id, ondelete="CASCADE"), nullable=False, index=True)
    expires_at = db.Column(db.DateTime(timezone=True), nullable=False, index=True)


class AccountRecovery(db.Model):
    user_id = db.Column(db.ForeignKey(User.id, ondelete="CASCADE"), primary_key=True)
    code_hash = db.Column(db.String(64), nullable=False)


class Site(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    name = db.Column(db.String(120), nullable=False)
    municipality = db.Column(db.String(120), nullable=False)
    barangay = db.Column(db.String(120), nullable=False)
    latitude = db.Column(db.Float)
    longitude = db.Column(db.Float)
    monitor_id = db.Column(db.ForeignKey(User.id), index=True)


class Batch(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.ForeignKey(Site.id), nullable=False, index=True)
    site = db.relationship(Site)
    species = db.Column(db.String(120), nullable=False)
    scientific_name = db.Column(db.String(200))
    gbif_id = db.Column(db.Integer)
    planted_on = db.Column(db.Date, nullable=False)
    planted = db.Column(db.Integer, db.CheckConstraint("planted > 0"), nullable=False)
    remarks = db.Column(db.Text)
    visits = db.relationship("Visit", back_populates="batch")
    schedule_override = db.relationship("BatchSchedule", uselist=False, cascade="all, delete-orphan",
                                        passive_deletes=True)

    @property
    def inspection_interval_days(self):
        return self.schedule_override.interval_days if self.schedule_override else None


class ProgramSettings(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    interval_days = db.Column(db.Integer, db.CheckConstraint("interval_days BETWEEN 1 AND 3650"), nullable=False)
    threshold = db.Column(db.Numeric(5, 2), db.CheckConstraint("threshold BETWEEN 0 AND 100"), nullable=False)
    warning_threshold = db.Column(db.Numeric(5, 2), db.CheckConstraint(
        "warning_threshold BETWEEN 0 AND 100"), nullable=False, default=50)


class BatchSchedule(db.Model):
    batch_id = db.Column(db.ForeignKey(Batch.id, ondelete="CASCADE"), primary_key=True)
    interval_days = db.Column(db.Integer, db.CheckConstraint("interval_days BETWEEN 1 AND 3650"), nullable=False)


class SeedBatch(db.Model):
    key = db.Column(db.String(40), primary_key=True)
    batch_id = db.Column(db.ForeignKey(Batch.id, ondelete="SET NULL"), unique=True)


class Visit(db.Model):
    __table_args__ = (
        db.UniqueConstraint("batch_id", "visited_on"),
        db.CheckConstraint("alive >= 0 AND dead >= 0"),
    )
    id = db.Column(db.Integer, primary_key=True)
    batch_id = db.Column(db.ForeignKey(Batch.id), nullable=False)
    batch = db.relationship(Batch, back_populates="visits")
    visited_on = db.Column(db.Date, nullable=False)
    alive = db.Column(db.Integer, nullable=False)
    dead = db.Column(db.Integer, nullable=False)
    notes = db.Column(db.Text)
    reporter_id = db.Column(db.ForeignKey(User.id), nullable=False)

    @property
    def unaccounted(self):
        return self.batch.planted - self.alive - self.dead


class PipelineRun(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    actor_id = db.Column(db.ForeignKey(User.id), nullable=False, index=True)
    started = db.Column(db.DateTime(timezone=True), nullable=False)
    stages = db.Column(db.JSON, nullable=False)
    rejected = db.Column(db.JSON, nullable=False)
    summary = db.Column(db.JSON, nullable=False)


class InspectionEdit(db.Model):
    id = db.Column(db.Integer, primary_key=True)
    visit_id = db.Column(db.ForeignKey(Visit.id, ondelete="CASCADE"), nullable=False, index=True)
    changed_by = db.Column(db.ForeignKey(User.id, ondelete="SET NULL"))
    editor_name = db.Column(db.String(80), nullable=False)
    changed_at = db.Column(db.DateTime(timezone=True), nullable=False)
    reason = db.Column(db.String(500), nullable=False)
    before = db.Column(db.JSON, nullable=False)
    after = db.Column(db.JSON, nullable=False)


class FieldPhoto(db.Model):
    __table_args__ = (db.CheckConstraint(
        "(CASE WHEN site_id IS NULL THEN 0 ELSE 1 END + "
        "CASE WHEN batch_id IS NULL THEN 0 ELSE 1 END + "
        "CASE WHEN visit_id IS NULL THEN 0 ELSE 1 END) = 1",
        name="one_photo_parent"),)
    id = db.Column(db.Integer, primary_key=True)
    site_id = db.Column(db.ForeignKey(Site.id, ondelete="CASCADE"), unique=True)
    batch_id = db.Column(db.ForeignKey(Batch.id, ondelete="CASCADE"), unique=True)
    visit_id = db.Column(db.ForeignKey(Visit.id, ondelete="CASCADE"), unique=True)
    caption = db.Column(db.String(240), nullable=False)
    content = db.deferred(db.Column(db.LargeBinary, nullable=False))

