# Respaldo LOCAL de la base de datos vogel_casino (formato custom de pg_dump) con verificacion de integridad.
# - No toca la base original (solo lectura). El archivo queda en backups/ (ignorada por Git) con permisos solo para
#   el usuario actual. Los SECRETOS (secrets/) NO se incluyen: se respaldan aparte y nunca junto a la base.
# - Escribe un manifiesto JSON con: SHA-256 del archivo, conteos y huellas de ledger/monederos/auditoria.
# - Comprueba que el archivo se puede LEER con pg_restore --list y que el SHA-256 coincide tras copiarlo al equipo.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/backup-db.ps1 [-Dir backups]
param([string]$Dir = 'backups')
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
New-Item -ItemType Directory -Force $Dir | Out-Null
$abs = (Resolve-Path $Dir).Path
# Solo el usuario actual puede leer la carpeta (los respaldos contienen hashes de contrasenas y datos de cuentas).
$me = [System.Security.Principal.WindowsIdentity]::GetCurrent().Name   # identidad efectiva (no $env:USERNAME)
icacls $abs /inheritance:r /grant:r "${me}:(OI)(CI)F" | Out-Null

$digestSql = @'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT (SELECT count(*) FROM users) || '|' ||
       (SELECT count(*) FROM wallets) || '|' ||
       (SELECT count(*) FROM ledger_transactions) || '|' ||
       (SELECT count(*) FROM ledger_entries) || '|' ||
       (SELECT count(*) FROM audit_log) || '|' ||
       (SELECT count(*) FROM audit_checkpoints) || '|' ||
       (SELECT COALESCE(sum(amount), 0) FROM ledger_entries) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id::text || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM ledger_transactions) || '|' ||
       (SELECT md5(COALESCE(string_agg(user_id::text || ':' || available || ':' || reserved || ':' || surplus || ':' || version, ',' ORDER BY user_id), '')) FROM wallets) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM audit_log);
COMMIT;
'@
function Get-Digest([string]$db) {
  $line = ($digestSql | docker compose exec -T postgres psql -U postgres -d $db -v ON_ERROR_STOP=1 -q -At) | Where-Object { $_ -match '\|' } | Select-Object -First 1
  if (-not $line) { throw "No se pudo calcular la huella de $db" }
  $p = $line.Trim().Split('|')
  return [ordered]@{ users = [int64]$p[0]; wallets = [int64]$p[1]; ledger_transactions = [int64]$p[2]; ledger_entries = [int64]$p[3];
                     audit_log = [int64]$p[4]; audit_checkpoints = [int64]$p[5]; ledger_sum = [int64]$p[6];
                     ledger_digest = $p[7]; wallets_digest = $p[8]; audit_digest = $p[9] }
}

$ts = Get-Date -Format 'yyyyMMdd-HHmmss'
$name = "vogel-casino-$ts"
$before = Get-Digest 'vogel_casino'
Write-Host "Origen: $($before.ledger_transactions) transacciones, $($before.wallets) monederos, $($before.audit_log) eventos de auditoria"

docker compose exec -T postgres sh -c "pg_dump -U postgres -Fc -f /tmp/$name.dump vogel_casino && pg_restore --list /tmp/$name.dump > /dev/null && sha256sum /tmp/$name.dump" | Tee-Object -Variable inner | Out-Null
if ($LASTEXITCODE -ne 0) { throw 'pg_dump o la lectura del respaldo fallaron' }
$sumInner = (($inner | Select-Object -Last 1) -split '\s+')[0]
# (docker cp no lee /tmp: es tmpfs) Copia BINARIA por cmd, que no altera los bytes como lo haria la tuberia de PowerShell.
$file = "$abs\$name.dump"
cmd /c ('docker compose exec -T postgres cat /tmp/' + $name + '.dump > "' + $file + '"')
if ($LASTEXITCODE -ne 0) { throw 'No se pudo copiar el respaldo al equipo' }
docker compose exec -T postgres rm -f "/tmp/$name.dump" | Out-Null
$sumHost = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
if ($sumHost -ne $sumInner) { Remove-Item $file -Force; throw "El SHA-256 del archivo copiado no coincide ($sumHost <> $sumInner)" }

$after = Get-Digest 'vogel_casino'
$stable = ($before.ledger_digest -eq $after.ledger_digest) -and ($before.audit_digest -eq $after.audit_digest) -and ($before.wallets_digest -eq $after.wallets_digest)
if (-not $stable) { Write-Host 'AVISO: hubo escrituras mientras se respaldaba; la huella del manifiesto es la de DESPUES y puede no coincidir. Repite el respaldo sin trafico.' }
$pgv = (docker compose exec -T postgres psql -U postgres -d vogel_casino -At -c 'show server_version').Trim()
$manifest = [ordered]@{ file = "$name.dump"; created_utc = (Get-Date).ToUniversalTime().ToString('o'); database = 'vogel_casino'; server_version = $pgv;
                        sha256 = $sumHost; bytes = (Get-Item $file).Length; stable_during_backup = $stable; source = $before }
$manifest | ConvertTo-Json -Depth 5 | Set-Content -Path "$abs\$name.manifest.json" -Encoding UTF8
icacls $file /inheritance:r /grant:r "${me}:F" | Out-Null
icacls "$abs\$name.manifest.json" /inheritance:r /grant:r "${me}:F" | Out-Null
Write-Host "RESPALDO OK: $file"
Write-Host "  sha256 $sumHost"
Write-Host "  manifiesto $name.manifest.json (conteos y huellas del ledger, monederos y auditoria)"
Write-Output $file
