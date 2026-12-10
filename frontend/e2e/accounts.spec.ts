import { test, expect, type Page, type BrowserContext } from "@playwright/test";

const password = "browser test passphrase 2026";
let requestOwnerState:
  Awaited<ReturnType<BrowserContext["storageState"]>> | undefined;
let approvalAdminState:
  Awaited<ReturnType<BrowserContext["storageState"]>> | undefined;
let processingAccountantState:
  Awaited<ReturnType<BrowserContext["storageState"]>> | undefined;
async function resume(
  page: Page,
  state: typeof approvalAdminState,
  email: string,
) {
  if (state) {
    await page.context().addCookies(state.cookies);
    await page.goto("/");
  } else await login(page, email);
  await expect(
    page.getByRole("button", { name: /^(Projects|Projekty)$/, exact: true }),
  ).toBeVisible();
}
async function login(page: Page, email: string) {
  await page.goto("/");
  await page.getByLabel("Adres e-mail", { exact: true }).fill(email);
  await page.getByLabel("Hasło", { exact: true }).fill(password);
  await page.getByRole("button", { name: "Zaloguj się", exact: true }).click();
  await expect(
    page.getByRole("button", { name: "Zaloguj się", exact: true }),
  ).not.toBeVisible();
}

test("manager sees assigned project and cannot use admin APIs", async ({
  page,
}) => {
  await login(page, "manager@example.org");
  await expect(
    page.getByRole("button", { name: "Użytkownicy", exact: true }),
  ).toHaveCount(0);
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Educational MUN 1", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Educational MUN 2", { exact: true }),
  ).toHaveCount(0);
  expect((await page.request.get("/api/admin/users")).status()).toBe(403);
  await page.getByRole("button", { name: "Menu konta", exact: true }).click();
  await page.getByRole("menuitem", { name: "Język", exact: true }).hover();
  await page
    .getByRole("menuitemradio", { name: "English", exact: true })
    .click();
  await page.getByRole("button", { name: "Account menu", exact: true }).click();
  await page.getByRole("menuitem", { name: "Appearance", exact: true }).hover();
  await page.getByRole("menuitemradio", { name: "Dark", exact: true }).click();
  await expect(page.locator("html")).toHaveClass("dark");
});

test("project creation persists a Material icon and selector context", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await page.getByRole("button", { name: "Nowy projekt", exact: true }).click();
  await page.getByLabel("Kod projektu", { exact: true }).fill("UI-MATERIAL");
  await page
    .getByLabel("Nazwa projektu", { exact: true })
    .fill("MUN z ikoną Material");
  await page.getByLabel("Data rozpoczęcia", { exact: true }).fill("2026-12-01");
  await page.getByRole("button", { name: "Nauka", exact: true }).click();
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/admin/projects") &&
      r.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Utwórz projekt", exact: true })
    .click();
  const created = await (await response).json();
  expect(created.icon_name).toBe("science");
  await expect(
    page.getByRole("heading", { name: "MUN z ikoną Material", exact: true }),
  ).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "MUN z ikoną Material", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Educational MUN 2", exact: true }),
  ).toHaveCount(0);
  await page
    .getByRole("button", {
      name: "Wybierz projekt: MUN z ikoną Material",
      exact: true,
    })
    .first()
    .click();
  await page
    .getByRole("menuitemradio", { name: "Wszystkie projekty", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Educational MUN 2", exact: true }),
  ).toBeVisible();
});

test("custom project SVG renders from the authenticated icon endpoint", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await page.getByRole("button", { name: "Nowy projekt", exact: true }).click();
  await page.getByLabel("Kod projektu", { exact: true }).fill("UI-UPLOAD");
  await page
    .getByLabel("Nazwa projektu", { exact: true })
    .fill("MUN z własną ikoną");
  await page.getByLabel("Data rozpoczęcia", { exact: true }).fill("2026-12-01");
  await page
    .getByRole("radio", { name: "Własny obraz lub SVG", exact: true })
    .check();
  await page.locator('input[type="file"]').setInputFiles({
    name: "custom.svg",
    mimeType: "image/svg+xml",
    buffer: Buffer.from(
      '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 24 24"><circle cx="12" cy="12" r="10" fill="#8BC34A"/></svg>',
    ),
  });
  const response = page.waitForResponse(
    (r) =>
      r.url().endsWith("/api/admin/projects") &&
      r.request().method() === "POST",
  );
  await page
    .getByRole("button", { name: "Utwórz projekt", exact: true })
    .click();
  const created = await (await response).json();
  expect(created.icon_name).toBeNull();
  const image = page.locator(`img[src="${created.icon_url}"]`).first();
  await expect(image).toBeVisible();
  await expect
    .poll(() =>
      image.evaluate((element: HTMLImageElement) => element.naturalWidth),
    )
    .toBeGreaterThan(0);
  const asset = await page.request.get(created.icon_url);
  expect(asset.status()).toBe(200);
  expect(asset.headers()["content-type"]).toBe("image/svg+xml");
});

