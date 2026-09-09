"use client";

import React, { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";

export function Dropdown({ options, value, onChange, className, placeholder = "Select...", searchable = false }) {
  const [isOpen, setIsOpen] = useState(false);
  const [query, setQuery] = useState("");
  const dropdownRef = useRef(null);

  useEffect(() => {
    function handleClickOutside(event) {
      if (dropdownRef.current && !dropdownRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const selectedOption = options.find((opt) =>
    typeof opt === "object" ? opt.value === value : opt === value
  );

  const displayLabel = selectedOption
    ? (typeof selectedOption === "object" ? selectedOption.label : selectedOption)
    : placeholder;

  // Filter options by the search query when searchable is enabled
  const visibleOptions = searchable && query.trim()
    ? options.filter((opt) => {
        const label = String(typeof opt === "object" ? opt.label : opt).toLowerCase();
        return label.includes(query.trim().toLowerCase());
      })
    : options;

  return (
    <div ref={dropdownRef} className={cn("relative inline-block text-left min-w-[120px]", className)}>
      <button
        type="button"
        onClick={() => { setIsOpen(!isOpen); if (!isOpen) setQuery(""); }}
        className="w-full inline-flex items-center justify-between gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold text-foreground hover:bg-secondary transition-all cursor-pointer shadow-sm focus:outline-none focus:ring-1 focus:ring-primary"
      >
        <span className="truncate">{displayLabel}</span>
        <svg
          className={cn("h-4 w-4 text-muted-foreground transition-transform duration-200", isOpen && "rotate-180")}
          fill="none"
          viewBox="0 0 24 24"
          stroke="currentColor"
          strokeWidth="2"
        >
          <path strokeLinecap="round" strokeLinejoin="round" d="M19 9l-7 7-7-7" />
        </svg>
      </button>

      {isOpen && (
        <div className="absolute right-0 z-50 mt-1 w-full min-w-[140px] origin-top-right rounded-lg border border-border bg-card shadow-lg focus:outline-none overflow-hidden">
          {searchable && (
            <div className="p-1.5 border-b border-border/60 bg-secondary/20">
              <input
                autoFocus
                type="text"
                placeholder="Search stock..."
                value={query}
                onChange={(e) => setQuery(e.target.value)}
                className="w-full bg-card border border-border rounded-md px-2 py-1 text-xs font-semibold text-foreground placeholder-muted-foreground/60 focus:outline-none focus:border-primary/50"
              />
            </div>
          )}
          <div className="max-h-60 overflow-y-auto py-1">
            {visibleOptions.length === 0 ? (
              <div className="px-3 py-2 text-xs font-semibold text-muted-foreground">
                {searchable ? "No matches" : "No options"}
              </div>
            ) : (
              visibleOptions.map((opt, index) => {
                const optVal = typeof opt === "object" ? opt.value : opt;
                const optLabel = typeof opt === "object" ? opt.label : opt;
                const isSelected = optVal === value;

                return (
                  <button
                    key={index}
                    type="button"
                    onClick={() => {
                      onChange(optVal);
                      setIsOpen(false);
                      setQuery("");
                    }}
                    className={cn(
                      "w-full text-left px-3 py-2 text-xs transition-colors cursor-pointer block truncate",
                      isSelected
                        ? "bg-primary/10 text-primary font-bold"
                        : "text-foreground hover:bg-secondary hover:text-foreground"
                    )}
                  >
                    {optLabel}
                  </button>
                );
              })
            )}
          </div>
        </div>
      )}
    </div>
  );
}
