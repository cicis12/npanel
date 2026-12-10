import paths from "@/lib/material-icons.json";
import { cn } from "@/lib/utils";
import type { Project } from "@/lib/api";

/** Local SVG geometry from Google's Material Icons, Apache-2.0; see licenses/. */
export function Icon({
  name,
  className,
}: {
  name: string;
  className?: string;
}) {
  const shape = paths[name as keyof typeof paths] || paths.folder;
  return (
    <svg
      viewBox="0 0 24 24"
      fill="currentColor"
      aria-hidden="true"
      focusable="false"
      className={cn("size-6 shrink-0", className)}
    >
      {shape.map((d, i) => (
        <path d={d} key={i} />
      ))}
    </svg>
  );
}
export function ProjectIcon({
  project,
  className,
}: {
  project: Project;
  className?: string;
}) {
  return project.icon_url ? (
    <img
      src={project.icon_url}
      alt=""
      width={24}
      height={24}
      className={cn("size-6 shrink-0 rounded object-contain", className)}
    />
  ) : (
    <Icon name={project.icon_name || "folder"} className={className} />
  );
}
export const projectIcons = [
  "folder",
  "school",
  "public",
  "groups",
  "account_balance",
  "event",
  "volunteer_activism",
  "science",
  "work",
  "payments",
];
