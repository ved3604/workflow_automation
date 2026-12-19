from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

from app.config import settings
from app.models import AlertSetting, Base, Credential, Profile, Site, Step, Workflow
from app.security import encrypt_secret

connect_args = {"check_same_thread": False} if settings.DATABASE_URL.startswith("sqlite") else {}
engine = create_engine(settings.DATABASE_URL, connect_args=connect_args, future=True)
SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


def init_db() -> None:
    Base.metadata.create_all(bind=engine)
    # Lightweight additive column migration for existing local SQLite DBs
    if settings.DATABASE_URL.startswith("sqlite"):
        with engine.begin() as conn:
            for tbl in ("workflows", "profiles"):
                cols = [row[1] for row in conn.execute(text(f"PRAGMA table_info({tbl})")).fetchall()]
                if "site_name" not in cols:
                    conn.execute(text(f"ALTER TABLE {tbl} ADD COLUMN site_name VARCHAR(150) DEFAULT 'Nexus Vendor Hub'"))
    db = SessionLocal()
    try:
        _seed_defaults(db)
    finally:
        db.close()


def _seed_defaults(db) -> None:
    # 0) Seed Super-Admin Sites & default AlertSetting
    default_sites = [
        ("Nexus Vendor Hub", settings.MOCK_PORTAL_URL, "Nexus Enterprise", "production"),
        ("Acme FinOps Portal", "https://finops.acme-example.internal", "Acme Corp", "staging"),
        ("Orbit HR Onboarding", "https://hr.orbit-example.internal", "Orbit Logistics", "sandbox"),
    ]
    for s_name, s_url, s_cust, s_env in default_sites:
        if not db.query(Site).filter_by(name=s_name).first():
            db.add(Site(name=s_name, base_url=s_url, customer=s_cust, environment=s_env))
    if not db.query(AlertSetting).first():
        db.add(AlertSetting(enabled=False, smtp_host="smtp.gmail.com", smtp_port=587, use_tls=True))

    # 1) Seed encrypted credentials (never stored in plaintext)
    demo_creds = {
        "demo_user": ("demo", "Mock portal demo username"),
        "demo_pass": ("demo123", "Mock portal demo password"),
        "alice_user": ("alice", "Mock portal alice username (concurrency test)"),
        "alice_pass": ("alice123", "Mock portal alice password (concurrency test)"),
    }
    for name, (val, desc) in demo_creds.items():
        if not db.query(Credential).filter_by(name=name).first():
            db.add(Credential(name=name, encrypted_value=encrypt_secret(val), description=desc))

    # 2) Seed sample source profile for Chrome Extension & upload demo
    if not db.query(Profile).filter_by(name="Acme Cloud Solutions (Vendor)").first():
        db.add(
            Profile(
                name="Acme Cloud Solutions (Vendor)",
                kind="vendor",
                data={
                    "full_name": "Priya Patel",
                    "email": "priya.patel@acmecloud.in",
                    "phone": "+91 9825012345",
                    "company_name": "Acme Cloud Solutions Pvt. Ltd.",
                    "tax_id": "24AABCA1234F1Z5",
                    "city": "Ahmedabad",
                    "state": "Gujarat",
                    "postal_code": "380009",
                    "category": "Cloud Services",
                    "department": "AI Engineering",
                    "start_date": "2026-12-20",
                    "address": "402 SG Highway Tech Park, Navrangpura, Ahmedabad",
                    "notes": "Enterprise MSP & AI automation partner.",
                },
            )
        )

    # Create a tiny sample compliance file for the upload step
    sample_doc = settings.UPLOADS_DIR / "sample_compliance.txt"
    if not sample_doc.exists():
        sample_doc.write_text("Acme Cloud Solutions - Vendor Compliance Certificate 2026\nStatus: Verified\n", encoding="utf-8")

    # 3) Seed Workflow 1: Full multi-step vendor onboarding + pagination + iframe + download
    base_url = settings.MOCK_PORTAL_URL
    wf_name = "Vendor Onboarding E2E (Mock Portal)"
    if not db.query(Workflow).filter_by(name=wf_name).first():
        wf = Workflow(
            name=wf_name,
            description=(
                "Demonstrates authentication, session reuse, paginated table extraction (5 pages), "
                "3-page vendor form with dropdown/date/checkbox/file upload, surprise modal handling, "
                "iframe verification, and CSV download."
            ),
            credential_profile="demo",
        )
        db.add(wf)
        db.flush()

        steps = [
            (1, "Open Login Page", "goto", "", [], "Navigate to mock portal login page", f"{base_url}/login", {}),
            (2, "Fill Username", "fill", "#username", [], "Username input field", "{{secret:demo_user}}", {}),
            (3, "Fill Password", "fill", "#password", [], "Password input field", "{{secret:demo_pass}}", {}),
            (4, "Click Sign In", "click", "#btn-login", [], "Sign In submit button", "", {}),
            (5, "Verify Dashboard", "assert_text", "#vendors-table", [], "Vendor directory table visible", "Apex Partner", {}),
            (6, "Extract Paginated Vendors", "extract_table", "#vendors-table", [], "Extract all 5 pages of vendors", "", {"next_selector": "#page-next", "max_pages": 5}),
            (7, "Open Vendor Form", "click", "#cta-new-vendor", [], "Register Vendor button", "", {}),
            (8, "Fill Company Name", "fill", "#company_name", [], "Company Name field", "Acme Cloud Solutions", {}),
            (9, "Fill Contact Name", "fill", "#contact_name", [], "Primary Contact Name field", "Priya Patel", {}),
            (10, "Fill Email", "fill", "#email", [], "Business Email field", "priya@acmecloud.in", {}),
            (11, "Fill Phone", "fill", "#phone", [], "Phone Number field", "+91 9825012345", {}),
            (12, "Select Category", "select", "#category", [], "Vendor Category dropdown", "Cloud Services", {}),
            (13, "Fill Incorporation Date", "fill", "#inc_date", [], "Incorporation Date field", "2022-05-14", {}),
            (14, "Check Agreement", "check", "#agreed", [], "Confirm policy agreement checkbox", "", {}),
            (15, "Go to Step 2", "click", "#btn-step1-next", [], "Continue to Step 2 button", "", {}),
            (16, "Fill Street Address", "fill", "#address", [], "Street Address textarea", "402 SG Highway Tech Park", {}),
            (17, "Fill City", "fill", "#city", [], "City field", "Ahmedabad", {}),
            (18, "Fill State", "fill", "#state", [], "State field", "Gujarat", {}),
            (19, "Fill Postal Code", "fill", "#postal_code", [], "Postal Code field", "380009", {}),
            (20, "Fill Tax ID", "fill", "#tax_id", [], "Tax GST ID field", "24AABCA1234F1Z5", {}),
            (21, "Upload Compliance Doc", "upload", "#document", [], "Compliance document file input", str(sample_doc), {}),
            (22, "Go to Step 3 Review", "click", "#btn-step2-next", [], "Continue to Review button", "", {}),
            (23, "Submit Vendor Registration", "click", "#btn-submit-vendor", [], "Submit vendor registration finalize onboarding button", "", {}),
            (24, "Assert Confirmation", "assert_text", "#confirmation-text", [], "Vendor submission confirmation text", "Acme Cloud Solutions", {}),
            (25, "Open Iframe Page", "goto", "", [], "Navigate to nested iframe page", f"{base_url}/iframe-page", {}),
            (26, "Verify Inside Iframe", "switch_frame", "#partner-frame", [], "Fill and verify code inside partner iframe", "PTR-2026", {"input_selector": "#partner_code", "click_selector": "#btn-verify-partner", "assert_selector": "#iframe-ack", "assert_text": "verified inside iframe"}),
            (27, "Open Downloads Page", "goto", "", [], "Navigate to downloads page", f"{base_url}/downloads", {}),
            (28, "Download Vendors CSV", "download", "#download-vendors-csv", [], "Download Vendors CSV link", "", {}),
        ]
        for order, name, action, selector, fallbacks, intent, value, params in steps:
            db.add(
                Step(
                    workflow_id=wf.id,
                    order=order,
                    name=name,
                    action=action,
                    selector=selector,
                    fallbacks=fallbacks,
                    intent=intent,
                    value=value,
                    params=params,
                )
            )

    # 4) Seed Workflow 2: Fast Fault-Injection Workflow (short — ideal for rapid self-healing demo)
    wf2_name = "Quick Fault-Injection Demo"
    if not db.query(Workflow).filter_by(name=wf2_name).first():
        wf2 = Workflow(
            name=wf2_name,
            description="Short workflow targeting vendor Step 3 submit button for fast rename/move/modal/remove demos.",
            credential_profile="demo",
        )
        db.add(wf2)
        db.flush()
        quick_steps = [
            (1, "Open Login Page", "goto", "", [], "Navigate to login page", f"{base_url}/login", {}),
            (2, "Fill Username", "fill", "#username", [], "Username input", "{{secret:demo_user}}", {}),
            (3, "Fill Password", "fill", "#password", [], "Password input", "{{secret:demo_pass}}", {}),
            (4, "Click Sign In", "click", "#btn-login", [], "Sign In button", "", {}),
            (5, "Open Vendor Step 1", "goto", "", [], "Open vendor step 1", f"{base_url}/vendor/step1", {}),
            (6, "Fill Company", "fill", "#company_name", [], "Company name input", "Moksh Demo Vendor", {}),
            (7, "Fill Contact", "fill", "#contact_name", [], "Primary contact name", "Ved Patel", {}),
            (8, "Fill Email", "fill", "#email", [], "Business email", "ved@demo.in", {}),
            (9, "Go to Step 2", "click", "#btn-step1-next", [], "Continue to Step 2", "", {}),
            (10, "Go to Step 3", "click", "#btn-step2-next", [], "Continue to Review", "", {}),
            (11, "Submit Vendor Registration", "click", "#btn-submit-vendor", [], "Submit vendor registration finalize complete onboarding button", "", {}),
            (12, "Assert Success", "assert_text", "#confirmation-text", [], "Confirm registration recorded", "Moksh Demo Vendor", {}),
        ]
        for order, name, action, selector, fallbacks, intent, value, params in quick_steps:
            db.add(
                Step(
                    workflow_id=wf2.id,
                    order=order,
                    name=name,
                    action=action,
                    selector=selector,
                    fallbacks=fallbacks,
                    intent=intent,
                    value=value,
                    params=params,
                )
            )

    db.commit()
