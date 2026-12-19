"""Production MSG91 + TRAI DLT transactional SMS service, idempotent retries & DLR webhook processor."""
import hashlib
import hmac
import json
import re
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone
from flask import current_app
from database import db
from models.extras import SmsLog

INDIAN_MOBILE_REGEX = re.compile(r"^(?:\+91|91|0)?([6-9]\d{9})$")

EVENT_DLT_CONFIG_MAP = {
    "otp_register": "MSG91_DLT_TE_ID_OTP_REGISTER",
    "otp_login": "MSG91_DLT_TE_ID_OTP_LOGIN",
    "order_confirmed": "MSG91_DLT_TE_ID_ORDER_CONFIRMED",
    "payment_confirmed": "MSG91_DLT_TE_ID_PAYMENT_CONFIRMED",
    "payment_failed": "MSG91_DLT_TE_ID_PAYMENT_FAILED",
    "order_processing": "MSG91_DLT_TE_ID_ORDER_PROCESSING",
    "order_shipped": "MSG91_DLT_TE_ID_ORDER_SHIPPED",
    "out_for_delivery": "MSG91_DLT_TE_ID_OUT_FOR_DELIVERY",
    "order_delivered": "MSG91_DLT_TE_ID_ORDER_DELIVERED",
    "order_cancelled": "MSG91_DLT_TE_ID_ORDER_CANCELLED",
    "refund_update": "MSG91_DLT_TE_ID_REFUND_UPDATE",
}

ACTIVE_NON_RETRY_STATUSES = ("gateway_accepted", "sent", "delivered", "dev_simulated")


def normalize_indian_mobile(raw_phone: str) -> str:
    """Validate and normalize an Indian mobile number strictly to canonical +91XXXXXXXXXX."""
    cleaned = re.sub(r"[\s\-().]", "", str(raw_phone or "").strip())
    match = INDIAN_MOBILE_REGEX.match(cleaned)
    if not match:
        raise ValueError(
            "Please enter a valid 10-digit Indian mobile number starting with 6, 7, 8, or 9."
        )
    return f"+91{match.group(1)}"


def mask_mobile(mobile_e164: str) -> str:
    if len(mobile_e164) >= 4:
        return f"{mobile_e164[:3]}******{mobile_e164[-4:]}"
    return mobile_e164


def get_dlt_template_id(event_type: str) -> str:
    """Resolve the distinct TRAI DLT Template ID registered for this SMS event."""
    if event_type == "otp_reset":
        event_type = "otp_login"
    cfg_key = EVENT_DLT_CONFIG_MAP.get(event_type)
    if cfg_key:
        val = (current_app.config.get(cfg_key) or "").strip()
        if val:
            return val
    return ""


def _readiness_check(event_type: str) -> tuple[bool, list[str], str, str, str, str]:
    provider = (current_app.config.get("SMS_PROVIDER") or "development").strip().lower()
    auth_key = (current_app.config.get("MSG91_AUTH_KEY") or "").strip()
    sender_id = (current_app.config.get("MSG91_SENDER_ID") or "VELORA").strip()[:6]
    dlt_pe_id = (current_app.config.get("MSG91_DLT_PE_ID") or current_app.config.get("SMS_ENTITY_ID") or "").strip()
    dlt_te_id = get_dlt_template_id(event_type)

    missing = []
    if provider != "msg91":
        missing.append("SMS_PROVIDER=msg91")
    if not auth_key:
        missing.append("MSG91_AUTH_KEY")
    if not sender_id:
        missing.append("MSG91_SENDER_ID")
    if not dlt_pe_id:
        missing.append("MSG91_DLT_PE_ID")
    if not dlt_te_id:
        env_key = EVENT_DLT_CONFIG_MAP.get(event_type, "DLT_TEMPLATE_ID")
        missing.append(env_key)

    ready = len(missing) == 0
    return ready, missing, auth_key, sender_id, dlt_pe_id, dlt_te_id


