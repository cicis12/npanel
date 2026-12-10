import secrets
import uuid
from datetime import timedelta

import pyotp
from sqlalchemy import case, delete, select, update
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.accounting.models import Project, User
from app.auth.models import (
    AccountToken,
    AuthAudit,
    AuthSession,
    AuthThrottle,
    ProjectMembership,
    RecoveryCode,
    Role,
    UserRole,
)
from app.auth.security import (
    PASSWORDS,
    AuthError,
    Settings,
    hash_password,
    matching_totp_step,
    now,
    token,
    verify_password,
)


def audit(
    db: Session,
    event: str,
    actor: User | None,
    target: User | None = None,
    *,
    reference_id: uuid.UUID | None = None,
):
    db.add(
        AuthAudit(
            event=event,
            reference_id=reference_id,
            actor_id=actor.id if actor else None,
            target_id=target.id if target else None,
        )
    )


def roles(db: Session, user_id: uuid.UUID) -> set[Role]:
    return set(db.scalars(select(UserRole.role).where(UserRole.user_id == user_id)))


def profile(db: Session, user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "display_name": user.display_name,
        "is_active": user.is_active,
        "locale": user.locale,
        "totp_enabled": user.totp_enabled,
        "roles": sorted(roles(db, user.id)),
        "project_ids": [
            str(value)
            for value in db.scalars(
                select(ProjectMembership.project_id).where(ProjectMembership.user_id == user.id)
            )
        ],
    }


def require_admin(db: Session, actor: User):
    if Role.ADMIN not in roles(db, actor.id):
        raise AuthError("forbidden", 403)


def require_accounting(db: Session, actor: User):
    if not roles(db, actor.id).intersection({Role.ADMIN, Role.ACCOUNTANT}):
        raise AuthError("forbidden", 403)


def throttle(engine, settings: Settings, key: str, limit: int, minutes: int = 15):
    """Independent transaction keeps attempt counts when authentication rolls back."""
    stamp = now()
    expired = AuthThrottle.window_start <= stamp - timedelta(minutes=minutes)
    statement = insert(AuthThrottle).values(
        key=settings.digest("throttle:" + key),
        window_start=stamp,
        attempts=1,
    )
    statement = statement.on_conflict_do_update(
        index_elements=[AuthThrottle.key],
        set_={
            "window_start": case((expired, stamp), else_=AuthThrottle.window_start),
            "attempts": case((expired, 1), else_=AuthThrottle.attempts + 1),
        },
    ).returning(AuthThrottle.attempts)
    with engine.begin() as connection:
        attempts = connection.scalar(statement)
    if attempts > limit:
        raise AuthError("too_many_attempts", 429)


def revoke_sessions(db: Session, user_id: uuid.UUID):
    db.execute(
        update(AuthSession)
        .where(AuthSession.user_id == user_id, AuthSession.revoked_at.is_(None))
        .values(revoked_at=now())
    )


def retire_tokens(db: Session, user_id: uuid.UUID):
    db.execute(
        update(AccountToken)
        .where(AccountToken.user_id == user_id, AccountToken.used_at.is_(None))
        .values(used_at=now())
    )


def clear_pending_totp(user: User):
    user.totp_pending_secret, user.totp_pending_expires_at = None, None


def new_session(db: Session, settings: Settings, user: User, user_agent: str, *, kind="FULL"):
    raw, csrf, stamp = token(), token(), now()
    session = AuthSession(
        user_id=user.id,
        token_hash=settings.digest(raw),
        csrf_hash=settings.digest(csrf) if kind == "FULL" else None,
        kind=kind,
        created_at=stamp,
        last_seen_at=stamp,
        expires_at=stamp + (timedelta(hours=12) if kind == "FULL" else timedelta(minutes=5)),
        reauthenticated_at=stamp if kind == "FULL" else None,
        user_agent=user_agent[:250],
    )
    db.add(session)
    db.flush()
    return session, raw, csrf


def authenticate(db: Session, settings: Settings, raw: str | None):
    if not raw or len(raw) > 200:
        raise AuthError("authentication_required", 401)
    session = db.scalar(select(AuthSession).where(AuthSession.token_hash == settings.digest(raw)))
    stamp = now()
    if (
        not session
        or session.kind != "FULL"
        or session.revoked_at
        or session.expires_at <= stamp
        or session.last_seen_at <= stamp - timedelta(minutes=30)
    ):
        raise AuthError("authentication_required", 401)
    user = db.get(User, session.user_id)
    if not user or not user.is_active or not user.password_hash:
        raise AuthError("authentication_required", 401)
    # Limit writes while retaining a conservative idle timeout.
    if session.last_seen_at < stamp - timedelta(seconds=60):
        session.last_seen_at = stamp
    return user, session


