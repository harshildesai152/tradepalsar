import React from "react";
import { cn } from "@/lib/utils";

/**
 * A mockup wrapper that displays only the product screenshot image itself
 * without any device frame chrome, borders, background colors, or labels.
 */
export function DeviceMockup({ variant, src, alt, className }) {
  if (variant === "phone") {
    return (
      <img
        src={src}
        alt={alt}
        width={640}
        height={1024}
        loading="lazy"
        className={cn("block h-auto w-[530px] mix-blend-multiply", className)}
      />
    );
  }

  return (
    <img
      src={src}
      alt={alt}
      width={1280}
      height={832}
      loading="lazy"
      className={cn("block h-auto w-[540px] max-w-[78vw] mix-blend-multiply", className)}
    />
  );
}