test("mobile sidebar and centered settings remain usable", async ({ page }) => {
  await page.setViewportSize({ width: 390, height: 844 });
  await login(page, "admin@example.org");
  await expect(
    page.getByRole("heading", { name: "Ustawienia", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Otwórz nawigację", exact: true })
    .click();
  const drawer = page.getByRole("dialog", { name: "Usługi", exact: true });
  await expect(drawer).toBeVisible();
  await drawer.getByRole("button", { name: "Projekty", exact: true }).click();
  await expect(drawer).not.toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Projekty", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("admin top bar previews a project manager and returns to admin", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await page.getByRole("button", { name: "Podgląd jako", exact: true }).click();
  await page
    .getByRole("menuitemradio", { name: /manager@example.org/ })
    .click();
  await expect(
    page.getByRole("button", { name: /^(Zakończ podgląd|Exit preview)$/ }),
  ).toBeVisible();
  await expect(
    page.getByRole("heading", { name: "Educational MUN 1", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Educational MUN 2", { exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^(Użytkownicy|Users)$/ }),
  ).toHaveCount(0);
  await page.reload();
  await expect(
    page.getByRole("button", { name: /^(Zakończ podgląd|Exit preview)$/ }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: /^(Ustawienia|Settings)$/, exact: true })
    .click();
  await page
    .getByRole("button", {
      name: /^(Uwierzytelnianie dwuskładnikowe|Two-factor authentication)/,
    })
    .click();
  await expect(
    page.getByRole("button", { name: /^(Skonfiguruj 2FA|Set up 2FA)$/ }),
  ).toBeDisabled();
  await page
    .getByRole("button", { name: /^(Zakończ podgląd|Exit preview)$/ })
    .click();
  await expect(
    page.getByRole("button", { name: /^(Użytkownicy|Users)$/ }),
  ).toBeVisible();
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await expect(
    page.getByText("Educational MUN 2", { exact: true }),
  ).toBeVisible();
});

test("admin creates account; recipient activates and enrolls 2FA", async ({
  page,
  browser,
}) => {
  const errors: string[] = [];
  page.on("pageerror", (error) => errors.push(error.message));
  await login(page, "admin@example.org");
  await page.screenshot({
    path: "/tmp/npanel-account-security.png",
    fullPage: true,
  });
  await page.getByRole("button", { name: "Użytkownicy", exact: true }).click();
  await page
    .getByLabel("Imię i nazwisko", { exact: true })
    .fill("Nowa Księgowa");
  await page
    .getByLabel("Adres e-mail", { exact: true })
    .fill("new-account@example.org");
  await page.getByLabel("Księgowy", { exact: true }).check();
  await page.getByLabel("Kierownik projektu", { exact: true }).check();
  await page.getByRole("button", { name: "Utwórz konto", exact: true }).click();
  const link = page.getByLabel("Jednorazowy link do konta", { exact: true });
  await expect(link).toBeVisible();
  const url = await link.inputValue();
  const context = await browser.newContext();
  const recipient = await context.newPage();
  await recipient.goto(url);
  await expect(recipient).toHaveURL(new URL("/activate", url).href);
  await recipient.getByLabel("Nowe hasło", { exact: true }).fill(password);
  await recipient.getByLabel("Powtórz hasło", { exact: true }).fill(password);
  await recipient
    .getByRole("button", { name: "Zapisz hasło", exact: true })
    .click();
  await expect(
    recipient.getByText("Hasło zapisane. Możesz się zalogować.", {
      exact: true,
    }),
  ).toBeVisible();
  await login(recipient, "new-account@example.org");
  await recipient
    .getByRole("button", { name: /^Uwierzytelnianie dwuskładnikowe/ })
    .click();
  await recipient
    .getByRole("button", { name: "Skonfiguruj 2FA", exact: true })
    .click();
  await expect(recipient.locator('img[src^="data:image/png"]')).toBeVisible();
  const secret = await recipient.locator("code").first().innerText();
  // Node's built-in crypto computes the RFC 6238 test code; no external service receives the key.
  const { createHmac } = await import("node:crypto");
  const alphabet = "ABCDEFGHIJKLMNOPQRSTUVWXYZ234567";
  const bits = [...secret]
    .map((char) => alphabet.indexOf(char).toString(2).padStart(5, "0"))
    .join("");
  const key = Buffer.from(
    bits.match(/.{8}/g)!.map((byte) => parseInt(byte, 2)),
  );
  const counter = Buffer.alloc(8);
  counter.writeBigUInt64BE(BigInt(Math.floor(Date.now() / 30000)));
  const digest = createHmac("sha1", key).update(counter).digest();
  const offset = digest[digest.length - 1] & 15;
  const otp = ((digest.readUInt32BE(offset) & 0x7fffffff) % 1000000)
    .toString()
    .padStart(6, "0");
  await recipient
    .getByLabel("6-cyfrowy kod z aplikacji", { exact: true })
    .fill(otp);
  await recipient
    .getByRole("button", { name: "Potwierdź i włącz", exact: true })
    .click();
  await expect(
    recipient.getByRole("heading", {
      name: "Zapisz kody odzyskiwania",
      exact: true,
    }),
  ).toBeVisible();
  const recovery = await recipient.locator("code").first().innerText();
  await recipient
    .getByRole("button", { name: "Kody zostały zapisane", exact: true })
    .click();
  await recipient
    .getByRole("button", { name: "Menu konta", exact: true })
    .click();
  await recipient
    .getByRole("menuitem", { name: "Wyloguj", exact: true })
    .click();
  await recipient
    .getByLabel("Adres e-mail", { exact: true })
    .fill("new-account@example.org");
  await recipient.getByLabel("Hasło", { exact: true }).fill(password);
  await recipient
    .getByRole("button", { name: "Zaloguj się", exact: true })
    .click();
  await expect(
    recipient.getByRole("heading", {
      name: "Potwierdź logowanie",
      exact: true,
    }),
  ).toBeVisible();
  await recipient
    .getByLabel("Kod z aplikacji lub kod odzyskiwania", { exact: true })
    .fill(recovery);
  await recipient
    .getByRole("button", { name: "Kontynuuj", exact: true })
    .click();
  await expect(
    recipient.getByRole("button", { name: "Menu konta", exact: true }),
  ).toBeVisible();
  expect(errors).toEqual([]);
  await context.close();
});

test("mobile login is usable and production CSP blocks injected HTML scripts", async ({
  page,
  baseURL,
}) => {
  await page.setViewportSize({ width: 390, height: 844 });
  // Inject untrusted parser-inserted HTML while preserving the server's CSP.
  // DevTools-created scripts are not representative: strict-dynamic trusts
  // non-parser-inserted scripts (https://www.w3.org/TR/CSP3/#strict-dynamic-usage).
  await page.route(new URL("/", baseURL!).href, async (route) => {
    const original = await route.fetch();
    const html = await original.text();
    await route.fulfill({
      response: original,
      body: html.replace(
        "</body>",
        "<script>window.__npanelInlineExecuted = true</script></body>",
      ),
    });
  });
  const response = await page.goto("/");
  const policy = response!.headers()["content-security-policy"];
  expect(policy).toContain("'nonce-");
  expect(policy).not.toContain("unsafe-inline");
  const nextResponse = await page.request.get("/");
  expect(nextResponse.headers()["content-security-policy"]).not.toBe(policy);
  expect(
    await page.evaluate(
      () =>
        (window as Window & { __npanelInlineExecuted?: boolean })
          .__npanelInlineExecuted,
    ),
  ).toBeUndefined();
  await expect(
    page.getByRole("button", { name: "Zaloguj się", exact: true }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "/tmp/npanel-account-login-mobile.png",
    fullPage: true,
  });
});

for (const failure of ["schema", "offline", "malformed", "proxy"] as const) {
  test(`refresh reports ${failure} errors accurately and recovers`, async ({
    page,
  }) => {
    await page.route("**/api/projects", async (route) => {
      if (failure === "offline") return route.abort("failed");
      if (failure === "schema")
        return route.fulfill({
          status: 503,
          contentType: "application/json",
          body: JSON.stringify({ detail: "database_not_ready" }),
        });
      return route.fulfill({
        status: failure === "proxy" ? 502 : 200,
        contentType: "text/html",
        body: "<html>Unavailable</html>",
      });
    });
    await login(page, "manager@example.org");
    const expected =
      failure === "schema"
        ? /database needs an update|Baza danych wymaga aktualizacji/
        : failure === "offline"
          ? /Cannot reach the server|Nie można połączyć się z serwerem/
          : failure === "proxy"
            ? /app server is temporarily unavailable|Serwer aplikacji jest chwilowo niedostępny/
            : /server returned an invalid response|Serwer zwrócił nieprawidłową odpowiedź/;
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(
      expected,
    );
    await expect(
      page.getByText("The operation failed. Please try again.", {
        exact: true,
      }),
    ).toHaveCount(0);
    await page.reload();
    await expect(page.getByRole("main").getByRole("alert")).toHaveText(
      expected,
    );
    await page.unroute("**/api/projects");
    await page
      .getByRole("button", { name: /^(Reload data|Wczytaj dane ponownie)$/ })
      .click();
    await expect(
      page.getByRole("button", { name: /^(Menu konta|Account menu)$/ }),
    ).toBeVisible();
    await expect(page.getByRole("main").getByRole("alert")).toHaveCount(0);
  });
}

test("page title is bold beside the left-aligned logo and top bar controls align", async ({
  page,
}) => {
  await login(page, "manager@example.org");
  const title = page.getByTestId("topbar-page-title"),
    logo = page.getByRole("link", { name: "NPanel", exact: true });
  const titleBox = await title.boundingBox(),
    logoBox = await logo.boundingBox();
  expect(logoBox!.x).toBeLessThan(64);
  expect(titleBox!.x).toBeGreaterThanOrEqual(logoBox!.x + logoBox!.width);
  expect(titleBox!.x - logoBox!.x - logoBox!.width).toBeLessThan(17);
  const controls = await page
    .locator("header button:visible, header a")
    .evaluateAll((elements) =>
      elements.map((element) => {
        const box = element.getBoundingClientRect();
        return { height: box.height, center: box.y + box.height / 2 };
      }),
    );
  for (const control of controls) {
    expect(control.height).toBe(44);
    expect(control.center).toBe(32);
  }
  const style = await title.evaluate((el) => ({
    fontSize: parseFloat(getComputedStyle(el).fontSize),
    fontWeight: Number(getComputedStyle(el).fontWeight),
  }));
  expect(style.fontSize).toBeGreaterThanOrEqual(24);
  expect(style.fontWeight).toBeGreaterThanOrEqual(700);
  await expect(
    page.getByText(/^(Finanse fundacji|Foundation finance)$/),
  ).toHaveCount(0);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
});

test("admins edit projects and assign multiple managers including users without a role", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await page.getByRole("button", { name: "Nowy projekt", exact: true }).click();
  await page.getByLabel("Kod projektu", { exact: true }).fill("EDIT-MANAGERS");
  await page
    .getByLabel("Nazwa projektu", { exact: true })
    .fill("Project to edit");
  await page.getByLabel("Data rozpoczęcia", { exact: true }).fill("2026-12-01");
  const managers = page.getByRole("group", {
    name: "Kierownicy projektu",
    exact: true,
  });
  await managers
    .getByLabel("Jan · Kierownik projektu", { exact: true })
    .check();
  await managers
    .getByLabel("Maria · Nowa kierowniczka", { exact: true })
    .check();
  await page
    .getByRole("button", { name: "Utwórz projekt", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Project to edit", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", {
      name: "Edytuj projekt: Project to edit",
      exact: true,
    })
    .click();
  await expect(page.getByLabel("Kod projektu", { exact: true })).toHaveValue(
    "EDIT-MANAGERS",
  );
  await expect(
    managers.getByLabel("Jan · Kierownik projektu", { exact: true }),
  ).toBeChecked();
  await expect(
    managers.getByLabel("Maria · Nowa kierowniczka", { exact: true }),
  ).toBeChecked();
  await page
    .getByLabel("Nazwa projektu", { exact: true })
    .fill("Renamed project");
  await page
    .getByLabel("Status projektu", { exact: true })
    .selectOption("ARCHIVED");
  await page
    .getByLabel("Zasady akceptacji", { exact: true })
    .selectOption("ANY");
  await page
    .getByRole("button", { name: "Zapisz projekt", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Renamed project", exact: true }),
  ).toBeVisible();
  await page.reload();
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await page
    .getByRole("button", {
      name: "Edytuj projekt: Renamed project",
      exact: true,
    })
    .click();
  await expect(page.getByLabel("Status projektu", { exact: true })).toHaveValue(
    "ARCHIVED",
  );
  await expect(
    page.getByLabel("Zasady akceptacji", { exact: true }),
  ).toHaveValue("ANY");
  await page.getByRole("button", { name: "Anuluj", exact: true }).click();
  await page
    .getByRole("button", {
      name: "Edytuj projekt: Renamed project",
      exact: true,
    })
    .click();
  await managers
    .getByLabel("Jan · Kierownik projektu", { exact: true })
    .uncheck();
  await page
    .getByRole("button", { name: "Zapisz projekt", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: "Renamed project", exact: true }),
  ).toBeVisible();
  // The new manager can see the project, but cannot create or edit it.
  await page.getByRole("button", { name: "Menu konta", exact: true }).click();
  await page.getByRole("menuitem", { name: "Wyloguj", exact: true }).click();
  await login(page, "unassigned@example.org");
  await page.getByRole("button", { name: "Projekty", exact: true }).click();
  await expect(
    page.getByRole("heading", { name: "Renamed project", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Nowy projekt", exact: true }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("button", { name: /^Edytuj projekt:/ }),
  ).toHaveCount(0);
});

test("manager budget shows cash, partially unpaid invoices and fuzzy history without aggregate access", async ({
  page,
}) => {
  await login(page, "manager@example.org");
  await expect(page.getByTestId("topbar-page-title")).toHaveText(
    /^(Budget|Budżet)$/,
  );
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    /3[\s\u00a0]*150,00|3,150\.00/,
  );
  await expect(page.getByTestId("budget-afterInvoicePayments")).toContainText(
    /2[\s\u00a0]*950,00|2,950\.00/,
  );
  const activity = page.getByRole("list", {
    name: /^(Transactions|Operacje)$/,
  });
  await expect(
    activity
      .locator('li[data-status="UNPAID"]')
      .getByText("FV/2026/12", { exact: true }),
  ).toBeVisible();
  await expect(activity.locator('li[data-status="UNPAID"]')).toContainText(
    /-.*200[,.]00/,
  );
  const stamps = await activity
    .locator("li")
    .evaluateAll((items) =>
      items.map((item) => item.getAttribute("data-posted-at")),
    );
  expect(stamps).toEqual([...stamps].sort());
  await page.screenshot({
    path: "/tmp/npanel-budget-desktop.png",
    fullPage: true,
  });
  const search = page.getByRole("searchbox", {
    name: /^(Search balance changes|Szukaj w zmianach salda)$/,
  });
  await search.fill("bielty lodz");
  await expect(page.getByText("Bilety Łódź", { exact: true })).toBeVisible();
  await expect(
    page.getByText(/^(Matching changes|Pasujące zmiany): 1$/),
  ).toBeVisible();
  await search.fill("secret");
  await expect(
    page.getByText(/^(No matching changes\.|Brak pasujących zmian\.)$/),
  ).toBeVisible();
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    /3[\s\u00a0]*150,00|3,150\.00/,
  );
  await page
    .locator("header")
    .getByRole("button", { name: /^(Select project|Wybierz projekt):/ })
    .click();
  await expect(
    page.getByRole("menuitemradio", {
      name: /^(Whole foundation|Cała fundacja)$/,
    }),
  ).toHaveCount(0);
  await expect(
    page.getByRole("menuitemradio", {
      name: /^(All projects|Wszystkie projekty)$/,
    }),
  ).toHaveCount(0);
  await page.keyboard.press("Escape");
  expect((await page.request.get("/api/budget?scope=general")).status()).toBe(
    403,
  );
  await search.fill("");
  await expect(page.getByText("Bilety Łódź", { exact: true })).toBeVisible();
  const unpaidOnly = page.getByRole("checkbox", {
    name: /^(Only unpaid|Tylko niezapłacone)$/,
  });
  await unpaidOnly.check();
  await expect(activity.locator("li")).toHaveCount(1);
  await expect(activity.locator('li[data-status="PAID"]')).toHaveCount(0);
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    /3[\s\u00a0]*150,00|3,150\.00/,
  );
  await expect(page.getByTestId("budget-afterInvoicePayments")).toContainText(
    /2[\s\u00a0]*950,00|2,950\.00/,
  );
  await unpaidOnly.uncheck();
  await expect(page.getByText("Bilety Łódź", { exact: true })).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: "/tmp/npanel-budget-mobile.png",
    fullPage: true,
  });
});

test("financial workspace reconciles general, project totals and whole foundation", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await page.getByRole("button", { name: "Budżet", exact: true }).click();
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    /8[\s\u00a0]*150,00/,
  );
  const selector = () =>
    page.locator("header").getByRole("button", { name: /^Wybierz projekt:/ });
  await selector().click();
  await page
    .getByRole("menuitemradio", {
      name: "Budżet ogólny (bez projektu)",
      exact: true,
    })
    .click();
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    "750,00",
  );
  await selector().click();
  await page
    .getByRole("menuitemradio", { name: "Cała fundacja", exact: true })
    .click();
  await expect(page.getByTestId("budget-allocatedCash")).toContainText(
    /8[\s\u00a0]*900,00/,
  );
  await expect(page.getByTestId("budget-afterInvoicePayments")).toContainText(
    /8[\s\u00a0]*700,00/,
  );
});

