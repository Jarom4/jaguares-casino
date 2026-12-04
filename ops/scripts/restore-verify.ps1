# Restaura un respaldo en una base AISLADA y desechable (vogel_casino_restore) y VERIFICA que no se perdieron ni
# duplicaron movimientos: sha256, lectura del archivo, conteos y huellas contra el manifiesto, verify-ledger y verify-audit
# sobre la copia restaurada, y comprobacion de que la base ORIGINAL no cambio. Nunca escribe en vogel_casino.
# -NegativeTest: ademas altera la COPIA restaurada y exige que verify-ledger lo detecte (la verificacion tiene dientes).
# -Keep: no borra la base restaurada al terminar.
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/restore-verify.ps1 -Backup backups\vogel-casino-AAAAMMDD-HHMMSS.dump [-NegativeTest] [-Keep]
param([Parameter(Mandatory = $true)][string]$Backup, [switch]$NegativeTest, [switch]$Keep)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$TARGET = 'vogel_casino_restore'   # unica base que este script puede crear o borrar
$file = (Resolve-Path $Backup).Path
$manifestPath = $file -replace '\.dump$', '.manifest.json'
$fail = New-Object System.Collections.Generic.List[string]
function Check([string]$what, [bool]$ok, [string]$detail = '') {
  $tag = if ($ok) { 'PASA ' } else { 'FALLA' }
  Write-Host "[$tag] $what  $detail"
  if (-not $ok) { $fail.Add($what) }
}
function Psql([string]$db, [string]$sql) { $sql | docker compose exec -T postgres psql -U postgres -d $db -v ON_ERROR_STOP=1 -q -At }

$digestSql = @'
BEGIN ISOLATION LEVEL REPEATABLE READ READ ONLY;
SELECT (SELECT count(*) FROM users) || '|' || (SELECT count(*) FROM wallets) || '|' || (SELECT count(*) FROM ledger_transactions) || '|' ||
       (SELECT count(*) FROM ledger_entries) || '|' || (SELECT count(*) FROM audit_log) || '|' || (SELECT count(*) FROM audit_checkpoints) || '|' ||
       (SELECT COALESCE(sum(amount), 0) FROM ledger_entries) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id::text || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM ledger_transactions) || '|' ||
       (SELECT md5(COALESCE(string_agg(user_id::text || ':' || available || ':' || reserved || ':' || surplus || ':' || version, ',' ORDER BY user_id), '')) FROM wallets) || '|' ||
       (SELECT md5(COALESCE(string_agg(stream_id || ':' || stream_seq || ':' || encode(hash, 'hex'), ',' ORDER BY stream_id, stream_seq), '')) FROM audit_log);
COMMIT;
'@
function Get-Digest([string]$db) {
  $line = ($digestSql | docker compose exec -T postgres psql -U postgres -d $db -v ON_ERROR_STOP=1 -q -At) | Where-Object { $_ -match '\|' } | Select-Object -First 1
  $p = $line.Trim().Split('|')
  return [ordered]@{ users = [int64]$p[0]; wallets = [int64]$p[1]; ledger_transactions = [int64]$p[2]; ledger_entries = [int64]$p[3];
                     audit_log = [int64]$p[4]; audit_checkpoints = [int64]$p[5]; ledger_sum = [int64]$p[6];
                     ledger_digest = $p[7]; wallets_digest = $p[8]; audit_digest = $p[9] }
}

Write-Host "== Restauracion de prueba: $file"
$origBefore = Get-Digest 'vogel_casino'

