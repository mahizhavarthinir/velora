# VELORA — Phase 10H: Customer Notifications & Communication Center

## 1. Notification Architecture
Phase 10H implements a reliable, transactional outbox notification engine on branch `phase-10h-notifications`:
- **Central Event Dispatcher**: `dispatch_notification_event()` in [notification_service.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/services/notification_service.py) renders versioned templates, sanitizes sensitive context (OTPs, passwords, tokens), checks customer category/promotional preferences, persists an atomic `Notification` (for in-app display) alongside channel-specific `NotificationOutbox` entries, and dispatches external Email/SMS asynchronously in non-testing Waitress workers without blocking checkout or critical order transactions.
- **No False Confirmations**:
  - SMS sent via MSG91 records `gateway_accepted` until a carrier Delivery Report (DLR) webhook confirms `delivered` or `failed`.
  - Unconfigured SMS (`SMS_PROVIDER != 'msg91'`) is recorded honestly in the outbox as `provider_unavailable` (and `SmsLog` `dev_simulated`).
  - Email sent via configured SMTP records `sent` (submitted to SMTP server, never falsely `delivered`); unconfigured email records `logged_dev` (development) or `provider_unavailable` with an explicit notice that it was NOT delivered.

---

## 2. Database Schema Changes (Additive & Non-Destructive)
- **Extended `notifications` (`Notification` in `models/extras.py`)**: Added `category`, `event_type`, `idempotency_key` (unique), `related_order_id`, `related_return_id`, `read_at`.
- **New `notification_preferences` (`NotificationPreference` in `models/notifications.py`)**: Stores `order_delivery_updates`, `payment_updates`, `returns_refunds`, `promotional_messages` (default `False`), `in_app_enabled`, `email_enabled`, `sms_transactional_enabled`, `promotional_sms_opt_in` (default `False`), `promotional_email_opt_in` (default `False`).
- **New `notification_templates` (`NotificationTemplate` in `models/notifications.py`)**: Stores versioned (`version` integer) templates for in-app, email subject/body, SMS text, optional DLT template ID overrides, and active state.
- **New `notification_outbox` (`NotificationOutbox` in `models/notifications.py`)**: Unified outbox and delivery audit log tracking `channel`, `event_type`, `category`, `template_version`, `idempotency_key` (unique), `recipient_masked`, `status`, `retry_count`, `max_retries` (default `3`), `provider_name`, `provider_message_id`, `provider_response`, `failure_reason`, and `delivered_at`.

All migrations run idempotently in [database.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/database.py).

---

## 3. API Endpoints
### Customer Endpoints (`routes/features.py`)
- `GET /notifications` — Notification Centre & Preferences page (`@login_required`).
- `GET /api/notifications` — Paginated/filtered notifications (`category`, `unread_only`, `limit`) and accurate `unread_count` (`{"notifications": [], "unread_count": 0}` when signed out).
- `POST /api/notifications/<id>/read` — Owner-verified single-notification read marker with `read_at`.
- `POST /api/notifications/read` — Mark all unread notifications read for current user.
- `GET / PUT /api/notifications/preferences` — Read/update communication preferences with transactional vs promotional consent isolation.

### Admin Endpoints (`routes/admin.py`, `@admin_required` + audit logged)
- `GET /admin/notifications` — Admin Communication Dashboard UI (`templates/admin/notifications.html`).
- `GET /api/admin/notifications` — Filterable outbox history (`search`, `channel`, `status`, `category`, `event_type`, `user_id`), status summary metrics, MSG91/SMTP readiness flags, and masked customer consent overview.
- `POST /api/admin/notifications/<id>/retry` — Bounded retry for eligible `failed`, `provider_unavailable`, `logged_dev`, or `queued` records (`max_retries = 3`).
- `GET / PUT /api/admin/notification-templates` — Inspect and update notification templates safely with automatic version increments.

---

## 4. Event Triggers Supported
- **Account**: `account_registered`, `mobile_verified`, `password_changed`, `password_reset_completed`.
- **Orders & Delivery**: `order_confirmed`, `order_processing`, `order_shipped`, `out_for_delivery`, `order_delivered`, `cancellation_requested`, `order_cancelled`, `cancellation_rejected`.
- **Payments**: `payment_pending`, `payment_confirmed`, `payment_failed`.
- **Returns & Refunds**: `return_requested`, `return_approved`, `return_rejected`, `pickup_updated`, `return_inspected`, `refund_pending`, `refund_processed`, `refund_failed`.
- **Promotional**: `promo_campaign` (strictly blocked unless explicit `promotional_messages` and channel opt-ins are granted).

