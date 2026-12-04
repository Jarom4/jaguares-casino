# Genera los secretos de desarrollo local en ./secrets (aleatorios, criptográficamente seguros).
# No sobrescribe archivos existentes salvo que se indique -Force.
# Uso:  powershell -ExecutionPolicy Bypass -File ops/scripts/new-dev-secrets.ps1
param([switch]$Force)

$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$dir = Join-Path $root 'secrets'
New-Item -ItemType Directory -Force $dir | Out-Null

$names = @(
  'postgres_superuser_password',
  'vc_migrator_password',
  'vc_app_password',
  'vc_readonly_password',
  'vc_maintenance_password',
  'vc_treasurer_password',
  'vc_sports_password',
  'redis_password',
  'app_secret_key',        # 32 bytes en hex: HMAC de CSRF y de códigos de recuperación
  'app_encryption_key',    # 32 bytes en hex: AES-256-GCM de los secretos TOTP
  'payments_internal_token' # 32 bytes en hex: el backend se identifica ante la pasarela de pagos de prueba
)

$rng = [System.Security.Cryptography.RandomNumberGenerator]::Create()
foreach ($n in $names) {
  $path = Join-Path $dir "$n.txt"
  if ((Test-Path $path) -and -not $Force) {
    Write-Host "Ya existe, se conserva: $n"
    continue
  }
  $bytes = New-Object byte[] 32
  $rng.GetBytes($bytes)
  $hex = -join ($bytes | ForEach-Object { $_.ToString('x2') })
  [System.IO.File]::WriteAllText($path, $hex, (New-Object System.Text.UTF8Encoding($false)))
  Write-Host "Creado: $n"
}

# Interfaz de Mailpit (por Caddy): contraseña legible para ti + hash bcrypt para Caddy.
$pwPath = Join-Path $dir 'mailpit_ui_password.txt'
$hashPath = Join-Path $dir 'mailpit_ui_hash.txt'
if ($Force -or -not (Test-Path $pwPath) -or -not (Test-Path $hashPath)) {
  $bytes = New-Object byte[] 16
  $rng.GetBytes($bytes)
  $plain = -join ($bytes | ForEach-Object { $_.ToString('x2') })
  [System.IO.File]::WriteAllText($pwPath, $plain, (New-Object System.Text.UTF8Encoding($false)))
  # La contraseña viaja al contenedor por variable de entorno (no por la línea de comandos).
  $env:VC_MAILPIT_PW = $plain
  $hash = docker run --rm -e VC_MAILPIT_PW 'caddy:2.11.9-alpine@sha256:003a97808e781aa9f7e75cc2f43d34d461099031faf5e20faefb9f61126836f0' sh -c 'caddy hash-password --plaintext "$VC_MAILPIT_PW"'
  Remove-Item Env:\VC_MAILPIT_PW
  if ($LASTEXITCODE -ne 0 -or -not $hash) { throw 'No se pudo generar el hash de la contraseña de Mailpit (¿Docker encendido?)' }
  [System.IO.File]::WriteAllText($hashPath, ($hash | Select-Object -First 1).Trim(), (New-Object System.Text.UTF8Encoding($false)))
  Write-Host 'Creado: mailpit_ui_password y mailpit_ui_hash'
} else { Write-Host 'Ya existe, se conserva: mailpit_ui_password y mailpit_ui_hash' }

# Clave de Stripe en MODO PRUEBA (sk_test_...): no se genera; la pegas tú. Vacía = depósitos desactivados.
$stripePath = Join-Path $dir 'stripe_secret_key.txt'
if (-not (Test-Path $stripePath)) {
  [System.IO.File]::WriteAllText($stripePath, '', (New-Object System.Text.UTF8Encoding($false)))
  Write-Host 'Creado vacío: stripe_secret_key (pega ahí tu clave sk_test_ para activar los depósitos de prueba)'
}

# Restringe la carpeta al usuario actual (quita la herencia de permisos).
icacls $dir /inheritance:r /grant:r "$($env:USERNAME):(OI)(CI)F" | Out-Null
Write-Host "Listo. Los valores NO se muestran ni se registran."