def _dispatch_msg91_with_retry(
    *,
    auth_key: str,
    sender_id: str,
    dlt_pe_id: str,
    dlt_te_id: str,
    normalized_mobile: str,
    variables: dict | None,
    max_retries: int = 2,
) -> tuple[str, str | None, str | None, str | None, int]:
    """Call MSG91 Flow v5 API with bounded transient-error retries (never retries 4xx auth errors)."""
    payload = {
        "template_id": dlt_te_id,
        "sender": sender_id,
        "DLT_TE_ID": dlt_te_id,
        "DLT_PE_ID": dlt_pe_id,
        "short_url": "0",
        "recipients": [
            {
                "mobiles": normalized_mobile.lstrip("+"),
                **(variables or {}),
            }
        ],
    }
    raw_body = json.dumps(payload).encode("utf-8")
    retries_used = 0
    is_testing = bool(current_app.config.get("TESTING", False))

    for attempt in range(max_retries + 1):
        req = urllib.request.Request(
            "https://control.msg91.com/api/v5/flow/",
            data=raw_body,
            headers={
                "Content-Type": "application/json",
                "authkey": auth_key,
            },
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=8) as resp:
                resp_text = resp.read().decode("utf-8", "ignore") or "{}"
                resp_data = json.loads(resp_text)
                msg_id = str(
                    resp_data.get("request_id")
                    or resp_data.get("message")
                    or resp_data.get("data")
                    or ""
                )[:120]
                if resp.status in (200, 201, 202) and resp_data.get("type") != "error":
                    return "gateway_accepted", msg_id or None, str(resp.status), "Accepted by MSG91 gateway; awaiting DLR.", retries_used
                err = str(resp_data.get("message") or f"MSG91 API rejected HTTP {resp.status}")[:280]
                return "failed", msg_id or None, str(resp.status), err, retries_used
        except urllib.error.HTTPError as err:
            code_str = str(err.code)
            err_msg = f"MSG91 HTTP {err.code}: {err.reason}"
            if err.code in (429, 500, 502, 503, 504) and attempt < max_retries:
                retries_used += 1
                if not is_testing:
                    time.sleep(0.25 * (attempt + 1))
                continue
            return "failed", None, code_str, err_msg[:280], retries_used
        except Exception as exc:
            if attempt < max_retries:
                retries_used += 1
                if not is_testing:
                    time.sleep(0.25 * (attempt + 1))
                continue
            return "failed", None, "NETWORK_ERR", f"MSG91 connection failed: {exc}"[:280], retries_used

    return "failed", None, "RETRY_EXHAUSTED", "MSG91 retries exhausted.", retries_used


