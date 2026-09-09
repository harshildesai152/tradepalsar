"use client";

import React, { useState, useRef, useEffect } from "react";
import { cn } from "@/lib/utils";

// Helper to parse date string formatted as "D Month YYYY"
const parseDateStr = (str) => {
  if (!str) return new Date();
  const parts = str.split(" ");
  if (parts.length === 3) {
    const day = parseInt(parts[0], 10);
    const monthStr = parts[1];
    const year = parseInt(parts[2], 10);
    const monthIndex = [
      "January", "February", "March", "April", "May", "June",
      "July", "August", "September", "October", "November", "December"
    ].indexOf(monthStr);
    if (monthIndex !== -1 && !isNaN(day) && !isNaN(year)) {
      return new Date(year, monthIndex, day);
    }
  }
  return new Date();
};

export function DatePicker({ value, onChange, className }) {
  const [isOpen, setIsOpen] = useState(false);
  const [prevValue, setPrevValue] = useState(value);
  const [viewDate, setViewDate] = useState(() => parseDateStr(value));
  const containerRef = useRef(null);

  if (value !== prevValue) {
    setPrevValue(value);
    setViewDate(parseDateStr(value));
  }

  useEffect(() => {
    function handleClickOutside(event) {
      if (containerRef.current && !containerRef.current.contains(event.target)) {
        setIsOpen(false);
      }
    }
    document.addEventListener("mousedown", handleClickOutside);
    return () => document.removeEventListener("mousedown", handleClickOutside);
  }, []);

  const year = viewDate.getFullYear();
  const month = viewDate.getMonth();

  const monthNames = [
    "January", "February", "March", "April", "May", "June",
    "July", "August", "September", "October", "November", "December"
  ];
  const monthName = monthNames[month];

  // Days in current viewed month
  const daysInMonth = new Date(year, month + 1, 0).getDate();
  // Index of the first day of the week (0 = Sunday, 1 = Monday, etc.)
  const firstDayIndex = new Date(year, month, 1).getDay();

  const calendarCells = [];
  // Empty spaces before first day of month
  for (let i = 0; i < firstDayIndex; i++) {
    calendarCells.push(null);
  }
  // Days of the month
  for (let i = 1; i <= daysInMonth; i++) {
    calendarCells.push(i);
  }

  const selectedDateObj = parseDateStr(value);
  const isSelectedDay = (day) => {
    if (!day || !value) return false;
    return (
      selectedDateObj.getDate() === day &&
      selectedDateObj.getMonth() === month &&
      selectedDateObj.getFullYear() === year
    );
  };

  const handlePrevMonth = () => {
    setViewDate(new Date(year, month - 1, 1));
  };

  const handleNextMonth = () => {
    setViewDate(new Date(year, month + 1, 1));
  };

  const handleSelectDay = (day) => {
    if (day) {
      onChange(`${day} ${monthName} ${year}`);
      setIsOpen(false);
    }
  };

  return (
    <div ref={containerRef} className={cn("relative inline-block text-left", className)}>
      <button
        onClick={() => setIsOpen(!isOpen)}
        className="inline-flex items-center gap-2 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-semibold text-foreground hover:bg-secondary cursor-pointer shadow-sm transition-all focus:outline-none focus:ring-1 focus:ring-primary"
      >
        <span className="truncate font-semibold">{value || "Select Date..."}</span>
        <svg
          xmlns="http://www.w3.org/2000/svg"
          fill="none"
          viewBox="0 0 24 24"
          strokeWidth={1.8}
          stroke="currentColor"
          className="w-4 h-4 text-muted-foreground"
        >
          <path
            strokeLinecap="round"
            strokeLinejoin="round"
            d="M6.75 3v2.25M17.25 3v2.25M3 18.75V7.5a2.25 2.25 0 012.25-2.25h13.5A2.25 2.25 0 0121 7.5v11.25m-18 0A2.25 2.25 0 005.25 21h13.5A2.25 2.25 0 0021 18.75m-18 0v-7.5A2.25 2.25 0 015.25 9h13.5A2.25 2.25 0 0121 11.25v7.5m-9-6h.008v.008H12v-.008zM12 15h.008v.008H12V15zm0 2.25h.008v.008H12v-.008zM9.75 15h.008v.008H9.75V15zm0 2.25h.008v.008H9.75v-.008zM7.5 15h.008v.008H7.5V15zm0 2.25h.008v.008H7.5v-.008zm6.75-4.5h.008v.008h-.008v-.008zm0 2.25h.008v.008h-.008V15zm0 2.25h.008v.008h-.008v-.008zm2.25-4.5h.008v.008H16.5v-.008zm0 2.25h.008v.008H16.5V15z"
          />
        </svg>
      </button>

      {isOpen && (
        <div className="absolute right-0 z-50 mt-1 w-64 origin-top-right rounded-xl border border-border bg-card p-3 shadow-lg focus:outline-none">
          <div className="flex items-center justify-between mb-2">
            <span className="text-xs font-bold text-foreground">{monthName} {year}</span>
            <div className="flex gap-1">
              <button 
                type="button" 
                onClick={handlePrevMonth}
                className="p-1 rounded hover:bg-secondary text-muted-foreground text-[10px] cursor-pointer"
              >
                &lt;
              </button>
              <button 
                type="button" 
                onClick={handleNextMonth}
                className="p-1 rounded hover:bg-secondary text-muted-foreground text-[10px] cursor-pointer"
              >
                &gt;
              </button>
            </div>
          </div>

          <div className="grid grid-cols-7 gap-1 text-center text-[10px] font-bold text-muted-foreground mb-1">
            <span>Su</span>
            <span>Mo</span>
            <span>Tu</span>
            <span>We</span>
            <span>Th</span>
            <span>Fr</span>
            <span>Sa</span>
          </div>

          <div className="grid grid-cols-7 gap-1 text-center text-xs">
            {calendarCells.map((day, idx) => {
              const isSelected = isSelectedDay(day);
              return (
                <div key={idx} className="h-6 w-full flex items-center justify-center">
                  {day ? (
                    <button
                      type="button"
                      onClick={() => handleSelectDay(day)}
                      className={cn(
                        "h-6 w-6 rounded-md font-semibold text-[10px] flex items-center justify-center cursor-pointer transition-all",
                        isSelected
                          ? "bg-primary text-primary-foreground font-bold shadow-sm"
                          : "text-foreground hover:bg-secondary"
                      )}
                    >
                      {day}
                    </button>
                  ) : (
                    <span />
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </div>
  );
}
