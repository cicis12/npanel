import base64
import hashlib
import hmac
import logging
import uuid
from datetime import date, datetime, timedelta
from typing import Annotated, Literal
from urllib.parse import quote
from zoneinfo import ZoneInfo

from fastapi import Depends, FastAPI, File, Form, Query, Request, Response, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, EmailStr, Field, ValidationError
from sqlalchemy import delete, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.accounting import accounts as fiscal_accounts
from app.accounting import budget
from app.accounting.models import (
    AccountType,
    ActivityType,
    ApprovalPolicy,
    BudgetAccount,
    FiscalAccount,
    InvoiceLedgerLink,
    PayableInvoice,
    Project,
    ProjectStatus,
    User,
)
from app.approvals import service as approvals
from app.auth import service
from app.auth.models import AuthAudit, AuthSession, ProjectMembership, Role, UserRole
from app.auth.security import AUTH_LOCK, AuthError, Settings, hash_password, now
from app.db import make_engine
from app.documents import decode_document
from app.processing import service as processing
from app.processing import validation as processing_input
from app.processing.models import AccountingQueue, PaymentExport, RequestResolution
from app.project_icons import MATERIAL_PROJECT_ICONS, MAX_ICON_BYTES, validate_icon
from app.reimbursements import service as reimbursement_service
from app.reimbursements.limits import DocumentBodyLimit
from app.reimbursements.models import ReimbursementRequest
from app.reimbursements.validation import CURRENCIES, Submission
from app.request_updates import inbox as request_inbox
from app.request_updates import service as request_update_service
from app.request_updates.validation import ApprovalInput, ReadEvents, Reply, StatusChange
from app.signatures import service as signature_service
from app.signatures.models import SignatureRequest
from app.signatures.validation import SignatureSubmission
from app.storage import MAX_DOCUMENT_STORED_BYTES, ObjectStore
from app.storage import object_store as configured_object_store


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Input):
    email: EmailStr
    password: str = Field(min_length=1, max_length=128)


class Factor(Input):
    code: str = Field(default="", max_length=100)


class Reauthentication(Factor):
    password: str = Field(min_length=1, max_length=128)


class Challenge(Factor):
    challenge: str = Field(min_length=1, max_length=200)


class Activation(Factor):
    token: str = Field(min_length=1, max_length=200)
    password: str = Field(min_length=15, max_length=128)


class PasswordChange(Reauthentication):
    new_password: str = Field(min_length=15, max_length=128)


class Access(Input):
    roles: set[Role] = Field(default_factory=set)
    project_ids: set[uuid.UUID] = Field(default_factory=set)
    is_active: bool


class Invitation(Input):
    email: EmailStr
    display_name: str = Field(min_length=1, max_length=200, pattern=r"\S")
    roles: set[Role] = Field(default_factory=set)
    project_ids: set[uuid.UUID] = Field(default_factory=set)


class Preferences(Input):
    locale: str = Field(pattern=r"^(pl|en)$")


class Preview(Input):
    user_id: uuid.UUID


class ProjectCreation(Input):
    activity_type: ActivityType = ActivityType.PAID
    code: str = Field(min_length=1, max_length=50, pattern=r"\S")
    name: str = Field(min_length=1, max_length=250, pattern=r"\S")
    start_date: date
    end_date: date | None = None
    main_admin_id: uuid.UUID
    approver_ids: set[uuid.UUID] = Field(min_length=1, max_length=1000)
    manager_ids: set[uuid.UUID] = Field(default_factory=set, max_length=1000)
    approval_policy: ApprovalPolicy = ApprovalPolicy.ALL
    icon_name: str | None = "folder"
    status: ProjectStatus = ProjectStatus.ACTIVE


class ProjectUpdate(ProjectCreation):
    activity_type: ActivityType | None = None
    # No replacement icon means preserve the current icon.
    icon_name: str | None = None


class BudgetClassification(Input):
    cash_account_ids: set[uuid.UUID] = Field(max_length=1000)
    payable_account_ids: set[uuid.UUID] = Field(max_length=1000)


