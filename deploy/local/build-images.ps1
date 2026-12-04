# VOGEL CASINO · Fase 3 · Construye las imágenes de PRODUCCIÓN (etiqueta :prod) y las empaqueta en un solo .tar.
# No toca las imágenes ni los contenedores del casino local (que usan la etiqueta :h0).
# Uso: powershell -NoProfile -ExecutionPolicy Bypass -File deploy/local/build-images.ps1 [-Out deploy/out/images.tar]
param([string]$Out = 'deploy/out/images.tar')
$ErrorActionPreference = 'Continue'  # los avisos de docker van por stderr; se decide por el código de salida
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
New-Item -ItemType Directory -Force (Split-Path -Parent $Out) | Out-Null
$images = [ordered]@{
  'vogel-casino/backend:prod'  = 'backend'
  'vogel-casino/frontend:prod' = 'frontend'
  'vogel-casino/postgres:prod' = 'ops/postgres'
  'vogel-casino/caddy:prod'    = 'ops/caddy'
}
foreach ($tag in $images.Keys) {
  Write-Host "== construyendo $tag"
  docker build --pull=false -t $tag $images[$tag] 2>&1 | Select-String -Pattern 'ERROR|error:|Successfully|naming to' | Select-Object -Last 3
  if ($LASTEXITCODE -ne 0) { throw "falló la construcción de $tag" }
}
Write-Host "== empaquetando en $Out"
if (Test-Path $Out) { Remove-Item $Out -Force }
docker save -o $Out @($images.Keys)
if ($LASTEXITCODE -ne 0) { throw 'docker save falló' }
$hash = (Get-FileHash $Out -Algorithm SHA256).Hash.ToLower()
Set-Content -Path "$Out.sha256" -Value "$hash  images.tar" -Encoding ascii -NoNewline
'{0:N0} MB, sha256 {1}' -f ((Get-Item $Out).Length / 1MB), $hash.Substring(0, 16)
