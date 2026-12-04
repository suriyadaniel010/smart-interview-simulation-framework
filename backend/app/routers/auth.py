import ipaddress
from fastapi import APIRouter, Depends, HTTPException, status, Request, Response
from sqlalchemy.orm import Session
from sqlalchemy.exc import IntegrityError

from app.database import get_db
from app import models, schemas
from app.security import hash_password, verify_password, create_access_token, get_current_user, AUTH_COOKIE_NAME
from app.authz import is_admin_email
from app.config import settings
from app.rate_limit import limiter

router = APIRouter(prefix="/api/auth", tags=["auth"])


def _set_auth_cookie(response: Response, token: str, expires_minutes: int) -> None:
    """Set the candidate session as an httpOnly cookie.

    The token is ALSO still returned in the JSON body (below) for backward
    compatibility, but the frontend no longer reads it out of that body into
    localStorage -- the cookie is what actually authenticates subsequent
    requests, so it can't be read or exfiltrated by injected/XSS'd JS.
    """
    response.set_cookie(
        key=AUTH_COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=settings.COOKIE_SECURE,
        max_age=expires_minutes * 60,
        path="/",
    )


def _user_out(user: models.User) -> schemas.UserOut:
    """Return the authenticated user with an authoritative server-side role flag."""
    return schemas.UserOut(
        id=str(user.id),
        full_name=user.full_name,
        email=user.email,
        college=user.college,
        branch=user.branch,
        is_admin=is_admin_email(user.email),
    )


@router.post("/register", response_model=schemas.TokenResponse, status_code=status.HTTP_201_CREATED)
@limiter.limit("5/minute")
def register(request: Request, payload: schemas.UserRegister, response: Response, db: Session = Depends(get_db)):
    existing = db.query(models.User).filter(models.User.email == payload.email).first()
    if existing:
        raise HTTPException(status_code=400, detail="An account with this email already exists")

    user = models.User(
        full_name=payload.full_name,
        email=payload.email,
        hashed_password=hash_password(payload.password),
        college=payload.college,
        branch=payload.branch,
    )
    db.add(user)
    db.commit()
    db.refresh(user)

    token = create_access_token(subject=user.id)
    _set_auth_cookie(response, token, settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return schemas.TokenResponse(access_token=token, user=_user_out(user))


@router.post("/login", response_model=schemas.TokenResponse)
@limiter.limit("10/minute")
def login(request: Request, payload: schemas.UserLogin, response: Response, db: Session = Depends(get_db)):
    user = db.query(models.User).filter(models.User.email == payload.email).first()
    if not user or not verify_password(payload.password, user.hashed_password):
        raise HTTPException(status_code=401, detail="Incorrect email or password")

    token = create_access_token(subject=user.id)
    _set_auth_cookie(response, token, settings.ACCESS_TOKEN_EXPIRE_MINUTES)
    return schemas.TokenResponse(access_token=token, user=_user_out(user))


@router.get("/me", response_model=schemas.UserOut)
def me(current_user: models.User = Depends(get_current_user)):
    return _user_out(current_user)


@router.post("/logout")
def logout(response: Response):
    response.delete_cookie(key=AUTH_COOKIE_NAME, path="/")
    return {"logged_out": True}


@router.post("/claim-invitation/{schedule_token}", response_model=schemas.GuestClaimResponse)
@limiter.limit("10/minute")
def claim_invitation(request: Request, schedule_token: str, response: Response, db: Session = Depends(get_db)):
    """Passwordless candidate access using a single-use-style signed invitation token.

    The schedule token is long, random and time-bound by the interview window. It
    creates (or reuses) the candidate identity and returns a normal JWT so the
    rest of the platform keeps the same authorization guarantees.
    """
    schedule = db.query(models.InterviewSchedule).filter(models.InterviewSchedule.secure_token == schedule_token).first()
    if not schedule:
        raise HTTPException(status_code=404, detail="Invalid interview invitation")
    if schedule.status in {"cancelled", "expired"}:
        raise HTTPException(status_code=410, detail="This interview invitation is no longer active")
    user = db.query(models.User).filter(models.User.email == schedule.candidate_email.lower()).first()
    if not user:
        import secrets
        user = models.User(
            full_name=schedule.candidate_name,
            email=schedule.candidate_email.lower(),
            hashed_password=hash_password(secrets.token_urlsafe(32)),
            college=None,
            branch=None,
        )
        db.add(user); db.commit(); db.refresh(user)
    expires_minutes = max(30, schedule.duration_minutes + 45)
    token = create_access_token(subject=user.id, expires_minutes=expires_minutes)
    _set_auth_cookie(response, token, expires_minutes)
    return schemas.GuestClaimResponse(
        access_token=token,
        user=_user_out(user),
        schedule_token=schedule.secure_token,
        scheduled_start=schedule.scheduled_start,
        duration_minutes=schedule.duration_minutes,
    )


@router.post("/local-admin", response_model=schemas.TokenResponse)
@limiter.limit("20/minute")
def local_admin(request: Request, db: Session = Depends(get_db)):
    """Local-demo convenience: /admin can open directly without showing candidate login.
    Disabled by DEMO_ADMIN_AUTO_LOGIN=false. Restricted to loopback requests.
    """
    if not settings.DEMO_ADMIN_AUTO_LOGIN:
        raise HTTPException(status_code=403, detail="Automatic local recruiter login is disabled")
    host = (request.client.host if request.client else "")
    try:
        addr = ipaddress.ip_address(host)
        local_demo_host = addr.is_loopback or addr.is_private
    except ValueError:
        local_demo_host = host == "localhost"
    if not local_demo_host:
        raise HTTPException(status_code=403, detail="Local recruiter login is only available on the demo host")
    email = settings.admin_email_list[0] if settings.admin_email_list else "recruiter@local.demo"
    user = db.query(models.User).filter(models.User.email == email).first()
    if not user:
        user = models.User(full_name=settings.DEMO_ADMIN_NAME, email=email, hashed_password=hash_password(settings.JWT_SECRET_KEY + "::local-admin"))
        db.add(user)
        try:
            db.commit()
        except IntegrityError:
            # Two /admin page loads can both see "no user yet" and both try
            # to create it (React re-renders/dev double-effects trigger this
            # reliably right after a fresh `docker compose down -v`). The
            # loser used to blow up with an unhandled 500 instead of just
            # using the row the winner already created.
            db.rollback()
            user = db.query(models.User).filter(models.User.email == email).first()
        else:
            db.refresh(user)
    return schemas.TokenResponse(access_token=create_access_token(subject=user.id), user=_user_out(user))
