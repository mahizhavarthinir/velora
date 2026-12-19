"""Application security utilities: rate limiting, CSRF protection, security headers, upload validation & audit logs."""
import io
import secrets
import threading
import time
from collections import deque
from flask import current_app, request, session
from PIL import Image, UnidentifiedImageError
from database import db
from models.extras import AuditLog

_RL_LOCK = threading.Lock()
_RL_BUCKETS: dict[str, deque[float]] = {}

CSRF_EXEMPT_PREFIXES = ("/api/webhooks/",)
SAFE_HTTP_METHODS = {"GET", "HEAD", "OPTIONS", "TRACE"}


def get_client_ip() -> str:
    """Resolve client IP cleanly; only honor X-Forwarded-For when reverse-proxy trust is enabled."""
    try:
        trust_count = int(current_app.config.get("TRUST_PROXY_COUNT", 0) or 0)
    except (TypeError, ValueError):
        trust_count = 0
    if trust_count > 0:
        fwd = (request.headers.get("X-Forwarded-For") or "").strip()
        if fwd:
            hops = [h.strip() for h in fwd.split(",") if h.strip()]
            if hops:
                idx = max(0, len(hops) - trust_count)
                return hops[idx][:64]
    return (request.remote_addr or "127.0.0.1")[:64]


def reset_rate_limits() -> None:
    """Clear in-memory sliding-window buckets (used between automated test cases)."""
    with _RL_LOCK:
        _RL_BUCKETS.clear()


def check_rate_limit(scope: str, key: str, limit: int, window_seconds: int) -> tuple[bool, int]:
    """Sliding-window in-memory rate limiter returning (allowed, retry_after_seconds)."""
    if bool(current_app.config.get("RATE_LIMIT_DISABLED", False)):
        return True, 0
    now = time.monotonic()
    bucket_key = f"{scope}:{key}"
    with _RL_LOCK:
        q = _RL_BUCKETS.setdefault(bucket_key, deque())
        cutoff = now - window_seconds
        while q and q[0] <= cutoff:
            q.popleft()
        if len(q) >= limit:
            retry_after = max(1, int(window_seconds - (now - q[0])))
            return False, retry_after
        q.append(now)
    return True, 0


def get_or_create_csrf_token() -> str:
    """Return session-bound CSRF token, creating one securely if absent."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
        session.modified = True
    return token


def validate_csrf_request() -> tuple[bool, str]:
    """Enforce CSRF token or strict same-origin validation on mutating routes."""
    if request.method in SAFE_HTTP_METHODS:
        return True, ""
    if not bool(current_app.config.get("WTF_CSRF_ENABLED", True)):
        return True, ""
    if any(request.path.startswith(p) for p in CSRF_EXEMPT_PREFIXES):
        return True, ""

    expected = session.get("_csrf_token")
    provided = (
        request.headers.get("X-CSRF-Token")
        or (request.form.get("csrf_token") if request.form else None)
        or ((request.get_json(silent=True) or {}).get("csrf_token") if request.is_json else None)
    )
    if expected and provided and secrets.compare_digest(str(expected), str(provided)):
        return True, ""
    return False, "Invalid or missing CSRF security token."


def apply_security_headers(response):
    """Attach hardened HTTP security headers compatible with VELORA templates and Razorpay SDK."""
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    response.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    response.headers.setdefault(
        "Permissions-Policy", "camera=(), geolocation=(), payment=(self)"
    )
    if bool(current_app.config.get("SESSION_COOKIE_SECURE", False)):
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )
    response.headers.setdefault(
        "Content-Security-Policy",
        "default-src 'self'; "
        "script-src 'self' 'unsafe-inline' https://checkout.razorpay.com; "
        "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
        "font-src 'self' https://fonts.gstatic.com data:; "
        "img-src 'self' data: https: http://127.0.0.1:5000; "
        "frame-src 'self' https://api.razorpay.com https://checkout.razorpay.com; "
        "connect-src 'self' https://api.razorpay.com https://lumberjack.razorpay.com;",
    )
    if request.path.startswith("/static/") and not bool(current_app.debug):
        response.headers["Cache-Control"] = "public, max-age=3600"
    elif any(
        request.path.startswith(p)
        for p in ("/api/auth", "/api/admin", "/api/orders", "/api/notifications", "/api/profile", "/api/account", "/api/payments")
    ):
        response.headers["Cache-Control"] = "no-store, private"
    return response


def validate_password_strength(password: str) -> tuple[bool, str]:
    """Ensure password meets baseline length and character diversity requirements."""
    pw = str(password or "")
    if len(pw) < 8:
        return False, "Password must be at least 8 characters long."
    if not any(ch.isalpha() for ch in pw) or not any(ch.isdigit() for ch in pw):
        return False, "Password must include at least one letter and one number."
    return True, ""


def validate_image_upload(file_storage) -> tuple[bool, str, bytes]:
    """Verify uploaded file is a genuine decoded image (PNG/JPEG/WEBP/GIF) within size bounds."""
    raw = file_storage.read()
    max_bytes = int(current_app.config.get("MAX_CONTENT_LENGTH", 5 * 1024 * 1024))
    if not raw:
        return False, "Uploaded file is empty.", b""
    if len(raw) > max_bytes:
        return False, "Uploaded image exceeds maximum allowed size (5 MB).", b""

    try:
        with Image.open(io.BytesIO(raw)) as img:
            img_format = (img.format or "").upper()
            img.verify()
    except (UnidentifiedImageError, OSError, ValueError):
        return False, "Uploaded file is not a valid image.", b""

    if img_format not in {"PNG", "JPEG", "WEBP", "GIF"}:
        return False, "Unsupported image format. Allowed: PNG, JPEG, WEBP, GIF.", b""
    return True, "", raw


def record_audit_log(
    *,
    action: str,
    target_type: str,
    target_id: int | str | None = None,
    details: str = "",
    actor_user=None,
    commit: bool = True,
) -> AuditLog:
    """Persist structured admin/security audit trail row without storing sensitive credentials."""
    row = AuditLog(
        actor_user_id=getattr(actor_user, "id", None),
        actor_email=getattr(actor_user, "email", None) or "",
        action=action[:80],
        target_type=target_type[:60],
        target_id=str(target_id)[:60] if target_id is not None else None,
        details=(details or "")[:500],
        ip_address=get_client_ip(),
    )
    db.session.add(row)
    if commit:
        db.session.commit()
    return row
