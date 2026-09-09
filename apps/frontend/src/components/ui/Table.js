"use client";

import React from "react";
import { cn } from "@/lib/utils";

export function TableContainer({ children, className }) {
  return (
    <div className={cn("w-full overflow-x-auto border border-border rounded-xl bg-card shadow-sm", className)}>
      {children}
    </div>
  );
}

export function Table({ children, className, ...props }) {
  return (
    <table className={cn("w-full border-collapse text-left text-xs", className)} {...props}>
      {children}
    </table>
  );
}

export function TableHeader({ children, className, ...props }) {
  return (
    <thead className={cn("bg-secondary/50 border-b border-border text-[10px] uppercase font-bold tracking-wider text-muted-foreground", className)} {...props}>
      {children}
    </thead>
  );
}

export function TableBody({ children, className, ...props }) {
  return (
    <tbody className={cn("divide-y divide-border/60 bg-card text-foreground", className)} {...props}>
      {children}
    </tbody>
  );
}

export function TableRow({ children, className, isHighlighted, ...props }) {
  return (
    <tr
      className={cn(
        "transition-colors hover:bg-secondary/40",
        isHighlighted && "bg-primary/5 hover:bg-primary/10",
        className
      )}
      {...props}
    >
      {children}
    </tr>
  );
}

export function TableCell({ children, className, isHeader, align = "left", ...props }) {
  const Component = isHeader ? "th" : "td";
  return (
    <Component
      className={cn(
        "px-4 py-3 font-medium border-border",
        align === "center" && "text-center",
        align === "right" && "text-right",
        isHeader ? "font-bold text-[10px] py-2.5 uppercase" : "text-xs",
        className
      )}
      {...props}
    >
      {children}
    </Component>
  );
}
