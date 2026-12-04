# Jugar desde el teléfono (misma Wi-Fi)

El acceso por red local es **opcional y está apagado por defecto**. No publica nada en Internet: no usa túneles, servicios externos, UPnP ni reenvío de puertos.

## 1. Antes de empezar

- La computadora y el teléfono deben estar en **la misma red Wi-Fi de tu casa**. No uses la **red de invitados** (suele aislar los dispositivos) ni redes públicas, de escuela o cafetería.
- Algunos routers tienen **aislamiento de clientes** (AP isolation). Si está activo, el teléfono no podrá ver la computadora.
- **No cambies el perfil de red de Windows.** En esta PC el Firewall está desactivado en los perfiles Privado y Dominio; la Wi-Fi está como «Pública» y así conviene dejarla.

## 2. Encender y apagar el casino

Abre PowerShell en la carpeta del proyecto (`C:\Users\Kidin\.gemini\antigravity\scratch\vogel-casino`) con Docker Desktop abierto.

Iniciar solo para la computadora:

```powershell
docker compose up -d --wait
```

Activar el acceso del teléfono la **primera vez en tu red de casa** (guarda la «huella» del router):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-start.ps1 -ConfiarEnEstaRed
```

Las siguientes veces:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-start.ps1
```

Si la computadora está en otra red (otro router), el script **se niega** a abrir la LAN.

Apagar el acceso del teléfono (el casino sigue en la computadora):

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File ops/scripts/lan-stop.ps1
```

Detener todo el casino:

```powershell
docker compose stop
```

> Apaga la red local antes de llevarte la computadora a otra Wi-Fi. Si reinicias la computadora, vuelve a ejecutar `lan-start.ps1`. Cualquier `docker compose up -d` normal también devuelve el casino a «solo computadora».

## 3. Direcciones

| Desde | Dirección |
|---|---|
| La computadora | `https://localhost:8443` |
| El teléfono | `https://IP-DE-LA-PC:8443`. Al 24-nov-2026 la IP es `192.168.100.4`: **`https://192.168.100.4:8443`** |

La IP la asigna el router y **puede cambiar** (reinicio del router, otra red). Para verla:

```powershell
Get-NetIPConfiguration | Where-Object IPv4DefaultGateway | ForEach-Object { $_.InterfaceAlias + '  ' + $_.IPv4Address.IPAddress }
```

También la imprime `lan-start.ps1`. Si cambió, vuelve a ejecutarlo: emite un certificado nuevo para la IP nueva **sin que tengas que reinstalar nada en el teléfono**. Si quieres que no cambie, reserva la IP en el router (DHCP estático); es opcional y lo haces tú.

## 4. Instalar el certificado en el teléfono (una sola vez)

El archivo es `secrets\lan\vogel-casino-ca.crt` (se crea al ejecutar `lan-start.ps1`). Es la parte **pública** de la autoridad de tu casino. **Nunca copies `ca.key` ni `server.key`.**

Pásalo al teléfono por **cable USB**, Quick Share o AirDrop (evita enviarlo por servicios en la nube).

Antes de aceptar, comprueba que la **huella SHA-256** que muestra el teléfono coincide con la que imprimió `lan-start.ps1` (`ca_huella_sha256=...`).

Esta autoridad tiene **restricciones de nombre**: solo puede certificar direcciones privadas (`10.x`, `172.16–31.x`, `192.168.x`, `127.x`) y `localhost`. Aunque alguien robara su clave, no serviría para suplantar un sitio de Internet. Caduca en 2 años.

### Android
Los nombres varían un poco según la marca.
1. Ajustes → busca «certificado» (suele estar en *Seguridad y privacidad → Más ajustes de seguridad → Cifrado y credenciales*).
2. *Instalar un certificado* → **Certificado de CA** → *Instalar de todos modos*.
3. Elige `vogel-casino-ca.crt`. Android pedirá tu PIN y avisará que «la red puede estar supervisada»: es el aviso normal de cualquier CA propia.
4. Abre **Chrome** y entra a la dirección. Firefox para Android usa su propio almacén y no se recomienda.

Para quitarlo: *Cifrado y credenciales → Credenciales de usuario* → VOGEL CASINO → Quitar.

### iPhone / iPad
1. Envía el archivo al iPhone (AirDrop) y ábrelo: dirá «Perfil descargado».
2. *Ajustes → General → VPN y gestión de dispositivos* → perfil de VOGEL CASINO → **Instalar**.
3. **Paso obligatorio:** *Ajustes → General → Información → Ajustes de confianza de certificados* → activa la confianza total para «VOGEL CASINO CA local».
4. Abre Safari y entra a la dirección.

Para quitarlo: *VPN y gestión de dispositivos* → perfil → Eliminar.

## 5. Comprobar que funciona

1. En la computadora, `lan-start.ps1` debe terminar con **RED LOCAL ACTIVADA**.
2. En el teléfono abre `https://IP:8443/api/health`. Debe mostrar `{"status":"ok"}` **sin ningún aviso de certificado**.
3. Entra en `https://IP:8443`, inicia sesión y abre Ruleta, Dados o Blackjack.

| Si pasa esto | Revisa |
|---|---|
| No carga (tiempo agotado) | Misma Wi-Fi, no es la red de invitados, el router no aísla clientes, la LAN está activada, la IP no cambió. Desactiva los datos móviles o la VPN del teléfono. |
| «La conexión no es privada» | Falta instalar o confiar el certificado (en iPhone, el paso 3). **No** pulses «continuar de todos modos»: instala el certificado. |
| «Solicitud rechazada por seguridad» | Entra exactamente con `https://IP:8443` (la misma IP que muestra el script). |

## 6. Qué cambia desde el teléfono

- Se puede iniciar y cerrar sesión y jugar a los tres juegos.
- **Registro y recuperación de contraseña:** hazlos en la computadora. Los correos son de prueba (Mailpit) y solo se leen allí; Mailpit no se expone a la red.
- **Administración:** solo desde la computadora (la LAN la bloquea).
- **Llaves de seguridad / passkeys:** no funcionan al entrar por una IP (norma WebAuthn). El código TOTP sí.

## 7. Protección opcional adicional (requiere administrador)

Windows ya tiene una regla de Docker que permite conexiones entrantes en redes públicas. Si quieres que el puerto 8443 rechace además cualquier origen que no sea de tu intranet, puedes crear **tú** esta regla en un PowerShell de administrador (el proyecto no cambia el firewall):

```powershell
New-NetFirewallRule -DisplayName "VOGEL CASINO 8443 sin Internet" -Direction Inbound -Protocol TCP -LocalPort 8443 -RemoteAddress Internet -Action Block
```

No se ha probado en este equipo. Para quitarla: `Remove-NetFirewallRule -DisplayName "VOGEL CASINO 8443 sin Internet"`.