async function openReimbursements(page: Page) {
  await expect(
    page.getByRole("button", { name: /^(Projects|Projekty)$/, exact: true }),
  ).toBeVisible();
  const requestNavigation = page.getByRole("button", {
    name: /^(Request reimbursement|Wniosek o zwrot wydatków)$/,
    exact: true,
  });
  const meResponse = await page.request.get("/api/auth/me");
  expect(meResponse.ok()).toBeTruthy();
  const me = await meResponse.json();
  const canUseGeneralBudget = me.roles.some((role: string) =>
    ["ADMIN", "ACCOUNTANT"].includes(role),
  );
  if (!canUseGeneralBudget) await expect(requestNavigation).toBeVisible();
  if (canUseGeneralBudget && !(await requestNavigation.isVisible())) {
    await page
      .locator("header")
      .getByRole("button", { name: /^(Select project|Wybierz projekt):/ })
      .click();
    await page
      .getByRole("menuitemradio", {
        name: /^(General budget \(no project\)|Budżet ogólny \(bez projektu\))$/,
        exact: true,
      })
      .click();
  }
  await page
    .getByRole("button", {
      name: /^(Request reimbursement|Wniosek o zwrot wydatków)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", {
      name: /^(Submit request|Złóż wniosek)$/,
      exact: true,
    }),
  ).toBeEnabled();
}
async function fillReimbursement(page: Page, title: string) {
  const field = (en: string, pl: string) =>
    page.getByLabel(new RegExp(`^(${en}|${pl})$`), { exact: true });
  await field("Payment title", "Tytuł płatności").fill(title);
  await field("Description and purpose", "Opis i cel wydatku").fill(
    "Event materials purchased personally.",
  );
  await field("Amount to reimburse", "Kwota do zwrotu").fill("123.45");
  await field(
    "Date you paid personally",
    "Data osobistego opłacenia wydatku",
  ).fill("2026-12-04");
  await page
    .getByRole("checkbox", { name: /^(I confirm that|Potwierdzam, że)/ })
    .check();
  await field("Recipient’s full name", "Imię i nazwisko odbiorcy").fill(
    "Jan Kowalski",
  );
  await field("Invoice number", "Numer faktury").fill(title + "-FV");
  await field("Invoice issue date", "Data wystawienia faktury").fill(
    "2026-12-04",
  );
  await field("Seller name", "Nazwa sprzedawcy").fill("MUN supplier");
}

