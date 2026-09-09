import React from "react";
import { cn } from "@/lib/utils";

export function Button({ className, variant = "default", size = "default", children, ...props }) {
  return (
    <button
      className={cn(
        "inline-flex items-center justify-center gap-2 rounded-full text-sm font-semibold transition-all duration-200 cursor-pointer disabled:pointer-events-none disabled:opacity-50",
        variant === "default" && "bg-primary text-primary-foreground hover:bg-primary/90",
        variant === "hero" && "bg-primary text-primary-foreground hover:opacity-90 shadow-md shadow-primary/20",
        variant === "heroOutline" && "border border-border bg-card/75 text-foreground hover:bg-muted",
        size === "xl" && "px-6 py-3.5 text-base",
        size === "default" && "px-4 py-2",
        className
      )}
      {...props}
    >
      {children}
    </button>
  );
}
