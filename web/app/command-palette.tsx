"use client";

import { useEffect, useMemo, useRef, useState } from "react";

export type CommandItem = {
  id: string;
  label: string;
  hint: string;
  action: () => void;
};

export function CommandPalette({
  open,
  onClose,
  items,
}: {
  open: boolean;
  onClose: () => void;
  items: CommandItem[];
}) {
  const [query, setQuery] = useState("");
  const [activeIndex, setActiveIndex] = useState(0);
  const inputRef = useRef<HTMLInputElement>(null);

  const filtered = useMemo(() => {
    const q = query.trim().toLowerCase();
    if (!q) return items;
    return items.filter(
      (item) => item.label.toLowerCase().includes(q) || item.hint.toLowerCase().includes(q)
    );
  }, [items, query]);

  useEffect(() => {
    if (!open) return;
    requestAnimationFrame(() => inputRef.current?.focus());
  }, [open]);

  if (!open) return null;

  const safeIndex = filtered.length ? Math.min(activeIndex, filtered.length - 1) : 0;

  return (
    <div
      className="palette-backdrop"
      role="dialog"
      aria-modal="true"
      aria-label="Quick command palette"
      onClick={(event) => {
        if (event.target === event.currentTarget) onClose();
      }}
      onKeyDown={(event) => {
        if (event.key === "Escape") {
          event.preventDefault();
          onClose();
        } else if (event.key === "ArrowDown" && filtered.length) {
          event.preventDefault();
          setActiveIndex((safeIndex + 1) % filtered.length);
        } else if (event.key === "ArrowUp" && filtered.length) {
          event.preventDefault();
          setActiveIndex((safeIndex - 1 + filtered.length) % filtered.length);
        } else if (event.key === "Enter" && filtered[safeIndex]) {
          event.preventDefault();
          filtered[safeIndex].action();
          onClose();
        }
      }}
    >
      <div className="palette-card">
        <label className="palette-search">
          <span className="sr-only">Search commands and sections</span>
          <input
            ref={inputRef}
            type="search"
            value={query}
            placeholder="Jump to section or run action…"
            onChange={(event) => {
              setQuery(event.target.value);
              setActiveIndex(0);
            }}
          />
        </label>
        {filtered.length === 0 ? (
          <p className="palette-empty">No matching commands.</p>
        ) : (
          <ul className="palette-list" role="listbox">
            {filtered.map((item, idx) => (
              <li key={item.id}>
                <button
                  type="button"
                  role="option"
                  aria-selected={idx === safeIndex}
                  className={`palette-item${idx === safeIndex ? " palette-item-active" : ""}`}
                  onMouseEnter={() => setActiveIndex(idx)}
                  onClick={() => {
                    item.action();
                    onClose();
                  }}
                >
                  <span>{item.label}</span>
                  <small>{item.hint}</small>
                </button>
              </li>
            ))}
          </ul>
        )}
        <div className="palette-footer">
          <small>↑↓ Navigate · Enter Select · Esc Close</small>
        </div>
      </div>
    </div>
  );
}
