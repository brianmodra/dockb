"""Auth flow routes: the login URL, password sign-in, and the loopback callback.

``GET /api/auth/login?provider=google`` returns the provider's consent URL.
``GET /callback`` is the loopback redirect target the provider sends the code to;
it completes the login and sets the HttpOnly session cookie, then renders a small
HTML success or error page for the browser tab. See ``README_auth.md`` §6.

``POST /api/auth/login/password`` signs in with a username and password, and
``POST /api/auth/change-password`` replaces one after proving the current one.
Argon2 runs at ~46 MiB and ~80 ms, so both run in threads of their own rather than on
the event loop. See ``README_auth.md`` §7.
"""

# pylint: disable=invalid-name,missing-function-docstring,global-statement

from __future__ import annotations

import asyncio
import html
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
from typing import Any, TypeVar

from fastapi import APIRouter, BackgroundTasks, Depends, HTTPException, Query, Request, Response
from fastapi.responses import HTMLResponse
from starlette.concurrency import run_in_threadpool

from dockb.controllers.schemas.auth import (
    ChangePasswordRequest,
    PasswordLoginRequest,
    PasswordResetConfirmRequest,
    PasswordResetRequest,
    StatusResponse,
    TwoFactorConfirmRequest,
    TwoFactorDisableRequest,
    TwoFactorEnrollRequest,
    TwoFactorVerifyRequest,
)
from dockb.infrastructure.accounts.common import AccountError
from dockb.infrastructure.email.service import EmailDeliveryError, EmailUnavailableError
from dockb.passwords import MAX_SIMULTANEOUS_HASHES, PasswordPolicyError
from dockb.services.auth_service import (
    InvalidLoginStateError,
    InvalidResetTokenError,
    InvalidTwoFactorError,
    LoginFailedError,
    PasswordUnchangedError,
    RateLimitedError,
    SessionCookie,
    TooManyWrongCodesError,
    TwoFactorAlreadyEnabledError,
    UnknownProviderError,
)

router = APIRouter(tags=["auth"])
logger = logging.getLogger(__name__)

_Result = TypeVar("_Result")

# More threads than MAX_SIMULTANEOUS_HASHES, because a sign-in that emails a code holds its
# thread while the mail server answers.
_password_threads = ThreadPoolExecutor(max_workers=2 * MAX_SIMULTANEOUS_HASHES, thread_name_prefix="password")

_auth_service: Any = None

_SESSION_COOKIE = "dockb_session"

_PAGE_CSS = """
body { font-family: system-ui, sans-serif; background: #f6f6f4; color: #222; margin: 0;
       display: flex; align-items: center; justify-content: center; height: 100vh; }
.card { background: #fff; padding: 2rem 2.5rem; border-radius: 12px;
        box-shadow: 0 1px 4px rgba(0,0,0,.12); text-align: center; max-width: 32rem; }
"""

_SUCCESS_PAGE = f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Signed in</title><style>{_PAGE_CSS}</style></head>
<body><div class="card"><h2>You're signed in</h2><p>Close this tab and return to DockB.</p></div></body></html>"""


def _error_page(message: str) -> str:
    """Render the error page, escaping *message* (browser-controlled text)."""
    safe_message = html.escape(message)
    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Sign-in failed</title><style>{_PAGE_CSS}</style></head>