def send_transactional_sms(
    *,
    mobile_number: str,
    event_type: str,
    message_body: str,
    variables: dict | None = None,
    user_id: int | None = None,
    order_id: int | None = None,
    idempotency_key: str | None = None,
    commit: bool = True,
) -> dict:
    """Dispatch transactional SMS idempotently via MSG91 DLT or honest development simulation."""
    if idempotency_key:
        existing = SmsLog.query.filter_by(idempotency_key=idempotency_key).first()
        if existing and existing.status in ACTIVE_NON_RETRY_STATUSES:
            current_app.logger.info(
                "SMS duplicate suppressed key=%s status=%s mobile=%s",
                idempotency_key,
                existing.status,
                mask_mobile(existing.mobile_number),
            )
            return {
                "log_id": existing.id,
                "mobile_number": existing.mobile_number,
                "masked_mobile": mask_mobile(existing.mobile_number),
                "duplicate_prevented": True,
                "delivered_via_carrier": existing.status == "delivered",
                "gateway_accepted": existing.status in ("gateway_accepted", "sent", "delivered"),
                "mode": "live_msg91" if existing.provider == "msg91" else "development",
                "provider": existing.provider,
                "status": existing.status,
                "notice": f"Duplicate SMS suppressed (existing status: {existing.status}).",
            }
    else:
        existing = None

    try:
        normalized_mobile = normalize_indian_mobile(mobile_number)
    except ValueError as exc:
        log = existing or SmsLog(
            user_id=user_id,
            order_id=order_id,
            mobile_number=str(mobile_number or "")[:20],
            event_type=event_type,
            provider="validation",
            sender_id=current_app.config.get("MSG91_SENDER_ID", "VELORA"),
            dlt_pe_id="",
            dlt_template_id="",
            idempotency_key=idempotency_key,
            message_body=message_body,
            status="failed",
            error_message=str(exc),
        )
        if not existing:
            db.session.add(log)
        else:
            log.status = "failed"
            log.error_message = str(exc)
        if commit:
            db.session.commit()
        return {
            "log_id": log.id,
            "delivered_via_carrier": False,
            "gateway_accepted": False,
            "mode": "validation_error",
            "status": "failed",
            "error": str(exc),
        }

    is_live_ready, missing_items, auth_key, sender_id, dlt_pe_id, dlt_te_id = _readiness_check(event_type)

    provider_name = "development"
    status = "dev_simulated"
    provider_msg_id = None
    gw_code = None
    status_detail = None
    error_message = None
    retries_used = 0
    mode_label = "development"

    if is_live_ready:
        provider_name = "msg91"
        mode_label = "live_msg91"
        status, provider_msg_id, gw_code, detail, retries_used = _dispatch_msg91_with_retry(
            auth_key=auth_key,
            sender_id=sender_id,
            dlt_pe_id=dlt_pe_id,
            dlt_te_id=dlt_te_id,
            normalized_mobile=normalized_mobile,
            variables=variables,
        )
        if status == "gateway_accepted":
            status_detail = detail
            current_app.logger.info(
                "MSG91 SMS accepted event=%s mobile=%s request_id=%s retries=%d",
                event_type,
                mask_mobile(normalized_mobile),
                provider_msg_id,
                retries_used,
            )
        else:
            error_message = detail
            status_detail = detail
            current_app.logger.warning(
                "MSG91 SMS failed event=%s mobile=%s code=%s retries=%d",
                event_type,
                mask_mobile(normalized_mobile),
                gw_code,
                retries_used,
            )
    else:
        reason = ", ".join(missing_items)
        error_message = (
            f"Development/Testing mode active ({reason} not configured). "
            "SMS logged in database only; NOT transmitted via live telecom carrier."
        )
        status_detail = "Development simulation only (live credentials missing)"

    if existing:
        log = existing
        log.provider = provider_name
        log.sender_id = sender_id
        log.dlt_pe_id = dlt_pe_id or "DLT_PE_UNCONFIGURED_DEV"
        log.dlt_template_id = dlt_te_id or "DLT_UNCONFIGURED_DEV"
        log.status = status
        log.retry_count = int(log.retry_count or 0) + retries_used + 1
        log.provider_message_id = provider_msg_id
        log.gateway_status_code = gw_code
        log.delivery_status_detail = status_detail
        log.error_message = error_message
        log.updated_at = datetime.now(timezone.utc)
    else:
        log = SmsLog(
            user_id=user_id,
            order_id=order_id,
            mobile_number=normalized_mobile,
            event_type=event_type,
            provider=provider_name,
            sender_id=sender_id,
            dlt_pe_id=dlt_pe_id or "DLT_PE_UNCONFIGURED_DEV",
            dlt_template_id=dlt_te_id or "DLT_UNCONFIGURED_DEV",
            idempotency_key=idempotency_key,
            message_body=message_body,
            status=status,
            retry_count=retries_used,
            provider_message_id=provider_msg_id,
            gateway_status_code=gw_code,
            delivery_status_detail=status_detail,
            error_message=error_message,
        )
        db.session.add(log)

    if commit:
        db.session.flush()
        try:
            from services.notification_service import sync_sms_log_to_outbox

            sync_sms_log_to_outbox(log)
        except Exception:
            pass
        db.session.commit()
    else:
        db.session.flush()

    return {
        "log_id": log.id,
        "mobile_number": normalized_mobile,
        "masked_mobile": mask_mobile(normalized_mobile),
        "delivered_via_carrier": False,  # Confirmed only after DLR delivered callback
        "gateway_accepted": status == "gateway_accepted",
        "mode": mode_label,
        "provider": provider_name,
        "status": status,
        "provider_message_id": provider_msg_id or "",
        "retry_count": int(log.retry_count or 0),
        "notice": (
            "Accepted by MSG91 gateway (awaiting carrier DLR delivery confirmation)."
            if status == "gateway_accepted"
            else (error_message or "Failed to send SMS.")
        ),
    }


