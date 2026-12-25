<#
.SYNOPSIS
  Safe timestamped PostgreSQL backup for InsightEd (`pg_dump` custom format).
.DESCRIPTION
  Runs pg_dump inside the running `insighted-postgres` container without modifying data
  and writes a verified backup file under ./backups/.
#>
param(
  [string]$OutDir = ".\backups",
  [string]$Container = "insighted-postgres",
  [string]$DbUser = "insighted",
  [string]$DbName = "insighted",
  [switch]$SchemaOnly
)

$ErrorActionPreference = "Stop"
if (-not (Test-Path $OutDir)) {
  New-Item -ItemType Directory -Path $OutDir -Force | Out-Null
}

$stamp = Get-Date -Format "yyyyMMdd_HHmmss"
$suffix = if ($SchemaOnly) { "schema" } else { "full" }
$outFile = Join-Path $OutDir "insighted_${suffix}_${stamp}.dump"

$argsList = @("exec", $Container, "pg_dump", "-U", $DbUser, "-d", $DbName, "-Fc")
if ($SchemaOnly) { $argsList += "--schema-only" }

Write-Host "Creating PostgreSQL backup -> $outFile"
$proc = Start-Process -FilePath "docker" -ArgumentList $argsList -NoNewWindow -Wait -PassThru -RedirectStandardOutput $outFile
if ($proc.ExitCode -ne 0) {
  throw "pg_dump failed with exit code $($proc.ExitCode)"
}

$sizeBytes = (Get-Item $outFile).Length
if ($sizeBytes -le 0) {
  throw "Backup file is empty: $outFile"
}
$hash = (Get-FileHash -Path $outFile -Algorithm SHA256).Hash
Write-Host "Backup complete: $outFile ($sizeBytes bytes)"
Write-Host "SHA256: $hash"
