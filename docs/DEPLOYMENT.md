# VELORA Production Deployment, Backup & Rollback Guide

## 1. Pre-Deployment Checklist
1. Confirm `.env` is configured outside Git (never commit `.env`):
   - Set `FLASK_ENV=production` and `FLASK_DEBUG=0`.
   - Set a cryptographically random `SECRET_KEY` (>= 32 hex/URL-safe characters). Startup fails closed if left at the dev default.
   - Configure MySQL 8.4+ (`DB_HOST`, `DB_PORT`, `DB_NAME=velora_db`, `DB_USER`, `DB_PASSWORD`).
   - Configure Razorpay (`PAYMENT_MODE=test` for staging/sandbox; switch `PAYMENT_MODE=live` + `rzp_live_...` keys only with explicit business authorization).
   - Configure MSG91 + TRAI DLT (`SMS_PROVIDER=msg91`, `MSG91_AUTH_KEY`, `MSG91_DLT_PE_ID`, `MSG91_WEBHOOK_SECRET`, and all DLT Template IDs).
2. Run incremental schema migrations (never drops tables):
   ```powershell
   .\.venv\Scripts\flask.exe --app app init-db
   ```
3. Run the automated verification suite:
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```

## 2. Running in Production (WSGI)
### Windows (Waitress)
```powershell
.\.venv\Scripts\python.exe wsgi.py
# Or explicitly:
.\.venv\Scripts\waitress-serve.exe --host=127.0.0.1 --port=5000 --threads=8 wsgi:application
```
### Linux (Gunicorn + Nginx)
```bash
gunicorn -w 4 -b 127.0.0.1:5000 --timeout 60 wsgi:application
```
Place Nginx in front for TLS termination using `deploy/nginx.conf.example`.

## 3. Health Checks & Logs
- **Readiness Endpoint**: `GET /api/health` returns `200 {"status": "healthy", "database": "connected", ...}` or `503` if MySQL is unreachable.
- **Rotating Logs**: Stored in `logs/velora.log` (git-ignored, 2 MB rotation x 5 backups). Payment/API secrets are never logged.

## 4. Automated Backups & Non-Destructive Restore Verification
```powershell
# Create timestamped backup + verify non-destructive dry-run restore
.\.venv\Scripts\python.exe scripts\backup_db.py

# Verify any existing backup file
.\.venv\Scripts\python.exe scripts\backup_db.py --verify backups\velora_db_backup_pre_phase9_*.json
```

## 5. Rollback Procedure
1. **Code Rollback**:
   - Switch back to `backup/pre-phase8` (or desired Git commit/tag) and restart Waitress/Gunicorn.
2. **Database Recovery**:
   - Restore MySQL from `mysqldump` snapshot or the verified JSON backup in `backups/` after stopping incoming write traffic.
