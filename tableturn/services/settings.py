"""Runtime configuration stored per branch in DB (seeded from env Settings on initial boot)."""

from typing import cast

from sqlalchemy import select
from sqlalchemy.orm import Session

from ..clock import Clock
from ..models import Branch, BranchConfig
from ..schemas import SettingsOut, SettingsPatchIn, Upgrade
from ..settings import Settings
from .realtime import broker
from .tables import max_covers


def get_config(session: Session, branch: Branch, fallback: Settings) -> BranchConfig:
    cfg = session.scalar(select(BranchConfig).where(BranchConfig.branch_id == branch.id))
    if cfg is None:
        cfg = BranchConfig(
            branch_id=branch.id,
            default_quote_minutes=fallback.default_quote_minutes,
            small_party_upgrade=fallback.small_party_upgrade,
        )
        session.add(cfg)
        session.flush()
    return cfg


def get_settings_out(session: Session, branch: Branch, fallback: Settings) -> SettingsOut:
    cfg = get_config(session, branch, fallback)
    return SettingsOut(
        default_quote_minutes=cfg.default_quote_minutes,
        small_party_upgrade=cast(Upgrade, cfg.small_party_upgrade),
        max_covers=max_covers(session, branch.id),
    )


def update_settings(
    session: Session,
    branch: Branch,
    patch: SettingsPatchIn,
    clock: Clock,
    fallback: Settings,
) -> SettingsOut:
    cfg = get_config(session, branch, fallback)
    if patch.default_quote_minutes is not None:
        cfg.default_quote_minutes = patch.default_quote_minutes
    if patch.small_party_upgrade is not None:
        cfg.small_party_upgrade = patch.small_party_upgrade
    cfg.updated_at = clock.now()
    session.commit()
    broker.publish("settings_changed", extra={"default_quote_minutes": cfg.default_quote_minutes})
    return SettingsOut(
        default_quote_minutes=cfg.default_quote_minutes,
        small_party_upgrade=cast(Upgrade, cfg.small_party_upgrade),
        max_covers=max_covers(session, branch.id),
    )
