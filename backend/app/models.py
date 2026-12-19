from datetime import datetime
from sqlalchemy import (
    Boolean,
    Column,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    JSON,
    String,
    Text,
)
from sqlalchemy.orm import declarative_base, relationship

Base = declarative_base()


class Site(Base):
    """Customer website / target portal managed by the Super-Admin Control Plane."""
    __tablename__ = "sites"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), unique=True, nullable=False)
    base_url = Column(String(300), nullable=False)
    customer = Column(String(150), default="")
    environment = Column(String(40), default="production")  # production | staging | sandbox
    status = Column(String(40), default="active")
    created_at = Column(DateTime, default=datetime.utcnow)


class AlertSetting(Base):
    """Singleton SMTP notification configuration (password stored encrypted with Fernet)."""
    __tablename__ = "alert_settings"

    id = Column(Integer, primary_key=True, index=True)
    enabled = Column(Boolean, default=False)
    smtp_host = Column(String(200), default="smtp.gmail.com")
    smtp_port = Column(Integer, default=587)
    smtp_username = Column(String(200), default="")
    smtp_password_enc = Column(Text, default="")
    use_tls = Column(Boolean, default=True)
    from_email = Column(String(200), default="")
    to_email = Column(String(200), default="")
    updated_at = Column(DateTime, default=datetime.utcnow)


class NotificationLog(Base):
    """Audit trail of critical alerts sent (or simulated when SMTP is disabled)."""
    __tablename__ = "notification_logs"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, nullable=True)
    site_name = Column(String(150), default="")
    severity = Column(String(30), default="critical")  # critical | warning | info
    subject = Column(String(255), nullable=False)
    recipient = Column(String(200), default="")
    message = Column(Text, default="")
    delivery_status = Column(String(40), default="logged_only")  # sent | failed | logged_only
    error = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Credential(Base):
    __tablename__ = "credentials"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(100), unique=True, nullable=False, index=True)
    encrypted_value = Column(Text, nullable=False)
    description = Column(String(255), default="")
    created_at = Column(DateTime, default=datetime.utcnow)


