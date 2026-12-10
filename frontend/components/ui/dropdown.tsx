"use client";
import * as Menu from "@radix-ui/react-dropdown-menu";
import { cn } from "@/lib/utils";
import { Icon } from "@/components/icon";
import type { ComponentProps } from "react";

export { Menu };
export function MenuContent({
  className,
  ...props
}: ComponentProps<typeof Menu.Content>) {
  return (
    <Menu.Portal>
      <Menu.Content
        sideOffset={8}
        collisionPadding={12}
        className={cn(
          "z-50 max-h-[min(70vh,32rem)] min-w-56 overflow-y-auto rounded-2xl bg-card p-2 text-foreground shadow-[0_6px_24px_#0003] outline-none",
          className,
        )}
        {...props}
      />
    </Menu.Portal>
  );
}
export function MenuItem({
  className,
  ...props
}: ComponentProps<typeof Menu.Item>) {
  return (
    <Menu.Item
      className={cn(
        "flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-3 text-sm outline-none data-[highlighted]:bg-muted data-[disabled]:pointer-events-none data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    />
  );
}
export function MenuRadio({
  className,
  children,
  ...props
}: ComponentProps<typeof Menu.RadioItem>) {
  return (
    <Menu.RadioItem
      className={cn(
        "flex min-h-12 cursor-pointer items-center gap-3 rounded-xl px-3 text-sm outline-none data-[highlighted]:bg-muted data-[disabled]:opacity-50",
        className,
      )}
      {...props}
    >
      {children}
      <span className="ml-auto pl-2">
        <Menu.ItemIndicator>
          <Icon name="check" className="size-4" />
        </Menu.ItemIndicator>
      </span>
    </Menu.RadioItem>
  );
}