test("manager submits invoice reimbursement and other managers cannot access the original", async ({
  page,
  browser,
}) => {
  await login(page, "manager@example.org");
  await openReimbursements(page);
  await expect(
    page.getByRole("radio", { name: /paragon|receipt/i }),
  ).toHaveCount(0);
  for (const name of [
    /^(Title and description|Tytuł i opis)$/,
    /^(Amount|Kwota)$/,
    /^(Reimbursement details|Dane do zwrotu)$/,
    /^(Invoice evidence|Dokument faktury)$/,
  ])
    await expect(page.getByRole("heading", { name })).toBeVisible();
  await fillReimbursement(page, "MUN reimbursement");
  await page
    .getByLabel(/^(Bank account number|Numer rachunku bankowego)$/, {
      exact: true,
    })
    .fill("PL61109010140000071219812874");
  await page.locator('input[name="document"]').setInputFiles({
    name: "invoice.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.7\nOriginal MUN invoice bytes"),
  });
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: "/tmp/npanel-reimbursement-form.png",
    fullPage: true,
  });
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/reimbursements"),
  );
  await page
    .getByRole("button", {
      name: /^(Submit request|Złóż wniosek)$/,
      exact: true,
    })
    .click();
  const saved = await (await response).json();
  await expect(
    page.getByRole("status").filter({
      hasText: /Request submitted for review|Wniosek zarejestrowano/,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", {
      name: /^(View request|Zobacz wniosek)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByText("PL61109010140000071219812874", { exact: true }),
  ).toBeVisible();
  const download = page.waitForEvent("download");
  await page
    .getByRole("link", {
      name: /^(Download original invoice|Pobierz oryginał faktury)$/,
      exact: true,
    })
    .click();
  expect((await download).suggestedFilename()).toBe("invoice.pdf");
  const context = await browser.newContext();
  try {
    const other = await context.newPage();
    await login(other, "unassigned@example.org");
    await expect(
      other.getByRole("button", { name: /^(Projects|Projekty)$/, exact: true }),
    ).toBeVisible();
    expect(
      (await other.request.get(`/api/reimbursements/${saved.id}`)).status(),
    ).toBe(404);
    expect(
      (
        await other.request.get(`/api/reimbursements/${saved.id}/document`)
      ).status(),
    ).toBe(404);
  } finally {
    await context.close();
  }
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.evaluate(() => window.scrollTo(0, 0));
  await page.screenshot({
    path: "/tmp/npanel-reimbursement-mobile.png",
    fullPage: true,
  });
});

