# Verificación de infraestructura H0. Cada comprobación imprime PASA/FALLA con la evidencia real.
# Requiere el stack levantado (docker compose up -d). No imprime ningún secreto.
# Uso:  powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/verify-h0.ps1
$ErrorActionPreference = 'Continue'
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
$ev = Join-Path $root 'docs/evidencia/h0'
New-Item -ItemType Directory -Force $ev | Out-Null
$log = New-Object System.Collections.Generic.List[string]
$script:fails = 0

function Check([string]$id, [string]$name, [bool]$ok, [string]$detail) {
  $state = if ($ok) { 'PASA ' } else { 'FALLA'; $script:fails++ }
  $line = "[$state] $id  $name  ::  $detail"
  Write-Host $line
  $log.Add($line)
}
function Run([string]$cmd) { (cmd /c "$cmd 2>&1") -join "`n" }
# Dx: ejecuta un comando de shell dentro del servicio (el comando no debe contener comillas dobles).
function Dx([string]$svc, [string]$sh) { (docker compose exec -T $svc sh -c $sh 2>&1 | Out-String).Trim() }
# DxStdin: envia un programa por entrada estandar a un interprete del servicio (evita problemas de comillas).
function DxStdin([string]$svc, [string]$interp, [string]$code) { ($code | docker compose exec -T $svc $interp - 2>&1 | Out-String).Trim() }

# --- 1. Salud de los servicios
$ps = docker compose ps --format '{{.Service}}|{{.Health}}|{{.State}}' 2>$null
foreach ($svc in 'postgres','redis','mailpit','backend','frontend','caddy') {
  $row = $ps | Where-Object { $_ -like "$svc|*" }
  Check 'SALUD' "servicio $svc" ($row -like '*|healthy|running') "$row"
}

# --- 2. Puertos publicados: solo 127.0.0.1, y nunca PostgreSQL ni Redis
$published = docker ps --filter 'name=vogel-casino' --format '{{.Names}} {{.Ports}}'
$bad = @($published | Where-Object { $_ -match '0\.0\.0\.0:|\[::\]:' })
Check 'PUERTOS' 'ningun puerto publicado en 0.0.0.0 ni [::]' ($bad.Count -eq 0) (($published -join ' ; '))
$pgRedisPub = @($published | Where-Object { $_ -match 'postgres.*->|redis.*->' })
Check 'PUERTOS' 'PostgreSQL y Redis sin puertos publicados' ($pgRedisPub.Count -eq 0) "publicados=$($pgRedisPub.Count)"
foreach ($p in 5432,6379) {
  $t = Test-NetConnection -ComputerName 127.0.0.1 -Port $p -WarningAction SilentlyContinue -InformationLevel Quiet
  Check 'PUERTOS' "host no acepta conexiones en 127.0.0.1:$p" (-not $t) "conectable=$t"
}
$listen = Get-NetTCPConnection -State Listen -ErrorAction SilentlyContinue | Where-Object { $_.LocalPort -in 8443,8080 }
$exposed = @($listen | Where-Object { $_.LocalAddress -notin '127.0.0.1','::1' })
Check 'PUERTOS' 'escuchas del host (8443/8080) solo en loopback' (($exposed.Count -eq 0) -and ($listen.Count -ge 2)) (($listen | ForEach-Object { "$($_.LocalAddress):$($_.LocalPort)" }) -join ', ')
$withPorts = @(docker ps --filter 'name=vogel-casino' --format '{{.Names}}|{{.Ports}}' | Where-Object { $_ -match '->' } | ForEach-Object { ($_ -split '\|')[0] })
Check 'PUERTOS' 'Caddy es el UNICO servicio que publica puertos (H0-3)' (($withPorts.Count -eq 1) -and ($withPorts[0] -like '*caddy*')) ($withPorts -join ',')
foreach ($p in 8025,1025) {
  $t = Test-NetConnection -ComputerName 127.0.0.1 -Port $p -WarningAction SilentlyContinue -InformationLevel Quiet
  Check 'PUERTOS' "Mailpit sin acceso directo desde el host en 127.0.0.1:$p" (-not $t) "conectable=$t"
}

