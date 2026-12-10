"use client";

import { useEffect, useRef, useState, type InputHTMLAttributes } from "react";
import QRCode from "qrcode";
import { Button } from "@/components/ui/button";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import {
  api,
  ApiError,
  type User,
  type Project,
  type Role,
  type DeviceSession,
  type Audit,
} from "@/lib/api";
import { AppShell } from "@/components/app-shell";
import { SettingsOverview } from "@/components/settings-overview";
import { ManageAccounts } from "@/components/manage-accounts";
import { AccountantWorkspace } from "@/components/accountant-workspace";
import { MessagesWorkspace } from "@/components/messages-workspace";
import { SignatureWorkspace } from "@/components/signature-workspace";
import { ReimbursementWorkspace } from "@/components/reimbursement-workspace";
import { BudgetWorkspace } from "@/components/budget-workspace";
import { ProjectForm } from "@/components/project-form";
import { Icon, ProjectIcon } from "@/components/icon";
import pl from "@/messages/pl.json";
import en from "@/messages/en.json";

type Language = "pl" | "en";
type Message = keyof typeof pl;
const dictionaries: Record<Language, Record<Message, string>> = { pl, en };
const roleOptions: Role[] = ["ADMIN", "ACCOUNTANT", "PROJECT_MANAGER"];
const themes = ["light", "dark"] as const;
function value(form: HTMLFormElement, name: string) {
  return String(new FormData(form).get(name) || "");
}
function Field({
  label,
  id,
  ...props
}: InputHTMLAttributes<HTMLInputElement> & { label: string; id: string }) {
  return (
    <label htmlFor={id} className="grid gap-2 text-sm font-medium">
      {label}
      <Input id={id} name={id} {...props} />
    </label>
  );
}
function SectionTitle({ title, hint }: { title: string; hint?: string }) {
  return (
    <div className="mb-6">
      <h2 className="text-xl font-semibold tracking-tight">{title}</h2>
      {hint && (
        <p className="mt-2 max-w-2xl text-sm leading-6 text-muted-foreground">
          {hint}
        </p>
      )}
    </div>
  );
}

