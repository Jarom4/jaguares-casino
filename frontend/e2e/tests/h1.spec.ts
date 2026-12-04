import { expect, test, type BrowserContext, type Locator, type Page } from "@playwright/test";
import { NEW_PASSWORD, PASSWORD, alerta, login, rand, registerAndVerify, tokenFromMail, totp, watchConsole } from "./helpers";

const SHOTS = "/results/capturas";

test.describe("H1 · jugador", () => {
  const email = `e2e.${rand()}@example.com`;
  const alias = `e2e_${rand()}`;

  test("la portada es honesta, responsive y sin violaciones de CSP", async ({ page }) => {
    const problems = watchConsole(page);
    await page.goto("/");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("casino digital");
    await expect(page.getByRole("heading", { name: "Siete maneras de jugar" })).toBeVisible();
    await expect(page.getByText("créditos exclusivamente virtuales").first()).toBeVisible();
    // Todo script en línea o externo lleva el nonce de la CSP.
    const sinNonce = await page.evaluate(() => [...document.querySelectorAll("script")].filter((s) => !s.nonce && !s.getAttribute("nonce")).length);
    expect(sinNonce).toBe(0);
    await page.screenshot({ path: `${SHOTS}/01-portada-escritorio.png`, fullPage: true });
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("registro → correo → verificación (token en el fragmento, se borra de la URL)", async ({ page, request }) => {
    const problems = watchConsole(page);
    await page.goto("/registro");
    await page.screenshot({ path: `${SHOTS}/02-registro.png` });
    // Sin los requisitos no se envía nada y se explica qué falta (frase larga + declaración de edad).
    const submit = page.getByRole("button", { name: "Crear cuenta" });
    await page.getByLabel("Correo electrónico").fill(email);
    await page.getByLabel("Alias público").fill(alias);
    await page.getByLabel("Contraseña", { exact: true }).fill("corta");
    await submit.click();
    await expect(page.getByText("Para crear tu cuenta falta:")).toBeVisible();
    await expect(page.getByText(/al menos 15 caracteres/)).toBeVisible();
    await expect(page.getByText(/mayoría de edad/)).toBeVisible();
    await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
    await page.getByLabel(/Declaro que soy mayor de 18/).check();
    await expect(page.getByText("Para crear tu cuenta falta:")).toBeHidden();
    await submit.click();
    await expect(page.getByText("Revisa tu correo")).toBeVisible();

    // Sin verificar el correo no se entra.
    await login(page, email);
    await expect(page.getByText(/verificar tu correo/i)).toBeVisible();

    const token = await tokenFromMail(request, email, "Verifica");
    await page.goto(`/verificar-correo#token=${token}`);
    await expect(page.getByText("Correo verificado")).toBeVisible();
    expect(page.url()).not.toContain("token"); // el token se retira de la barra de direcciones
    // El enlace es de un solo uso (se navega a otra ruta antes: un cambio solo de fragmento no recarga la página).
    await page.goto("/");
    await page.goto(`/verificar-correo#token=${token}`);
    await expect(page.getByText(/no es válido o ya caducó/i)).toBeVisible();
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("alias malicioso rechazado y sin inyección de HTML", async ({ page }) => {
    await page.goto("/registro");
    await page.getByLabel("Correo electrónico").fill(`e2e.xss.${rand()}@example.com`);
    await page.getByLabel("Alias público").fill("<img src=x onerror=alert(1)>");
    await page.getByLabel("Contraseña", { exact: true }).fill(PASSWORD);
    await page.getByLabel(/Declaro que soy mayor de 18/).check();
    await page.getByRole("button", { name: "Crear cuenta" }).click();
    await expect(alerta(page)).toContainText("alias");
    expect(await page.locator("img[src='x']").count()).toBe(0);
  });

  test("inicio de sesión, cookie segura, perfil, sesiones y cierre", async ({ page, context }) => {
    const problems = watchConsole(page);
    await login(page, email, "contrasena-equivocada-1234");
    await expect(alerta(page)).toContainText("incorrectos");
    await login(page, email);
    await expect(page).toHaveURL(/\/perfil$/);
    await expect(page.getByRole("heading", { level: 1 })).toContainText(`Hola, ${alias}`);
    await page.screenshot({ path: `${SHOTS}/03-perfil.png`, fullPage: true });

    // Cookie de sesión: __Host-, HttpOnly, Secure, SameSite=Lax y NO visible para JavaScript.
    const cookie = (await context.cookies()).find((c) => c.name === "__Host-vc_session");
    expect(cookie).toBeTruthy();
    expect(cookie).toMatchObject({ httpOnly: true, secure: true, sameSite: "Lax", path: "/" });
    expect(await page.evaluate(() => document.cookie)).not.toContain("vc_session");

    // Sesiones activas
    await expect(page.getByText("esta sesión")).toBeVisible();

    // Cambiar el alias y el avatar
    const nuevo = `${alias}_x`.slice(0, 24);
    await page.getByLabel("Alias", { exact: true }).fill(nuevo);
    await page.getByLabel("Color del avatar").selectOption("cobre");
    await page.getByRole("button", { name: "Guardar cambios" }).click();
    await expect(page.getByText("Perfil actualizado.")).toBeVisible();
    await expect(page.getByRole("heading", { level: 1 })).toContainText(`Hola, ${nuevo}`);

    // CSRF desde el navegador: una mutación sin el token por sesión se rechaza aunque lleve la cookie.
    const sinToken = await page.evaluate(async () => {
      const r = await fetch("/api/v1/auth/logout", { method: "POST", headers: { "Content-Type": "application/json" }, body: "{}" });
      return r.status;
    });
    expect(sinToken).toBe(403);
    await expect(page.getByText(`Hola, ${nuevo}`)).toBeVisible(); // seguimos con sesión

    // Cierre de sesión
    await page.getByRole("button", { name: "Salir" }).click();
    await expect(page.getByRole("link", { name: "Entrar" }).first()).toBeVisible();
    await page.goto("/perfil");
    await expect(page).toHaveURL(/\/entrar$/); // ruta protegida
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("recuperación de acceso por correo (un solo uso)", async ({ page, request }) => {
    await page.goto("/recuperar");
    await page.getByLabel("Correo electrónico").fill(email);
    await page.getByRole("button", { name: "Enviar enlace" }).click();
    await expect(page.getByText("Revisa tu correo")).toBeVisible();
    const token = await tokenFromMail(request, email, "Restablece");
    await page.goto(`/restablecer#token=${token}`);
    await page.getByLabel("Nueva contraseña").fill(NEW_PASSWORD);
    await page.getByRole("button", { name: "Cambiar contraseña" }).click();
    await expect(page.getByText("Contraseña actualizada")).toBeVisible();
    await page.goto("/");
    await page.goto(`/restablecer#token=${token}`);
    await page.getByLabel("Nueva contraseña").fill(`${NEW_PASSWORD} otra vez`);
    await page.getByRole("button", { name: "Cambiar contraseña" }).click();
    await expect(alerta(page)).toContainText("no es válido o ya caducó");
    await login(page, email, NEW_PASSWORD);
    await expect(page).toHaveURL(/\/perfil$/);
  });

  test("cambiar la contraseña desde el perfil", async ({ page }) => {
    await login(page, email, NEW_PASSWORD);
    await expect(page).toHaveURL(/\/perfil$/);
    await page.getByLabel("Contraseña actual").fill(NEW_PASSWORD);
    await page.getByLabel("Nueva contraseña").fill(PASSWORD);
    await page.getByRole("button", { name: "Cambiar contraseña" }).click();
    await expect(page.getByText(/Contraseña actualizada/)).toBeVisible();
  });

  test("un jugador no puede entrar a la administración", async ({ page, request }) => {
    await login(page, email, PASSWORD);
    await expect(page).toHaveURL(/\/perfil$/); // esperar a que termine el inicio de sesión antes de navegar
    await page.goto("/admin");
    await expect(page).toHaveURL(/\/perfil$/);
    const api = await page.evaluate(async () => (await fetch("/api/v1/admin/users")).status);
    expect(api).toBe(403);
    void request;
  });

  test("fuerza bruta: tras varios fallos la interfaz informa el bloqueo", async ({ page }) => {
    const victima = `e2e.fb.${rand()}@example.com`;
    for (let i = 0; i < 5; i++) {
      await login(page, victima, `intento-incorrecto-${i}-xxxxxxxx`);
      await expect(alerta(page)).toBeVisible();
    }
    await expect(alerta(page)).toContainText("Demasiados intentos");
    await page.screenshot({ path: `${SHOTS}/04-bloqueo.png` });
  });
});

test.describe("H1 · administrador con segundo factor", () => {
  const adminEmail = process.env.E2E_ADMIN_EMAIL ?? "";
  const adminPw = process.env.E2E_ADMIN_PW ?? "";
  test.skip(!adminEmail || !adminPw, "Sin administrador de prueba (lo crea ops/scripts/e2e.ps1)");

  test("alta obligatoria de TOTP, panel, step-up y verificación de auditoría", async ({ page, request, context }) => {
    const problems = watchConsole(page);
    // Crea un jugador "víctima" para la revocación.
    const victimEmail = `e2e.v.${rand()}@example.com`;
    const victimAlias = `e2e_v${rand()}`;
    await registerAndVerify(page, request, victimEmail, victimAlias);
    await context.clearCookies();

    await login(page, adminEmail, adminPw);
    await expect(page).toHaveURL(/\/mfa$/); // MFA obligatorio: no hay acceso sin configurarlo
    expect((await page.goto("/admin"))?.url()).toMatch(/\/mfa$/);
    await page.getByTestId("choose-totp").click();
    await page.getByTestId("begin-totp").click();
    // El QR se genera en el servidor local y llega como imagen (data URI): ninguna petición sale a servicios externos.
    const qr = page.getByTestId("totp-qr");
    await expect(qr).toBeVisible();
    expect(await qr.getAttribute("src")).toMatch(/^data:image\/svg\+xml;base64,/);
    // El secreto NO está en la página hasta que la persona pide la clave manual.
    await expect(page.getByTestId("totp-secret")).toHaveCount(0);
    await page.getByTestId("show-secret").click();
    const secret = (await page.getByTestId("totp-secret").innerText()).replace(/\s/g, "");
    await page.screenshot({ path: `${SHOTS}/05-alta-mfa.png` });
    await page.getByLabel("Código de 6 dígitos").fill("000000");
    await page.getByRole("button", { name: "Confirmar y activar" }).click();
    await expect(alerta(page)).toContainText("no es válido");
    await page.getByLabel("Código de 6 dígitos").fill(totp(secret));
    await page.getByRole("button", { name: "Confirmar y activar" }).click();
    await expect(page.getByText("Segundo factor activado")).toBeVisible();
    const codes = await page.getByRole("list", { name: "Códigos de recuperación" }).locator("li").allInnerTexts();
    expect(codes).toHaveLength(10);
    await page.screenshot({ path: `${SHOTS}/06-codigos-recuperacion.png` });
    await expect(page.getByRole("button", { name: "Continuar" })).toBeDisabled();
    await page.getByLabel("Ya guardé mis códigos de recuperación.").check();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page).toHaveURL(/\/perfil$/);

    // Panel administrativo
    await page.getByRole("link", { name: "Administración" }).first().click();
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Panel de administración");
    // El panel pagina de 15 en 15 y la base de desarrollo acumula usuarios de pruebas E2E anteriores: se pulsa
    // «Cargar más» hasta que aparezca la víctima (antes se asumía que cabía en la primera página).
    // El tope de pulsaciones debe superar a los usuarios acumulados (la víctima es la más nueva y sale al final).
    test.setTimeout(600_000);
    for (let i = 0; i < 1_000 && !(await page.getByText(victimEmail).isVisible()); i++) {
      const more = page.getByRole("button", { name: "Cargar más" });
      await more.waitFor({ state: "visible", timeout: 4000 }).catch(() => undefined); // el botón no existe mientras carga
      if (!(await more.isVisible())) break;
      await more.click();
      await page.waitForTimeout(600);
    }
    await expect(page.getByText(victimEmail)).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/07-admin.png`, fullPage: true });

    // Verificar la auditoría
    await page.getByRole("button", { name: "Verificar ahora" }).click();
    // recorre TODAS las cadenas: con miles de usuarios de prueba acumulados tarda más de 10 s
    await expect(page.getByText("Cadenas íntegras")).toBeVisible({ timeout: 120_000 });

    // Fase 2: ficha del usuario y las demás secciones del panel (solo lectura: aquí no se suspende ni se pausa nada)
    await page.getByRole("button", { name: `Ver ficha de ${victimAlias}`, exact: true }).click();
    await expect(page.getByTestId("user-detail")).toContainText(victimEmail);
    await expect(page.getByRole("button", { name: "Suspender cuenta" })).toBeDisabled(); // sin motivo no se puede
    await page.getByRole("button", { name: "Cerrar ficha" }).click();
    await page.getByRole("tab", { name: "Monitoreo" }).click();
    await expect(page.getByTestId("monitor")).toContainText("En línea");
    await page.getByRole("tab", { name: "Juegos" }).click();
    for (const id of ["dados", "blackjack", "ruleta", "baccarat", "casino_holdem", "crash", "futbol_1x2"]) await expect(page.getByTestId(`game-row-${id}`)).toBeVisible();
    await page.getByRole("tab", { name: "Reportes" }).click();
    await expect(page.getByText("Resultado de la casa")).toBeVisible();
    await page.getByRole("tab", { name: "Deportes" }).click();
    await expect(page.getByText("Exposición por partido")).toBeVisible();
    await expect(page.getByText("Premier League")).toBeVisible();
    await page.screenshot({ path: `${SHOTS}/07b-admin-deportes.png`, fullPage: true });
    await page.getByRole("tab", { name: "Usuarios" }).click();

    // El administrador NO recibe billetera de jugador automáticamente
    await page.goto("/billetera");
    await expect(page.getByText("Sin billetera de jugador")).toBeVisible();
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Panel de administración");

    // Acción sensible: pide segundo factor reciente (step-up) solo si pasaron más de 10 min; aquí es reciente → directo.
    // SOLO la víctima de esta prueba: el panel puede mostrar cuentas de otras ejecuciones y no se tocan.
    // Al volver al panel la lista empieza en la primera página: se busca por su correo.
    await page.getByTestId("user-search").fill(victimEmail);
    await page.getByRole("button", { name: "Buscar" }).click();
    await page.getByRole("button", { name: `Revocar sesiones de ${victimAlias}`, exact: true }).click();
    await expect(page.getByText(/Se revocaron \d+ sesión/)).toBeVisible();

    // Cerrar sesión y volver a entrar: ahora se pide el segundo factor (código de recuperación, de un solo uso).
    await page.getByRole("button", { name: "Salir" }).click();
    await login(page, adminEmail, adminPw);
    await expect(page).toHaveURL(/\/mfa$/);
    expect((await page.goto("/admin"))?.url()).toMatch(/\/mfa$/); // con solo la contraseña no hay acceso
    await page.getByLabel("Código").fill("123456");
    await page.getByRole("button", { name: "Verificar código" }).click();
    await expect(alerta(page)).toContainText("no es válido");
    await page.getByLabel("Código").fill(codes[0]);
    await page.getByRole("button", { name: "Verificar código" }).click();
    await expect(page).toHaveURL(/\/perfil$/);
    expect(problems, problems.join("\n")).toEqual([]);
  });
});

/** Autenticador VIRTUAL de Chromium (CDP, dominio WebAuthn). No es una llave física. */
async function virtualAuthenticator(page: Page, context: BrowserContext) {
  const cdp = await context.newCDPSession(page);
  await cdp.send("WebAuthn.enable");
  const { authenticatorId } = await cdp.send("WebAuthn.addVirtualAuthenticator", {
    options: {
      protocol: "ctap2",
      transport: "usb",
      hasResidentKey: false,
      hasUserVerification: true,
      isUserVerified: true,
      automaticPresenceSimulation: true,
    },
  });
  return { cdp, authenticatorId };
}

test.describe("H1 · administrador con llave de seguridad (autenticador virtual de Chromium)", () => {
  const email = process.env.E2E_ADMIN2_EMAIL ?? "";
  const pw = process.env.E2E_ADMIN2_PW ?? "";
  test.skip(!email || !pw, "Sin administrador de prueba (lo crea ops/scripts/e2e.ps1)");

  test("alta obligatoria con llave, acceso con llave, protección del último factor y revocación", async ({ page, context }) => {
    const problems = watchConsole(page);
    const { cdp, authenticatorId } = await virtualAuthenticator(page, context);

    await login(page, email, pw);
    await expect(page).toHaveURL(/\/mfa$/); // MFA obligatorio para administradores
    await page.getByTestId("choose-key").click();
    await page.getByLabel("Nombre de la llave").fill("Llave virtual de pruebas");
    await page.getByTestId("register-key").click();
    await expect(page.getByText("Segundo factor activado")).toBeVisible();
    const codes = await page.getByRole("list", { name: "Códigos de recuperación" }).locator("li").allInnerTexts();
    expect(codes).toHaveLength(10);
    await page.getByLabel("Ya guardé mis códigos de recuperación.").check();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page).toHaveURL(/\/perfil$/);
    await page.screenshot({ path: `${SHOTS}/08-llave-registrada.png`, fullPage: true });

    // El autenticador guardó una credencial; el servidor solo conoce la clave pública.
    expect((await cdp.send("WebAuthn.getCredentials", { authenticatorId })).credentials).toHaveLength(1);
    await expect(page.getByTestId("key-row")).toHaveCount(1);
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Panel de administración");

    // Cerrar sesión y entrar: contraseña + llave.
    await page.getByRole("button", { name: "Salir" }).click();
    await login(page, email, pw);
    await expect(page).toHaveURL(/\/mfa$/);
    expect((await page.goto("/admin"))?.url()).toMatch(/\/mfa$/); // solo con la contraseña no hay acceso
    await page.getByTestId("use-key").click();
    await expect(page).toHaveURL(/\/perfil$/);
    await page.goto("/admin");
    await expect(page.getByRole("heading", { level: 1 })).toContainText("Panel de administración");
    await page.goto("/perfil");

    // Un administrador no puede quedarse sin segundo factor: la única llave no se puede revocar.
    await page.getByTestId("revoke-key").click();
    await expect(alerta(page)).toContainText(/último|segundo factor/i);
    await expect(page.getByTestId("key-row")).toHaveCount(1);

    // La misma llave no se puede registrar dos veces (el servidor la excluye y el navegador lo rechaza).
    await page.getByTestId("add-key").click();
    await page.getByLabel("Nombre de la llave").fill("Duplicada");
    await page.getByTestId("confirm-add-key").click();
    await expect(alerta(page)).toContainText("ya está registrada");
    await expect(page.getByTestId("key-row")).toHaveCount(1);

    // Con una segunda llave (otro autenticador virtual) sí se puede revocar la primera.
    await cdp.send("WebAuthn.removeVirtualAuthenticator", { authenticatorId });
    const segundo = await cdp.send("WebAuthn.addVirtualAuthenticator", {
      options: { protocol: "ctap2", transport: "usb", hasResidentKey: false, hasUserVerification: true, isUserVerified: true, automaticPresenceSimulation: true },
    });
    await page.getByLabel("Nombre de la llave").fill("Segunda llave");
    await page.getByTestId("confirm-add-key").click();
    await expect(page.getByTestId("key-row")).toHaveCount(2);
    await page.getByTestId("key-row").first().getByTestId("revoke-key").click();
    await expect(page.getByTestId("key-row")).toHaveCount(1);
    await expect(page.getByTestId("key-row")).toContainText("Segunda llave");

    // Con una llave sin credencial (autenticador sin la clave) el acceso falla de forma limpia.
    await cdp.send("WebAuthn.clearCredentials", { authenticatorId: segundo.authenticatorId });
    await page.getByRole("button", { name: "Salir" }).click();
    await login(page, email, pw);
    await page.getByTestId("use-key").click();
    await expect(alerta(page)).toBeVisible();
    await expect(page).toHaveURL(/\/mfa$/);
    // Los códigos de recuperación siguen funcionando.
    await page.getByLabel("Código").fill(codes[1]);
    await page.getByRole("button", { name: "Verificar código" }).click();
    await expect(page).toHaveURL(/\/perfil$/);
    expect(problems, problems.join("\n")).toEqual([]);
  });
});

test.describe("H1 · jugador con llave de seguridad opcional", () => {
  test("alta voluntaria desde el perfil y acceso con llave", async ({ page, request, context }) => {
    await virtualAuthenticator(page, context);
    const email = `e2e.wk.${rand()}@example.com`;
    await registerAndVerify(page, request, email, `e2e_wk${rand()}`);
    await login(page, email);
    await expect(page).toHaveURL(/\/perfil$/);
    await page.getByRole("link", { name: "Activar" }).click();
    await page.getByTestId("choose-key").click();
    await page.getByLabel("Nombre de la llave").fill("Mi llave");
    await page.getByTestId("register-key").click();
    await page.getByLabel("Ya guardé mis códigos de recuperación.").check();
    await page.getByRole("button", { name: "Continuar" }).click();
    await expect(page.getByText(/Activada · 1 llave/)).toBeVisible();

    await page.getByRole("button", { name: "Salir" }).click();
    await login(page, email);
    await expect(page).toHaveURL(/\/mfa$/);
    await page.getByTestId("use-key").click();
    await expect(page).toHaveURL(/\/perfil$/);
  });
});

test.describe("H2 · billetera y clasificación", () => {
  /** Compara los dígitos del importe mostrado (el separador de miles depende del idioma del navegador). */
  const credits = (loc: Locator, n: number) => expect.poll(async () => (await loc.innerText()).replace(/\D/g, "")).toBe(String(n));

  test("saldo inicial al verificar el correo, bono con cuenta atrás, historial y clasificación", async ({ page, request }) => {
    const problems = watchConsole(page);
    const email = `e2e.w.${rand()}@example.com`;
    const alias = `e2e_w${rand()}`;
    await registerAndVerify(page, request, email, alias);
    await login(page, email);
    await expect(page).toHaveURL(/\/perfil$/);
    await page.getByRole("navigation", { name: "Principal" }).getByRole("link", { name: "Billetera" }).click();
    await expect(page).toHaveURL(/\/billetera$/);
    // 10,000 créditos concedidos una sola vez al verificar el correo; todo viene del servidor
    await credits(page.getByTestId("balance-available"), 10000);
    await expect(page.getByTestId("balance-reserved")).toHaveText("0");
    await expect(page.getByTestId("balance-surplus")).toHaveText("0");
    await credits(page.getByTestId("balance-net-worth"), 10000);
    await expect(page.getByTestId("recharge-status")).toContainText("patrimonio total");
    await expect(page.getByTestId("release-status")).toContainText("No tienes excedente");
    await expect(page.getByTestId("history-item")).toHaveCount(1);
    await expect(page.getByTestId("history-item").first()).toContainText("Saldo inicial");
    await page.screenshot({ path: `${SHOTS}/09-billetera-inicial.png`, fullPage: true });

    // Bono diario: se reclama una vez y empieza la cuenta atrás de 24 h
    await page.getByTestId("bonus-claim").click();
    await credits(page.getByTestId("balance-available"), 11000);
    await expect(page.getByTestId("bonus-claim")).toHaveCount(0); // el servidor ya no lo permite: no se ofrece
    await expect(page.getByTestId("bonus-status").getByTestId("countdown")).toBeVisible();
    await expect(page.getByTestId("history-item")).toHaveCount(2);
    await expect(page.getByTestId("history-item").first()).toContainText("Bono diario");
    await page.screenshot({ path: `${SHOTS}/10-billetera-bono.png`, fullPage: true });
    // recargar la página conserva el estado (viene del servidor, no del navegador)
    await page.reload();
    await credits(page.getByTestId("balance-available"), 11000);
    await expect(page.getByTestId("bonus-claim")).toHaveCount(0);
    expect(await page.evaluate(() => JSON.stringify(localStorage) + JSON.stringify(sessionStorage))).not.toMatch(/11000|10000|balance/i);

    // Clasificación por patrimonio total
    await page.getByRole("navigation", { name: "Principal" }).getByRole("link", { name: "Clasificación" }).click();
    await expect(page).toHaveURL(/\/clasificacion$/);
    await expect(page.getByTestId("leaderboard-row").filter({ hasText: alias })).toContainText("tú");
    await expect(page.getByTestId("my-rank")).toContainText("#");
    await page.screenshot({ path: `${SHOTS}/11-clasificacion.png`, fullPage: true });
    expect(problems, problems.join("\n")).toEqual([]);
  });

  test("las llamadas de billetera sin sesión se rechazan y la interfaz exige iniciar sesión", async ({ page }) => {
    await page.goto("/billetera");
    await expect(page).toHaveURL(/\/entrar$/);
    const status = await page.evaluate(async () => (await fetch("/api/v1/wallet")).status);
    expect(status).toBe(401);
  });

  test.describe("en teléfono", () => {
    test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });
    test("la billetera no desborda horizontalmente", async ({ page, request }) => {
      const email = `e2e.wm.${rand()}@example.com`;
      await registerAndVerify(page, request, email, `e2e_wm${rand()}`);
      await login(page, email);
      await expect(page).toHaveURL(/\/perfil$/);
      await page.goto("/billetera");
      await credits(page.getByTestId("balance-available"), 10000);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await page.screenshot({ path: `${SHOTS}/movil-billetera.png`, fullPage: true });
      await page.goto("/clasificacion");
      await expect(page.getByTestId("leaderboard-row").first()).toBeVisible();
      expect(await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth)).toBeLessThanOrEqual(1);
    });
  });
});

test.describe("H1 · móvil", () => {
  test.use({ viewport: { width: 390, height: 844 }, hasTouch: true, isMobile: true });

  for (const ruta of ["/", "/entrar", "/registro"]) {
    test(`sin desbordamiento horizontal en ${ruta}`, async ({ page }) => {
      await page.goto(ruta);
      const overflow = await page.evaluate(() => document.documentElement.scrollWidth - window.innerWidth);
      expect(overflow).toBeLessThanOrEqual(1);
      await page.screenshot({ path: `${SHOTS}/movil-${ruta === "/" ? "portada" : ruta.slice(1)}.png`, fullPage: true });
    });
  }

  test("el menú móvil abre y navega", async ({ page }) => {
    await page.goto("/");
    await page.getByRole("button", { name: "Abrir menú" }).click();
    await page.getByRole("navigation", { name: "Principal móvil" }).getByRole("link", { name: "Crear cuenta" }).click();
    await expect(page).toHaveURL(/\/registro$/);
  });
});
