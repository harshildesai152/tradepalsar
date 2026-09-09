"use client";

import React, { useState, useEffect } from "react";
import { ThemeContext } from "@/lib/ThemeContext";

// Inline script injected in the <head> by the root layout applies the stored
// theme class BEFORE first paint, so there is no light->dark flash. The
// provider only needs to keep React state in sync with the DOM class.
export function ThemeProvider({ children }) {
  const [theme, setTheme] = useState("light");

  useEffect(() => {
    let savedTheme = null;
    try {
      savedTheme = localStorage.getItem("theme");
    } catch {
      // localStorage unavailable (privacy mode) — fall through to light.
    }
    const resolved = savedTheme === "dark" ? "dark" : "light";
    setTheme(resolved);
    document.documentElement.classList.toggle("dark", resolved === "dark");
  }, []);

  const toggleTheme = () => {
    const nextTheme = theme === "light" ? "dark" : "light";
    setTheme(nextTheme);
    try {
      localStorage.setItem("theme", nextTheme);
    } catch {
      // ignore storage failures
    }
    document.documentElement.classList.toggle("dark", nextTheme === "dark");
  };

  return (
    <ThemeContext.Provider value={{ theme, toggleTheme }}>
      {children}
    </ThemeContext.Provider>
  );
}