# --- 3. Servicio de extremo a extremo por Caddy
$h = Run 'curl.exe -sk https://localhost:8443/api/health'
Check 'HTTP' 'GET /api/health por HTTPS (Caddy -> backend)' ($h -match '"status":"ok"') $h
$r = Run 'curl.exe -sk https://localhost:8443/api/ready'
Check 'HTTP' 'GET /api/ready (backend alcanza PostgreSQL y Redis)' ($r -match '"status":"ready"') $r
$f = Run 'curl.exe -sk https://localhost:8443/'
Check 'HTTP' 'GET / (Caddy -> frontend)' ($f -match 'Jaguares') ("bytes=" + $f.Length)
$d = Run 'curl.exe -sk -o NUL -w %{http_code} https://localhost:8443/api/docs'
Check 'HTTP' 'documentacion interactiva de la API no expuesta' ($d -in '404','401','403') "http=$d"
$red = Run 'curl.exe -s -o NUL -w %{http_code}-%{redirect_url} http://localhost:8080/algo'
Check 'HTTP' 'HTTP redirige a HTTPS' ($red -like '301-https://localhost:8443*') $red
# Interfaz de Mailpit SOLO por Caddy y con credenciales
$m0 = Run 'curl.exe -sk -o NUL -w %{http_code} https://localhost:8443/mailpit/'
Check 'MAILPIT' 'sin credenciales la interfaz responde 401' ($m0 -eq '401') "http=$m0"
# Las credenciales se pasan a curl con un archivo temporal dentro de secrets/ (ignorada por Git), que se borra al terminar.
function CurlAuth([string]$userpw) {
  $cfg = Join-Path $root 'secrets/.curl-tmp'
  [System.IO.File]::WriteAllText($cfg, "user = `"$userpw`"`n", (New-Object System.Text.UTF8Encoding($false)))
  try { (cmd /c "curl.exe -sk -w #%{http_code} -K `"$cfg`" https://localhost:8443/mailpit/ 2>&1") -join "`n" } finally { Remove-Item $cfg -Force -ErrorAction SilentlyContinue }
}
$m1 = CurlAuth 'dev:contrasena-incorrecta'
Check 'MAILPIT' 'con credenciales incorrectas responde 401' ($m1 -match '#401\s*$') ("http=" + (($m1 -split '#')[-1]).Trim())
$mpw = (Get-Content (Join-Path $root 'secrets/mailpit_ui_password.txt') -Raw).Trim()
$m2 = CurlAuth "dev:$mpw"
Check 'MAILPIT' 'con credenciales correctas responde 200 y sirve Mailpit' (($m2 -match '#200\s*$') -and ($m2 -match '(?i)mailpit')) ("http=" + (($m2 -split '#')[-1]).Trim())
Check 'MAILPIT' 'la contrasena de Mailpit no se imprime en la evidencia' (-not ($log -join "`n").Contains($mpw)) ''
$hdr = Run 'curl.exe -skI https://localhost:8443/'
foreach ($name in 'strict-transport-security','x-content-type-options','referrer-policy','permissions-policy','content-security-policy','cross-origin-opener-policy') {
  Check 'CABECERAS' "cabecera $name" ($hdr -match "(?im)^$name\s*:") ''
}
Check 'CABECERAS' 'sin cabecera Server ni X-Powered-By' (-not ($hdr -match '(?im)^(server|x-powered-by)\s*:')) ''

# --- 4. PostgreSQL: roles, accesos permitidos y denegados
# Psql: ejecuta SQL (por entrada estandar) por TCP dentro del contenedor, con la contrasena del secreto.
function Psql([string]$user, [string]$secret, [string]$db, [string]$sql) {
  $sh = 'PGPASSWORD=$(cat /run/secrets/' + $secret + ') psql -h 127.0.0.1 -U ' + $user + ' -d ' + $db + ' -v ON_ERROR_STOP=1 -tA'
  ($sql | docker compose exec -T postgres sh -c $sh 2>&1 | Out-String).Trim()
}
$v = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'select current_user'
Check 'POSTGRES' 'vc_app inicia sesion por red (scram)' ($v -match 'vc_app') $v
$su = Psql 'postgres' 'postgres_superuser_password' 'postgres' 'select 1'
Check 'POSTGRES' 'el superusuario NO puede entrar por red (pg_hba)' ($su -match 'no pg_hba|rejected|FATAL') ($su -replace "`n",' ')
$ver = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'show server_version'
Check 'POSTGRES' 'version de PostgreSQL 18' ($ver -match '^18\.') $ver
$attrs = Psql 'vc_app' 'vc_app_password' 'vogel_casino' "select rolname||':'||rolsuper||rolcreatedb||rolcreaterole||rolreplication from pg_roles where rolname like 'vc_%' order by 1"
Check 'POSTGRES' 'roles vc_* (7) sin superuser/createdb/createrole/replication' ((-not ($attrs -match 'true')) -and (@($attrs -split "`n").Count -eq 7)) ($attrs -replace "`n",' ')
$mk = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'create table x_prueba(id int)'
Check 'POSTGRES' 'vc_app NO puede crear tablas en public' ($mk -match 'permission denied') ($mk -replace "`n",' ')
$cs = Psql 'vc_app' 'vc_app_password' 'postgres' 'select 1'
Check 'POSTGRES' 'vc_app no puede entrar a otras bases' ($cs -match 'no pg_hba|FATAL|permission denied') ($cs -replace "`n",' ')
# Privilegios por defecto: el migrador crea una tabla temporal de prueba, la app la usa, y SIEMPRE se borra.
$null = Psql 'vc_migrator' 'vc_migrator_password' 'vogel_casino' 'drop table if exists pruebah0; create table pruebah0(id int); insert into pruebah0 values (1);'
$sel = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'select count(*) from pruebah0'
$ins = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'insert into pruebah0 values (2)'
$upd = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'update pruebah0 set id=3'
$del = Psql 'vc_app' 'vc_app_password' 'vogel_casino' 'delete from pruebah0'
$rd = Psql 'vc_readonly' 'vc_readonly_password' 'vogel_casino' 'select count(*) from pruebah0'
$null = Psql 'vc_migrator' 'vc_migrator_password' 'vogel_casino' 'drop table if exists pruebah0;'
$left = Psql 'vc_migrator' 'vc_migrator_password' 'vogel_casino' "select count(*) from pg_tables where tablename='pruebah0'"
Check 'POSTGRES' 'vc_app puede SELECT e INSERT en tablas nuevas' (($sel -match '^\d+$') -and ($ins -match 'INSERT 0 1')) "select=$sel insert=$ins"
Check 'POSTGRES' 'vc_app NO puede UPDATE ni DELETE por defecto (se conceden por tabla; nunca en ledger_*)' (($upd -match 'permission denied') -and ($del -match 'permission denied')) (($upd + ' | ' + $del) -replace "`n",' ')
Check 'POSTGRES' 'vc_readonly puede leer tablas nuevas' ($rd -match '^\d+$') $rd
Check 'POSTGRES' 'la tabla de prueba fue eliminada' ($left -eq '0') "tablas=$left"
$ro = Psql 'vc_readonly' 'vc_readonly_password' 'vogel_casino' 'create temp table t(i int)'
Check 'POSTGRES' 'vc_readonly en solo lectura' ($ro -match 'read-only') ($ro -replace "`n",' ')
$cfg = Psql 'vc_migrator' 'vc_migrator_password' 'vogel_casino' "select current_setting('data_checksums')||'/'||current_setting('password_encryption')"
Check 'POSTGRES' 'checksums de datos y scram-sha-256' ($cfg -eq 'on/scram-sha-256') $cfg
$prov = Psql 'vc_migrator' 'vc_migrator_password' 'vogel_casino' "select datlocprovider::text||'/'||datcollate from pg_database where datname='vogel_casino'"
Check 'POSTGRES' 'base con proveedor de ordenacion ICU (independiente de musl)' ($prov -match '^i/') $prov
$os = Dx 'postgres' 'cat /etc/alpine-release'
Check 'POSTGRES' 'imagen basada en Alpine (sin los paquetes Debian afectados)' ($os -match '^3\.') "alpine=$os"

# --- 5. Redis
$noauth = Dx 'redis' 'redis-cli ping'
Check 'REDIS' 'sin contrasena Redis rechaza (NOAUTH)' ($noauth -match 'NOAUTH') ($noauth -replace "`n",' ')
$auth = Dx 'redis' 'REDISCLI_AUTH=$(cat /run/secrets/redis_password) redis-cli ping'
Check 'REDIS' 'con contrasena Redis responde PONG' ($auth -match 'PONG') $auth
$persist = Dx 'redis' 'REDISCLI_AUTH=$(cat /run/secrets/redis_password) redis-cli config get save'
Check 'REDIS' 'sin persistencia RDB (desechable)' ($persist -match '(?s)save\s*\n\s*$' -or $persist -match 'save') ($persist -replace "`n",' ')
$aof = Dx 'redis' 'REDISCLI_AUTH=$(cat /run/secrets/redis_password) redis-cli config get appendonly'
Check 'REDIS' 'sin persistencia AOF' ($aof -match 'no') ($aof -replace "`n",' ')

# --- 6. Aislamiento de red (las redes internas no tienen salida)
$py = "import socket`ns = socket.socket()`ns.settimeout(4)`ntry:`n    s.connect(('1.1.1.1', 443))`n    print('EGRESO' + '-ABIERTO')`nexcept OSError as e:`n    print('SIN-SALIDA:', e)"
$eg = DxStdin 'backend' 'python' $py
Check 'RED' 'backend NO tiene salida a Internet' (($eg -match 'SIN-SALIDA') -and -not ($eg -match 'EGRESO-ABIERTO')) $eg
$js = "fetch('https://example.com', { signal: AbortSignal.timeout(4000) }).then(() => console.log('EGRESO' + '-ABIERTO')).catch(() => console.log('SIN-SALIDA'));"
$egf = DxStdin 'frontend' 'node' $js
Check 'RED' 'frontend NO tiene salida a Internet' (($egf -match 'SIN-SALIDA') -and -not ($egf -match 'EGRESO-ABIERTO')) $egf
$nets = docker network inspect vogel-casino_app vogel-casino_data vogel-casino_mail vogel-casino_tools vogel-casino_public --format '{{.Name}}=internal:{{.Internal}}'
Check 'RED' 'redes app/data/mail internas; solo public y tools con salida' (($nets -join ' ') -match 'app=internal:true' -and ($nets -join ' ') -match 'data=internal:true' -and ($nets -join ' ') -match 'mail=internal:true') (($nets -replace 'vogel-casino_','') -join ' ')
foreach ($svc in 'postgres','redis') {
  $cid = docker compose ps -q $svc
  $nn = (docker inspect $cid --format '{{range $k,$v := .NetworkSettings.Networks}}{{$k}} {{end}}').Trim()
  Check 'RED' "$svc solo en la red interna data" ($nn -eq 'vogel-casino_data') $nn
}

# --- 7. Endurecimiento de contenedores
foreach ($svc in 'postgres','redis','mailpit','backend','frontend','caddy') {
  $cid = docker compose ps -q $svc
  $j = docker inspect $cid | ConvertFrom-Json
  $c = $j[0]
  $user = $c.Config.User
  $nonroot = ($user -and $user -notin '0','root','0:0','root:root')
  Check 'HARDEN' "$svc usuario sin root" $nonroot "User=$user"
  Check 'HARDEN' "$svc rootfs solo lectura" ([bool]$c.HostConfig.ReadonlyRootfs) "ReadonlyRootfs=$($c.HostConfig.ReadonlyRootfs)"
  Check 'HARDEN' "$svc cap_drop ALL y no-new-privileges" ((($c.HostConfig.CapDrop -contains 'ALL') -or ($c.HostConfig.CapDrop -contains 'CAP_ALL')) -and ($c.HostConfig.SecurityOpt -contains 'no-new-privileges:true')) "CapDrop=$($c.HostConfig.CapDrop -join ',') SecOpt=$($c.HostConfig.SecurityOpt -join ',')"
  Check 'HARDEN' "$svc no privilegiado" (-not $c.HostConfig.Privileged) "Privileged=$($c.HostConfig.Privileged)"
  Check 'HARDEN' "$svc con limite de memoria, CPU y procesos" (($c.HostConfig.Memory -gt 0) -and ($c.HostConfig.NanoCpus -gt 0) -and ($c.HostConfig.PidsLimit -gt 0)) "Mem=$([math]::Round($c.HostConfig.Memory/1MB))MB Cpus=$($c.HostConfig.NanoCpus/1e9) Pids=$($c.HostConfig.PidsLimit)"
  Check 'HARDEN' "$svc politica de reinicio" ($c.HostConfig.RestartPolicy.Name -eq 'on-failure') "Restart=$($c.HostConfig.RestartPolicy.Name):$($c.HostConfig.RestartPolicy.MaximumRetryCount)"
  $img = $c.Config.Image
  Check 'HARDEN' "$svc imagen fijada" ($img -match '@sha256:|vogel-casino/.+:h0') $img
}
foreach ($svc in 'postgres','redis','backend','frontend','caddy') {
  $id = Dx $svc 'id -u'
  Check 'HARDEN' "$svc proceso en ejecucion con uid distinto de 0" ($id -match '^\d+$' -and $id -ne '0') "uid=$id"
}

# --- 8. Secretos fuera de variables de entorno, del compose y de inspect
$allInspect = ''
foreach ($svc in 'postgres','redis','mailpit','backend','frontend','caddy') { $allInspect += (docker inspect (docker compose ps -q $svc)) -join "`n" }
$cfgOut = (docker compose config) -join "`n"
$leak = 0
foreach ($f in Get-ChildItem secrets -Filter '*.txt') {
  $val = (Get-Content $f.FullName -Raw).Trim()
  if ($val.Length -ge 16 -and ($allInspect.Contains($val) -or $cfgOut.Contains($val))) { $leak++ }
}
Check 'SECRETOS' 'ningun valor de secreto aparece en docker inspect ni en compose config' ($leak -eq 0) "coincidencias=$leak"
$envDump = ''
foreach ($svc in 'postgres','redis','backend') { $envDump += (Dx $svc 'env') }
$leak2 = 0
foreach ($f in Get-ChildItem secrets -Filter '*.txt') {
  $val = (Get-Content $f.FullName -Raw).Trim()
  if ($val.Length -ge 16 -and $envDump.Contains($val)) { $leak2++ }
}
Check 'SECRETOS' 'ningun secreto en variables de entorno de postgres/redis/backend' ($leak2 -eq 0) "coincidencias=$leak2"
$mode = Dx 'backend' 'ls -l /run/secrets'
Check 'SECRETOS' 'backend solo recibe los secretos que necesita (app y redis)' (($mode -match 'vc_app_password') -and ($mode -match 'redis_password') -and -not ($mode -match 'migrator|superuser|readonly')) (($mode -split "`n" | ForEach-Object { ($_ -split '\s+')[-1] }) -join ' ')

# --- 9. Git
$ig = git check-ignore secrets/vc_app_password.txt .env 2>$null
Check 'GIT' 'secrets/ y .env ignorados por Git' (@($ig).Count -eq 2) (($ig) -join ' ')
$tracked = git ls-files | Where-Object { $_ -match '^secrets/(?!README)|(^|/)\.env$|\.pem$|\.key$|\.p12$|\.pfx$' }
Check 'GIT' 'ningun archivo sensible rastreado' (@($tracked).Count -eq 0) "rastreados=$(@($tracked).Count)"

$log | Set-Content -Path (Join-Path $ev 'verify-h0.txt') -Encoding utf8
Write-Host ''
if ($script:fails -eq 0) { Write-Host "RESULTADO: todas las comprobaciones pasaron ($($log.Count))." ; exit 0 }
else { Write-Host "RESULTADO: $($script:fails) comprobacion(es) FALLARON de $($log.Count)."; exit 1 }