---

## 5. Notification Preferences & Consent Rules
- Transactional SMS opt-in (`users.sms_opt_in` / `sms_transactional_enabled`) **never** implies or enables promotional consent (`promotional_messages`, `promotional_sms_opt_in`, `promotional_email_opt_in`).
- Disabling `promotional_messages` automatically disables both `promotional_email_opt_in` and `promotional_sms_opt_in`.
- Blocked promotional dispatches record `status = 'skipped_opt_out'` cleanly.

---

## 6. MSG91 & Email Integration
- **MSG91**: Reuses [sms_service.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/services/sms_service.py) environment variables (`SMS_PROVIDER`, `MSG91_AUTH_KEY`, `MSG91_SENDER_ID`, `MSG91_DLT_PE_ID`, `MSG91_WEBHOOK_SECRET`, and per-event `MSG91_DLT_TE_ID_*`), syncing `SmsLog` rows and `/api/webhooks/msg91/dlr` updates cleanly into `NotificationOutbox`. Duplicate identical DLR payloads are suppressed without overwriting terminal states.
- **Email**: Configured via `EMAIL_PROVIDER`, `SMTP_HOST`, `SMTP_PORT`, `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_USE_TLS`, `EMAIL_FROM_ADDRESS`, and `EMAIL_FROM_NAME` in [config.py](file:///c:/Users/Mahizhavarthini.R/ecommerce-website/config.py). Development mode defaults to honest `logged_dev` without claiming delivery.

---

## 7. Security Controls & Privacy
- Customer notifications & preferences strictly enforce `user_id` ownership (`404` on cross-user `/api/notifications/<id>/read`).
- Admin endpoints enforce `@admin_required` (`403` for `customer` and `delivery_partner` roles) and CSRF verification, and record `AuditLog` entries.
- Webhook DLR endpoint `/api/webhooks/msg91/dlr` authenticates requests via `X-MSG91-Webhook-Secret` / Bearer token / `X-MSG91-Signature` HMAC-SHA256 (`503` if unconfigured, `401` if invalid).
- `payload_json` sanitization strips keys containing `otp`, `password`, `secret`, `token`, `cvv`, or `auth_key`, and outbox views mask emails/mobile numbers.
- External notification failures are caught without rolling back confirmed orders, payments, deliveries, or refunds.

---

## 8. Verified Test & Live Check Results
- **Full Pytest Suite** (`.\.venv\Scripts\python.exe -m pytest -v`): **`30 passed in 63.07s`**, `0` failed, `0` skipped.
  - Covers `test_01`–`test_39` (Phases 9–10G regression) plus `test_40_phase10h_notifications_outbox_preferences_and_privacy` and `test_41_phase10h_lifecycle_events_msg91_email_retries_and_admin_rbac`.
- **Live Waitress HTTP Smoke Checks** (`http://127.0.0.1:5000`): `/api/health -> 200`, `/notifications -> 200`, `/admin/notifications -> 200`, `/api/notifications -> 200`, unauthenticated `/api/notifications/preferences -> 401`, `/api/admin/notifications -> 401`, `/api/admin/notification-templates -> 401`.
- **MySQL 8.4.9 `velora_db` Verification**: Preserved `25` categories, `968` products, `2` orders, `6` users; `25` `notification_templates` seeded, `0` fabricated outbox or preference records.

---

## 9. Known Limitations
1. Real external email transmission requires configuring an authenticated SMTP relay (`EMAIL_PROVIDER=smtp` and `SMTP_HOST`); locally, email runs in `development` mode (`logged_dev`).
2. Real carrier SMS delivery requires live `MSG91_*` and TRAI DLT credentials in `.env`.
3. Bulk marketing campaign UI/scheduling is intentionally excluded (`promo_campaign` is strictly opt-in gated at the service layer).
4. Live Chrome automated visual verification in this environment remained blocked by tool permission policy; live verification relies on Waitress HTTP checks and the full pytest suite.
