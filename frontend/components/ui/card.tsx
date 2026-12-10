import * as React from "react";
import { cn } from "@/lib/utils";
export function Card({ className, ...props }: React.ComponentProps<"section">) {
  return (
    <section
      className={cn(
        "rounded-3xl border border-transparent bg-card p-6 sm:p-8",
        className,
      )}
      {...props}
    />
  );
}