# 1) integridad del archivo
$manifest = Get-Content $manifestPath -Raw | ConvertFrom-Json
$sum = (Get-FileHash $file -Algorithm SHA256).Hash.ToLower()
Check 'sha256 del respaldo = manifiesto' ($sum -eq $manifest.sha256) $sum.Substring(0, 16)
if ($fail.Count -gt 0) { Write-Host 'RESTAURACION ABORTADA: el archivo no es el original.'; exit 1 }
cmd /c ('docker compose exec -T postgres sh -c "cat > /tmp/restore-in.dump" < "' + $file + '"')
if ($LASTEXITCODE -ne 0) { throw 'No se pudo copiar el respaldo al contenedor de ensayo' }
docker compose exec -T postgres sh -c 'pg_restore --list /tmp/restore-in.dump > /dev/null'
Check 'el archivo se puede leer (pg_restore --list)' ($LASTEXITCODE -eq 0)

# 2) restauracion en la base aislada (la original NO se toca)
Psql 'postgres' "DROP DATABASE IF EXISTS $TARGET;" | Out-Null
Psql 'postgres' "CREATE DATABASE $TARGET OWNER vc_migrator ENCODING 'UTF8' TEMPLATE template0;" | Out-Null
Psql 'postgres' "REVOKE ALL ON DATABASE $TARGET FROM PUBLIC; GRANT CONNECT ON DATABASE $TARGET TO vc_app, vc_readonly;" | Out-Null
docker compose exec -T postgres pg_restore -U postgres -d $TARGET --exit-on-error /tmp/restore-in.dump
Check 'pg_restore termino sin errores' ($LASTEXITCODE -eq 0)
docker compose exec -T postgres rm -f /tmp/restore-in.dump | Out-Null

# 3) mismos movimientos: ni perdidos ni duplicados
$r = Get-Digest $TARGET
foreach ($k in 'users', 'wallets', 'ledger_transactions', 'ledger_entries', 'audit_log', 'audit_checkpoints', 'ledger_sum', 'ledger_digest', 'wallets_digest', 'audit_digest') {
  Check "restaurado.$k = manifiesto" ("$($r[$k])" -eq "$($manifest.source.$k)") "$($r[$k])"
}
Check 'la suma de todas las entradas es 0' ($r.ledger_sum -eq 0)

# 4) verificadores de la aplicacion sobre la COPIA
docker compose run --rm --no-deps -e DB_NAME=$TARGET backend python -m app.cli verify-ledger
Check 'verify-ledger sobre la copia restaurada' ($LASTEXITCODE -eq 0)
docker compose run --rm --no-deps -e DB_NAME=$TARGET backend python -m app.cli verify-audit
Check 'verify-audit sobre la copia restaurada' ($LASTEXITCODE -eq 0)

# 5) prueba con dientes: una alteracion en la copia DEBE ser detectada
if ($NegativeTest) {
  $has = [int](Psql $TARGET 'SELECT count(*) FROM wallets;')
  if ($has -gt 0) {
    Psql $TARGET "ALTER TABLE wallets DISABLE TRIGGER USER; UPDATE wallets SET available = available + 1 WHERE user_id = (SELECT user_id FROM wallets ORDER BY user_id LIMIT 1); ALTER TABLE wallets ENABLE TRIGGER USER;" | Out-Null
    docker compose run --rm --no-deps -e DB_NAME=$TARGET backend python -m app.cli verify-ledger | Out-Null
    Check 'prueba negativa: verify-ledger DETECTA un saldo alterado en la copia' ($LASTEXITCODE -eq 1)
  } else { Write-Host '[OMITE] prueba negativa: no hay monederos que alterar' }
}

# 6) la base original no cambio durante el ensayo
$origAfter = Get-Digest 'vogel_casino'
Check 'la base ORIGINAL no cambio durante la restauracion' (($origBefore | ConvertTo-Json) -eq ($origAfter | ConvertTo-Json))

if (-not $Keep) { Psql 'postgres' "DROP DATABASE IF EXISTS $TARGET;" | Out-Null; Write-Host "(base $TARGET eliminada)" }
if ($fail.Count -eq 0) { Write-Host 'RESTAURACION VERIFICADA: sin movimientos perdidos ni duplicados.'; exit 0 }
Write-Host "RESTAURACION CON FALLOS: $($fail -join '; ')"
exit 1