def create_app(
    settings: Settings | None = None, engine=None, icon_store: ObjectStore | None = None
) -> FastAPI:
    settings = settings or Settings.from_env()
    engine = engine if engine is not None else make_engine()
    store = icon_store if icon_store is not None else configured_object_store(settings)
    app = FastAPI(title="NPanel", docs_url=None, redoc_url=None, openapi_url=None)
    app.state.settings, app.state.engine = settings, engine
    app.state.icon_store = store
    app.add_middleware(DocumentBodyLimit)

    @app.middleware("http")
    async def browser_security(request: Request, call_next):
        if (
            request.method not in {"GET", "HEAD", "OPTIONS"}
            and request.headers.get("origin") != settings.origin
        ):
            response = JSONResponse({"detail": "invalid_origin"}, status_code=403)
        else:
            response = await call_next(request)
        response.headers["Cache-Control"] = "no-store"
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Referrer-Policy"] = "no-referrer"
        return response

    @app.exception_handler(AuthError)
    async def authentication_error(request: Request, error: AuthError):
        # Failures persist independently of the failed request's rolled-back transaction.
        if error.code in {
            "invalid_credentials",
            "invalid_second_factor",
            "invalid_challenge",
            "too_many_attempts",
        }:
            with engine.begin() as connection:
                connection.execute(
                    AuthAudit.__table__.insert().values(
                        id=uuid.uuid4(),
                        event="failure:" + error.code,
                    )
                )
        headers = {"Retry-After": "900"} if error.status == 429 else {}
        return JSONResponse({"detail": error.code}, status_code=error.status, headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, error: RequestValidationError):
        # Validation errors must not echo passwords, TOTP secrets or invitation tokens.
        return JSONResponse({"detail": "invalid_request"}, status_code=422)

    @app.exception_handler(DBAPIError)
    def database_error(request: Request, error: DBAPIError):
        # Report schema/configuration problems without leaking SQL, parameters or credentials.
        sqlstate = getattr(error.orig, "sqlstate", None)
        code = "database_not_ready" if sqlstate in {"42703", "42P01"} else "database_unavailable"
        logging.getLogger(__name__).error("Database request failed: %s", code)
        return JSONResponse({"detail": code}, status_code=503)

    def database(request: Request):
        with Session(engine) as db:
            # Low-volume single-foundation service: shared reads, serialized identity mutations.
            # This coordinates every API worker for role changes, last-admin protection,
            # one-use challenges, TOTP replay protection and token consumption.
            lock = (
                "pg_advisory_xact_lock_shared"
                if request.method in {"GET", "HEAD"}
                else "pg_advisory_xact_lock"
            )
            db.execute(text(f"SELECT {lock}(:key)"), {"key": AUTH_LOCK})
            try:
                # Apply the write barrier even to public auth endpoints, which do
                # not use the authenticated actor dependency (login/activation).
                if request.method not in {"GET", "HEAD"}:
                    raw = request.cookies.get(settings.cookie_name)
                    if raw:
                        try:
                            _, existing = service.authenticate(db, settings, raw)
                        except AuthError:
                            existing = None
                        if (
                            existing
                            and existing.preview_user_id
                            and request.url.path
                            not in {
                                "/api/auth/preview",
                                "/api/auth/logout",
                            }
                        ):
                            raise AuthError("preview_read_only", 403)
                yield db
                db.commit()
            except Exception:
                db.rollback()
                for key in db.info.get("pending_icons", []) + db.info.get("pending_documents", []):
                    try:
                        store.delete(key)
                    except Exception:
                        logging.getLogger(__name__).warning(
                            "Private object rollback cleanup failed"
                        )
                raise
            else:
                for key in db.info.get("obsolete_icons", []):
                    try:
                        store.delete(key)
                    except Exception:
                        logging.getLogger(__name__).warning("Replaced private icon cleanup failed")

    # Commit/cleanup before sending success or authentication cookies to the client.
    Db = Annotated[Session, Depends(database, scope="function")]

    def current(request: Request, db: Db):
        user, session = service.authenticate(
            db, settings, request.cookies.get(settings.cookie_name)
        )
        if request.method not in {"GET", "HEAD"}:
            csrf = request.headers.get("x-csrf-token", "")
            if (
                not csrf
                or len(csrf) > 200
                or not hmac.compare_digest(settings.digest(csrf), session.csrf_hash)
            ):
                raise AuthError("invalid_csrf", 403)
        request.state.real_user = user
        request.state.auth_session = session
        if session.preview_user_id:
            service.require_admin(db, user)
            if request.url.path not in {
                "/api/auth/preview",
                "/api/auth/preview/users",
                "/api/auth/logout",
            }:
                target = db.get(User, session.preview_user_id)
                if not target or not target.is_active:
                    service.audit(db, "user_preview_ended", user, target)
                    session.preview_user_id = None
                else:
                    user = target
        request.state.user = user
        return user

    Actor = Annotated[User, Depends(current)]

    def admin(db: Db, actor: Actor):
        service.require_admin(db, actor)
        return actor

    Admin = Annotated[User, Depends(admin)]

    def limit(request: Request, label: str, identifier: str | None = None):
        peer = request.client.host if request.client else "unknown"
        service.throttle(engine, settings, f"{label}:ip:{peer}", 60)
        if identifier is not None:
            service.throttle(engine, settings, f"{label}:subject:{identifier}", 10)

    def cookies(response: Response, result):
        session, raw, csrf = result
        response.set_cookie(
            settings.cookie_name,
            raw,
            max_age=43200,
            secure=settings.secure_cookies,
            httponly=True,
            samesite="strict",
            path="/",
        )
        response.set_cookie(
            "npanel_csrf",
            csrf,
            max_age=43200,
            secure=settings.secure_cookies,
            httponly=False,
            samesite="strict",
            path="/",
        )

    def replace_session(db: Session, response: Response, request: Request, actor: User):
        service.revoke_sessions(db, actor.id)
        cookies(
            response,
            service.new_session(db, settings, actor, request.headers.get("user-agent", "")),
        )

    def project_view(db, project):
        return {
            "id": str(project.id),
            "main_admin_id": str(project.main_admin_id),
            "approver_ids": sorted(str(person.id) for person in project.approvers),
            "manager_ids": sorted(
                str(value)
                for value in db.scalars(
                    select(ProjectMembership.user_id).where(
                        ProjectMembership.project_id == project.id
                    )
                )
            ),
            "code": project.code,
            "name": project.name,
            "status": project.status,
            "approval_policy": project.approval_policy,
            "activity_type": project.activity_type,
            "start_date": project.start_date,
            "end_date": project.end_date,
            "icon_name": project.icon_name,
            "icon_url": f"/api/projects/{project.id}/icon" if project.icon_object_key else None,
        }

    @app.get("/api/health")
    def health():
        # SELECT LIMIT 0 verifies connectivity and required schema, even for an empty DB.
        with engine.connect() as connection:
            connection.execute(select(Project).limit(0))
            connection.execute(select(AuthSession).limit(0))
            connection.execute(select(BudgetAccount).limit(0))
            connection.execute(select(PayableInvoice).limit(0))
            connection.execute(select(InvoiceLedgerLink).limit(0))
            connection.execute(select(ReimbursementRequest).limit(0))
        return {"status": "ok"}

    @app.post("/api/auth/login")
    def login(body: Credentials, request: Request, response: Response, db: Db):
        limit(request, "login", str(body.email).lower())
        user, result = service.login(
            db, settings, str(body.email), body.password, request.headers.get("user-agent", "")
        )
        if result[0].kind == "MFA":
            return {"mfa_required": True, "challenge": result[1]}
        cookies(response, result)
        return {"mfa_required": False, "user": service.profile(db, user)}

    @app.post("/api/auth/mfa")
    def login_mfa(body: Challenge, request: Request, response: Response, db: Db):
        limit(request, "mfa", body.challenge)
        user, result = service.complete_mfa(
            db, settings, body.challenge, body.code, request.headers.get("user-agent", "")
        )
        cookies(response, result)
        return {"user": service.profile(db, user)}

    @app.post("/api/auth/activate")
    def activate(body: Activation, request: Request, db: Db):
        limit(request, "activate", body.token)
        service.accept_token(db, settings, body.token, body.password, body.code)
        return {"ok": True}

    @app.get("/api/auth/me")
    def me(request: Request, db: Db, actor: Actor):
        original = request.state.real_user
        session = request.state.auth_session
        return {
            **service.profile(db, actor),
            "can_preview": Role.ADMIN in service.roles(db, original.id),
            "preview": {
                "user_id": str(session.preview_user_id),
                "admin_name": original.display_name,
            }
            if session.preview_user_id
            else None,
        }

    @app.get("/api/auth/preview/users")
    def preview_users(request: Request, db: Db, actor: Actor):
        service.require_admin(db, request.state.real_user)
        return [
            {"id": str(user.id), "display_name": user.display_name, "email": user.email}
            for user in db.scalars(
                select(User)
                .where(User.is_active.is_(True), User.id != request.state.real_user.id)
                .order_by(User.display_name, User.email)
            )
        ]

    @app.post("/api/auth/preview")
    def start_preview(body: Preview, request: Request, db: Db, actor: Actor):
        original = request.state.real_user
        service.require_admin(db, original)
        session = request.state.auth_session
        target = db.get(User, body.user_id)
        if not target or not target.is_active or target.id == original.id:
            raise AuthError("preview_user_unavailable", 409)
        if session.preview_user_id:
            service.audit(db, "user_preview_ended", original, db.get(User, session.preview_user_id))
        session.preview_user_id = target.id
        service.audit(db, "user_preview_started", original, target)
        return {"ok": True}

    @app.delete("/api/auth/preview")
    def stop_preview(request: Request, db: Db, actor: Actor):
        original = request.state.real_user
        service.require_admin(db, original)
        session = request.state.auth_session
        if session.preview_user_id:
            service.audit(db, "user_preview_ended", original, db.get(User, session.preview_user_id))
            session.preview_user_id = None
        return {"ok": True}

    @app.post("/api/auth/logout")
    def logout(request: Request, response: Response, db: Db, actor: Actor):
        request.state.auth_session.revoked_at = now()
        if request.state.auth_session.preview_user_id:
            service.audit(
                db,
                "user_preview_ended",
                request.state.real_user,
                db.get(User, request.state.auth_session.preview_user_id),
            )
        service.audit(db, "logout", actor)
        response.delete_cookie(
            settings.cookie_name,
            path="/",
            secure=settings.secure_cookies,
            httponly=True,
            samesite="strict",
        )
        response.delete_cookie(
            "npanel_csrf", path="/", secure=settings.secure_cookies, samesite="strict"
        )
        return {"ok": True}

    @app.post("/api/auth/password")
    def password_change(
        body: PasswordChange, request: Request, response: Response, db: Db, actor: Actor
    ):
        limit(request, "password", str(actor.id))
        service.reauthenticate(db, settings, actor, body.password, body.code)
        actor.password_hash = hash_password(body.new_password)
        service.clear_pending_totp(actor)
        service.retire_tokens(db, actor.id)
        replace_session(db, response, request, actor)
        service.audit(db, "password_changed", actor)
        return {"ok": True}

    @app.patch("/api/auth/preferences")
    def preferences(body: Preferences, db: Db, actor: Actor):
        actor.locale = body.locale
        return {"ok": True}

    @app.get("/api/auth/sessions")
    def sessions(request: Request, db: Db, actor: Actor):
        if request.state.auth_session.preview_user_id:
            return []  # Preview never exposes another user's devices or security sessions.
        records = db.scalars(
            select(AuthSession)
            .where(
                AuthSession.user_id == actor.id,
                AuthSession.kind == "FULL",
                AuthSession.revoked_at.is_(None),
                AuthSession.expires_at > now(),
                AuthSession.last_seen_at > now() - timedelta(minutes=30),
            )
            .order_by(AuthSession.created_at.desc())
        )
        return [
            {
                "id": str(record.id),
                "current": record.id == request.state.auth_session.id,
                "user_agent": record.user_agent,
                "created_at": record.created_at,
                "last_seen_at": record.last_seen_at,
                "expires_at": record.expires_at,
            }
            for record in records
        ]

    @app.delete("/api/auth/sessions/{session_id}")
    def revoke(session_id: uuid.UUID, db: Db, actor: Actor):
        record = db.get(AuthSession, session_id)
        if not record or record.user_id != actor.id:
            raise AuthError("session_not_found", 404)
        record.revoked_at = now()
        service.audit(db, "session_revoked", actor)
        return {"ok": True}

    @app.post("/api/auth/totp/setup")
    def totp_setup(request: Request, db: Db, actor: Actor):
        limit(request, "totp_setup", str(actor.id))
        return service.begin_totp(db, settings, actor)

    @app.post("/api/auth/totp/confirm")
    def totp_confirm(body: Factor, request: Request, response: Response, db: Db, actor: Actor):
        limit(request, "totp_confirm", str(actor.id))
        codes = service.confirm_totp(db, settings, actor, body.code)
        replace_session(db, response, request, actor)
        return {"recovery_codes": codes}

    @app.post("/api/auth/totp/disable")
    def totp_disable(
        body: Reauthentication, request: Request, response: Response, db: Db, actor: Actor
    ):
        limit(request, "totp_disable", str(actor.id))
        service.reauthenticate(db, settings, actor, body.password, body.code)
        service.disable_totp(db, actor)
        replace_session(db, response, request, actor)
        return {"ok": True}

    @app.post("/api/auth/totp/recovery-codes")
    def recovery_codes(
        body: Reauthentication, request: Request, response: Response, db: Db, actor: Actor
    ):
        limit(request, "recovery", str(actor.id))
        if not actor.totp_enabled:
            raise AuthError("totp_not_enabled")
        service.reauthenticate(db, settings, actor, body.password, body.code)
        codes = service.new_recovery_codes(db, settings, actor)
        replace_session(db, response, request, actor)
        service.audit(db, "recovery_codes_regenerated", actor)
        return {"recovery_codes": codes}

    @app.get("/api/admin/users")
    def list_users(db: Db, actor: Admin):
        return [service.profile(db, user) for user in db.scalars(select(User).order_by(User.email))]

    @app.post("/api/admin/users", status_code=201)
    def invite(body: Invitation, db: Db, actor: Admin):
        user, link = service.invite_user(
            db, settings, actor, str(body.email), body.display_name, body.roles, body.project_ids
        )
        return {"user": service.profile(db, user), **link}

    def find_user(db: Session, user_id: uuid.UUID):
        target = db.get(User, user_id)
        if not target:
            raise AuthError("user_not_found", 404)
        return target

    @app.put("/api/admin/users/{user_id}/access")
    def access(user_id: uuid.UUID, body: Access, db: Db, actor: Admin):
        target = find_user(db, user_id)
        service.update_access(db, actor, target, body.roles, body.project_ids, body.is_active)
        return service.profile(db, target)

    @app.post("/api/admin/users/{user_id}/reset-link")
    def reset_link(user_id: uuid.UUID, db: Db, actor: Admin):
        return service.issue_token(db, settings, actor, find_user(db, user_id))

    @app.get("/api/projects")
    def projects(db: Db, actor: Actor):
        return [project_view(db, project) for project in service.visible_projects(db, actor)]

    @app.get("/api/projects/{project_id}")
    def project(project_id: uuid.UUID, db: Db, actor: Actor):
        return project_view(db, service.require_project(db, actor, project_id))

    @app.get("/api/projects/{project_id}/icon")
    def project_icon(project_id: uuid.UUID, db: Db, actor: Actor):
        project = service.require_project(db, actor, project_id)
        if not project.icon_object_key:
            raise AuthError("icon_not_found", 404)
        key, content_type = project.icon_object_key, project.icon_content_type
        # Complete authorization/idle updates before external storage I/O so an
        # unavailable bucket cannot hold the shared identity lock during retries.
        db.commit()
        content = store.get(key)
        if len(content) > MAX_ICON_BYTES:
            raise AuthError("storage_unavailable", 503)
        return Response(
            content,
            media_type=content_type,
            headers={
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "Content-Disposition": 'inline; filename="project-icon"',
            },
        )

    def save_project(db, actor, data, icon, project=None):
        try:
            body = (ProjectUpdate if project else ProjectCreation).model_validate_json(data)
        except ValidationError as error:
            raise AuthError("invalid_request", 422) from error
        if body.end_date and body.end_date < body.start_date:
            raise AuthError("project_dates_invalid")
        if (
            (body.icon_name is not None and body.icon_name not in MATERIAL_PROJECT_ICONS)
            or (icon is not None and body.icon_name is not None)
            or (project is None and icon is None and body.icon_name is None)
        ):
            raise AuthError("invalid_icon")
        # The main project administrator also needs scoped project access.
        managers = body.manager_ids | {body.main_admin_id}
        needed = body.approver_ids | managers
        people = {
            user.id: user
            for user in db.scalars(
                select(User).where(User.id.in_(needed), User.is_active.is_(True))
            )
        }
        if people.keys() != needed:
            raise AuthError("project_users_invalid")
        uploaded = validate_icon(icon.file.read(MAX_ICON_BYTES + 1)) if icon else None
        key = f"project-icons/{uuid.uuid4().hex}.{uploaded[2]}" if uploaded else None
        creating = project is None
        if creating:
            project = Project(created_by=actor.id)
            db.add(project)
        previous_key = project.icon_object_key
        with db.no_autoflush:
            for field in ("start_date", "end_date", "main_admin_id", "approval_policy", "status"):
                setattr(project, field, getattr(body, field))
            if body.activity_type is not None:
                project.activity_type = body.activity_type
            project.code, project.name = body.code.strip(), body.name.strip()
            project.approvers = [people[user_id] for user_id in body.approver_ids]
            if uploaded or body.icon_name is not None:
                project.icon_name = None if uploaded else body.icon_name
                project.icon_object_key = key
                project.icon_content_type = uploaded[1] if uploaded else None
                if previous_key:
                    db.info.setdefault("obsolete_icons", []).append(previous_key)
        try:
            db.flush()
        except IntegrityError as error:
            raise AuthError("project_code_exists", 409) from error
        previous = set(
            db.scalars(
                select(ProjectMembership.user_id).where(ProjectMembership.project_id == project.id)
            )
        )
        db.execute(
            delete(ProjectMembership).where(
                ProjectMembership.project_id == project.id,
                ProjectMembership.user_id.not_in(managers),
            )
        )
        db.add_all(
            ProjectMembership(user_id=user_id, project_id=project.id)
            for user_id in managers - previous
        )
        already_managers = set(
            db.scalars(
                select(UserRole.user_id).where(
                    UserRole.user_id.in_(managers), UserRole.role == Role.PROJECT_MANAGER
                )
            )
        )
        db.add_all(
            UserRole(user_id=user_id, role=Role.PROJECT_MANAGER)
            for user_id in managers - already_managers
        )
        for user_id in (managers ^ previous) | (managers - already_managers):
            service.audit(db, "access_updated", actor, db.get(User, user_id))
        if uploaded:
            db.info.setdefault("pending_icons", []).append(key)
            store.put(key, uploaded[0], uploaded[1])
        service.audit(db, "project_created" if creating else "project_updated", actor)
        db.flush()
        return project_view(db, project)

    @app.post("/api/admin/projects", status_code=201)
    def create_project(
        db: Db,
        actor: Admin,
        data: Annotated[str, Form(max_length=32768)],
        icon: Annotated[UploadFile | None, File()] = None,
    ):
        return save_project(db, actor, data, icon)

    @app.put("/api/admin/projects/{project_id}")
    def update_project(
        project_id: uuid.UUID,
        db: Db,
        actor: Admin,
        data: Annotated[str, Form(max_length=32768)],
        icon: Annotated[UploadFile | None, File()] = None,
    ):
        project = db.get(Project, project_id)
        if project is None:
            raise AuthError("project_not_found", 404)
        return save_project(db, actor, data, icon, project)

    @app.get("/api/budget")
    def budget_report(
        db: Db,
        actor: Actor,
        scope: str = Query(default="projects", max_length=64),
        q: str = Query(default="", max_length=160),
        as_of: date | None = None,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
        unpaid_only: bool = False,
    ):
        return budget.report(
            db,
            actor,
            scope,
            as_of or datetime.now(ZoneInfo("Europe/Warsaw")).date(),
            q,
            offset,
            limit,
            unpaid_only,
        )

    @app.get("/api/budget/accounts")
    def budget_accounts(db: Db, actor: Actor):
        service.require_accounting(db, actor)
        selected = {row.account_id: row.kind for row in db.scalars(select(BudgetAccount))}
        return [
            {
                "id": str(account.id),
                "code": account.code,
                "name": account.name,
                "type": account.type,
                "kind": selected.get(account.id),
            }
            for account in db.scalars(
                select(FiscalAccount)
                .where(
                    FiscalAccount.is_configured,
                    FiscalAccount.type.in_([AccountType.ASSET, AccountType.LIABILITY]),
                )
                .order_by(FiscalAccount.code)
            )
        ]

    @app.put("/api/budget/accounts")
    def configure_budget(body: BudgetClassification, db: Db, actor: Actor):
        service.require_accounting(db, actor)
        selected = body.cash_account_ids | body.payable_account_ids
        accounts = {
            row.id: row
            for row in db.scalars(select(FiscalAccount).where(FiscalAccount.id.in_(selected)))
        }
        if (
            body.cash_account_ids & body.payable_account_ids
            or accounts.keys() != selected
            or any(accounts[value].type != AccountType.ASSET for value in body.cash_account_ids)
            or any(
                accounts[value].type != AccountType.LIABILITY for value in body.payable_account_ids
            )
        ):
            raise AuthError("invalid_budget_accounts", 422)
        db.execute(delete(BudgetAccount))
        db.add_all(
            BudgetAccount(account_id=value, kind=kind)
            for values, kind in (
                (body.cash_account_ids, "CASH"),
                (body.payable_account_ids, "PAYABLE"),
            )
            for value in values
        )
        service.audit(db, "budget_accounts_updated", actor)
        return {"ok": True}

    @app.post("/api/accountant/requests/{request_id}/evidence", status_code=201)
    def accountant_bank_evidence(
        request_id: uuid.UUID, db: Db, actor: Actor, document: UploadFile = File(...)
    ):
        row = processing.active_request(db, actor, request_id)
        evidence = processing.retain_bank_evidence(db, settings, store, actor, row, document)
        return {"id": str(evidence.id)}

    @app.get("/api/accountant/evidence/{evidence_id}")
    def accountant_evidence_download(evidence_id: uuid.UUID, db: Db, actor: Actor):
        processing.require(db, actor)
        evidence = db.get(processing.BankEvidence, evidence_id)
        if not evidence:
            raise AuthError("resource_not_found", 404)
        content = decode_document(
            settings,
            store.get(evidence.object_key),
            evidence.sha256,
            evidence.size,
        )
        service.audit(db, "bank_evidence_downloaded", actor, reference_id=evidence.request_id)
        return Response(
            content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": (
                    "attachment; filename*=UTF-8''" + quote(evidence.file_name, safe="")
                ),
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.post("/api/accountant/accounts", status_code=201)
    def accountant_account(body: processing_input.AccountCreation, db: Db, actor: Actor):
        processing.require(db, actor)
        if (body.classification == "CASH" and body.type != "ASSET") or (
            body.classification == "PAYABLE" and body.type != "LIABILITY"
        ):
            raise AuthError("accounting_account_invalid", 422)
        if db.scalar(select(FiscalAccount.id).where(FiscalAccount.code == body.code)):
            raise AuthError("account_code_exists", 409)
        account = FiscalAccount(code=body.code, name=body.name, type=AccountType(body.type))
        db.add(account)
        db.flush()
        if body.classification:
            db.add(BudgetAccount(account_id=account.id, kind=body.classification))
        service.audit(db, "fiscal_account_created", actor, reference_id=account.id)
        return {"id": str(account.id)}

    @app.get("/api/accountant/accounts")
    def accountant_accounts(db: Db, actor: Actor):
        processing.require(db, actor)
        return [
            fiscal_accounts.view(db, row)
            for row in db.scalars(select(FiscalAccount).order_by(FiscalAccount.code))
        ]

    @app.put("/api/accountant/accounts/{account_id}")
    def accountant_save_account(
        account_id: uuid.UUID, body: fiscal_accounts.AccountDetails, db: Db, actor: Actor
    ):
        processing.require(db, actor)
        return fiscal_accounts.save(db, actor, account_id, body)

    @app.get("/api/accountant/trial-balance")
    def accountant_trial_balance(db: Db, actor: Actor, start: date, end: date, year_start: date):
        processing.require(db, actor)
        return fiscal_accounts.trial_balance(db, start, end, year_start)

    @app.get("/api/accountant/accounts/{account_id}/ledger")
    def accountant_ledger(
        account_id: uuid.UUID,
        db: Db,
        actor: Actor,
        start: date,
        end: date,
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
    ):
        processing.require(db, actor)
        return fiscal_accounts.ledger(db, account_id, start, end, offset, limit)

    @app.get("/api/accountant/options")
    def accountant_options(db: Db, actor: Actor):
        processing.require(db, actor)
        return {
            "accounts": [
                {
                    "id": str(a.id),
                    "code": a.code,
                    "name": a.name,
                    "type": a.type,
                    "classification": (
                        db.get(BudgetAccount, a.id).kind if db.get(BudgetAccount, a.id) else None
                    ),
                }
                for a in db.scalars(
                    select(FiscalAccount)
                    .where(FiscalAccount.is_configured)
                    .order_by(FiscalAccount.code)
                )
            ]
        }

    @app.get("/api/accountant/requests")
    def accountant_requests(
        db: Db,
        actor: Actor,
        kind: Literal["REIMBURSEMENT", "TRANSFER"],
        offset: int = Query(0, ge=0),
        limit: int = Query(50, ge=1, le=100),
    ):
        processing.require(db, actor)
        query = (
            select(ReimbursementRequest)
            .join(
                approvals.RequestWorkflow,
                approvals.RequestWorkflow.reimbursement_id == ReimbursementRequest.id,
            )
            .where(
                ReimbursementRequest.request_kind == kind,
                approvals.phase_sql() == "IN_PROGRESS",
                ~select(AccountingQueue.id)
                .where(AccountingQueue.request_id == ReimbursementRequest.id)
                .exists(),
            )
        )
        return [
            reimbursement_service.view(db, settings, row)
            for row in db.scalars(
                query.order_by(ReimbursementRequest.created_at, ReimbursementRequest.id)
                .offset(offset)
                .limit(limit)
            )
        ]

    @app.get("/api/accountant/entries")
    def accountant_entry(db: Db, actor: Actor, number: str = Query(min_length=1, max_length=80)):
        processing.require(db, actor)
        entry = db.scalar(
            select(processing.JournalEntry).where(
                processing.JournalEntry.entry_num == number,
                processing.JournalEntry.status == "POSTED",
            )
        )
        if not entry:
            raise AuthError("posted_entries_required", 404)
        return {"id": str(entry.id), "entry_num": entry.entry_num}

    @app.get("/api/accountant/queue/count")
    def accountant_queue_count(db: Db, actor: Actor):
        processing.require(db, actor)
        from sqlalchemy import func

        return {
            "count": db.scalar(
                select(func.count())
                .select_from(AccountingQueue)
                .where(
                    ~select(RequestResolution.request_id)
                    .where(RequestResolution.request_id == AccountingQueue.request_id)
                    .exists()
                )
            )
        }

    @app.get("/api/accountant/queue")
    def accountant_queue(db: Db, actor: Actor):
        processing.require(db, actor)
        rows = list(
            db.scalars(
                select(AccountingQueue)
                .where(
                    ~select(RequestResolution.request_id)
                    .where(RequestResolution.request_id == AccountingQueue.request_id)
                    .exists()
                )
                .order_by(AccountingQueue.created_at)
            )
        )
        return {
            "count": len(rows),
            "items": [processing.queue_view(db, settings, row) for row in rows],
        }

    @app.post("/api/accountant/requests/{request_id}/preview")
    def accountant_preview(
        request_id: uuid.UUID, body: processing_input.Plan, db: Db, actor: Actor
    ):
        row = processing.active_request(db, actor, request_id)
        return processing.plan(db, settings, actor, row, body)

    @app.post("/api/accountant/requests/{request_id}/queue", status_code=201)
    def accountant_enqueue(
        request_id: uuid.UUID, body: processing_input.Plan, db: Db, actor: Actor
    ):
        row = processing.active_request(db, actor, request_id)
        queue = processing.enqueue(db, settings, actor, row, body)
        return processing.queue_view(db, settings, queue)

    @app.post("/api/accountant/requests/{request_id}/reject")
    def accountant_reject(
        request_id: uuid.UUID, body: processing_input.Rejection, db: Db, actor: Actor
    ):
        row = processing.active_request(db, actor, request_id)
        processing.reject(db, settings, actor, row, body)
        return {"ok": True}

    @app.post("/api/accountant/requests/{request_id}/manual")
    def accountant_manual(
        request_id: uuid.UUID, body: processing_input.Manual, db: Db, actor: Actor
    ):
        row = processing.active_request(db, actor, request_id)
        processing.manual(db, settings, actor, row, body)
        return {"ok": True}

    @app.post("/api/accountant/queue/{queue_id}/post")
    def accountant_post(
        queue_id: uuid.UUID, body: processing_input.Confirmation, db: Db, actor: Actor
    ):
        queue, row = processing.queued(db, actor, queue_id)
        processing.post_recognition(db, settings, actor, queue, row)
        return processing.queue_view(db, settings, queue)

    @app.post("/api/accountant/queue/{queue_id}/settle")
    def accountant_settle(
        queue_id: uuid.UUID, body: processing_input.Settlement, db: Db, actor: Actor
    ):
        queue, row = processing.queued(db, actor, queue_id)
        entry = processing.settle(db, settings, actor, queue, row, body)
        return {"entry_num": entry.entry_num}

    @app.post("/api/accountant/exports", status_code=201)
    def accountant_export(body: processing_input.Export, db: Db, actor: Actor):
        batch = processing.export_payments(db, settings, actor, body)
        return {
            "id": str(batch.id),
            "url": f"/api/accountant/exports/{batch.id}",
            "sha256": batch.sha256,
        }

    @app.get("/api/accountant/exports/{export_id}")
    def accountant_export_download(export_id: uuid.UUID, db: Db, actor: Actor):
        processing.require(db, actor)
        batch = db.get(PaymentExport, export_id)
        if not batch:
            raise AuthError("resource_not_found", 404)
        content = base64.b64decode(settings.decrypt(batch.content_encrypted), validate=True)
        if hashlib.sha256(content).hexdigest() != batch.sha256:
            raise AuthError("document_integrity_error", 409)
        service.audit(db, "payment_export_downloaded", actor, reference_id=batch.id)
        return Response(
            content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": f'attachment; filename="elixir-{batch.id}.txt"',
                "Content-Security-Policy": "sandbox; default-src 'none'",
            },
        )

    @app.get("/api/reimbursements/options")
    def reimbursement_options(actor: Actor):
        return {"currencies": CURRENCIES}

    @app.post("/api/reimbursements", status_code=201)
    def submit_reimbursement(
        request: Request,
        response: Response,
        db: Db,
        actor: Actor,
        data: Annotated[str, Form(max_length=32768)],
        document: Annotated[UploadFile | None, File()] = None,
    ):
        try:
            body = Submission.model_validate_json(data)
        except ValidationError as error:
            raise AuthError("invalid_request", 422) from error
        row, created = reimbursement_service.submit(db, settings, store, actor, body, document)
        response.status_code = 201 if created else 200
        return reimbursement_service.view(db, settings, row)

    @app.get("/api/reimbursements")
    def list_reimbursements(
        db: Db,
        actor: Actor,
        request_kind: Literal["REIMBURSEMENT", "TRANSFER"] = "REIMBURSEMENT",
        scope: str = Query(default="all", max_length=64),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
    ):
        query = select(ReimbursementRequest).where(
            ReimbursementRequest.request_kind == request_kind
        )
        if not reimbursement_service.can_account(db, actor):
            query = query.where(
                (ReimbursementRequest.requester_id == actor.id)
                | approvals.approver_clause(ReimbursementRequest, actor.id)
            )
        if scope == "general":
            query = query.where(ReimbursementRequest.project_id.is_(None))
        elif scope != "all":
            try:
                project_id = uuid.UUID(scope)
            except ValueError as error:
                raise AuthError("invalid_request", 422) from error
            query = query.where(ReimbursementRequest.project_id == project_id)
        return [
            reimbursement_service.view(db, settings, row)
            for row in db.scalars(
                query.order_by(ReimbursementRequest.created_at.desc(), ReimbursementRequest.id)
                .offset(offset)
                .limit(limit)
            )
        ]

    @app.get("/api/reimbursements/{request_id}")
    def reimbursement_details(request_id: uuid.UUID, request: Request, db: Db, actor: Actor):
        row = reimbursement_service.required_request(db, actor, request_id)
        service.audit(
            db,
            "transfer_accessed" if row.request_kind == "TRANSFER" else "reimbursement_accessed",
            request.state.real_user,
            db.get(User, row.requester_id),
            reference_id=row.id,
        )
        return reimbursement_service.view(db, settings, row, details=True)

    @app.get("/api/reimbursements/{request_id}/document")
    def reimbursement_document(request_id: uuid.UUID, request: Request, db: Db, actor: Actor):
        row = reimbursement_service.required_request(db, actor, request_id)
        if row.file_object_key is None:
            raise AuthError("attachment_not_found", 404)
        key, filename, digest, size = (
            row.file_object_key,
            row.file_name,
            row.file_sha256,
            row.file_size,
        )
        service.audit(
            db,
            "transfer_document_access"
            if row.request_kind == "TRANSFER"
            else "reimbursement_document_access",
            request.state.real_user,
            db.get(User, row.requester_id),
            reference_id=row.id,
        )
        db.commit()
        encrypted = store.get(key)
        if len(encrypted) > MAX_DOCUMENT_STORED_BYTES:
            raise AuthError("attachment_unavailable", 503)
        content = decode_document(settings, encrypted, digest, size)
        return Response(
            content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename=invoice.bin; filename*=UTF-8''"
                + quote(filename, safe=""),
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Frame-Options": "DENY",
            },
        )

    @app.post("/api/signature-requests", status_code=201)
    def submit_signature_request(
        response: Response,
        db: Db,
        actor: Actor,
        data: Annotated[str, Form(max_length=32768)],
        document: Annotated[UploadFile | None, File()] = None,
    ):
        try:
            body = SignatureSubmission.model_validate_json(data)
        except ValidationError as error:
            raise AuthError("invalid_request", 422) from error
        row, created = signature_service.submit(db, settings, store, actor, body, document)
        response.status_code = 201 if created else 200
        return signature_service.view(db, row)

    @app.get("/api/signature-requests")
    def list_signature_requests(
        db: Db,
        actor: Actor,
        scope: str = Query(default="all", max_length=64),
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
    ):
        query = select(SignatureRequest)
        if Role.ADMIN not in service.roles(db, actor.id):
            query = query.where(
                (SignatureRequest.requester_id == actor.id)
                | approvals.approver_clause(SignatureRequest, actor.id)
            )
        if scope == "general":
            query = query.where(SignatureRequest.project_id.is_(None))
        elif scope != "all":
            try:
                project_id = uuid.UUID(scope)
            except ValueError as error:
                raise AuthError("invalid_request", 422) from error
            query = query.where(SignatureRequest.project_id == project_id)
        return [
            signature_service.view(db, row)
            for row in db.scalars(
                query.order_by(SignatureRequest.created_at.desc(), SignatureRequest.id)
                .offset(offset)
                .limit(limit)
            )
        ]

    @app.get("/api/signature-requests/{request_id}")
    def signature_request_details(request_id: uuid.UUID, request: Request, db: Db, actor: Actor):
        row = signature_service.required_request(db, actor, request_id)
        service.audit(
            db,
            "signature_request_accessed",
            request.state.real_user,
            db.get(User, row.requester_id),
            reference_id=row.id,
        )
        return signature_service.view(db, row, details=True)

    @app.get("/api/signature-requests/{request_id}/document")
    def signature_request_document(request_id: uuid.UUID, request: Request, db: Db, actor: Actor):
        row = signature_service.required_request(db, actor, request_id)
        key, filename, digest, size = (
            row.file_object_key,
            row.file_name,
            row.file_sha256,
            row.file_size,
        )
        service.audit(
            db,
            "signature_document_accessed",
            request.state.real_user,
            db.get(User, row.requester_id),
            reference_id=row.id,
        )
        db.commit()
        encrypted = store.get(key)
        if len(encrypted) > MAX_DOCUMENT_STORED_BYTES:
            raise AuthError("attachment_unavailable", 503)
        content = decode_document(settings, encrypted, digest, size)
        return Response(
            content,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": "attachment; filename=document.bin; filename*=UTF-8''"
                + quote(filename, safe=""),
                "Content-Security-Policy": "default-src 'none'; sandbox",
                "X-Frame-Options": "DENY",
            },
        )

    @app.get("/api/messages/unread")
    def message_unread_count(db: Db, actor: Actor):
        return {"unread_count": request_inbox.unread_count(db, actor)}

    @app.get("/api/messages")
    def messages_inbox(
        request: Request,
        db: Db,
        actor: Actor,
        unread_only: bool = False,
        offset: int = Query(default=0, ge=0),
        limit: int = Query(default=50, ge=1, le=100),
    ):
        service.audit(db, "request_inbox_accessed", request.state.real_user, actor)
        return request_inbox.threads(db, settings, actor, unread_only, offset, limit)

    def register_request_updates(prefix, required_request):
        @app.get(prefix + "/{request_id}/messages")
        def request_messages(
            request_id: uuid.UUID,
            request: Request,
            db: Db,
            actor: Actor,
            offset: int = Query(default=0, ge=0),
            limit: int = Query(default=50, ge=1, le=100),
        ):
            row = required_request(db, actor, request_id)
            service.audit(
                db,
                "request_messages_accessed",
                request.state.real_user,
                db.get(User, row.requester_id),
                reference_id=row.id,
            )
            return request_update_service.timeline(db, settings, row, actor, offset, limit)

        @app.post(prefix + "/{request_id}/approval", status_code=201)
        def decide_request(
            request_id: uuid.UUID, body: ApprovalInput, response: Response, db: Db, actor: Actor
        ):
            row = required_request(db, actor, request_id)
            decision, created = approvals.decide(db, settings, actor, row, body)
            response.status_code = 201 if created else 200
            return {
                "id": str(decision.id),
                "decision": decision.decision,
                "workflow": approvals.describe(db, actor, row),
            }

        @app.post(prefix + "/{request_id}/read")
        def read_request_messages(request_id: uuid.UUID, body: ReadEvents, db: Db, actor: Actor):
            row = required_request(db, actor, request_id)
            request_inbox.mark_read(db, actor, row, body.event_ids)
            service.audit(db, "request_messages_read", actor, reference_id=row.id)
            return {"ok": True}

        @app.post(prefix + "/{request_id}/messages", status_code=201)
        def reply_to_request(
            request_id: uuid.UUID,
            body: Reply,
            response: Response,
            db: Db,
            actor: Actor,
        ):
            row = required_request(db, actor, request_id)
            event, created = request_update_service.append(db, settings, row, actor, body)
            response.status_code = 201 if created else 200
            return request_update_service.event_view(db, settings, event)

        @app.post(prefix + "/{request_id}/status", status_code=201)
        def change_request_status(
            request_id: uuid.UUID,
            body: StatusChange,
            response: Response,
            db: Db,
            actor: Actor,
        ):
            row = required_request(db, actor, request_id)
            event, created = request_update_service.append(db, settings, row, actor, body)
            response.status_code = 201 if created else 200
            return request_update_service.event_view(db, settings, event)

    register_request_updates("/api/reimbursements", reimbursement_service.required_request)
    register_request_updates("/api/signature-requests", signature_service.required_request)

    @app.get("/api/admin/audit")
    def audit_history(db: Db, actor: Admin):
        return [
            {
                "id": str(item.id),
                "event": item.event,
                "reference_id": str(item.reference_id) if item.reference_id else None,
                "actor_id": item.actor_id,
                "target_id": item.target_id,
                "created_at": item.created_at,
            }
            for item in db.scalars(
                select(AuthAudit).order_by(AuthAudit.created_at.desc()).limit(200)
            )
        ]

    return app