def retry_failed_sms_log(log_id: int) -> dict:
    """Safely retry only previously failed SMS logs without creating duplicate records."""
    log = db.session.get(SmsLog, log_id)
    if not log:
        raise ValueError("SMS log record not found.")
    if log.status != "failed":
        raise ValueError(
            f"Cannot retry SMS log #{log.id} with status '{log.status}'. Only 'failed' records may be retried."
        )

    is_live_ready, missing_items, auth_key, sender_id, dlt_pe_id, dlt_te_id = _readiness_check(log.event_type)
    if not is_live_ready:
        raise ValueError(
            f"Live MSG91 credentials missing ({', '.join(missing_items)}). Configure .env before retrying."
        )

    status, req_id, gw_code, detail, extra_retries = _dispatch_msg91_with_retry(
        auth_key=auth_key,
        sender_id=sender_id,
        dlt_pe_id=dlt_pe_id,
        dlt_te_id=dlt_te_id,
        normalized_mobile=log.mobile_number,
        variables=None,
    )
    log.status = status
    log.provider = "msg91"
    log.provider_message_id = req_id or log.provider_message_id
    log.gateway_status_code = gw_code
    log.delivery_status_detail = detail
    log.error_message = None if status == "gateway_accepted" else detail
    log.retry_count = int(log.retry_count or 0) + 1 + extra_retries
    log.updated_at = datetime.now(timezone.utc)
    try:
        from services.notification_service import sync_sms_log_to_outbox

        sync_sms_log_to_outbox(log)
    except Exception:
        pass
    db.session.commit()
    return log.to_dict()


def _map_msg91_dlr_status(raw_status: str, raw_desc: str) -> tuple[str, str]:
    code = str(raw_status or "").strip().lower()
    desc = str(raw_desc or "").strip().lower()
    combined = f"{code} {desc}".strip()

    if code in ("1", "delivrd", "delivered", "success") or "deliv" in desc:
        return "delivered", "Handset delivery confirmed by carrier DLR"
    if code in ("3", "sent", "submitted", "dispatched") or "sent" in desc or "submit" in desc:
        return "sent", "Submitted to telecom operator"
    if code in ("2", "4", "5", "6", "9", "16", "failed", "undelivered", "rejected", "expired", "dnd", "blocked") or any(
        w in combined for w in ("fail", "undeliv", "reject", "expir", "dnd", "block", "invalid", "error")
    ):
        return "failed", f"Delivery failed ({raw_desc or raw_status or 'carrier rejection'})"
    return "sent", f"DLR update received ({raw_desc or raw_status})"


def verify_webhook_auth(headers, raw_body: bytes) -> bool:
    """Authenticate incoming MSG91 webhook request using configured secret or HMAC signature."""
    secret = (current_app.config.get("MSG91_WEBHOOK_SECRET") or "").strip()
    if not secret:
        return False

    header_token = (
        headers.get("X-MSG91-Webhook-Secret")
        or headers.get("X-Webhook-Token")
        or ""
    ).strip()
    auth_header = (headers.get("Authorization") or "").strip()
    if auth_header.lower().startswith("bearer "):
        bearer_token = auth_header[7:].strip()
    else:
        bearer_token = ""

    if header_token and hmac.compare_digest(header_token, secret):
        return True
    if bearer_token and hmac.compare_digest(bearer_token, secret):
        return True

    sig_header = (headers.get("X-MSG91-Signature") or "").strip().lower()
    if sig_header:
        expected = hmac.new(secret.encode("utf-8"), raw_body or b"", hashlib.sha256).hexdigest().lower()
        if hmac.compare_digest(sig_header, expected):
            return True

    return False


