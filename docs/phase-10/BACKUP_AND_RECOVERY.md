# InsightEd — Backup & Recovery Runbook (Phase 10)

## 1. Automated Backups
Run `scripts/backup_postgres.ps1` (Windows) or an equivalent cron job on Linux:
```powershell
.\scripts\backup_postgres.ps1 -OutDir .\backups
```
Verify SHA-256 digest and store encrypted off-host copies with a 30-day daily + 12-month monthly retention policy.

## 2. Schema-Only Smoke Backup
```powershell
.\scripts\backup_postgres.ps1 -OutDir .\backups -SchemaOnly
```

## 3. Restore Verification (Disposable Database First!)
Never restore directly over a live production database before testing against a disposable target:
```bash
# Create disposable DB
docker exec insighted-postgres psql -U insighted -d postgres -c "CREATE DATABASE insighted_restore_test;"

# Restore custom-format dump
docker exec -i insighted-postgres pg_restore -U insighted -d insighted_restore_test --no-owner < backups/insighted_full_YYYYMMDD_HHMMSS.dump

# Verify Alembic revision & row counts
docker exec insighted-postgres psql -U insighted -d insighted_restore_test -c "SELECT version_num FROM alembic_version; SELECT count(*) FROM products;"

# Clean up disposable DB
docker exec insighted-postgres psql -U insighted -d postgres -c "DROP DATABASE insighted_restore_test;"
```

## 4. Encrypted Ephemeral Uploads
- College ID verification documents live under `/var/insighted/ephemeral_uploads` encrypted with AES-256-GCM; keep `ID_ENCRYPTION_KEY` in a separate secret manager.
- Marketplace images live under `/var/insighted/ephemeral_uploads/marketplace`. Back up separately if persistent across host replacement (or migrate to S3/R2 object storage).
