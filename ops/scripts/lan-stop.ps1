# VOGEL CASINO · apaga el acceso desde la red local: Caddy vuelve a escuchar SOLO en 127.0.0.1 y el backend deja de
# aceptar el origen de la LAN. No borra datos ni certificados.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-stop.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
docker compose up -d --wait --force-recreate caddy backend 2>&1 | Out-Null
if ($LASTEXITCODE -ne 0) { Write-Host 'FALLO al volver al modo local. Para cerrar todo: docker compose stop' -ForegroundColor Yellow; exit 1 }
$escucha = @(Get-NetTCPConnection -State Listen -LocalPort 8443 -ErrorAction SilentlyContinue | ForEach-Object { $_.LocalAddress } | Sort-Object -Unique)
$abiertas = @($escucha | Where-Object { $_ -ne '127.0.0.1' })
if ($abiertas.Count -gt 0) { Write-Host "FALLO: 8443 sigue abierto en $($abiertas -join ', ')" -ForegroundColor Red; exit 1 }
Write-Host 'RED LOCAL APAGADA: VOGEL CASINO solo responde en https://localhost:8443' -ForegroundColor Green