def process_msg91_dlr_payload(payload) -> dict:
    """Process one or many MSG91 DLR report entries and update existing SmsLog rows cleanly."""
    if isinstance(payload, list):
        entries = payload
    elif isinstance(payload, dict):
        if isinstance(payload.get("reports"), list):
            entries = payload["reports"]
        elif isinstance(payload.get("data"), list):
            entries = payload["data"]
        else:
            entries = [payload]
    else:
        raise ValueError("Invalid DLR webhook payload format.")

    updated_ids: list[int] = []
    duplicate_count = 0
    unmatched = 0
    now = datetime.now(timezone.utc)
    rank = {"dev_simulated": 0, "gateway_accepted": 1, "sent": 2, "failed": 3, "delivered": 4}

    for entry in entries:
        if not isinstance(entry, dict):
            continue
        req_id = str(
            entry.get("requestId")
            or entry.get("request_id")
            or entry.get("crqid")
            or entry.get("message_id")
            or ""
        ).strip()
        raw_mobile = str(
            entry.get("telNum")
            or entry.get("mobile")
            or entry.get("mobiles")
            or entry.get("receiver")
            or ""
        ).strip()
        raw_status = str(entry.get("status") or entry.get("report_status") or entry.get("event") or "").strip()
        raw_desc = str(entry.get("desc") or entry.get("description") or entry.get("reason") or "").strip()

        log_row = None
        if req_id:
            log_row = SmsLog.query.filter_by(provider_message_id=req_id).order_by(SmsLog.id.desc()).first()

        norm_mobile = None
        if raw_mobile:
            try:
                norm_mobile = normalize_indian_mobile(raw_mobile)
            except ValueError:
                norm_mobile = None

        if not log_row and norm_mobile:
            log_row = (
                SmsLog.query.filter(
                    SmsLog.mobile_number == norm_mobile,
                    SmsLog.status.in_(("gateway_accepted", "sent")),
                )
                .order_by(SmsLog.id.desc())
                .first()
            )

        if not log_row:
            unmatched += 1
            continue

        mapped_status, detail = _map_msg91_dlr_status(raw_status, raw_desc)

        # Suppress duplicate identical DLR callback replays without mutating terminal records
        if log_row.dlr_payload and log_row.status == mapped_status:
            try:
                prev_dlr = json.loads(log_row.dlr_payload)
                if prev_dlr.get("status") == raw_status and prev_dlr.get("desc") == raw_desc:
                    duplicate_count += 1
                    continue
            except Exception:
                pass

        # Preserve terminal 'delivered' status against delayed/reordered 'sent' callbacks
        cur_rank = rank.get(log_row.status, 0)
        new_rank = rank.get(mapped_status, 1)
        if log_row.status != "delivered" or mapped_status == "delivered":
            if new_rank >= cur_rank or mapped_status == "failed":
                log_row.status = mapped_status

        log_row.gateway_status_code = (raw_status or log_row.gateway_status_code or "")[:40]
        log_row.delivery_status_detail = detail[:255]
        if mapped_status == "failed":
            log_row.error_message = detail[:290]
        elif mapped_status == "delivered":
            log_row.error_message = None
            log_row.delivered_at = log_row.delivered_at or now

        sanitized_entry = {
            "request_id": req_id,
            "mobile_masked": mask_mobile(norm_mobile or log_row.mobile_number),
            "status": raw_status,
            "desc": raw_desc,
            "processed_at": now.isoformat(),
        }
        log_row.dlr_payload = json.dumps(sanitized_entry)
        log_row.updated_at = now
        updated_ids.append(log_row.id)
        try:
            from services.notification_service import sync_sms_log_to_outbox

            sync_sms_log_to_outbox(log_row)
        except Exception:
            pass

        current_app.logger.info(
            "MSG91 DLR processed log_id=%d status=%s mobile=%s",
            log_row.id,
            log_row.status,
            mask_mobile(log_row.mobile_number),
        )

    db.session.commit()
    return {
        "updated_count": len(updated_ids),
        "updated_log_ids": updated_ids,
        "unmatched_count": unmatched,
        "duplicate_count": duplicate_count,
    }