<body><div class="card"><h2>Sign-in failed</h2><p>{safe_message}</p></div></body></html>"""


def get_auth_service() -> Any:
    return _auth_service


def set_auth_service(service: Any) -> None:
    global _auth_service  # noqa: PLW0603
    _auth_service = service


def _set_session_cookie(response: Response, cookie: SessionCookie) -> None:
    """Attach the session cookie, shared by both ways in.

    ``HttpOnly`` keeps it away from the editor's JavaScript, and it is scoped to
    ``/api`` so it is sent to the routes that authenticate it and withheld from
    everything else the server serves, including ``/callback`` and the docs.

    ``SameSite=Strict`` closes the form-post CSRF hole for password sign-in, where
    there is no ``state`` or PKCE to protect the request. The OAuth callback is a
    top-level navigation to a loopback URL on this same origin, so it is still
    sent; and the editor is served same-origin from ``/editor/`` rather than from
    ``file://``, which is what lets a same-site cookie reach the manuscript routes
    at all.

    ``Secure`` keeps the cookie off any plain-http connection that is not this machine.
    Browsers treat ``http://localhost`` and ``http://127.0.0.1`` as secure origins and
    still send it there, so the local editor works; a deployment reached over a network
    must serve https.
    """
    response.set_cookie(
        _SESSION_COOKIE, cookie.token, max_age=cookie.expires_in, httponly=True, secure=True, samesite="strict", path="/api"
    )


def _caller_ip(request: Request) -> str:
    """The address used to throttle a sign-in, and nothing else.

    The connection's own peer, unless ``DOCKB_TRUSTED_PROXIES`` names that peer, in which
    case uvicorn has already replaced it with the address the proxy forwarded. This never
    reads ``X-Forwarded-For`` itself, because a caller can write anything there and would
    get a fresh throttle allowance for each invented address.
    """
    return request.client.host if request.client is not None else ""


async def _run_password_check(check: Callable[..., _Result], *args: Any, **kwargs: Any) -> _Result:
    """Run *check*, which hashes a password, in the threads kept for that.

    Argon2id is slow on purpose, so it may not run on the event loop. Callers beyond the
    limit wait without holding a thread, which leaves the shared pool to every other route.
    """
    return await asyncio.get_running_loop().run_in_executor(_password_threads, partial(check, *args, **kwargs))


def _too_many_attempts(exc: RateLimitedError) -> HTTPException:
    """A 429 carrying ``Retry-After``, so a client can back off without parsing the body.

    The wait is measured so that waiting this long is enough to be let through.
    """
    return HTTPException(
        status_code=429,
        detail="too_many_attempts",
        headers={"Retry-After": str(max(1, int(exc.retry_after + 0.999)))},
    )


def _too_many_requests(exc: RateLimitedError) -> HTTPException:
    """The 429 for a request that would send an email too soon after earlier ones."""
    return HTTPException(
        status_code=429,
        detail="too_many_requests",
        headers={"Retry-After": str(max(1, int(exc.retry_after + 0.999)))},
    )


@router.get("/api/auth/login")
def auth_login(
    provider: str = Query(..., description="OAuth provider name, e.g. google or github"),
    svc: Any = Depends(get_auth_service),
) -> dict[str, str]:
    if svc is None:
        raise HTTPException(status_code=503, detail="auth_service_unavailable")
    try:
        authorization_url = svc.begin_login(provider)
    except UnknownProviderError as exc:
        raise HTTPException(status_code=400, detail=f"unsupported_provider: {exc}") from exc
    return {"authorization_url": authorization_url}


@router.get("/api/auth/config")
def auth_config(
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """Describe the available ways in, so the editor can render a password form.

    ``login_required`` is constant: no configuration makes this false, because there is
    no way to reach the API without signing in. A service that is not wired yet still
    answers true, so the editor shows its gate rather than opening onto a login it cannot
    complete.
    """
    if svc is None:
        return {"login_required": True, "providers": []}
    return {"login_required": svc.requires_login, "providers": svc.providers}


@router.get("/callback")
def auth_callback(
    code: str = Query(""),
    state: str = Query(""),
    error: str | None = Query(None),
    svc: Any = Depends(get_auth_service),
) -> HTMLResponse:
    if svc is None:
        return HTMLResponse(_error_page("The backend is not ready. Try again shortly."), status_code=503)
    if error:
        return HTMLResponse(_error_page(f"The provider reported a problem: {error}"))
    try:
        sign_in = svc.complete_login(state=state, code=code)
    except InvalidLoginStateError as exc:
        return HTMLResponse(_error_page(f"Sign-in could not be completed ({exc}). Please try again."))
    except LoginFailedError:
        return HTMLResponse(_error_page("This account cannot sign in."))
    except AccountError as exc:
        return HTMLResponse(_error_page(f"Sign-in could not be completed: {exc}."))
    response = HTMLResponse(_SUCCESS_PAGE)
    _set_session_cookie(response, sign_in.cookie)
    return response


def get_authenticated_user(request: Request, svc: Any = Depends(get_auth_service)) -> str:
    """Resolve the caller from the session cookie, or answer 401.

    Authentication only. The auth router's own routes use this, so that a caller who
    must change their password can still reach the routes that let them do that.
    Every other gated route goes through ``get_current_user``, which adds the
    must-change refusal on top.
    """
    if svc is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    token = request.cookies.get(_SESSION_COOKIE, "")
    user_id: str | None = svc.resolve_cookie(token)
    if user_id is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return user_id


def get_current_user(
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> str:
    """Resolve the caller, refusing one who must change their password first.

    A login on a temporary password mints a real session, so without this the gate
    would let that session reach every manuscript route and the temporary password
    would keep working indefinitely. A flag shown but not enforced is not a control.
    It lives here because this is the dependency the manuscript routers are all
    registered with, so one place covers every route rather than each router having
    to remember. See ``README_auth.md`` §7.
    """
    if svc is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    if svc.requires_password_change(user_id):
        raise HTTPException(status_code=403, detail="password_change_required")
    return user_id


def get_current_admin(
    user_id: str = Depends(get_current_user),
    svc: Any = Depends(get_auth_service),
) -> str:
    """Resolve the caller, refusing one who is not an administrator.

    The role is read from the account on every request, so revoking it stops a live session at once.
    """
    if not svc.is_admin(user_id):
        raise HTTPException(status_code=403, detail="admin_required")
    return user_id


def get_owner(
    user: str = Depends(get_current_user),
    svc: Any = Depends(get_auth_service),
) -> str:
    """Resolve the signed-in account to the id that owns documents in the graph.

    The session carries the username, because that is the identity the sessions,
    cookies and app state key on — but a username is mutable provider data, and the
    graph and the document tree are keyed by the account id, which never moves. A
    document scoped by username would read as absent the day the account was
    renamed, so every route that reads or writes a manuscript scopes itself through
    this dependency rather than through the session identity directly.
    """
    account = svc.get_user(user) if svc is not None else None
    if account is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return str(account["id"])


@router.get("/api/auth/me")
def auth_me(
    request: Request,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """The signed-in caller's profile, and whether a password change is pending.

    Reachable while a change is pending, because the editor needs both answers to
    render the change-password screen at all. It reads only the account row, so it
    is not a way to the data: every route that serves a manuscript is still closed.
    """
    profile = svc.get_user(user_id)
    if profile is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    method = svc.two_factor_method(user_id)
    return {
        "user": {
            "id": profile["id"],
            "username": profile["username"],
            # A provider account may have no address, and the store keeps that as
            # NULL so the unique email constraint does not collide two of them. The
            # wire format stays a plain string, which is what the editor's
            # UserProfile declares, so the empty string is substituted here.
            "email": profile["email"] or "",
            "display_name": profile["display_name"],
            "avatar_url": profile["avatar_url"],
        },
        "password_change_required": svc.requires_password_change(user_id),
        "two_factor_enabled": method is not None,
        "two_factor_method": method,
        "is_admin": svc.is_admin(user_id),
        "session_expires_in": svc.session_expires_in(request.cookies.get(_SESSION_COOKIE, "")),
    }


def _profile_for(user_id: str, svc: Any) -> dict[str, Any]:
    """The profile block a password sign-in returns alongside its cookie."""
    profile = svc.get_user(user_id)
    if profile is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    return {
        "id": profile["id"],
        "username": profile["username"],
        "email": profile["email"] or "",
        "display_name": profile["display_name"],
        "avatar_url": profile["avatar_url"],
    }


def _sign_in_response(user_id: str, cookie: SessionCookie, svc: Any) -> dict[str, Any]:
    """The common body returned once an account has a live session."""
    method = svc.two_factor_method(user_id)
    return {
        "user": _profile_for(user_id, svc),
        "password_change_required": svc.requires_password_change(user_id),
        "two_factor_enabled": method is not None,
        "two_factor_method": method,
        "is_admin": svc.is_admin(user_id),
        "session_expires_in": cookie.expires_in,
    }


@router.post("/api/auth/refresh")
def auth_refresh(
    request: Request,
    response: Response,
    _user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> dict[str, int]:
    """Replace the caller's cookie with a fresh one for the same sign-in.

    The editor calls this while the writer is active near the end of the cookie's life,
    so a session stays open while it is used and ends an hour after it stops being used.
    """
    cookie = svc.refresh_cookie(request.cookies.get(_SESSION_COOKIE, ""))
    if cookie is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    _set_session_cookie(response, cookie)
    return {"session_expires_in": cookie.expires_in}


@router.post("/api/auth/login/password")
async def auth_login_password(
    body: PasswordLoginRequest,
    request: Request,
    response: Response,
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """Sign in with a username and password, and set the session cookie."""
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        result = await _run_password_check(
            svc.login_with_password,
            body.username,
            body.password,
            client_ip=_caller_ip(request),
        )
    except RateLimitedError as exc:
        raise _too_many_attempts(exc) from exc
    except LoginFailedError as exc:
        raise HTTPException(status_code=401, detail="invalid_username_or_password") from exc
    if result.requires_two_factor:
        return {
            "two_factor_required": True,
            "challenge": result.challenge,
            "method": result.method,
            "two_factor_enabled": True,
            "two_factor_method": result.method,
        }
    _set_session_cookie(response, result.cookie)
    return _sign_in_response(result.username, result.cookie, svc)


@router.post("/api/auth/change-password")
async def auth_change_password(
    body: ChangePasswordRequest,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """Replace the caller's password, having first proved the one in force.

    ``current_password`` is required even though the session already names the
    account: on a temporary password — which is exactly the case this route exists
    to serve — the session proves nothing the account holder chose.

    A successful change ends the session it arrived on. Setting the password stamps
    ``credentials_changed_at``, and ``resolve_cookie`` refuses any session older
    than that stamp, so the cookie this request carried stops working. The response
    says so, and the editor presents the sign-in gate again.
    """
    if svc is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    try:
        await _run_password_check(svc.change_password, user_id, body.current_password, body.new_password)
    except LoginFailedError as exc:
        raise HTTPException(status_code=401, detail="invalid_username_or_password") from exc
    except PasswordUnchangedError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except PasswordPolicyError as exc:
        # The policy messages describe the rule and never quote the value, so this
        # is safe to show the person who is choosing the password.
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"status": "ok", "signed_out": True}


@router.post("/api/auth/logout")
def auth_logout(
    request: Request,
    response: Response,
    _user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> dict[str, str]:
    """End the sign-in this cookie carries and clear the cookie.

    Only this device is signed out; the user's other devices keep their own sign-ins.
    Reachable while a password change is pending: refusing it would trap a user who
    signed in on someone else's temporary password, with no way back to the gate.
    """
    if svc is None:
        raise HTTPException(status_code=401, detail="not_authenticated")
    svc.sign_out(request.cookies.get(_SESSION_COOKIE, ""))
    response.delete_cookie(_SESSION_COOKIE, path="/api")
    return {"status": "ok"}


def _send_password_reset(svc: Any, email: str) -> None:
    try:
        svc.request_password_reset(email)
    except (EmailUnavailableError, EmailDeliveryError) as exc:
        logger.warning("password reset email could not be sent: %s", exc)


@router.post("/api/auth/password-reset/request", status_code=202)
async def auth_request_password_reset(
    body: PasswordResetRequest,
    request: Request,
    tasks: BackgroundTasks,
    svc: Any = Depends(get_auth_service),
) -> StatusResponse:
    """Accept a reset request and mail the link after answering."""
    if svc is None or not svc.email_available:
        raise HTTPException(status_code=503, detail="email_unavailable")
    try:
        svc.limit_email_request(body.email, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_requests(exc) from exc
    tasks.add_task(_send_password_reset, svc, body.email)
    return StatusResponse(status="accepted")


@router.post("/api/auth/password-reset/confirm")
async def auth_confirm_password_reset(
    body: PasswordResetConfirmRequest,
    request: Request,
    svc: Any = Depends(get_auth_service),
) -> StatusResponse:
    """Replace the password named by a reset token."""
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        await _run_password_check(svc.reset_password, body.token, body.new_password, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_attempts(exc) from exc
    except InvalidResetTokenError as exc:
        raise HTTPException(status_code=400, detail="invalid_reset_token") from exc
    except PasswordPolicyError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return StatusResponse()


@router.post("/api/auth/2fa/enroll")
async def auth_begin_two_factor_enrollment(
    body: TwoFactorEnrollRequest,
    request: Request,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """Start enrolling the signed-in account in one 2FA method."""
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        enrollment = await run_in_threadpool(svc.begin_two_factor_enrollment, user_id, body.method, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_requests(exc) from exc
    except TwoFactorAlreadyEnabledError as exc:
        raise HTTPException(status_code=409, detail="two_factor_already_enabled") from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="unsupported_two_factor_method") from exc
    except EmailUnavailableError as exc:
        raise HTTPException(status_code=503, detail="email_unavailable") from exc
    except EmailDeliveryError as exc:
        raise HTTPException(status_code=503, detail="email_delivery_failed") from exc
    return {
        "method": enrollment.method,
        "secret": enrollment.secret,
        "provisioning_uri": enrollment.provisioning_uri,
    }


@router.post("/api/auth/2fa/confirm")
async def auth_confirm_two_factor_enrollment(
    body: TwoFactorConfirmRequest,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> StatusResponse:
    """Enable a pending 2FA method once its code checks out."""
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        await run_in_threadpool(svc.confirm_two_factor_enrollment, user_id, body.method, body.code)
    except TwoFactorAlreadyEnabledError as exc:
        raise HTTPException(status_code=409, detail="two_factor_already_enabled") from exc
    except InvalidTwoFactorError as exc:
        raise HTTPException(status_code=400, detail="invalid_two_factor_code") from exc
    return StatusResponse()


@router.post("/api/auth/2fa/disable")
async def auth_disable_two_factor(
    body: TwoFactorDisableRequest,
    request: Request,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> StatusResponse:
    """Remove the signed-in account's 2FA once a current code checks out.

    A session alone is not enough, so a stolen session cannot strip the second factor.
    """
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        await run_in_threadpool(svc.disable_two_factor, user_id, body.code, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_attempts(exc) from exc
    except InvalidTwoFactorError as exc:
        raise HTTPException(status_code=400, detail="invalid_two_factor_code") from exc
    return StatusResponse()


@router.post("/api/auth/2fa/resend")
async def auth_resend_email_otp(
    request: Request,
    user_id: str = Depends(get_authenticated_user),
    svc: Any = Depends(get_auth_service),
) -> StatusResponse:
    """Send a fresh email OTP to the signed-in account."""
    if svc is None or not svc.email_available:
        raise HTTPException(status_code=503, detail="email_unavailable")
    try:
        await run_in_threadpool(svc.resend_email_otp, user_id, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_requests(exc) from exc
    except EmailUnavailableError as exc:
        raise HTTPException(status_code=503, detail="email_unavailable") from exc
    except EmailDeliveryError as exc:
        raise HTTPException(status_code=503, detail="email_delivery_failed") from exc
    return StatusResponse()


@router.post("/api/auth/2fa/verify")
async def auth_verify_two_factor(
    body: TwoFactorVerifyRequest,
    request: Request,
    response: Response,
    svc: Any = Depends(get_auth_service),
) -> dict[str, Any]:
    """Complete a password sign-in challenge and set the session cookie."""
    if svc is None:
        raise HTTPException(status_code=503, detail="backend_not_ready")
    try:
        sign_in = await run_in_threadpool(svc.complete_two_factor_login, body.challenge, body.code, client_ip=_caller_ip(request))
    except RateLimitedError as exc:
        raise _too_many_attempts(exc) from exc
    except TooManyWrongCodesError as exc:
        raise HTTPException(status_code=400, detail="too_many_wrong_codes") from exc
    except InvalidTwoFactorError as exc:
        raise HTTPException(status_code=400, detail="invalid_two_factor_code") from exc
    _set_session_cookie(response, sign_in.cookie)
    return _sign_in_response(sign_in.username, sign_in.cookie, svc)
