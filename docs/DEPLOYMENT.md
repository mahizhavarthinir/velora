# VELORA Production Deployment, Render Setup, Backup & Rollback Guide

## 1. GitHub Repository & Pre-Deployment Checklist
Before pushing or creating a Render web service (NOTE: do not commit `.env`, `backups/`, `logs/`, or `services/.fx_cache.json`):
1. Confirm `.gitignore` excludes `.env`, `*.env.local`, `backups/`, `logs/`, `static/images/uploads/`, `*.log`, `*.sqlite`, `*.db`.
2. Confirm zero secrets exist in tracked files (`git ls-files` audit).
3. Run incremental migrations (`flask --app app init-db`) and full regression tests (`pytest -v`).

---

## 2. Render Web Service Configuration (Prepared — Not Yet Deployed)
- **Runtime**: Python 3.11+
- **Build Command**:
  ```bash
  pip install -r requirements.txt && flask --app app init-db
  ```
- **Start Command (Linux / Render)**:
  ```bash
  gunicorn -w 1 --threads 8 -b 0.0.0.0:$PORT --timeout 60 wsgi:application
  ```
  *(Use 1 worker with threads unless outbox jobs are moved to an external Redis/Celery worker — see single-instance worker note in `docs/PHASE10K_PRODUCTION_READINESS.md`.)*
- **Start Command (Windows Local / Waitress)**:
  ```powershell
  .\.venv\Scripts\python.exe wsgi.py
  ```
- **Health Check Path**: `/api/health` (returns HTTP `200` `{"status": "healthy", "database": "connected"}` or `503` if MySQL unreachable).
- **Proxy & HTTPS Settings**: Set `TRUST_PROXY_COUNT=1`, `FLASK_ENV=production`, `FLASK_DEBUG=0` (Render terminates TLS and injects `X-Forwarded-Proto` / `X-Forwarded-For`, handled by Werkzeug `ProxyFix`).

---

## 3. External Managed MySQL 8.0+ Hosting Requirements
Render does not bundle managed MySQL; connect an external MySQL 8.0/8.4+ instance (e.g., AWS RDS, Aiven, DigitalOcean Managed MySQL, or Railway MySQL) with:
- `utf8mb4` character set (`utf8mb4_unicode_ci` collation)
- TLS/SSL connection string in `DATABASE_URL` or `DB_HOST` / `DB_PORT` / `DB_NAME=velora_db` / `DB_USER` / `DB_PASSWORD`
- Pool & timeout defaults in `config.py`: `DB_POOL_SIZE=10`, `DB_MAX_OVERFLOW=20`, `DB_CONNECT_TIMEOUT=10`, `DB_READ_TIMEOUT=30`, `DB_WRITE_TIMEOUT=30`.

---

## 4. Required Production Environment Variables
Configure in Render Dashboard (never commit to Git):
- Core: `FLASK_ENV=production`, `FLASK_DEBUG=0`, `SECRET_KEY=<32+ char CSPRNG secret>`, `TRUST_PROXY_COUNT=1`, `ADMIN_EMAIL`, `ADMIN_PASSWORD=<strong unique password>`
- Database: `DATABASE_URL` (or `DB_HOST`, `DB_PORT`, `DB_NAME`, `DB_USER`, `DB_PASSWORD`)
- Payments (keep Test Mode until explicit business verification): `PAYMENT_MODE=test`, `ALLOW_RAZORPAY_LIVE_MODE=false`, `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET`
- SMS & Email: `SMS_PROVIDER=msg91` (plus `MSG91_*` & DLT template IDs), `EMAIL_PROVIDER=smtp` (plus `SMTP_*` & `EMAIL_FROM_*`)
- Tax: `STRICT_GST_REQUIRED=false` (set `true` only after configuring verified GST rates & HSN codes across sold catalog SKUs)

---

## 5. Static Files, Domain, DNS & HTTPS
- Static assets (`/static/css/`, `/static/js/`, `/static/images/`) are served cleanly with `Cache-Control: public, max-age=3600`.
- **Media Storage Warning**: Render's container filesystem is ephemeral on redeploys; user-uploaded review/return evidence images in `static/images/uploads/` require persistent disk mounting (`/var/data/uploads`) or external object storage (S3/R2) before public launch.
- Custom Domain & HTTPS: Point domain DNS `CNAME` / `ALIAS` to Render service hostname and verify automatic Let's Encrypt certificate provisioning.

---

## 6. Logs, Automated Backups & Retention
- **Structured Logs**: Written to stdout + `logs/velora.log` (2 MB rotation x 5) tagged with `[req=<X-Request-ID>]`.
- **Automated Backup & Dry-Run Restore Verification**:
  ```powershell
  .\.venv\Scripts\python.exe scripts\backup_db.py
  .\.venv\Scripts\python.exe scripts\backup_db.py --verify backups\<backup_file>.json
  ```
- **Retention Guidance**:
  - Production database backups: daily automated `mysqldump --single-transaction --routines --triggers` snapshots retained 7 days daily, 4 weeks weekly, and encrypted offsite before schema migrations.

---

## 7. Rollback Procedure
1. **Application Rollback**: In Render, click **Rollback to previous commit/deploy** (or locally `git checkout <previous-verified-commit>` and restart WSGI server).
2. **Database Rollback**: Schema migrations are additive (`ADD COLUMN` / `CREATE TABLE`), preserving backward compatibility. If data rollback is required, put app in maintenance mode, restore the pre-deploy `mysqldump` snapshot (or verified `backups/` JSON export), and re-verify `/api/health` and row counts before resuming traffic.
