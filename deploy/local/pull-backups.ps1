# VOGEL CASINO · Fase 3 · Copia FUERA del servidor: trae a esta PC los respaldos que aún no tiene (backups/nube/),
# comprueba su SHA-256 contra el manifiesto y deja la carpeta legible solo para tu usuario. Se puede programar en el
# Programador de tareas de Windows (por ejemplo, diario). No borra nada en el servidor.
$ErrorActionPreference = 'Continue'
Set-Location (Split-Path -Parent (Split-Path -Parent $PSScriptRoot))
$srv = Get-Content deploy/out/servidor.json -Raw | ConvertFrom-Json
$kh = Join-Path $HOME '.ssh\vogel_casino_known_hosts'
$sshArgs = @('-i', $srv.ssh_key, '-o', 'IdentitiesOnly=yes', '-o', 'StrictHostKeyChecking=yes', '-o', "UserKnownHostsFile=$kh")
$target = "ubuntu@$($srv.ip)"
$dest = 'backups/nube'
New-Item -ItemType Directory -Force $dest | Out-Null
icacls (Resolve-Path $dest) /inheritance:r /grant:r "$([System.Security.Principal.WindowsIdentity]::GetCurrent().Name):(OI)(CI)F" | Out-Null
$remote = ssh @sshArgs $target 'sudo ls -1 /opt/vogel-casino/backups/db' | Where-Object { $_ -match '^vogel-casino-.*\.(dump|manifest\.json)$' }
$new = 0
foreach ($f in $remote) {
  if (Test-Path "$dest/$f") { continue }
  # Se copia a una carpeta temporal legible por ubuntu y se trae con scp (nunca con redirección de PowerShell).
  ssh @sshArgs $target "sudo install -m 0400 -o ubuntu /opt/vogel-casino/backups/db/$f /home/ubuntu/.pull-$f"
  scp @sshArgs "${target}:/home/ubuntu/.pull-$f" "$dest/$f" | Out-Null
  ssh @sshArgs $target "rm -f /home/ubuntu/.pull-$f"
  $new++
}
$bad = 0
foreach ($m in Get-ChildItem $dest -Filter '*.manifest.json') {
  $j = Get-Content $m.FullName -Raw | ConvertFrom-Json
  $dump = Join-Path $dest $j.file
  if (-not (Test-Path $dump)) { continue }
  if ((Get-FileHash $dump -Algorithm SHA256).Hash.ToLower() -ne $j.sha256) { "SHA-256 NO COINCIDE: $($j.file)"; $bad++ }
}
"respaldos nuevos: $new · con huella incorrecta: $bad · carpeta: $dest"
if ($bad) { exit 1 }
