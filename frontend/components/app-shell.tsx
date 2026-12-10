"use client";
import { useRef, type ReactNode } from "react";
import { useQueueCount } from "@/lib/processing";
import { useUnreadMessages } from "@/lib/inbox";
import type { Project, User } from "@/lib/api";
import { Icon, ProjectIcon } from "@/components/icon";
import {
  Menu,
  MenuContent,
  MenuItem,
  MenuRadio,
} from "@/components/ui/dropdown";
import { Button } from "@/components/ui/button";

type Props = {
  user: User | null;
  pageTitle: string;
  tab: string;
  setTab: (value: string) => void;
  projects: Project[];
  selectedProject: string;
  onProject: (value: string) => void;
  previewUsers: { id: string; display_name: string; email: string }[];
  onPreview: (value: string) => void;
  onExitPreview: () => void;
  language: string;
  onLanguage: (value: "pl" | "en") => void;
  theme: string;
  onTheme: (value: string) => void;
  onLogout: () => void;
  t: (key: string) => string;
  busy: boolean;
  children: ReactNode;
};
export function AppShell(props: Props) {
  const {
    user,
    pageTitle,
    tab,
    setTab,
    projects,
    selectedProject,
    onProject,
    previewUsers,
    onPreview,
    onExitPreview,
    language,
    onLanguage,
    theme,
    onTheme,
    onLogout,
    t,
    busy,
    children,
  } = props;
  const drawer = useRef<HTMLDialogElement>(null);
  const unreadCount = useUnreadMessages(user);
  const queueCount = useQueueCount(user);
  const administrator = user?.roles.includes("ADMIN");
  const financial = user?.roles.some(
    (role) => role === "ADMIN" || role === "ACCOUNTANT",
  );
  const scopeName =
    selectedProject === "general"
      ? t("generalBudget")
      : selectedProject === "foundation"
        ? t("foundationBudget")
        : projects.find((item) => item.id === selectedProject)?.name ||
          t("allProjects");
  const project = projects.find((item) => item.id === selectedProject);
  const navigate = (value: string) => {
    setTab(value);
    drawer.current?.close();
  };
  const navItem = (value: string, icon: string, label: string) => (
    <button
      key={value}
      type="button"
      onClick={() => navigate(value)}
      aria-current={tab === value ? "page" : undefined}
      className={`flex h-14 w-full shrink-0 items-center gap-4 rounded-full px-5 text-left text-sm font-medium outline-none focus-visible:ring-2 focus-visible:ring-ring ${tab === value ? "bg-nav-selected text-nav-selected-foreground" : "hover:bg-muted"}`}
    >
      <Icon name={icon} />
      <span>{t(label)}</span>
      {value === "messages" && unreadCount > 0 && (
        <span
          role="img"
          aria-label={t("unreadMessages")}
          className="ml-auto size-2.5 shrink-0 rounded-full bg-red-600"
        />
      )}
    </button>
  );
  const navigation = (
    <div className="flex h-full flex-col overflow-y-auto px-3 py-5">
      <p className="px-5 pb-3 pt-2 text-xs font-medium text-muted-foreground">
        {t("workspace")}
      </p>
      {navItem("messages", "mail", "messages")}
      {navItem("projects", "folder", "projects")}
      {!!user?.roles.length && (
        <>
          <div className="mx-5 my-5 border-t border-border" />
          <p className="px-5 pb-3 text-xs font-medium text-muted-foreground">
            {t("projectManagement")}
          </p>
          {navItem("budget", "attach_money", "budget")}
        </>
      )}
      {!!user?.roles.length &&
        (project || (financial && selectedProject === "general")) && (
          <>
            {navItem("reimbursements", "payments", "reimbursements")}
            {navItem("transfers", "account_balance", "transfers")}
            {navItem("signatures", "description", "signatures")}
          </>
        )}
      {financial && (
        <>
          <div className="mx-5 my-5 border-t border-border" />
          <p className="px-5 pb-3 text-xs font-medium text-muted-foreground">
            {t("accountingWorkspace")}
          </p>
          {navItem("manageAccounts", "account_balance", "manageAccounts")}
          {navItem("accountantRefunds", "payments", "accountantRefunds")}
          {navItem(
            "accountantTransfers",
            "account_balance",
            "accountantTransfers",
          )}
        </>
      )}
      {administrator && (
        <>
          <div className="mx-5 my-5 border-t border-border" />
          <p className="px-5 pb-3 text-xs font-medium text-muted-foreground">
            {t("administration")}
          </p>
          {navItem("users", "people", "users")}
          {navItem("audit", "history", "audit")}
        </>
      )}
      <div className="mx-5 my-5 border-t border-border" />
      <p className="px-5 pb-3 text-xs font-medium text-muted-foreground">
        {t("account")}
      </p>
      {navItem("security", "settings", "settings")}
    </div>
  );
  const appearance = (
    <Menu.Root modal={false}>
      <Menu.Trigger asChild>
        <button
          type="button"
          aria-label={t("accountMenu")}
          className="grid size-11 shrink-0 place-items-center rounded-full text-on-primary outline-none hover:bg-black/10 focus-visible:ring-2 focus-visible:ring-black"
        >
          <Icon name="account_circle" />
        </button>
      </Menu.Trigger>
      <MenuContent align="end">
        {user && (
          <>
            <div className="max-w-72 px-3 py-3">
              <p className="font-medium">{user.display_name}</p>
              <p className="mt-1 truncate text-xs text-muted-foreground">
                {user.email}
              </p>
            </div>
            <Menu.Separator className="my-2 border-t border-border" />
            <MenuItem onSelect={() => navigate("security")}>
              <Icon name="settings" />
              {t("settings")}
            </MenuItem>
          </>
        )}
        <Menu.Sub>
          <Menu.SubTrigger className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-3 text-sm outline-none data-[highlighted]:bg-muted">
            <Icon name="language" />
            {t("language")}
            <Icon name="chevron_right" className="ml-auto size-5" />
          </Menu.SubTrigger>
          <Menu.Portal>
            <Menu.SubContent
              sideOffset={6}
              collisionPadding={12}
              className="z-50 min-w-44 rounded-2xl bg-card p-2 text-foreground shadow-[0_6px_24px_#0003]"
            >
              <Menu.RadioGroup
                value={language}
                onValueChange={(value) => onLanguage(value as "pl" | "en")}
              >
                <MenuRadio value="pl">Polski</MenuRadio>
                <MenuRadio value="en">English</MenuRadio>
              </Menu.RadioGroup>
            </Menu.SubContent>
          </Menu.Portal>
        </Menu.Sub>
        <Menu.Sub>
          <Menu.SubTrigger className="flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-3 text-sm outline-none data-[highlighted]:bg-muted">
            <Icon name={theme === "dark" ? "dark_mode" : "light_mode"} />
            {t("theme")}
            <Icon name="chevron_right" className="ml-auto size-5" />
          </Menu.SubTrigger>
          <Menu.Portal>
            <Menu.SubContent
              sideOffset={6}
              collisionPadding={12}
              className="z-50 min-w-44 rounded-2xl bg-card p-2 text-foreground shadow-[0_6px_24px_#0003]"
            >
              <Menu.RadioGroup value={theme} onValueChange={onTheme}>
                <MenuRadio value="light">
                  <Icon name="light_mode" />
                  {t("light")}
                </MenuRadio>
                <MenuRadio value="dark">
                  <Icon name="dark_mode" />
                  {t("dark")}
                </MenuRadio>
              </Menu.RadioGroup>
            </Menu.SubContent>
          </Menu.Portal>
        </Menu.Sub>
        {user && (
          <>
            <Menu.Separator className="my-2 border-t border-border" />
            <MenuItem disabled={busy} onSelect={onLogout}>
              <Icon name="logout" />
              {t("logout")}
            </MenuItem>
          </>
        )}
      </MenuContent>
    </Menu.Root>
  );
  return (
    <div className="min-h-screen">
      <header className="sticky top-0 z-30 flex h-16 items-center gap-2 bg-topbar px-3 text-on-primary shadow-sm sm:gap-4 sm:px-6">
        {user && (
          <button
            type="button"
            aria-label={t("openNavigation")}
            onClick={() => drawer.current?.showModal()}
            className="grid size-11 shrink-0 place-items-center rounded-full hover:bg-black/10 md:hidden"
          >
            <Icon name="menu" />
          </button>
        )}
        <div className="flex h-11 min-w-0 flex-1 items-center gap-2 sm:gap-3">
          <a
            href="/"
            aria-label="NPanel"
            className="grid size-11 shrink-0 place-items-center rounded-xl focus-visible:outline-2 focus-visible:outline-black"
          >
            <span className="grid size-9 place-items-center rounded-xl bg-black/10 text-lg font-bold">
              N
            </span>
          </a>
          <span
            data-testid="topbar-page-title"
            className="min-w-0 truncate text-lg font-bold leading-none tracking-tight sm:text-2xl"
            title={pageTitle}
          >
            {pageTitle}
          </span>
        </div>
        <div className="ml-auto flex h-11 shrink-0 items-center gap-1 sm:gap-2">
          {user?.can_preview && (
            <Menu.Root modal={false}>
              <Menu.Trigger asChild>
                <button
                  type="button"
                  aria-label={t("previewAs")}
                  disabled={busy}
                  className="grid size-11 shrink-0 place-items-center rounded-full hover:bg-black/10"
                >
                  <Icon name="visibility" />
                </button>
              </Menu.Trigger>
              <MenuContent align="end">
                <p className="px-3 py-2 text-xs font-medium text-muted-foreground">
                  {t("previewAs")}
                </p>
                <Menu.RadioGroup
                  value={user.preview?.user_id || ""}
                  onValueChange={onPreview}
                >
                  <MenuRadio value="">{t("adminView")}</MenuRadio>
                  {previewUsers.map((person) => (
                    <MenuRadio key={person.id} value={person.id}>
                      <span className="max-w-60 truncate">
                        {person.display_name}
                        <span className="block text-xs text-muted-foreground">
                          {person.email}
                        </span>
                      </span>
                    </MenuRadio>
                  ))}
                </Menu.RadioGroup>
              </MenuContent>
            </Menu.Root>
          )}
          {user && tab !== "messages" && (
            <Menu.Root modal={false}>
              <Menu.Trigger asChild>
                <button
                  type="button"
                  aria-label={`${t("selectProject")}: ${scopeName}`}
                  disabled={busy}
                  className="flex size-11 shrink-0 items-center justify-center rounded-full outline-none hover:bg-black/10 focus-visible:ring-2 focus-visible:ring-black lg:w-auto lg:gap-2 lg:px-3"
                >
                  {project ? (
                    <ProjectIcon project={project} />
                  ) : (
                    <Icon name="folder" />
                  )}
                  <span className="hidden max-w-56 truncate text-sm font-medium lg:inline">
                    {scopeName}
                  </span>
                  <Icon name="expand_more" className="hidden size-5 lg:block" />
                </button>
              </Menu.Trigger>
              <MenuContent align="end" className="max-w-[90vw]">
                <Menu.RadioGroup
                  value={selectedProject}
                  onValueChange={onProject}
                >
                  {!["reimbursements", "transfers", "signatures"].includes(
                    tab,
                  ) &&
                    (financial || tab !== "budget") && (
                      <MenuRadio value="">
                        <Icon name="folder" />
                        {t("allProjects")}
                      </MenuRadio>
                    )}
                  {financial && (
                    <>
                      <MenuRadio value="general">
                        <Icon name="account_balance" />
                        {t("generalBudget")}
                      </MenuRadio>
                      {!["reimbursements", "transfers", "signatures"].includes(
                        tab,
                      ) && (
                        <MenuRadio value="foundation">
                          <Icon name="public" />
                          {t("foundationBudget")}
                        </MenuRadio>
                      )}
                    </>
                  )}
                  {projects.map((item) => (
                    <MenuRadio key={item.id} value={item.id}>
                      <ProjectIcon project={item} />
                      <span className="max-w-64 truncate">
                        {item.name}
                        <span className="block text-xs text-muted-foreground">
                          {item.code}
                        </span>
                      </span>
                    </MenuRadio>
                  ))}
                </Menu.RadioGroup>
              </MenuContent>
            </Menu.Root>
          )}
          {user && (
            <button
              type="button"
              aria-label={t("openMessages")}
              onClick={() => navigate("messages")}
              className="relative grid size-11 shrink-0 place-items-center rounded-full outline-none hover:bg-black/10 focus-visible:ring-2 focus-visible:ring-black"
            >
              <Icon name="mail" />
              {unreadCount > 0 && (
                <span
                  role="img"
                  aria-label={t("unreadMessages")}
                  className="absolute right-1.5 top-1.5 size-2.5 rounded-full bg-red-600"
                />
              )}
            </button>
          )}
          {financial && (
            <button
              type="button"
              aria-label={`${t("accountingQueue")}: ${queueCount}`}
              onClick={() => navigate("accountingQueue")}
              className="relative flex h-11 shrink-0 items-center gap-1 rounded-full px-3 outline-none hover:bg-black/10 focus-visible:ring-2 focus-visible:ring-black"
            >
              <Icon name="payments" />
              <span className="min-w-5 rounded-full bg-on-primary px-1.5 text-center text-xs font-bold text-primary">
                {queueCount}
              </span>
            </button>
          )}
          {appearance}
        </div>
      </header>
      {user && (
        <>
          <aside
            aria-label={t("services")}
            className="fixed bottom-0 left-0 top-16 hidden w-64 bg-sidebar md:block"
          >
            <nav aria-label={t("services")} className="h-full">
              {navigation}
            </nav>
          </aside>
          <dialog
            ref={drawer}
            aria-label={t("services")}
            className="m-0 h-dvh max-h-none w-80 max-w-[85vw] rounded-r-[28px] bg-sidebar p-0 text-foreground backdrop:bg-black/40"
            onClick={(event) => {
              if (event.target === event.currentTarget) drawer.current?.close();
            }}
          >
            <div className="flex h-full flex-col">
              <div className="flex items-center justify-between px-6 pt-5">
                <span className="font-semibold">NPanel</span>
                <button
                  type="button"
                  aria-label={t("closeNavigation")}
                  onClick={() => drawer.current?.close()}
                  className="grid size-10 place-items-center rounded-full hover:bg-muted"
                >
                  <Icon name="close" />
                </button>
              </div>
              <nav
                className="min-h-0 flex-1 overflow-y-auto"
                aria-label={t("services")}
              >
                {navigation}
              </nav>
            </div>
          </dialog>
        </>
      )}
      <div className={user ? "md:ml-64" : ""}>
        {user?.preview && (
          <div
            role="status"
            className="flex flex-wrap items-center justify-between gap-3 bg-accent-container px-6 py-3 text-accent-container-foreground"
          >
            <p className="text-sm">
              <strong>
                {t("previewMode")}: {user.display_name}
              </strong>{" "}
              · {t("previewReadOnly")}
            </p>
            <Button variant="outline" disabled={busy} onClick={onExitPreview}>
              {t("exitPreview")}
            </Button>
          </div>
        )}
        {children}
      </div>
    </div>
  );
}
