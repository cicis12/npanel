"use client";
import { useState } from "react";
import type { Project, User } from "@/lib/api";
import { Icon, ProjectIcon, projectIcons } from "@/components/icon";
import { Card } from "@/components/ui/card";
import { Input } from "@/components/ui/input";
import { Button } from "@/components/ui/button";

export function ProjectForm({
  users,
  actorId,
  t,
  busy,
  project,
  onSave,
  onCancel,
}: {
  users: User[];
  actorId: string;
  t: (key: string) => string;
  busy: boolean;
  project?: Project;
  onSave: (data: FormData) => Promise<boolean>;
  onCancel: () => void;
}) {
  const [iconName, setIconName] = useState(project?.icon_name || "school");
  const [mode, setMode] = useState(project ? "keep" : "material");
  const [mainAdminId, setMainAdminId] = useState(
    project?.main_admin_id || actorId,
  );
  const [managerIds, setManagerIds] = useState<string[]>(
    () =>
      project?.manager_ids.filter((id) => id !== project.main_admin_id) || [],
  );
  const assigned = users.filter(
    (user) =>
      user.is_active ||
      user.id === project?.main_admin_id ||
      project?.approver_ids.includes(user.id) ||
      project?.manager_ids.includes(user.id),
  );
  return (
    <Card className="mb-8">
      <h2 className="mb-2 text-xl font-medium">
        {t(project ? "editProject" : "newProject")}
      </h2>
      <p className="mb-6 text-sm text-muted-foreground">
        {t(project ? "editProjectHint" : "newProjectHint")}
      </p>
      <form
        onSubmit={async (event) => {
          event.preventDefault();
          const form = event.currentTarget,
            fields = new FormData(form);
          const data = new FormData();
          data.set(
            "data",
            JSON.stringify({
              status: fields.get("status"),
              activity_type: fields.get("activity_type"),
              code: fields.get("code"),
              name: fields.get("name"),
              start_date: fields.get("start_date"),
              end_date: fields.get("end_date") || null,
              main_admin_id: fields.get("main_admin_id"),
              approval_policy: fields.get("approval_policy"),
              approver_ids: fields.getAll("approver_ids"),
              manager_ids: fields.getAll("manager_ids"),
              icon_name: mode === "material" ? iconName : null,
            }),
          );
          if (mode === "upload") data.set("icon", fields.get("icon") as File);
          if (await onSave(data)) {
            form.reset();
            setIconName("school");
            setMode("material");
            setMainAdminId(project?.main_admin_id || actorId);
            setManagerIds(
              project?.manager_ids.filter(
                (id) => id !== project.main_admin_id,
              ) || [],
            );
          }
        }}
      >
        <fieldset disabled={busy} className="space-y-6">
          <div className="grid gap-5 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              {t("projectCode")}
              <Input
                name="code"
                required
                maxLength={50}
                defaultValue={project?.code}
              />
            </label>
            <label className="grid gap-2 text-sm">
              {t("projectName")}
              <Input
                name="name"
                required
                maxLength={250}
                defaultValue={project?.name}
              />
            </label>
            <label className="grid gap-2 text-sm">
              {t("startDate")}
              <Input
                type="date"
                name="start_date"
                required
                defaultValue={project?.start_date}
              />
            </label>
            <label className="grid gap-2 text-sm">
              {t("endDate")}
              <Input
                type="date"
                name="end_date"
                defaultValue={project?.end_date || ""}
              />
            </label>
          </div>
          <div className="grid gap-5 sm:grid-cols-2">
            <label className="grid gap-2 text-sm">
              {t("mainProjectAdmin")}
              <select
                name="main_admin_id"
                aria-label={t("mainProjectAdmin")}
                value={mainAdminId}
                onChange={(event) => setMainAdminId(event.target.value)}
                className="h-12 rounded-xl border border-outline bg-background px-3"
              >
                {assigned.map((user) => (
                  <option key={user.id} value={user.id}>
                    {user.display_name}
                    {!user.is_active && ` (${t("inactive")})`}
                  </option>
                ))}
              </select>
            </label>
            <label className="grid gap-2 text-sm">
              {t("approvalPolicy")}
              <select
                name="approval_policy"
                aria-label={t("approvalPolicy")}
                defaultValue={project?.approval_policy || "ALL"}
                className="h-12 rounded-xl border border-outline bg-background px-3"
              >
                <option value="ALL">{t("ALL")}</option>
                <option value="ANY">{t("ANY")}</option>
              </select>
            </label>
          </div>
          <fieldset>
            <legend className="mb-3 text-sm font-medium">
              {t("projectApprovers")}
            </legend>
            <div className="flex flex-wrap gap-3">
              {assigned.map((user) => (
                <label
                  key={user.id}
                  className="flex items-center gap-2 rounded-xl bg-muted px-3 py-2 text-sm"
                >
                  <input
                    type="checkbox"
                    name="approver_ids"
                    value={user.id}
                    defaultChecked={
                      project
                        ? project.approver_ids.includes(user.id)
                        : user.id === actorId
                    }
                  />
                  {user.display_name}
                  {!user.is_active && ` (${t("inactive")})`}
                </label>
              ))}
            </div>
          </fieldset>
          <fieldset>
            <legend className="mb-3 text-sm font-medium">
              {t("projectManagers")}
            </legend>
            <div className="flex flex-wrap gap-3">
              <input type="hidden" name="manager_ids" value={mainAdminId} />
              {assigned.map((user) => (
                <label
                  key={user.id}
                  title={
                    user.id === mainAdminId ? t("mainProjectAdmin") : undefined
                  }
                  className={`flex items-center gap-2 rounded-xl px-3 py-2 text-sm ${user.id === mainAdminId ? "cursor-not-allowed bg-nav-selected text-nav-selected-foreground ring-1 ring-border" : "bg-muted"}`}
                >
                  <input
                    type="checkbox"
                    name="manager_ids"
                    value={user.id}
                    checked={
                      user.id === mainAdminId || managerIds.includes(user.id)
                    }
                    disabled={user.id === mainAdminId}
                    onChange={(event) =>
                      setManagerIds((previous) =>
                        event.target.checked
                          ? [...previous, user.id]
                          : previous.filter((id) => id !== user.id),
                      )
                    }
                  />
                  {user.display_name}
                  {!user.is_active && ` (${t("inactive")})`}
                  {user.id === mainAdminId && (
                    <Icon name="lock" className="size-4" />
                  )}
                </label>
              ))}
            </div>
          </fieldset>
          <label className="grid gap-2 text-sm sm:max-w-xs">
            {t("projectActivityType")}
            <select
              name="activity_type"
              aria-label={t("projectActivityType")}
              defaultValue={project?.activity_type || "PAID"}
              className="h-12 rounded-xl border border-outline bg-background px-3"
            >
              <option value="PAID">{t("activity_PAID")}</option>
              <option value="UNPAID">{t("activity_UNPAID")}</option>
            </select>
          </label>
          <label className="grid gap-2 text-sm sm:max-w-xs">
            {t("projectStatus")}
            <select
              name="status"
              aria-label={t("projectStatus")}
              defaultValue={project?.status || "ACTIVE"}
              className="h-12 rounded-xl border border-outline bg-background px-3"
            >
              <option value="ACTIVE">{t("ACTIVE")}</option>
              <option value="ARCHIVED">{t("ARCHIVED")}</option>
            </select>
          </label>
          <fieldset>
            <legend className="mb-3 text-sm font-medium">
              {t("projectIcon")}
            </legend>
            <div className="mb-4 flex flex-wrap gap-5 text-sm">
              {project && (
                <label className="flex items-center gap-2">
                  <input
                    type="radio"
                    name="icon_mode"
                    checked={mode === "keep"}
                    onChange={() => setMode("keep")}
                  />
                  <ProjectIcon project={project} />
                  {t("keepIcon")}
                </label>
              )}
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="icon_mode"
                  checked={mode === "material"}
                  onChange={() => setMode("material")}
                />
                {t("materialIcon")}
              </label>
              <label className="flex items-center gap-2">
                <input
                  type="radio"
                  name="icon_mode"
                  checked={mode === "upload"}
                  onChange={() => setMode("upload")}
                />
                {t("uploadIcon")}
              </label>
            </div>
            {mode === "material" ? (
              <div className="flex flex-wrap gap-2">
                {projectIcons.map((icon) => (
                  <button
                    type="button"
                    key={icon}
                    aria-label={t("icon_" + icon)}
                    title={t("icon_" + icon)}
                    aria-pressed={iconName === icon}
                    onClick={() => setIconName(icon)}
                    className={`grid size-12 place-items-center rounded-2xl outline-none focus-visible:ring-2 focus-visible:ring-ring ${iconName === icon ? "bg-nav-selected text-nav-selected-foreground ring-2 ring-ring" : "bg-muted hover:bg-nav-selected"}`}
                  >
                    <Icon name={icon} />
                  </button>
                ))}
              </div>
            ) : mode === "upload" ? (
              <label className="grid gap-3 text-sm">
                <Input
                  type="file"
                  name="icon"
                  accept=".png,.jpg,.jpeg,.webp,.svg"
                  required
                  className="h-auto p-3"
                />
                <span className="text-xs leading-5 text-muted-foreground">
                  {t("uploadIconHint")}
                </span>
              </label>
            ) : null}
          </fieldset>
          <div className="flex flex-wrap gap-3">
            <Button type="submit">
              <Icon name={project ? "edit" : "add"} />
              {t(busy ? "busy" : project ? "saveProject" : "createProject")}
            </Button>
            <Button type="button" variant="ghost" onClick={onCancel}>
              {t("cancel")}
            </Button>
          </div>
        </fieldset>
      </form>
    </Card>
  );
}
