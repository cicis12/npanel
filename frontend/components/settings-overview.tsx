import { Icon } from "@/components/icon";
import type { User } from "@/lib/api";

type Props = {
  user: User;
  t: (key: string) => string;
  onOpen: (panel: string) => void;
  language: string;
  theme: string;
};
export function SettingsOverview({ user, t, onOpen, language, theme }: Props) {
  const row = (panel: string, icon: string, title: string, status?: string) => (
    <button
      type="button"
      key={panel}
      onClick={() => onOpen(panel)}
      className="flex min-h-20 w-full items-center gap-4 bg-card px-5 py-5 text-left outline-none transition-colors hover:bg-muted focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:px-6"
    >
      <Icon name={icon} />
      <span className="min-w-0 flex-1 text-sm font-medium">{t(title)}</span>
      {status && (
        <span className="max-w-36 text-right text-xs text-muted-foreground">
          {status}
        </span>
      )}
      <Icon name="chevron_right" className="size-5 text-muted-foreground" />
    </button>
  );
  return (
    <div className="space-y-9">
      <section className="flex items-center gap-4 rounded-3xl bg-card px-6 py-6">
        <div className="grid size-14 shrink-0 place-items-center rounded-full bg-muted">
          <Icon name="account_circle" className="size-9" />
        </div>
        <div className="min-w-0">
          <h2 className="text-lg font-medium">{user.display_name}</h2>
          <p className="mt-1 truncate text-sm text-muted-foreground">
            {user.email}
          </p>
          <p className="mt-2 text-xs text-muted-foreground">
            {user.roles.map((role) => t(role)).join(" · ") || t("noRoles")}
          </p>
        </div>
      </section>
      <section>
        <h2 className="mb-2 text-xl font-medium">{t("security")}</h2>
        <p className="mb-5 text-sm leading-6 text-muted-foreground">
          {t("securityOverviewHint")}
        </p>
        <div className="overflow-hidden rounded-3xl [&>button+button]:border-t-2 [&>button+button]:border-background">
          {row("password", "lock", "changePassword", t("passwordProtected"))}
          {row(
            "mfa",
            "shield",
            "mfa",
            t(user.totp_enabled ? "mfaEnabled" : "mfaDisabled"),
          )}
          {row("sessions", "devices", "sessions")}
        </div>
      </section>
      <section>
        <h2 className="mb-2 text-xl font-medium">{t("preferences")}</h2>
        <p className="mb-5 text-sm leading-6 text-muted-foreground">
          {t("preferencesHint")}
        </p>
        <div className="overflow-hidden rounded-3xl [&>button+button]:border-t-2 [&>button+button]:border-background">
          {row(
            "language",
            "language",
            "language",
            language === "pl" ? "Polski" : "English",
          )}
          {row("theme", "palette", "theme", t(theme))}
        </div>
      </section>
    </div>
  );
}
