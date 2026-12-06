import { useState } from "react";

/** Trimmed and lowercased, like the hub stores it. */
export function normalTag(text: string): string {
  return text.trim().toLowerCase();
}

/** The kinds of work the aichat skill suggests; offered even before any namespace uses them. */
export const KIND_TAGS = ["design", "impl", "testing", "review", "research", "ops"];

/** Known tags that contain the typed text (those that start with it first), minus the taken ones. */
function completions(known: string[], taken: string[], typed: string): string[] {
  const pool = [...new Set([...known, ...KIND_TAGS])].filter((t) => !taken.includes(t)).sort();
  if (!typed) return pool;
  const starts = pool.filter((t) => t.startsWith(typed));
  const contains = pool.filter((t) => !t.startsWith(typed) && t.includes(typed));
  return [...starts, ...contains];
}

/** A text box with a dropdown of completions. Arrows move, Enter takes the highlighted one or adds the typed tag. */
function TagCombo({
  options,
  text,
  onText,
  onSubmit,
  onCancel,
}: {
  options: string[];
  text: string;
  onText: (t: string) => void;
  onSubmit: (tag: string) => void;
  onCancel: () => void;
}) {
  const [active, setActive] = useState(-1);
  const keyDown = (e: React.KeyboardEvent) => {
    if (e.key === "ArrowDown" || e.key === "ArrowUp") {
      e.preventDefault();
      const step = e.key === "ArrowDown" ? 1 : -1;
      setActive((i) => Math.max(-1, Math.min(options.length - 1, i + step)));
    } else if (e.key === "Enter") {
      e.preventDefault();
      onSubmit(active >= 0 ? options[active] : normalTag(text));
    } else if (e.key === "Escape") {
      e.preventDefault();
      e.stopPropagation();
      onCancel();
    }
  };
  return (
    <div className="combo">
      <input
        autoFocus
        value={text}
        maxLength={32}
        placeholder="type a tag or pick one"
        role="combobox"
        aria-expanded={options.length > 0}
        onChange={(e) => {
          onText(e.target.value);
          setActive(-1);
        }}
        onKeyDown={keyDown}
      />
      {options.length > 0 && (
        <ul className="combo-list" role="listbox">
          {options.map((t, i) => (
            <li
              key={t}
              role="option"
              aria-selected={i === active}
              className={i === active ? "active" : ""}
              onMouseEnter={() => setActive(i)}
              onMouseDown={(e) => {
                e.preventDefault();
                onSubmit(t);
              }}
            >
              {t}
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

/** A small pop-up to name a new tag: type one or pick a completion; Cancel / Add. */
function AddTagPopup({
  known,
  taken,
  onAdd,
  onCancel,
}: {
  known: string[];
  taken: string[];
  onAdd: (tag: string) => void;
  onCancel: () => void;
}) {
  const [text, setText] = useState("");
  const tag = normalTag(text);
  const add = (t: string) => {
    if (t && !taken.includes(t)) onAdd(t);
  };
  return (
    <div className="tag-popup card" role="dialog" aria-label="Add a tag">
      <TagCombo options={completions(known, taken, tag)} text={text} onText={setText} onSubmit={add} onCancel={onCancel} />
      <div className="row end">
        <button type="button" className="secondary" onClick={onCancel}>
          Cancel
        </button>
        <button type="button" disabled={!tag || taken.includes(tag)} onClick={() => add(tag)}>
          Add
        </button>
      </div>
    </div>
  );
}

/** Tags as chips: (−) removes one, (+) opens a pop-up that suggests the known tags. */
export function TagEditor({
  tags,
  known,
  disabled,
  onChange,
}: {
  tags: string[];
  known: string[];
  disabled?: boolean;
  onChange: (tags: string[]) => void;
}) {
  const [adding, setAdding] = useState(false);
  return (
    <span className="tag-editor">
      {tags.map((t) => (
        <span key={t} className="tag">
          {t}
          <button
            type="button"
            className="tag-remove"
            title={`remove tag ${t}`}
            aria-label={`remove tag ${t}`}
            disabled={disabled}
            onClick={() => onChange(tags.filter((x) => x !== t))}
          >
            −
          </button>
        </span>
      ))}
      <span className="tag-add-wrap">
        <button
          type="button"
          className="tag-add"
          title="add a tag"
          aria-label="add a tag"
          disabled={disabled || tags.length >= 10}
          onClick={() => setAdding(true)}
        >
          {tags.length === 0 ? "+ tag" : "+"}
        </button>
        {adding && (
          <AddTagPopup
            known={known}
            taken={tags}
            onCancel={() => setAdding(false)}
            onAdd={(tag) => {
              setAdding(false);
              onChange([...tags, tag]);
            }}
          />
        )}
      </span>
    </span>
  );
}