def verify_factor(db: Session, settings: Settings, user: User, code: str):
    if not user.totp_enabled:
        return
    step = matching_totp_step(settings.decrypt(user.totp_secret), code, user.totp_last_step)
    if step is not None:
        user.totp_last_step = step
        return
    normalized = code.replace("-", "").replace(" ", "").upper()
    recovery = db.get(RecoveryCode, settings.digest("recovery:" + normalized))
    if recovery and recovery.user_id == user.id and recovery.used_at is None:
        recovery.used_at = now()
        audit(db, "recovery_code_used", user)
        return
    raise AuthError("invalid_second_factor", 401)


def reauthenticate(db: Session, settings: Settings, user: User, password: str, code: str):
    if not verify_password(password, user.password_hash):
        raise AuthError("invalid_credentials", 401)
    verify_factor(db, settings, user, code)


def login(db: Session, settings: Settings, email: str, password: str, user_agent: str):
    user = db.scalar(select(User).where(User.email == email.strip().lower()))
    valid = verify_password(password, user.password_hash if user else None)
    if not valid or not user or not user.is_active:
        raise AuthError("invalid_credentials", 401)
    if PASSWORDS.check_needs_rehash(user.password_hash):
        user.password_hash = PASSWORDS.hash(password)
    kind = "MFA" if user.totp_enabled else "FULL"
    result = new_session(db, settings, user, user_agent, kind=kind)
    audit(db, "login_challenge" if kind == "MFA" else "login", user)
    return user, result


def complete_mfa(db: Session, settings: Settings, challenge: str, code: str, user_agent: str):
    session = db.scalar(
        select(AuthSession).where(
            AuthSession.token_hash == settings.digest(challenge),
            AuthSession.kind == "MFA",
        )
    )
    if not session or session.revoked_at or session.expires_at <= now():
        raise AuthError("invalid_challenge", 401)
    user = db.get(User, session.user_id)
    if not user or not user.is_active or not user.totp_enabled:
        raise AuthError("invalid_challenge", 401)
    verify_factor(db, settings, user, code)
    session.revoked_at = now()
    audit(db, "login", user)
    return user, new_session(db, settings, user, user_agent)


def issue_token(db: Session, settings: Settings, actor: User, target: User) -> dict:
    retire_tokens(db, target.id)
    raw = token()
    purpose = "RESET" if target.password_hash else "INVITE"
    if purpose == "RESET" and not target.is_active:
        raise AuthError("account_disabled")
    db.add(
        AccountToken(
            token_hash=settings.digest(raw),
            user_id=target.id,
            purpose=purpose,
            expires_at=now()
            + (timedelta(minutes=30) if purpose == "RESET" else timedelta(hours=48)),
        )
    )
    audit(db, "reset_link_issued" if purpose == "RESET" else "invite_issued", actor, target)
    return {"activation_url": f"{settings.origin}/activate#token={raw}", "purpose": purpose}


def accept_token(db: Session, settings: Settings, raw: str, password: str, code: str):
    record = db.get(AccountToken, settings.digest(raw))
    if not record or record.used_at or record.expires_at <= now():
        raise AuthError("invalid_account_token")
    user = db.get(User, record.user_id)
    if not user or (record.purpose == "RESET" and not user.is_active):
        raise AuthError("invalid_account_token")
    if record.purpose == "INVITE" and user.password_hash:
        raise AuthError("invalid_account_token")
    # A reset link never bypasses an enrolled second factor.
    verify_factor(db, settings, user, code)
    user.password_hash = hash_password(password)
    clear_pending_totp(user)
    user.is_active = True
    revoke_sessions(db, user.id)
    retire_tokens(db, user.id)
    audit(db, "password_reset" if record.purpose == "RESET" else "account_activated", user)


def validate_projects(db: Session, project_ids: set[uuid.UUID]):
    if (
        project_ids
        and set(db.scalars(select(Project.id).where(Project.id.in_(project_ids)))) != project_ids
    ):
        raise AuthError("unknown_project")


def replace_access(db: Session, target: User, new_roles: set[Role], project_ids: set[uuid.UUID]):
    db.execute(delete(UserRole).where(UserRole.user_id == target.id))
    db.execute(delete(ProjectMembership).where(ProjectMembership.user_id == target.id))
    db.add_all([UserRole(user_id=target.id, role=role) for role in sorted(new_roles)])
    db.add_all([ProjectMembership(user_id=target.id, project_id=value) for value in project_ids])