test("general-budget BLIK request records KSeF lookup without a receipt option", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await openReimbursements(page);
  await expect(
    page.getByRole("heading", {
      name: "Budżet ogólny (bez projektu)",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Przelew BLIK na telefon", exact: true })
    .click();
  await page
    .getByRole("radio", { name: "Faktura w KSeF", exact: true })
    .check();
  await fillReimbursement(page, "General KSeF refund");
  await page
    .getByLabel("Numer telefonu BLIK", { exact: true })
    .fill("501234567");
  await page.getByLabel("NIP sprzedawcy", { exact: true }).fill("8567346215");
  await expect(page.locator('input[name="document"]')).toHaveCount(0);
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/reimbursements"),
  );
  await page.getByRole("button", { name: "Złóż wniosek", exact: true }).click();
  const saved = await (await response).json();
  expect(saved.project_id).toBeNull();
  expect(saved.payout_method).toBe("BLIK");
  await expect(
    page.getByRole("status").filter({ hasText: "Wniosek zarejestrowano" }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Zobacz wniosek", exact: true })
    .click();
  await expect(page.getByText("+48501234567", { exact: true })).toBeVisible();
  await expect(
    page.getByText("Faktura oczekuje na wyszukanie i weryfikację w KSeF.", {
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("link", { name: "Pobierz oryginał faktury", exact: true }),
  ).toHaveCount(0);
});

test("accountant reviews stored reimbursements across workspaces", async ({
  page,
}) => {
  await login(page, "accountant@example.org");
  await openReimbursements(page);
  await page
    .getByRole("checkbox", {
      name: "Wszystkie projekty i budżet ogólny",
      exact: true,
    })
    .check();
  await expect(
    page.getByText("MUN reimbursement", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("General KSeF refund", { exact: true }),
  ).toBeVisible();
});

async function openTransfers(page: Page) {
  await openReimbursements(page);
  await page
    .getByRole("button", {
      name: /^(Request a transfer|Wniosek o przelew)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", {
      name: /^(Submit transfer request|Złóż wniosek o przelew)$/,
      exact: true,
    }),
  ).toBeEnabled();
}
async function fillTransfer(page: Page, title: string) {
  await page
    .getByLabel(/^(Tytuł płatności|Payment title)$/, { exact: true })
    .fill(title);
  await page
    .getByLabel(/^(Opis i cel wydatku|Description and purpose)$/, {
      exact: true,
    })
    .fill("Unpaid event supplier invoice.");
  await page
    .getByLabel(/^(Kwota do zapłaty|Amount to pay)$/, { exact: true })
    .fill("250.00");
  await page
    .getByLabel(/^(Numer faktury|Invoice number)$/, { exact: true })
    .fill(title + "-FV");
  await page
    .getByLabel(/^(Data wystawienia faktury|Invoice issue date)$/, {
      exact: true,
    })
    .fill("2026-12-04");
  await page
    .getByLabel(/^(Nazwa sprzedawcy|Seller name)$/, { exact: true })
    .fill("Event supplier");
}

test("manager requests an unpaid transfer with three sections and no refund details", async ({
  page,
}) => {
  await login(page, "manager@example.org");
  await openTransfers(page);
  await expect(page.locator("form h3")).toHaveCount(3);
  await expect(
    page.locator(
      'input[name="paid_on"], input[name="personally_paid"], input[name="bank_account"], input[name="phone"], input[name="beneficiary_name"]',
    ),
  ).toHaveCount(0);
  await fillTransfer(page, "Unpaid MUN supplier");
  await page.locator('input[name="document"]').setInputFiles({
    name: "supplier.pdf",
    mimeType: "application/pdf",
    buffer: Buffer.from("%PDF-1.7 unpaid supplier invoice"),
  });
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/reimbursements"),
  );
  await page
    .getByRole("button", {
      name: /^(Złóż wniosek o przelew|Submit transfer request)$/,
      exact: true,
    })
    .click();
  const result = await response;
  expect(result.status()).toBe(201);
  const saved = await result.json();
  expect(saved.request_kind).toBe("TRANSFER");
  expect(saved.payout_method).toBeNull();
  expect(saved.project_id).not.toBeNull();
  await expect(
    page.getByRole("status").filter({
      hasText: /Wniosek o przelew został złożony|Transfer request submitted/,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", {
      name: /^(Zobacz wniosek|View request)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("link", {
      name: /^(Pobierz oryginał faktury|Download original invoice)$/,
      exact: true,
    }),
  ).toBeVisible();
  const detail = await (
    await page.request.get(`/api/reimbursements/${saved.id}`)
  ).json();
  expect(detail.paid_on).toBeNull();
  expect(detail.personally_paid).toBe(false);
  expect(detail.payout).toBeNull();
  await page
    .getByRole("button", {
      name: /^(Wniosek o zwrot wydatków|Request reimbursement)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByText("Unpaid MUN supplier", { exact: true }),
  ).toHaveCount(0);
});

test("transfer navigation hides aggregate scopes and general request accepts KSeF", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await expect(
    page.getByRole("button", { name: "Projekty", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Wniosek o przelew", exact: true }),
  ).toHaveCount(0);
  await page
    .locator("header")
    .getByRole("button", { name: /^Wybierz projekt:/ })
    .click();
  await page
    .getByRole("menuitemradio", { name: "Cała fundacja", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Wniosek o przelew", exact: true }),
  ).toHaveCount(0);
  await openTransfers(page);
  await fillTransfer(page, "General unpaid KSeF invoice");
  await page
    .getByRole("radio", { name: "Faktura w KSeF", exact: true })
    .check();
  await page.getByLabel("NIP sprzedawcy", { exact: true }).fill("8567346215");
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/reimbursements"),
  );
  await page
    .getByRole("button", {
      name: /^(Złóż wniosek o przelew|Submit transfer request)$/,
      exact: true,
    })
    .click();
  const result = await response;
  expect(result.status()).toBe(201);
  const saved = await result.json();
  expect(saved.project_id).toBeNull();
  expect(saved.request_kind).toBe("TRANSFER");
  expect(saved.review_flags).toContain("KSEF_LOOKUP_PENDING");
  await expect(
    page.getByRole("status").filter({
      hasText: /Wniosek o przelew został złożony|Transfer request submitted/,
    }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  await expect(
    page.locator("form").filter({ has: page.locator('input[name="title"]') }),
  ).toBeVisible();
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
});

async function openSignatureRequests(page: Page) {
  await openReimbursements(page);
  await page
    .getByRole("button", {
      name: /^(Wniosek o podpis|Request a signature)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", {
      name: /^(Złóż wniosek o podpis|Submit signature request)$/,
      exact: true,
    }),
  ).toBeEnabled();
}
async function fillSignatureRequest(page: Page, title: string) {
  await page
    .getByLabel(/^(Tytuł wniosku|Request title)$/, { exact: true })
    .fill(title);
  await page
    .getByLabel(/^(Opis i uzasadnienie|Description and reason)$/, {
      exact: true,
    })
    .fill("Please countersign the MUN supplier agreement.");
}

test("manager submits an already signed document unchanged and the form works on mobile", async ({
  page,
}) => {
  await login(page, "manager@example.org");
  await openSignatureRequests(page);
  await expect(page.locator("form h3")).toHaveCount(3);
  await expect(
    page.locator(
      'form input[name="amount"], form input[name="paid_on"], form input[name="bank_account"]',
    ),
  ).toHaveCount(0);
  await fillSignatureRequest(page, "MUN agreement for signature");
  const original = Buffer.from(
    "%PDF-1.7\r\n/ByteRange [0 12 20 40] /Contents <deadbeef>\r\n%%EOF\n",
  );
  await page.locator('input[name="document"]').setInputFiles({
    name: "already-signed-agreement.pdf",
    mimeType: "application/pdf",
    buffer: original,
  });
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/signature-requests"),
  );
  await page
    .getByRole("button", {
      name: /^(Złóż wniosek o podpis|Submit signature request)$/,
      exact: true,
    })
    .click();
  const result = await response;
  expect(result.status()).toBe(201);
  const saved = await result.json();
  expect(saved.project_id).not.toBeNull();
  expect(saved.status).toBe("IN_REVIEW");
  await expect(
    page.getByRole("status").filter({
      hasText: /Wniosek o podpis został złożony|Signature request submitted/,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", {
      name: /^(Zobacz wniosek|View request)$/,
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("link", {
      name: /^(Pobierz oryginalny dokument|Download original document)$/,
      exact: true,
    }),
  ).toBeVisible();
  const downloaded = await page.request.get(
    `/api/signature-requests/${saved.id}/document`,
  );
  expect(await downloaded.body()).toEqual(original);
  expect(downloaded.headers()["content-type"]).toBe("application/octet-stream");
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= window.innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "/tmp/npanel-signature-mobile.png",
    fullPage: true,
  });
  requestOwnerState = await page.context().storageState();
});

test("admin submits a general signature request and can review requests across projects", async ({
  page,
}) => {
  await login(page, "admin@example.org");
  await expect(
    page.getByRole("button", { name: "Projekty", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Wniosek o podpis", exact: true }),
  ).toHaveCount(0);
  await openSignatureRequests(page);
  await fillSignatureRequest(page, "General signature request");
  await page.locator('input[name="document"]').setInputFiles({
    name: "signed-container.asice",
    mimeType: "application/octet-stream",
    buffer: Buffer.from("PK\x03\x04 signed container unchanged"),
  });
  const response = page.waitForResponse(
    (r) =>
      r.request().method() === "POST" &&
      r.url().endsWith("/api/signature-requests"),
  );
  await page
    .getByRole("button", { name: "Złóż wniosek o podpis", exact: true })
    .click();
  const result = await response;
  expect(result.status()).toBe(201);
  expect((await result.json()).project_id).toBeNull();
  await page
    .getByRole("checkbox", {
      name: "Wszystkie projekty i budżet ogólny",
      exact: true,
    })
    .check();
  await expect(
    page.getByText("MUN agreement for signature", { exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("General signature request", { exact: true }),
  ).toBeVisible();
  approvalAdminState = await page.context().storageState();
});

test("accountant is not routed signature requests assigned to admins", async ({
  page,
}) => {
  await login(page, "accountant@example.org");
  await expect(
    page.getByRole("button", { name: "Projekty", exact: true }),
  ).toBeVisible();
  expect(
    await (await page.request.get("/api/signature-requests?scope=all")).json(),
  ).toEqual([]);
  processingAccountantState = await page.context().storageState();
});

for (const requestCase of [
  {
    family: "reimbursements",
    kind: "REIMBURSEMENT",
    title: "MUN reimbursement",
    reject: false,
  },
  {
    family: "reimbursements",
    kind: "TRANSFER",
    title: "Unpaid MUN supplier",
    reject: true,
  },
  {
    family: "signature-requests",
    kind: "SIGNATURE",
    title: "MUN agreement for signature",
    reject: false,
  },
]) {
  test(`${requestCase.kind} approval shows the complete form, decision, routing and history`, async ({
    page,
    browser,
  }) => {
    await resume(page, approvalAdminState, "admin@example.org");
    const records = await (
      await page.request.get(
        `/api/${requestCase.family}?scope=all&request_kind=${requestCase.kind}`,
      )
    ).json();
    const record = records.find(
      (item: { title: string }) => item.title === requestCase.title,
    );
    expect(record.status).toBe("IN_REVIEW");
    await page
      .locator("header")
      .getByRole("button", { name: "Otwórz wiadomości", exact: true })
      .click();
    await page.locator(`[data-inbox-request="${record.id}"]`).click();
    const summary = page.getByRole("region", {
      name: "Pełny wniosek",
      exact: true,
    });
    await expect(summary).toBeVisible();
    await expect(
      summary.getByText(requestCase.title, { exact: true }),
    ).toBeVisible();
    if (requestCase.kind === "REIMBURSEMENT")
      await expect(
        summary.getByText("PL61109010140000071219812874", { exact: true }),
      ).toBeVisible();
    const panel = page.getByRole("region", { name: "Wiadomości", exact: true });
    await panel
      .getByRole("radio", {
        name: requestCase.reject ? "Odrzucam" : "Akceptuję",
        exact: true,
      })
      .check();
    const reason = "Niepotwierdzony cel wydatku. Prosimy o wyjaśnienie.";
    if (requestCase.reject)
      await panel.getByLabel("Powód odrzucenia", { exact: true }).fill(reason);
    const response = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        r.url().endsWith(`/api/${requestCase.family}/${record.id}/approval`),
    );
    await panel
      .getByRole("button", { name: "Zatwierdź decyzję", exact: true })
      .click();
    const result = await response;
    expect(result.status()).toBe(201);
    expect((await result.json()).workflow.status).toBe(
      requestCase.reject ? "CLOSED" : "IN_PROGRESS",
    );
    await expect(
      panel.getByRole("heading", { name: "Historia", exact: true }),
    ).toBeVisible();
    if (requestCase.reject)
      await expect(panel.getByText(reason, { exact: true })).toBeVisible();
    else {
      await expect(
        panel.getByRole("button", { name: "Wyślij odpowiedź", exact: true }),
      ).toBeVisible();
      await panel
        .getByLabel("Odpowiedź na wniosek", { exact: true })
        .fill(
          `Obsługa ${requestCase.kind}. <script>window.messageInjected=true</script>`,
        );
      await panel
        .getByRole("button", { name: "Wyślij odpowiedź", exact: true })
        .click();
      await expect(panel.getByRole("status")).toHaveText(
        "Odpowiedź została wysłana.",
      );
    }
    const processor = await browser.newContext({
      storageState: processingAccountantState,
    });
    try {
      const inbox = await (await processor.request.get(`/api/messages`)).json();
      expect(
        inbox.items.some((item: { id: string }) => item.id === record.id),
      ).toBe(!requestCase.reject && requestCase.kind !== "SIGNATURE");
    } finally {
      await processor.close();
    }
    const owner = await browser.newContext({ storageState: requestOwnerState });
    try {
      const manager = await owner.newPage();
      await manager.goto("/");
      await expect(
        manager.getByRole("button", {
          name: /^(Projects|Projekty)$/,
          exact: true,
        }),
      ).toBeVisible();
      await manager
        .locator("header")
        .getByRole("button", {
          name: /^(Otwórz wiadomości|Open messages)$/,
          exact: true,
        })
        .click();
      await manager.locator(`[data-inbox-request="${record.id}"]`).click();
      const history = manager.getByRole("region", {
        name: /^(Wiadomości|Messages)$/,
        exact: true,
      });
      if (requestCase.reject)
        await expect(history.getByText(reason, { exact: true })).toBeVisible();
      else
        await expect(
          history.getByText(
            `Obsługa ${requestCase.kind}. <script>window.messageInjected=true</script>`,
            { exact: true },
          ),
        ).toBeVisible();
      await expect(
        history.getByRole("radio", {
          name: /^(Akceptuję|Accept)$/,
          exact: true,
        }),
      ).toHaveCount(0);
      await expect(
        history.getByRole("button", {
          name: /^(Wyślij odpowiedź|Send reply)$/,
          exact: true,
        }),
      ).toHaveCount(0);
      expect(
        await manager.evaluate(
          () =>
            (window as Window & { messageInjected?: boolean }).messageInjected,
        ),
      ).toBeUndefined();
      await manager.setViewportSize({ width: 390, height: 844 });
      expect(
        await manager.evaluate(
          () => document.documentElement.scrollWidth <= innerWidth,
        ),
      ).toBe(true);
      if (requestCase.kind === "REIMBURSEMENT")
        await manager.screenshot({
          path: "/tmp/npanel-approval-mobile.png",
          fullPage: true,
        });
    } finally {
      await owner.close();
    }
  });
}

test("a closed request cannot be approved by a stale reviewer", async ({
  page,
}) => {
  await resume(page, approvalAdminState, "admin@example.org");
  const records = await (
    await page.request.get(
      "/api/reimbursements?scope=all&request_kind=TRANSFER",
    )
  ).json();
  const record = records.find(
    (item: { title: string }) => item.title === "Unpaid MUN supplier",
  );
  const csrf = (await page.context().cookies()).find(
    (cookie) => cookie.name === "npanel_csrf",
  )?.value;
  const response = await page.request.post(
    `/api/reimbursements/${record.id}/approval`,
    {
      headers: {
        "X-CSRF-Token": decodeURIComponent(csrf || ""),
        Origin: new URL(page.url()).origin,
      },
      data: {
        client_token: crypto.randomUUID(),
        decision: "ACCEPT",
        reason: "",
      },
    },
  );
  expect(response.status()).toBe(409);
});

test("global messages page flags new information and opening a thread records it per user", async ({
  page,
}) => {
  await page.context().addCookies(requestOwnerState?.cookies || []);
  await page.goto("/");
  await expect(
    page.getByRole("button", { name: /^(Projects|Projekty)$/, exact: true }),
  ).toBeVisible();
  await page
    .locator("header")
    .getByRole("button", {
      name: /^(Otwórz wiadomości|Open messages)$/,
      exact: true,
    })
    .click();
  await expect(
    page
      .getByRole("heading", { name: /^(Wiadomości|Messages)$/, exact: true })
      .first(),
  ).toBeVisible();
  await expect(
    page
      .locator("header")
      .getByRole("button", { name: /^(Select project|Wybierz projekt):/ }),
  ).toHaveCount(0);
  const inbox = page.getByRole("region", {
    name: /^(Skrzynka wiadomości|Message inbox)$/,
    exact: true,
  });
  const record = (
    await (await page.request.get("/api/messages")).json()
  ).items.find((item: { title: string }) => item.title === "MUN reimbursement");
  expect(record).toBeTruthy();
  // Earlier request-history tests may have read the first updates. A fresh accountant reply
  // proves the red dot tracks new information rather than merely the existence of requests.
  const reviewerContext = await page.context().browser()!.newContext();
  try {
    const reviewer = await reviewerContext.newPage();
    await login(reviewer, "accountant@example.org");
    await expect(
      reviewer.getByRole("button", {
        name: /^(Projects|Projekty)$/,
        exact: true,
      }),
    ).toBeVisible();
    const csrf = (await reviewerContext.cookies()).find(
      (cookie) => cookie.name === "npanel_csrf",
    )?.value;
    const response = await reviewer.request.post(
      `/api/reimbursements/${record.id}/messages`,
      {
        headers: {
          "X-CSRF-Token": decodeURIComponent(csrf || ""),
          Origin: new URL(reviewer.url()).origin,
        },
        data: {
          client_token: crypto.randomUUID(),
          body: "New reply for the global inbox.",
        },
      },
    );
    expect(response.status()).toBe(201);
    await page.evaluate(() =>
      window.dispatchEvent(new Event("npanel:inbox-changed")),
    );
    const shortcut = page.locator("header").getByRole("button", {
      name: /^(Otwórz wiadomości|Open messages)$/,
      exact: true,
    });
    await expect(
      shortcut.getByRole("img", {
        name: /^(Nowe informacje|New information)$/,
        exact: true,
      }),
    ).toBeVisible();
    await expect(
      inbox.locator(`[data-inbox-request="${record.id}"]`).getByRole("img"),
    ).toBeVisible();
    // Listing the inbox does not acknowledge the incoming update.
    expect(
      (await (await page.request.get("/api/messages/unread")).json())
        .unread_count,
    ).toBeGreaterThan(0);
    const readResponse = page.waitForResponse(
      (r) =>
        r.request().method() === "POST" &&
        r.url().endsWith(`/api/reimbursements/${record.id}/read`),
    );
    await inbox.locator(`[data-inbox-request="${record.id}"]`).click();
    expect((await readResponse).status()).toBe(200);
    await expect(
      page
        .getByRole("region", { name: /^(Wiadomości|Messages)$/, exact: true })
        .getByText("New reply for the global inbox.", { exact: true }),
    ).toBeVisible();
    await page
      .getByRole("button", {
        name: /^(Zamknij wiadomość|Close message)$/,
        exact: true,
      })
      .click();
    await expect(
      inbox.locator(`[data-inbox-request="${record.id}"]`).getByRole("img"),
    ).toHaveCount(0);
    expect(
      (await (await page.request.get("/api/messages/unread")).json())
        .unread_count,
    ).toBe(0);
    await expect(
      shortcut.getByRole("img", {
        name: /^(Nowe informacje|New information)$/,
        exact: true,
      }),
    ).toHaveCount(0);
    const after = await (await page.request.get("/api/messages")).json();
    expect(
      after.items.find((item: { id: string }) => item.id === record.id)
        .unread_count,
    ).toBe(0);
    await page.reload();
    await page
      .locator("header")
      .getByRole("button", {
        name: /^(Otwórz wiadomości|Open messages)$/,
        exact: true,
      })
      .click();
    await expect(
      page.locator(`[data-inbox-request="${record.id}"]`).getByRole("img"),
    ).toHaveCount(0);
    await page.setViewportSize({ width: 390, height: 844 });
    expect(
      await page.evaluate(
        () => document.documentElement.scrollWidth <= window.innerWidth,
      ),
    ).toBe(true);
    await page.screenshot({
      path: "/tmp/npanel-messages-inbox-mobile.png",
      fullPage: true,
    });
  } finally {
    await reviewerContext.close();
  }
});

test("accountant reviews reimbursement, queues, posts and exports without claiming payment", async ({
  page,
}) => {
  await resume(page, processingAccountantState, "accountant@example.org");
  await page
    .getByRole("button", { name: "Wnioski o rekompensatę", exact: true })
    .click();
  await page.getByRole("button", { name: /MUN reimbursement/ }).click();
  await expect(
    page.getByRole("region", { name: "Pełny wniosek", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("button", { name: "Znajdź fakturę w KSeF", exact: true }),
  ).toBeDisabled();
  await page
    .getByRole("button", { name: "Zaksięguj automatycznie", exact: true })
    .click();
  const options = await (
    await page.request.get("/api/accountant/options")
  ).json();
  const account = (code: string) =>
    options.accounts.find((a: { code: string }) => a.code === code).id;
  await page
    .getByRole("combobox", { name: "Konto kosztu", exact: true })
    .selectOption(account("401"));
  await page
    .getByRole("combobox", {
      name: "Konto zobowiązań wobec osoby do zwrotu",
      exact: true,
    })
    .selectOption(account("202"));
  await page
    .getByRole("combobox", {
      name: "Konto księgowe rachunku bankowego",
      exact: true,
    })
    .selectOption(account("130-01"));
  await page
    .getByLabel("Rachunek bankowy fundacji — NRB/IBAN PL", { exact: true })
    .fill("PL61109010140000071219812874");
  await page
    .getByLabel("Adres odbiorcy", { exact: true })
    .fill("Warszawa 00-001");
  await page
    .getByRole("checkbox", { name: /^Sprawdziłem\/am oryginał faktury/ })
    .check();
  await page
    .getByRole("button", { name: "Pokaż proponowany dekret", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Podgląd dekretu do sprawdzenia",
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("cell", {
      name: "401 Koszty działalności nieodpłatnej pożytku publicznego",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Tak, dodaj do kolejki", exact: true })
    .click();
  await expect(
    page.getByRole("button", { name: "Kolejka księgowości: 1", exact: true }),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Kolejka księgowości: 1", exact: true })
    .click();
  await page
    .getByRole("button", {
      name: "Zaksięguj koszt i zobowiązanie",
      exact: true,
    })
    .click();
  await expect(page.getByText(/^Zapis w księgach będzie trwały/)).toBeVisible();
  await page
    .getByRole("checkbox", { name: /^Sprawdziłem\/am dokument, konta/ })
    .check();
  await page
    .getByRole("button", {
      name: "Zaksięguj koszt i zobowiązanie",
      exact: true,
    })
    .last()
    .click();
  await expect(
    page.getByRole("checkbox", {
      name: "Dodaj do pliku Elixir-0",
      exact: true,
    }),
  ).toBeVisible();
  await page
    .getByRole("checkbox", { name: "Dodaj do pliku Elixir-0", exact: true })
    .check();
  await page
    .getByRole("button", { name: "Generuj plik Elixir-0 (1)", exact: true })
    .click();
  await page
    .getByLabel("Nazwa fundacji — zleceniodawca", { exact: true })
    .fill("Fundacja MUN");
  await page
    .getByLabel("Adres fundacji", { exact: true })
    .fill("Warszawa 00-001");
  await page
    .getByRole("checkbox", { name: /^Sprawdziłem\/am dane. Plik wymaga/ })
    .check();
  await page
    .getByRole("button", { name: "Generuj plik Elixir-0", exact: true })
    .click();
  await expect(
    page.getByRole("link", { name: "Pobierz Elixir-0", exact: true }),
  ).toBeVisible();
  const queued = await (await page.request.get("/api/accountant/queue")).json();
  expect(queued.count).toBe(1);
  expect(queued.items[0].request.status).toBe("IN_PROGRESS");
  expect(queued.items[0].export_id).toBeTruthy();
  const download = await page.request.get(
    `/api/accountant/exports/${queued.items[0].export_id}`,
  );
  expect(download.status()).toBe(200);
  expect((await download.body()).includes(Buffer.from("110,"))).toBe(true);
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "/tmp/npanel-accountant-queue.png",
    fullPage: true,
  });
  await page
    .getByRole("button", { name: "Potwierdź faktyczną zapłatę", exact: true })
    .click();
  await page
    .getByLabel("Numer dowodu bankowego / identyfikator transakcji", {
      exact: true,
    })
    .fill("WB/BROWSER/2026/12");
  await page
    .getByLabel("Dowód zapłaty z banku — plik (do 20 MiB)", { exact: true })
    .setInputFiles({
      name: "bank.pdf",
      mimeType: "application/pdf",
      buffer: Buffer.from("%PDF-browser-bank-evidence"),
    });
  await page
    .getByRole("checkbox", { name: /^Sprawdziłem\/am dowód bankowy/ })
    .check();
  await page
    .getByRole("button", {
      name: "Zaksięguj rozliczenie płatności",
      exact: true,
    })
    .click();
  await expect(
    page.getByRole("button", { name: "Kolejka księgowości: 0", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByText("Kolejka jest pusta.", { exact: true }),
  ).toBeVisible();
  const completed = await (
    await page.request.get(`/api/reimbursements/${queued.items[0].request.id}`)
  ).json();
  expect(completed.status).toBe("COMPLETED");
});

test("accountant configures a default account, opens its ledger and shows trial balance", async ({
  page,
}) => {
  await resume(page, processingAccountantState, "accountant@example.org");
  await page
    .getByRole("button", { name: "Zarządzanie kontami", exact: true })
    .click();
  const row = page.locator('[data-account-code="402"]');
  await expect(
    row.getByText("Szczegóły nieuzupełnione", { exact: true }),
  ).toBeVisible();
  await row.locator("summary").click();
  await row
    .getByLabel("Opis i zasady stosowania konta (opcjonalnie)", { exact: true })
    .fill("Koszty zużyte podczas odpłatnych wydarzeń edukacyjnych fundacji.");
  await row
    .getByRole("checkbox", { name: /^Konfiguracja konta została sprawdzona/ })
    .check();
  await row.getByRole("button", { name: "Zapisz", exact: true }).click();
  await expect(row.getByText("Skonfigurowane", { exact: true })).toBeVisible();
  const options = await (
    await page.request.get("/api/accountant/options")
  ).json();
  expect(options.accounts.some((a: { code: string }) => a.code === "402")).toBe(
    true,
  );
  await row
    .getByRole("button", { name: "Zobacz księgę konta", exact: true })
    .click();
  await expect(
    page.getByRole("heading", { name: /^Księga konta: 402/ }),
  ).toBeVisible();
  await expect(
    page.getByText(
      "Brak zaksięgowanych zapisów na koncie w wybranym okresie.",
      { exact: true },
    ),
  ).toBeVisible();
  await page
    .getByRole("button", { name: "Pokaż podsumowanie kont", exact: true })
    .click();
  await expect(
    page.getByRole("heading", {
      name: "Zestawienie obrotów i sald",
      exact: true,
    }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", { name: "Obroty w okresie", exact: true }),
  ).toBeVisible();
  await expect(
    page.getByRole("columnheader", {
      name: "Bilans otwarcia roku",
      exact: true,
    }),
  ).toBeVisible();
  await page.setViewportSize({ width: 390, height: 844 });
  expect(
    await page.evaluate(
      () => document.documentElement.scrollWidth <= innerWidth,
    ),
  ).toBe(true);
  await page.screenshot({
    path: "/tmp/npanel-trial-balance.png",
    fullPage: true,
  });
});