export function Accounts({ activation = false }: { activation?: boolean }) {
  const [language, setLanguage] = useState<Language>("pl");
  const [theme, setTheme] = useState<string>("light");
  const [user, setUser] = useState<User | null>(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [tab, setTab] = useState("security");
  const [settingsPanel, setSettingsPanel] = useState("overview");
  const [selectedProject, setSelectedProject] = useState("");
  const [showProjectForm, setShowProjectForm] = useState(false);
  const [editingProject, setEditingProject] = useState<Project | null>(null);
  const [challenge, setChallenge] = useState("");
  const [activationToken, setActivationToken] = useState("");
  const activationTokenRef = useRef<string | null>(null);
  const [activated, setActivated] = useState(false);
  const [projects, setProjects] = useState<Project[]>([]);
  const [users, setUsers] = useState<User[]>([]);
  const [previewUsers, setPreviewUsers] = useState<
    { id: string; display_name: string; email: string }[]
  >([]);
  const [sessions, setSessions] = useState<DeviceSession[]>([]);
  const [audits, setAudits] = useState<Audit[]>([]);
  const [setup, setSetup] = useState<{ secret: string; qr: string } | null>(
    null,
  );
  const [codes, setCodes] = useState<string[]>([]);
  const [accountLink, setAccountLink] = useState("");
  const [linkRecipient, setLinkRecipient] = useState("");
  const [editing, setEditing] = useState<User | null>(null);
  const t = (key: string) =>
    dictionaries[language][key as Message] ||
    (key.startsWith("event_")
      ? dictionaries[language].event_other
      : dictionaries[language].error);
  const administrator = user?.roles.includes("ADMIN") || false;
  const date = (stamp: string) =>
    new Intl.DateTimeFormat(language === "pl" ? "pl-PL" : "en-GB", {
      dateStyle: "medium",
      timeStyle: "short",
      timeZone: "Europe/Warsaw",
    }).format(new Date(stamp));

  function clearPrivateState() {
    setTab("security");
    setSettingsPanel("overview");
    setSelectedProject("");
    setShowProjectForm(false);
    setEditingProject(null);
    setLinkRecipient("");
    setUser(null);
    setUsers([]);
    setPreviewUsers([]);
    setProjects([]);
    setSessions([]);
    setAudits([]);
    setCodes([]);
    setSetup(null);
    setAccountLink("");
    setEditing(null);
    setChallenge("");
  }
  async function refresh() {
    const me = await api<User>("/auth/me");
    setUser(me);
    if (me.locale === "pl" || me.locale === "en") setLanguage(me.locale);
    const [available, devices] = await Promise.all([
      api<Project[]>("/projects"),
      api<DeviceSession[]>("/auth/sessions"),
    ]);
    setProjects(available);
    const stored = localStorage.getItem(`npanel_project:${me.id}`);
    const financial = me.roles.some(
      (role) => role === "ADMIN" || role === "ACCOUNTANT",
    );
    setSelectedProject(
      stored &&
        (available.some((project) => project.id === stored) ||
          (financial && ["general", "foundation"].includes(stored)))
        ? stored
        : !financial
          ? available[0]?.id || ""
          : "",
    );
    if (!user && me.roles.includes("PROJECT_MANAGER") && !financial)
      setTab("budget");
    setSessions(devices);
    if (me.can_preview) setPreviewUsers(await api("/auth/preview/users"));
    else setPreviewUsers([]);
    if (me.roles.includes("ADMIN")) {
      const [people, history] = await Promise.all([
        api<User[]>("/admin/users"),
        api<Audit[]>("/admin/audit"),
      ]);
      setUsers(people);
      setAudits(history);
    } else {
      setUsers([]);
      setAudits([]);
    }
    setError("");
  }
  async function run(operation: () => Promise<void>, showSaved = true) {
    if (busy) return false;
    setBusy(true);
    setError("");
    setNotice("");
    try {
      await operation();
      if (showSaved) setNotice("saved");
      return true;
    } catch (err) {
      setError(
        err instanceof ApiError
          ? err.code
          : err instanceof Error && err.message === "passwordMismatch"
            ? "passwordMismatch"
            : "error",
      );
      if (err instanceof ApiError && err.code === "authentication_required")
        clearPrivateState();
      if (err instanceof ApiError && err.code === "preview_read_only")
        await refresh();
      return false;
    } finally {
      setBusy(false);
    }
  }
  useEffect(() => {
    const savedLanguage = localStorage.getItem("npanel_language");
    if (savedLanguage === "pl" || savedLanguage === "en")
      setLanguage(savedLanguage);
    const savedTheme = localStorage.getItem("npanel_theme");
    if (savedTheme) setTheme(savedTheme.startsWith("dark") ? "dark" : "light");
    if (activation) {
      if (activationTokenRef.current === null) {
        activationTokenRef.current =
          new URLSearchParams(location.hash.slice(1)).get("token") || "";
        history.replaceState(null, "", location.pathname);
      }
      setActivationToken(activationTokenRef.current);
      setLoading(false);
    } else {
      refresh()
        .catch((err) => {
          if (!(err instanceof ApiError && err.status === 401))
            setError(err instanceof ApiError ? err.code : "network_error");
          clearPrivateState();
        })
        .finally(() => setLoading(false));
    }
    // Initial hydration only; later refreshes follow explicit account operations.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);
  useEffect(() => {
    document.documentElement.lang = language;
    localStorage.setItem("npanel_language", language);
  }, [language]);
  useEffect(() => {
    document.documentElement.className = theme;
    localStorage.setItem("npanel_theme", theme);
  }, [theme]);

  const feedback = (
    <div aria-live="polite" className="space-y-3">
      {error && (
        <p
          role="alert"
          className="rounded-2xl border border-destructive bg-card p-4 text-sm text-destructive"
        >
          {t(error)}
        </p>
      )}
      {[
        "database_not_ready",
        "database_unavailable",
        "network_error",
        "server_unavailable",
        "server_error",
        "invalid_response",
      ].includes(error) && (
        <Button
          type="button"
          variant="outline"
          disabled={busy}
          onClick={() => void run(refresh, false)}
        >
          {t("reloadData")}
        </Button>
      )}
      {notice && (
        <p
          role="status"
          className="rounded-2xl bg-accent-container p-4 text-sm text-accent-container-foreground"
        >
          {t(notice)}
        </p>
      )}
    </div>
  );
  function credentialFields(prefix: string, passwordLabel = "currentPassword") {
    return (
      <>
        <Field
          id={`${prefix}-password`}
          label={t(passwordLabel)}
          type="password"
          autoComplete="current-password"
          required
          maxLength={128}
        />
        {user?.totp_enabled && (
          <Field
            id={`${prefix}-code`}
            label={t("code")}
            autoComplete="one-time-code"
            maxLength={100}
            required
          />
        )}
      </>
    );
  }
  async function securityAction(
    form: HTMLFormElement,
    prefix: string,
    path: string,
    extra = {},
  ) {
    const result = await api<{ recovery_codes?: string[] }>(path, "POST", {
      password: value(form, `${prefix}-password`),
      code: value(form, `${prefix}-code`),
      ...extra,
    });
    form.reset();
    if (result.recovery_codes) setCodes(result.recovery_codes);
    await refresh();
  }
  function checks(
    name: string,
    values: { id: string; label: string }[],
    selected: string[] = [],
  ) {
    return (
      <div className="flex flex-wrap gap-3">
        {values.map((option) => (
          <label
            key={option.id}
            className="flex items-center gap-2 rounded-xl border border-border px-3 py-2 text-sm"
          >
            <input
              type="checkbox"
              name={name}
              value={option.id}
              defaultChecked={selected.includes(option.id)}
            />
            {option.label}
          </label>
        ))}
      </div>
    );
  }
  function accessFields(person?: User) {
    return (
      <>
        <fieldset className="space-y-3">
          <legend className="mb-3 text-sm font-semibold">{t("roles")}</legend>
          {checks(
            "roles",
            roleOptions.map((role) => ({ id: role, label: t(role) })),
            person?.roles,
          )}
        </fieldset>
        <fieldset className="space-y-3">
          <legend className="mb-3 text-sm font-semibold">
            {t("assigned")}
          </legend>
          {projects.length ? (
            checks(
              "project_ids",
              projects.map((project) => ({
                id: project.id,
                label: `${project.code} · ${project.name}`,
              })),
              person?.project_ids,
            )
          ) : (
            <p className="text-sm text-muted-foreground">{t("noProjects")}</p>
          )}
          <p className="text-xs text-muted-foreground">{t("allAccess")}</p>
        </fieldset>
      </>
    );
  }
  const accessFrom = (form: HTMLFormElement) => ({
    roles: new FormData(form).getAll("roles"),
    project_ids: new FormData(form).getAll("project_ids"),
  });

  return (
    <AppShell
      user={user}
      pageTitle={t(
        activation
          ? "activation"
          : user
            ? tab === "security"
              ? "settings"
              : tab
            : "login",
      )}
      tab={tab}
      setTab={(value) => {
        if (
          ["reimbursements", "transfers", "signatures"].includes(value) &&
          (!selectedProject || selectedProject === "foundation")
        ) {
          const financial = user?.roles.some(
            (role) => role === "ADMIN" || role === "ACCOUNTANT",
          );
          const target = financial ? "general" : projects[0]?.id || "";
          setSelectedProject(target);
          if (user) localStorage.setItem(`npanel_project:${user.id}`, target);
        }
        if (
          value === "projects" &&
          ["general", "foundation"].includes(selectedProject)
        ) {
          setSelectedProject("");
          if (user) localStorage.setItem(`npanel_project:${user.id}`, "");
        }
        if (
          value === "budget" &&
          !user?.roles.some(
            (role) => role === "ADMIN" || role === "ACCOUNTANT",
          ) &&
          !selectedProject &&
          projects.length
        ) {
          setSelectedProject(projects[0].id);
        }
        setTab(value);
        setSettingsPanel("overview");
        setError("");
        setNotice("");
        setAccountLink("");
      }}
      projects={projects}
      selectedProject={selectedProject}
      onProject={(id) => {
        setSelectedProject(id);
        if (user) localStorage.setItem(`npanel_project:${user.id}`, id);
        if (["reimbursements", "transfers", "signatures"].includes(tab))
          setTab(tab);
        else if (["general", "foundation"].includes(id) || tab === "budget")
          setTab("budget");
        else setTab("projects");
      }}
      previewUsers={previewUsers}
      onPreview={(id) => {
        void run(async () => {
          if (id) await api("/auth/preview", "POST", { user_id: id });
          else await api("/auth/preview", "DELETE");
          setProjects([]);
          setUsers([]);
          setSetup(null);
          setCodes([]);
          setAccountLink("");
          setEditing(null);
          setSettingsPanel("overview");
          setTab(id ? "projects" : "security");
          await refresh();
        }, false);
      }}
      onExitPreview={() => {
        void run(async () => {
          await api("/auth/preview", "DELETE");
          setTab("security");
          setSettingsPanel("overview");
          setProjects([]);
          setUsers([]);
          await refresh();
        }, false);
      }}
      language={language}
      onLanguage={(value) => {
        setLanguage(value);
        if (user && !user.preview)
          void run(async () => {
            await api("/auth/preferences", "PATCH", { locale: value });
          }, false);
      }}
      theme={theme}
      onTheme={setTheme}
      onLogout={() => {
        void run(async () => {
          await api("/auth/logout", "POST");
          clearPrivateState();
        }, false);
      }}
      t={t}
      busy={busy}
    >
      {loading ? (
        <main className="p-12 text-center" aria-busy="true">
          {t("loading")}
        </main>
      ) : !user || activation ? (
        <main className="mx-auto grid min-h-[75vh] max-w-lg content-center gap-5 px-5 py-10">
          {feedback}
          <Card>
            <h1 className="text-3xl font-semibold tracking-tight">
              {t(
                activation ? "activation" : challenge ? "mfaTitle" : "welcome",
              )}
            </h1>
            <p className="mb-7 mt-3 text-sm leading-6 text-muted-foreground">
              {t(
                activation
                  ? "activationHint"
                  : challenge
                    ? "mfaHint"
                    : "loginHint",
              )}
            </p>
            {activated ? (
              <div className="space-y-5">
                <p>{t("activated")}</p>
                <Button asChild>
                  <a href="/">{t("login")}</a>
                </Button>
              </div>
            ) : (
              <form
                onSubmit={(event) => {
                  event.preventDefault();
                  const form = event.currentTarget;
                  void run(async () => {
                    if (activation) {
                      if (
                        value(form, "new-password") !==
                        value(form, "repeat-password")
                      )
                        throw new Error("passwordMismatch");
                      await api("/auth/activate", "POST", {
                        token: activationToken,
                        password: value(form, "new-password"),
                        code: value(form, "activation-code"),
                      });
                      setActivationToken("");
                      activationTokenRef.current = "";
                      form.reset();
                      setActivated(true);
                    } else if (challenge) {
                      await api("/auth/mfa", "POST", {
                        challenge,
                        code: value(form, "login-code"),
                      });
                      form.reset();
                      setChallenge("");
                      await refresh();
                    } else {
                      const result = await api<{
                        mfa_required: boolean;
                        challenge?: string;
                      }>("/auth/login", "POST", {
                        email: value(form, "email"),
                        password: value(form, "password"),
                      });
                      form.reset();
                      if (result.mfa_required) setChallenge(result.challenge!);
                      else await refresh();
                    }
                  }, false);
                }}
              >
                <fieldset
                  disabled={busy || !!user?.preview}
                  className="grid gap-5"
                >
                  {activation ? (
                    <>
                      {!activationToken && (
                        <p role="alert" className="text-sm text-destructive">
                          {t("noToken")}
                        </p>
                      )}
                      <Field
                        id="new-password"
                        label={t("newPassword")}
                        type="password"
                        autoComplete="new-password"
                        minLength={15}
                        maxLength={128}
                        required
                      />
                      <Field
                        id="repeat-password"
                        label={t("repeatPassword")}
                        type="password"
                        autoComplete="new-password"
                        minLength={15}
                        maxLength={128}
                        required
                      />
                      <p className="text-xs text-muted-foreground">
                        {t("passwordHint")}
                      </p>
                      <Field
                        id="activation-code"
                        label={t("code")}
                        autoComplete="one-time-code"
                        maxLength={100}
                      />
                    </>
                  ) : challenge ? (
                    <Field
                      id="login-code"
                      label={t("code")}
                      autoComplete="one-time-code"
                      maxLength={100}
                      autoFocus
                      required
                    />
                  ) : (
                    <>
                      <Field
                        id="email"
                        label={t("email")}
                        type="email"
                        autoComplete="username"
                        required
                      />
                      <Field
                        id="password"
                        label={t("password")}
                        type="password"
                        autoComplete="current-password"
                        maxLength={128}
                        required
                      />
                    </>
                  )}
                  <Button
                    type="submit"
                    disabled={activation && !activationToken}
                  >
                    {t(
                      busy
                        ? "busy"
                        : activation
                          ? "activate"
                          : challenge
                            ? "continue"
                            : "login",
                    )}
                  </Button>
                  {challenge && (
                    <Button
                      type="button"
                      variant="ghost"
                      onClick={() => setChallenge("")}
                    >
                      {t("back")}
                    </Button>
                  )}
                </fieldset>
              </form>
            )}
            {!activation && !challenge && (
              <p className="mt-6 text-xs leading-5 text-muted-foreground">
                {t("forgot")}
              </p>
            )}
          </Card>
        </main>
      ) : (
        <main
          className={`mx-auto px-5 py-8 sm:px-8 sm:py-10 ${tab === "security" ? "max-w-3xl" : tab === "messages" ? "flex min-h-[calc(100dvh-4rem)] w-full max-w-none flex-col" : tab === "budget" ? "w-full max-w-none" : "max-w-6xl"}`}
        >
          <div className="mb-8 flex flex-wrap items-start justify-between gap-4">
            <div>
              <h1 className="text-3xl font-normal tracking-tight">
                {t(tab === "security" ? "settings" : tab)}
              </h1>
              <p className="mt-3 text-sm leading-6 text-muted-foreground">
                {t(
                  tab === "security"
                    ? "settingsHint"
                    : tab === "manageAccounts"
                      ? "manageAccountsHint"
                      : [
                            "accountantRefunds",
                            "accountantTransfers",
                            "accountingQueue",
                          ].includes(tab)
                        ? "accountantHint"
                        : tab === "messages"
                          ? "messagesHint"
                          : tab === "signatures"
                            ? "signatureHint"
                            : tab === "transfers"
                              ? "transferHint"
                              : tab === "reimbursements"
                                ? "reimbursementHint"
                                : tab === "budget"
                                  ? "budgetHint"
                                  : tab === "projects"
                                    ? "projectScope"
                                    : tab === "users"
                                      ? "userManagementHint"
                                      : "auditHint",
                )}
              </p>
            </div>
            {tab === "projects" && administrator && (
              <Button
                disabled={busy || !!user.preview}
                className="rounded-2xl bg-accent text-on-primary shadow-sm hover:bg-accent/90"
                onClick={() => {
                  setEditingProject(null);
                  setShowProjectForm(!showProjectForm);
                }}
              >
                <Icon name="add" />
                {t("newProject")}
              </Button>
            )}
          </div>
          <div className="mb-6">{feedback}</div>
          {codes.length > 0 && (
            <Card className="mb-6 border-primary">
              <SectionTitle
                title={t("recoveryTitle")}
                hint={t("recoveryHint")}
              />
              <div className="mb-5 grid gap-2 font-mono text-sm sm:grid-cols-2">
                {codes.map((code) => (
                  <code key={code} className="rounded-lg bg-muted p-3">
                    {code}
                  </code>
                ))}
              </div>
              <Button onClick={() => setCodes([])}>{t("dismissCodes")}</Button>
            </Card>
          )}
          {tab === "security" && (
            <div className="space-y-5">
              {settingsPanel === "overview" ? (
                <SettingsOverview
                  user={user}
                  t={t}
                  onOpen={setSettingsPanel}
                  language={language}
                  theme={theme}
                />
              ) : (
                <Button
                  variant="ghost"
                  onClick={() => {
                    setSettingsPanel("overview");
                    setError("");
                    setNotice("");
                  }}
                >
                  <Icon name="arrow_back" />
                  {t("backToSettings")}
                </Button>
              )}
              {settingsPanel === "language" && (
                <Card>
                  <SectionTitle
                    title={t("language")}
                    hint={t("preferencesHint")}
                  />
                  <div className="grid gap-3">
                    {["pl", "en"].map((value) => (
                      <Button
                        key={value}
                        variant={language === value ? "default" : "outline"}
                        onClick={() => {
                          setLanguage(value as Language);
                          if (!user.preview)
                            void run(async () => {
                              await api("/auth/preferences", "PATCH", {
                                locale: value,
                              });
                            }, false);
                        }}
                      >
                        <Icon name="language" />
                        {value === "pl" ? "Polski" : "English"}
                      </Button>
                    ))}
                  </div>
                </Card>
              )}
              {settingsPanel === "theme" && (
                <Card>
                  <SectionTitle
                    title={t("theme")}
                    hint={t("preferencesHint")}
                  />
                  <div className="grid gap-3 sm:grid-cols-2">
                    {themes.map((value) => (
                      <Button
                        key={value}
                        variant={theme === value ? "default" : "outline"}
                        onClick={() => setTheme(value)}
                      >
                        <Icon
                          name={value === "dark" ? "dark_mode" : "light_mode"}
                        />
                        {t(value)}
                      </Button>
                    ))}
                  </div>
                </Card>
              )}

              {settingsPanel === "mfa" && (
                <Card>
                  <SectionTitle title={t("mfa")} hint={t("mfaDescription")} />
                  <p
                    className={`mb-5 inline-block rounded-full px-4 py-2 text-sm ${user.totp_enabled ? "bg-accent-container text-accent-container-foreground" : "bg-muted"}`}
                  >
                    {t(user.totp_enabled ? "mfaEnabled" : "mfaDisabled")}
                  </p>
                  {!user.totp_enabled && !setup && (
                    <div>
                      <Button
                        disabled={busy || !!user?.preview}
                        onClick={() =>
                          void run(async () => {
                            const result = await api<{
                              secret: string;
                              uri: string;
                            }>("/auth/totp/setup", "POST");
                            setSetup({
                              secret: result.secret,
                              qr: await QRCode.toDataURL(result.uri, {
                                margin: 2,
                                width: 224,
                              }),
                            });
                          }, false)
                        }
                      >
                        {t("enableMfa")}
                      </Button>
                    </div>
                  )}
                  {setup && (
                    <div className="space-y-5">
                      <p className="text-sm leading-6 text-muted-foreground">
                        {t("setupHint")}
                      </p>
                      {/* Generated locally: no TOTP secret is sent to an image service. */}
                      <img
                        src={setup.qr}
                        alt={t("setupHint")}
                        width={224}
                        height={224}
                      />
                      <p className="text-xs text-muted-foreground">
                        {t("secret")}
                      </p>
                      <code className="block break-all rounded-xl bg-muted p-3 text-sm">
                        {setup.secret}
                      </code>
                      <form
                        onSubmit={(event) => {
                          event.preventDefault();
                          const form = event.currentTarget;
                          void run(async () => {
                            const result = await api<{
                              recovery_codes: string[];
                            }>("/auth/totp/confirm", "POST", {
                              code: value(form, "setup-code"),
                            });
                            setCodes(result.recovery_codes);
                            setSetup(null);
                            form.reset();
                            await refresh();
                          });
                        }}
                      >
                        <fieldset
                          disabled={busy || !!user?.preview}
                          className="grid gap-4"
                        >
                          <Field
                            id="setup-code"
                            label={t("otp")}
                            inputMode="numeric"
                            autoComplete="one-time-code"
                            pattern="[0-9]{6}"
                            required
                          />
                          <Button type="submit">{t("confirmMfa")}</Button>
                          <Button
                            type="button"
                            variant="ghost"
                            onClick={() => setSetup(null)}
                          >
                            {t("cancel")}
                          </Button>
                        </fieldset>
                      </form>
                    </div>
                  )}
                </Card>
              )}
              {settingsPanel === "password" && (
                <Card>
                  <SectionTitle
                    title={t("changePassword")}
                    hint={t("passwordHint")}
                  />
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      const form = event.currentTarget;
                      void run(async () => {
                        if (
                          value(form, "change-new") !==
                          value(form, "change-repeat")
                        )
                          throw new Error("passwordMismatch");
                        await securityAction(form, "change", "/auth/password", {
                          new_password: value(form, "change-new"),
                        });
                      });
                    }}
                  >
                    <fieldset
                      disabled={busy || !!user?.preview}
                      className="grid gap-4"
                    >
                      {credentialFields("change")}
                      <Field
                        id="change-new"
                        label={t("newPassword")}
                        type="password"
                        autoComplete="new-password"
                        minLength={15}
                        maxLength={128}
                        required
                      />
                      <Field
                        id="change-repeat"
                        label={t("repeatPassword")}
                        type="password"
                        autoComplete="new-password"
                        minLength={15}
                        maxLength={128}
                        required
                      />
                      <Button type="submit">{t("changePassword")}</Button>
                    </fieldset>
                  </form>
                </Card>
              )}
              {user.totp_enabled && settingsPanel === "mfa" && (
                <Card>
                  <SectionTitle
                    title={t("factorActions")}
                    hint={t("factorHint")}
                  />
                  <form
                    onSubmit={(event) => {
                      event.preventDefault();
                      const form = event.currentTarget;
                      const action = (
                        event.nativeEvent as SubmitEvent
                      ).submitter?.getAttribute("value");
                      void run(() =>
                        securityAction(
                          form,
                          "factor",
                          action === "disable"
                            ? "/auth/totp/disable"
                            : "/auth/totp/recovery-codes",
                        ),
                      );
                    }}
                  >
                    <fieldset
                      disabled={busy || !!user?.preview}
                      className="grid gap-4"
                    >
                      {credentialFields("factor")}
                      <Button type="submit" value="regenerate">
                        {t("regenerateCodes")}
                      </Button>
                      <Button type="submit" value="disable" variant="outline">
                        {t("disableMfa")}
                      </Button>
                    </fieldset>
                  </form>
                </Card>
              )}
              {settingsPanel === "sessions" && (
                <Card>
                  <SectionTitle
                    title={t("sessions")}
                    hint={t("sessionsHint")}
                  />
                  <div className="divide-y divide-border">
                    {sessions.map((session) => (
                      <div
                        key={session.id}
                        className="flex flex-wrap items-center justify-between gap-4 py-4"
                      >
                        <div className="min-w-0">
                          <p className="break-all text-sm font-medium">
                            {session.current
                              ? t("thisSession")
                              : session.user_agent || "—"}
                          </p>
                          <p className="mt-1 text-xs text-muted-foreground">
                            {t("lastSeen")}: {date(session.last_seen_at)}
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          disabled={busy || !!user?.preview}
                          onClick={() =>
                            void run(async () => {
                              await api(
                                `/auth/sessions/${session.id}`,
                                "DELETE",
                              );
                              if (session.current) clearPrivateState();
                              else await refresh();
                            })
                          }
                        >
                          {t("revoke")}
                        </Button>
                      </div>
                    ))}
                  </div>
                </Card>
              )}
            </div>
          )}
          {["reimbursements", "transfers"].includes(tab) && (
            <ReimbursementWorkspace
              key={`${tab}:${user.id}:${selectedProject}:${user.preview?.user_id || ""}`}
              requestKind={tab === "transfers" ? "TRANSFER" : "REIMBURSEMENT"}
              user={user}
              scope={selectedProject}
              projects={projects}
              language={language}
              t={t}
            />
          )}
          {tab === "manageAccounts" &&
            user.roles.some((role) =>
              ["ADMIN", "ACCOUNTANT"].includes(role),
            ) && (
              <ManageAccounts
                key={`${user.id}:${user.preview?.user_id || ""}`}
                user={user}
                language={language}
                t={t}
              />
            )}
          {[
            "accountantRefunds",
            "accountantTransfers",
            "accountingQueue",
          ].includes(tab) &&
            user.roles.some((role) =>
              ["ADMIN", "ACCOUNTANT"].includes(role),
            ) && (
              <AccountantWorkspace
                key={`${user.id}:${user.preview?.user_id || ""}:${tab}`}
                user={user}
                language={language}
                t={t}
                kind={
                  tab === "accountantTransfers" ? "TRANSFER" : "REIMBURSEMENT"
                }
                queueView={tab === "accountingQueue"}
                onManageAccounts={() => setTab("manageAccounts")}
              />
            )}
          {tab === "messages" && (
            <MessagesWorkspace
              key={`${user.id}:${user.preview?.user_id || ""}`}
              user={user}
              language={language}
              t={t}
            />
          )}
          {tab === "signatures" && (
            <SignatureWorkspace
              key={`${user.id}:${selectedProject}:${user.preview?.user_id || ""}`}
              user={user}
              scope={selectedProject}
              projects={projects}
              language={language}
              t={t}
            />
          )}
          {tab === "budget" && (
            <BudgetWorkspace
              key={`${user.id}:${selectedProject}:${user.preview?.user_id || ""}`}
              user={user}
              scope={selectedProject}
              projects={projects}
              language={language}
              t={t}
            />
          )}
          {tab === "projects" && (
            <>
              {showProjectForm && administrator && (
                <ProjectForm
                  key={editingProject?.id || "new"}
                  project={editingProject || undefined}
                  users={users}
                  actorId={user.id}
                  t={t}
                  busy={busy || !!user.preview}
                  onCancel={() => {
                    setShowProjectForm(false);
                    setEditingProject(null);
                  }}
                  onSave={async (data) =>
                    !!(await run(async () => {
                      const created = await api<Project>(
                        editingProject
                          ? `/admin/projects/${editingProject.id}`
                          : "/admin/projects",
                        editingProject ? "PUT" : "POST",
                        data,
                      );
                      localStorage.setItem(
                        `npanel_project:${user.id}`,
                        created.id,
                      );
                      setShowProjectForm(false);
                      setEditingProject(null);
                      await refresh();
                    }))
                  }
                />
              )}
              <Card>
                {!projects.length ? (
                  <div className="grid place-items-center gap-3 py-12 text-center">
                    <Icon
                      name="folder"
                      className="size-12 text-muted-foreground"
                    />
                    <p className="text-sm text-muted-foreground">
                      {t("noProjects")}
                    </p>
                  </div>
                ) : (
                  <div className="divide-y divide-border">
                    {projects
                      .filter(
                        (project) =>
                          !selectedProject || project.id === selectedProject,
                      )
                      .map((project) => (
                        <div
                          key={project.id}
                          className="flex flex-wrap items-center gap-4 py-5"
                        >
                          <span className="grid size-12 shrink-0 place-items-center rounded-2xl bg-muted">
                            <ProjectIcon project={project} />
                          </span>
                          <div className="min-w-0 flex-1">
                            <p className="text-xs text-muted-foreground">
                              {project.code}
                            </p>
                            <h2 className="mt-1 text-base font-medium">
                              {project.name}
                            </h2>
                            {project.start_date && (
                              <p className="mt-2 text-xs text-muted-foreground">
                                {project.start_date} —{" "}
                                {project.end_date || t("noEndDate")}
                              </p>
                            )}
                          </div>
                          <span
                            className={`rounded-full px-3 py-2 text-xs ${project.activity_type === "UNPAID" ? "bg-accent-container text-accent-container-foreground" : "bg-nav-selected text-nav-selected-foreground"}`}
                          >
                            {t(`activity_${project.activity_type}`)}
                          </span>
                          <span className="rounded-full bg-muted px-3 py-2 text-xs">
                            {t(project.status)}
                          </span>
                          <span className="rounded-full bg-muted px-3 py-2 text-xs">
                            {t(project.approval_policy)}
                          </span>
                          {administrator && (
                            <Button
                              type="button"
                              variant="outline"
                              disabled={busy || !!user.preview}
                              aria-label={`${t("editProject")}: ${project.name}`}
                              onClick={() => {
                                setEditingProject(project);
                                setShowProjectForm(true);
                                window.scrollTo({ top: 0, behavior: "smooth" });
                              }}
                            >
                              <Icon name="edit" />
                              {t("editProject")}
                            </Button>
                          )}
                          <button
                            type="button"
                            aria-label={`${t("selectProject")}: ${project.name}`}
                            onClick={() => {
                              setSelectedProject(project.id);
                              localStorage.setItem(
                                `npanel_project:${user.id}`,
                                project.id,
                              );
                            }}
                            className="grid size-10 place-items-center rounded-full hover:bg-muted"
                          >
                            <Icon name="chevron_right" />
                          </button>
                        </div>
                      ))}
                  </div>
                )}
              </Card>
            </>
          )}
          {tab === "users" && administrator && (
            <div className="grid items-start gap-6 xl:grid-cols-[1fr_1.2fr]">
              <Card>
                <SectionTitle title={t("invite")} hint={t("inviteHint")} />
                <form
                  onSubmit={(event) => {
                    event.preventDefault();
                    const form = event.currentTarget;
                    void run(async () => {
                      const result = await api<{ activation_url: string }>(
                        "/admin/users",
                        "POST",
                        {
                          email: value(form, "invite-email"),
                          display_name: value(form, "invite-name"),
                          ...accessFrom(form),
                        },
                      );
                      setAccountLink(result.activation_url);
                      setLinkRecipient(value(form, "invite-email"));
                      form.reset();
                      await refresh();
                    });
                  }}
                >
                  <fieldset
                    disabled={busy || !!user?.preview}
                    className="grid gap-5"
                  >
                    <Field
                      id="invite-name"
                      label={t("name")}
                      autoComplete="off"
                      required
                      maxLength={200}
                    />
                    <Field
                      id="invite-email"
                      label={t("email")}
                      type="email"
                      autoComplete="off"
                      required
                    />
                    {accessFields()}
                    <Button type="submit">{t("invite")}</Button>
                  </fieldset>
                </form>
                {accountLink && (
                  <div className="mt-6 space-y-3 rounded-2xl bg-muted p-4">
                    <h3 className="font-medium">{t("linkTitle")}</h3>
                    <p className="break-all text-sm font-medium">
                      {linkRecipient}
                    </p>
                    <p className="text-xs leading-5 text-muted-foreground">
                      {t("linkHint")}
                    </p>
                    <Field
                      id="account-link"
                      label={t("linkTitle")}
                      value={accountLink}
                      readOnly
                    />
                    <Button
                      variant="outline"
                      onClick={() =>
                        void run(async () => {
                          await navigator.clipboard.writeText(accountLink);
                          setNotice("copied");
                        }, false)
                      }
                    >
                      {t("copy")}
                    </Button>
                  </div>
                )}
              </Card>
              <div className="space-y-6">
                <Card>
                  <SectionTitle title={t("users")} />
                  <div className="divide-y divide-border">
                    {users.map((person) => (
                      <div
                        key={person.id}
                        className="flex flex-wrap items-center justify-between gap-3 py-4"
                      >
                        <div className="min-w-0">
                          <h3 className="font-medium">{person.display_name}</h3>
                          <p className="break-all text-xs text-muted-foreground">
                            {person.email}
                          </p>
                          <p className="mt-2 text-xs">
                            {person.roles.map((role) => t(role)).join(" · ") ||
                              t("noRoles")}
                          </p>
                          <p className="mt-1 text-xs text-muted-foreground">
                            {t(person.is_active ? "active" : "inactive")} ·{" "}
                            {t(
                              person.totp_enabled
                                ? "mfaEnabled"
                                : "mfaDisabled",
                            )}
                          </p>
                        </div>
                        <Button
                          variant="outline"
                          onClick={() => {
                            setEditing(person);
                            setError("");
                          }}
                        >
                          {t("edit")}
                        </Button>
                      </div>
                    ))}
                  </div>
                </Card>
                {editing && (
                  <Card key={editing.id}>
                    <SectionTitle
                      title={`${t("edit")} · ${editing.display_name}`}
                      hint={t("accessHint")}
                    />
                    <form
                      onSubmit={(event) => {
                        event.preventDefault();
                        const form = event.currentTarget;
                        void run(async () => {
                          await api(
                            `/admin/users/${editing.id}/access`,
                            "PUT",
                            {
                              ...accessFrom(form),
                              is_active: new FormData(form).has("is_active"),
                            },
                          );
                          setEditing(null);
                          await refresh();
                        });
                      }}
                    >
                      <fieldset
                        disabled={busy || !!user?.preview}
                        className="grid gap-5"
                      >
                        {accessFields(editing)}
                        <label className="flex items-center gap-2 text-sm">
                          <input
                            type="checkbox"
                            name="is_active"
                            defaultChecked={editing.is_active}
                          />
                          {t("active")}
                        </label>
                        <Button type="submit">{t("saveAccess")}</Button>
                        <Button
                          type="button"
                          variant="outline"
                          onClick={() =>
                            void run(async () => {
                              const result = await api<{
                                activation_url: string;
                              }>(
                                `/admin/users/${editing.id}/reset-link`,
                                "POST",
                              );
                              setAccountLink(result.activation_url);
                              setLinkRecipient(editing.email);
                            })
                          }
                        >
                          {t("resetLink")}
                        </Button>
                        <Button
                          type="button"
                          variant="ghost"
                          onClick={() => setEditing(null)}
                        >
                          {t("cancel")}
                        </Button>
                      </fieldset>
                    </form>
                  </Card>
                )}
              </div>
            </div>
          )}
          {tab === "audit" && administrator && (
            <Card>
              <SectionTitle title={t("audit")} />
              <div className="divide-y divide-border">
                {!audits.length && <p>{t("noAudit")}</p>}
                {audits.map((item) => (
                  <div
                    key={item.id}
                    className="grid gap-2 py-4 text-sm sm:grid-cols-[1fr_auto]"
                  >
                    <div>
                      <p className="font-medium">
                        {t(
                          item.event.startsWith("failure:")
                            ? "event_failure"
                            : `event_${item.event}`,
                        )}
                      </p>
                      <p className="mt-1 text-xs text-muted-foreground">
                        {t("actor")}:{" "}
                        {users.find((person) => person.id === item.actor_id)
                          ?.display_name || t("system")}
                        {item.target_id &&
                          ` · ${t("target")}: ${users.find((person) => person.id === item.target_id)?.display_name || "—"}`}
                      </p>
                    </div>
                    <time
                      className="text-xs text-muted-foreground"
                      dateTime={item.created_at}
                    >
                      {date(item.created_at)}
                    </time>
                  </div>
                ))}
              </div>
            </Card>
          )}
        </main>
      )}
    </AppShell>
  );
}
