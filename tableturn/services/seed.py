"""Load the branch, its 22 tables, runtime config, and demo users once. Idempotent."""

import csv
import logging
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..models import Branch, BranchConfig, DiningTable, User
from ..security import hash_password
from ..settings import Settings

log = logging.getLogger("tableturn.seed")

BRANCH = ("Baner", "Kothari's, Baner")


def seed(session: Session, seed_dir: str, settings: Settings | None = None) -> None:
    settings = settings or Settings()
    branch = session.scalar(select(Branch).where(Branch.code == BRANCH[0]))
    if branch is None:
        branch = Branch(code=BRANCH[0], name=BRANCH[1])
        session.add(branch)
        session.flush()
    if session.scalar(select(DiningTable.id).where(DiningTable.branch_id == branch.id).limit(1)) is None:
        with (Path(seed_dir) / "tables.csv").open(encoding="utf-8", newline="") as f:
            for row in csv.DictReader(f):
                session.add(
                    DiningTable(branch_id=branch.id, no=row["no"], seats=int(row["seats"]), section=row["section"])
                )
    if session.scalar(select(BranchConfig.id).where(BranchConfig.branch_id == branch.id).limit(1)) is None:
        session.add(
            BranchConfig(
                branch_id=branch.id,
                default_quote_minutes=settings.default_quote_minutes,
                small_party_upgrade=settings.small_party_upgrade,
            )
        )
    if settings.seed_demo_users:
        demo_accounts = [
            ("meera", "Meera", "host", settings.demo_host_password),
            ("joseph", "Joseph", "staff", settings.demo_staff_password),
            ("ravi", "Ravi", "manager", settings.demo_manager_password),
        ]
        for username, display_name, role, raw_pw in demo_accounts:
            if not raw_pw:
                continue
            if session.scalar(select(User.id).where(User.username == username).limit(1)) is None:
                session.add(
                    User(
                        username=username,
                        display_name=display_name,
                        role=role,
                        password_hash=hash_password(raw_pw),
                        is_active=True,
                    )
                )
    session.commit()
    count = session.scalar(select(DiningTable.id).where(DiningTable.branch_id == branch.id).limit(1))
    log.info("seed complete branch=%s tables_present=%s", branch.code, count is not None)
