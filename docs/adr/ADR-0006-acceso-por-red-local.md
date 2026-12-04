# ADR-0006 · Acceso por red local (H6)

Estado: aceptada (24-nov-2026), a petición del propietario.

**Decisión.** El modo LAN es una capa opcional (`docker-compose.lan.yml` + `lan-start.ps1`), nunca el comportamiento por defecto. Caddy añade un sitio distinto en el 8444 del contenedor, publicado solo en la IPv4 privada del equipo, más estrecho que el de localhost. El backend acepta un origen exacto por canal. HTTPS con una CA propia persistente con restricciones de nombre a redes privadas.

**Alternativas descartadas.** HTTP en la LAN (rompe cookies seguras y expone credenciales); CA interna de Caddy persistida (sin restricciones de nombre: instalarla en el teléfono permitiría suplantar cualquier sitio si se filtrara su clave); publicar en 0.0.0.0; túneles o servicios de terceros; cambiar el perfil de red o el firewall automáticamente.

**Consecuencias.** El usuario instala la CA una vez; si cambia la IP solo se reemite el certificado del servidor. Docker Desktop oculta la IP del cliente. Registro, correo y administración quedan en la computadora. El riesgo residual de Caddy aceptado antes «solo para localhost» ya no se arrastra: la dependencia vulnerable se eliminó antes de abrir la LAN.
