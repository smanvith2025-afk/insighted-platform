# InsightEd — Backup & Recovery Runbook (Phase 10)

## 1. Automated Backups
Run `scripts/backup_postgres.ps1` (Windows) or an equivalent cron job on Linux:
```powershell
.\scripts\backup_postgres.ps1 -OutDir .\backups
```
Verify SHA-256 digest and store encrypted off-host copies with a 30-day daily + 12-month monthly retention policy.

## 2. Verified Full Backup & Isolated Restore Drill (`2026-12-26`)

Performed against a disposable database (`insighted_restore_drill`) without modifying the active `insighted` database or Docker volumes:

- **Full backup:** `.\scripts\backup_postgres.ps1 -OutDir .\backups` → `insighted_full_20261226_000342.dump` (`400,311` bytes)
- **SHA-256:** `A8B652273BDD174DF51E915DFE97314829342033D3A961E0C9CB28C745D1AEC4`
- **Restore command:** `pg_restore -U insighted -d insighted_restore_drill --no-owner --exit-on-error` → exit `0`
- **Exact 1:1 source vs restored verification:**
  - `alembic_version`: `20261225_0008` (`alembic current` → `20261225_0008 (head)`)
  - Base tables: `67` (`66` application tables + `alembic_version`)
  - Extensions: `2` (`pg_trgm`, `btree_gist`)
  - GiST overlap constraints: `2` (`ex_equipment_bookings_no_overlap`, `ex_rental_bookings_no_overlap`)
  - Row counts: `products=168`, `product_variants=178`, `discovery_sources=27`, `provider_configs=11`, `colleges=3`, `lab_assets=4`
  - Representative records queried: `mitutoyo-digital-vernier-caliper`, `DS1054Z`
- **Cleanup:** Disposable database dropped and temporary `.\backups` removed.
- **Failure handling:** If `pg_restore --exit-on-error` fails, abort cutover, inspect the exact failing object/extension, confirm `pg_trgm` and `btree_gist` privileges, and never restore over the live database directly.

## 2b. Schema-Only Smoke Backup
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