class Profile(Base):
    __tablename__ = "profiles"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(150), nullable=False)
    kind = Column(String(50), default="vendor")  # vendor | candidate | invoice
    site_name = Column(String(150), default="Nexus Vendor Hub")
    data = Column(JSON, nullable=False, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    documents = relationship("Document", back_populates="profile", cascade="all, delete-orphan")


class Document(Base):
    __tablename__ = "documents"

    id = Column(Integer, primary_key=True, index=True)
    profile_id = Column(Integer, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)
    filename = Column(String(255), nullable=False)
    content_type = Column(String(100), default="application/octet-stream")
    storage_path = Column(String(500), nullable=False)
    extracted_text = Column(Text, default="")
    created_at = Column(DateTime, default=datetime.utcnow)

    profile = relationship("Profile", back_populates="documents")


class Workflow(Base):
    __tablename__ = "workflows"

    id = Column(Integer, primary_key=True, index=True)
    name = Column(String(180), unique=True, nullable=False)
    site_name = Column(String(150), default="Nexus Vendor Hub")
    description = Column(Text, default="")
    credential_profile = Column(String(100), default="demo")
    cron_expression = Column(String(100), nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    steps = relationship(
        "Step",
        back_populates="workflow",
        order_by="Step.order",
        cascade="all, delete-orphan",
    )
    runs = relationship("Run", back_populates="workflow", cascade="all, delete-orphan")


class Step(Base):
    __tablename__ = "steps"

    id = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False)
    order = Column(Integer, nullable=False)
    name = Column(String(150), default="")
    action = Column(String(50), nullable=False)  # goto, click, fill, select, check, upload, download, wait_for, switch_frame, handle_dialog, assert_text, extract_table
    selector = Column(String(500), default="")
    fallbacks = Column(JSON, default=list)
    intent = Column(String(300), default="")
    value = Column(Text, default="")
    params = Column(JSON, default=dict)
    version = Column(Integer, default=1)

    workflow = relationship("Workflow", back_populates="steps")
    healed_records = relationship("HealedSelector", back_populates="step", cascade="all, delete-orphan")


class Run(Base):
    __tablename__ = "runs"

    id = Column(Integer, primary_key=True, index=True)
    workflow_id = Column(Integer, ForeignKey("workflows.id", ondelete="CASCADE"), nullable=False)
    status = Column(String(30), default="queued", index=True)  # queued|running|paused|succeeded|failed|aborted
    credential_profile = Column(String(100), default="demo")
    llm_calls = Column(Integer, default=0)
    healed_count = Column(Integer, default=0)
    trigger = Column(String(40), default="manual")  # manual|cron|demo|test
    summary = Column(JSON, default=dict)
    error_message = Column(Text, default="")
    paused_step_id = Column(Integer, nullable=True)
    started_at = Column(DateTime, nullable=True)
    ended_at = Column(DateTime, nullable=True)
    created_at = Column(DateTime, default=datetime.utcnow)

    workflow = relationship("Workflow", back_populates="runs")
    run_steps = relationship(
        "RunStep",
        back_populates="run",
        order_by="RunStep.id",
        cascade="all, delete-orphan",
    )


class RunStep(Base):
    __tablename__ = "run_steps"

    id = Column(Integer, primary_key=True, index=True)
    run_id = Column(Integer, ForeignKey("runs.id", ondelete="CASCADE"), nullable=False)
    step_id = Column(Integer, ForeignKey("steps.id", ondelete="SET NULL"), nullable=True)
    step_order = Column(Integer, nullable=False)
    step_name = Column(String(150), default="")
    action = Column(String(50), nullable=False)
    selector_used = Column(String(500), default="")
    status = Column(String(30), default="pending")  # pending|running|passed|healed|failed|paused|aborted
    attempts = Column(Integer, default=0)
    healed = Column(Boolean, default=False)
    heal_source = Column(String(40), default="")  # fallback|semantic|llm|human
    error = Column(Text, default="")
    output = Column(JSON, default=dict)
    duration_ms = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.utcnow)

    run = relationship("Run", back_populates="run_steps")
    artifacts = relationship("Artifact", back_populates="run_step", cascade="all, delete-orphan")


class Artifact(Base):
    __tablename__ = "artifacts"

    id = Column(Integer, primary_key=True, index=True)
    run_step_id = Column(Integer, ForeignKey("run_steps.id", ondelete="CASCADE"), nullable=False)
    type = Column(String(50), nullable=False)  # screenshot|raw_dom|pruned_dom|error|repair_diff|download
    path = Column(String(500), nullable=False)
    meta = Column(JSON, default=dict)
    created_at = Column(DateTime, default=datetime.utcnow)

    run_step = relationship("RunStep", back_populates="artifacts")


class HealedSelector(Base):
    __tablename__ = "healed_selectors"

    id = Column(Integer, primary_key=True, index=True)
    step_id = Column(Integer, ForeignKey("steps.id", ondelete="CASCADE"), nullable=False)
    old_selector = Column(String(500), nullable=False)
    new_selector = Column(String(500), nullable=False)
    source = Column(String(40), default="llm")  # fallback|semantic|llm|human
    reason = Column(Text, default="")
    model = Column(String(120), default="")
    diff = Column(JSON, default=dict)
    success_count = Column(Integer, default=1)
    created_at = Column(DateTime, default=datetime.utcnow)

    step = relationship("Step", back_populates="healed_records")


class MappingLog(Base):
    __tablename__ = "mapping_logs"

    id = Column(Integer, primary_key=True, index=True)
    profile_id = Column(Integer, ForeignKey("profiles.id", ondelete="SET NULL"), nullable=True)
    page_url = Column(String(500), default="")
    field_count = Column(Integer, default=0)
    mapped_count = Column(Integer, default=0)
    injected_count = Column(Integer, default=0)
    model = Column(String(120), default="")
    mappings = Column(JSON, default=list)
    created_at = Column(DateTime, default=datetime.utcnow)