def invite_user(
    db: Session,
    settings: Settings,
    actor: User,
    email: str,
    display_name: str,
    new_roles: set[Role],
    project_ids: set[uuid.UUID],
):
    require_admin(db, actor)
    email = email.strip().lower()
    if db.scalar(select(User.id).where(User.email == email)):
        raise AuthError("email_exists", 409)
    validate_projects(db, project_ids)
    target = User(email=email, display_name=display_name.strip())
    db.add(target)
    db.flush()
    replace_access(db, target, new_roles, project_ids)
    return target, issue_token(db, settings, actor, target)


def update_access(
    db: Session,
    actor: User,
    target: User,
    new_roles: set[Role],
    project_ids: set[uuid.UUID],
    active: bool,
):
    require_admin(db, actor)
    validate_projects(db, project_ids)
    if (
        target.is_active
        and Role.ADMIN in roles(db, target.id)
        and (not active or Role.ADMIN not in new_roles)
    ):
        other_admin = db.scalar(
            select(User.id)
            .join(UserRole)
            .where(
                User.id != target.id,
                User.is_active.is_(True),
                User.password_hash.is_not(None),
                UserRole.role == Role.ADMIN,
            )
            .limit(1)
        )
        if not other_admin:
            raise AuthError("last_admin", 409)
    if active and not target.password_hash:
        raise AuthError("activation_required")
    replace_access(db, target, new_roles, project_ids)
    target.is_active = active
    revoke_sessions(db, target.id)
    if not active:
        clear_pending_totp(target)
        retire_tokens(db, target.id)
    audit(db, "access_updated", actor, target)


def visible_projects(db: Session, user: User):
    query = select(Project).order_by(Project.code)
    user_roles = roles(db, user.id)
    if not user_roles.intersection({Role.ADMIN, Role.ACCOUNTANT}):
        if Role.PROJECT_MANAGER not in user_roles:
            return []
        query = query.where(
            Project.id.in_(
                select(ProjectMembership.project_id).where(ProjectMembership.user_id == user.id)
            )
        )
    return list(db.scalars(query))


def require_project(db: Session, user: User, project_id: uuid.UUID):
    # Avoid revealing whether a project outside this user's scope exists.
    projects = visible_projects(db, user)
    project = next((project for project in projects if project.id == project_id), None)
    if project is None:
        raise AuthError("project_not_found", 404)
    return project


def begin_totp(db: Session, settings: Settings, user: User):
    if user.totp_enabled:
        raise AuthError("totp_already_enabled")
    secret = pyotp.random_base32()
    user.totp_pending_secret = settings.encrypt(secret)
    user.totp_pending_expires_at = now() + timedelta(minutes=10)
    audit(db, "totp_setup_started", user)
    return {
        "secret": secret,
        "uri": pyotp.TOTP(secret).provisioning_uri(user.email, issuer_name="NPanel"),
    }


def new_recovery_codes(db: Session, settings: Settings, user: User):
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    codes = [secrets.token_hex(10).upper() for _ in range(10)]
    db.add_all(
        [
            RecoveryCode(user_id=user.id, code_hash=settings.digest("recovery:" + code))
            for code in codes
        ]
    )
    return ["-".join(code[i : i + 5] for i in range(0, 20, 5)) for code in codes]


def confirm_totp(db: Session, settings: Settings, user: User, code: str):
    if (
        user.totp_enabled
        or not user.totp_pending_secret
        or not user.totp_pending_expires_at
        or user.totp_pending_expires_at <= now()
    ):
        raise AuthError("invalid_totp_setup")
    step = matching_totp_step(settings.decrypt(user.totp_pending_secret), code, None)
    if step is None:
        raise AuthError("invalid_second_factor", 401)
    user.totp_secret, user.totp_last_step, user.totp_enabled = user.totp_pending_secret, step, True
    user.totp_pending_secret, user.totp_pending_expires_at = None, None
    codes = new_recovery_codes(db, settings, user)
    revoke_sessions(db, user.id)
    audit(db, "totp_enabled", user)
    return codes


def disable_totp(db: Session, user: User):
    if not user.totp_enabled:
        raise AuthError("totp_not_enabled")
    user.totp_enabled, user.totp_secret, user.totp_last_step = False, None, None
    user.totp_pending_secret, user.totp_pending_expires_at = None, None
    db.execute(delete(RecoveryCode).where(RecoveryCode.user_id == user.id))
    revoke_sessions(db, user.id)
    audit(db, "totp_disabled", user)
