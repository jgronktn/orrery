import { useEffect, useRef, useState } from "react";
import ReactMarkdown from "react-markdown";
import remarkGfm from "remark-gfm";

import { api, type Message, type TimelineNode } from "../../api/client";
import { ThinkingLabel } from "./ThinkingLabel";
import { daysFromNow, fmtClock, fmtDateY, typeLabel } from "./timelineScale";

// Shared pieces of the activity-timeline surface, used by both the Function
// page and the Project page: the add-item composer (kind chips), the agent
// answer panel, and the selected-item detail panel.

export const KINDS = [
  { value: "task", label: "Action item", color: "#94824a" },
  { value: "milestone", label: "Milestone", color: "#2b2a26" },
  { value: "reminder", label: "Reminder", color: "#a86676" },
  { value: "note", label: "Note", color: "#66707f" },
  { value: "decision", label: "Decision", color: "#4f8073" },
] as const;

// Display order in the composer: Note · Decision · Reminder · Action item · Milestone.
const CHIPS = ["note", "decision", "reminder", "task", "milestone"].map(
  (v) => KINDS.find((k) => k.value === v)!,
);

// Actionable kinds can be completed (marked done) and appear in Open Items.
// Notes, Decisions, and Milestones are ongoing records — never completed,
// never listed in Open Items (they still show on the timeline).
export const ACTIONABLE_KINDS = new Set(["task", "reminder"]);
export const isActionable = (kind?: string | null): boolean =>
  ACTIONABLE_KINDS.has(kind ?? "");

// The kind chips (Note · Decision · Reminder · Action item · Milestone). Click a
// chip to open the detail form in the right sidebar, or drag it onto the
// timeline to place it at a date. `kind` highlights the one being composed.
export function Composer({
  kind,
  disabled,
  compact,
  onChoose,
}: {
  kind: string | null;
  disabled: boolean;
  compact?: boolean;
  onChoose: (k: string) => void;
}) {
  return (
    <div
      className={
        compact
          ? "flex items-center gap-2.5"
          : "flex items-center justify-center gap-6 border-b border-line bg-paper-alt px-8 py-2.5"
      }
    >
      {CHIPS.map((k) => {
        const on = kind === k.value;
        return (
          <button
            key={k.value}
            title="Drag onto the timeline, or click to add details"
            draggable={!disabled}
            onDragStart={(e) => {
              e.dataTransfer.setData("application/x-orrery-kind", k.value);
              e.dataTransfer.effectAllowed = "copy";
            }}
            onClick={() => !disabled && onChoose(k.value)}
            disabled={disabled}
            className={
              compact
                ? "inline-flex items-center gap-1 rounded-md px-1.5 py-0.5 hover:bg-rowhover disabled:opacity-40"
                : "inline-flex items-center gap-1.5 rounded-lg px-2 py-1 hover:bg-rowhover disabled:opacity-40"
            }
            style={{
              cursor: disabled ? "default" : "grab",
              background: on ? `${k.color}14` : undefined,
              boxShadow: on ? `inset 0 0 0 1px ${k.color}66` : undefined,
            }}
          >
            <span
              className={compact ? "[&>svg]:h-[18px] [&>svg]:w-[18px]" : undefined}
              style={{ color: k.color }}
            >
              <KindGlyph value={k.value} />
            </span>
            <span
              className={
                compact
                  ? "text-[11px] font-medium text-strong"
                  : "text-[12.5px] font-medium text-strong"
              }
            >
              {k.label}
            </span>
          </button>
        );
      })}
    </div>
  );
}

// The detail form for a new timeline item, shown in the right sidebar when a
// kind chip is clicked (or a chip is dropped on the timeline). Collects a
// title + optional details (→ description, indexed into the KB) + a date.
export function AddItemForm({
  kind,
  title,
  details,
  due,
  busy,
  onTitle,
  onDetails,
  onDue,
  onSave,
  onCancel,
}: {
  kind: string;
  title: string;
  details: string;
  due: string;
  busy?: boolean;
  onTitle: (v: string) => void;
  onDetails: (v: string) => void;
  onDue: (v: string) => void;
  onSave: () => void;
  onCancel: () => void;
}) {
  const meta = KINDS.find((k) => k.value === kind);
  const label = meta?.label ?? "item";
  const color = meta?.color ?? "#50708a";
  return (
    <div className="border-b border-line bg-[#f1f1ef]">
      <div className="flex h-[50px] items-center gap-2 border-b border-[#f8f8f6] bg-[#e8e8e4] px-5">
        <span style={{ color }}>
          <span className="[&>svg]:h-[18px] [&>svg]:w-[18px]">
            <KindGlyph value={kind} />
          </span>
        </span>
        <span className="text-[13px] font-semibold uppercase tracking-[0.08em] text-muted">
          New {label}
        </span>
        <button
          onClick={onCancel}
          aria-label="Cancel"
          className="ml-auto grid h-[25px] w-[25px] shrink-0 cursor-pointer place-items-center rounded-full border bg-transparent text-[14px] leading-none text-ink/55 hover:text-[#8a4a3c]"
          style={{ borderColor: `${color}80` }}
        >
          ✕
        </button>
      </div>
      <div className="flex flex-col gap-2 px-4 py-3">
        <input
          autoFocus
          value={title}
          onChange={(e) => onTitle(e.target.value)}
          onKeyDown={(e) => {
            if (e.key === "Enter") onSave();
            else if (e.key === "Escape") onCancel();
          }}
          placeholder="Title"
          className="rounded-lg border border-line-soft bg-white px-3 py-2 text-[13px] text-ink outline-none placeholder:text-hint"
        />
        <textarea
          value={details}
          rows={6}
          onChange={(e) => onDetails(e.target.value)}
          placeholder="Details (optional) — captured as searchable knowledge"
          className="resize-none rounded-lg border border-line-soft bg-white px-3 py-2 text-[12.5px] leading-relaxed text-ink outline-none placeholder:text-hint"
        />
        <div className="flex items-center gap-2">
          <input
            type="date"
            value={due}
            onChange={(e) => onDue(e.target.value)}
            title="Date (defaults to today)"
            className="rounded-lg border border-line-soft bg-white px-2 py-1.5 text-[12px] text-strong outline-none"
          />
          <button
            onClick={onSave}
            disabled={!title.trim() || busy}
            className="ml-auto flex items-center gap-1.5 rounded-lg bg-ink px-3 py-1.5 text-[12px] text-[#f6f4ef] hover:bg-ink-soft disabled:opacity-50"
          >
            {busy ? (
              <span className="h-2 w-2 animate-orrery-pulse rounded-full bg-[#f6f4ef]" />
            ) : null}
            Save
          </button>
        </div>
      </div>
    </div>
  );
}

export function KindGlyph({ value }: { value: string }) {
  if (value === "milestone") {
    return (
      <svg width="32" height="32" viewBox="0 0 16 16" aria-hidden>
        <path d="M3.5 1.5v13" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
        <path d="M3.5 2.5h8l-1.8 2.6 1.8 2.6h-8z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
      </svg>
    );
  }
  if (value === "reminder") {
    return (
      <svg width="32" height="32" viewBox="0 0 16 16" aria-hidden>
        <path
          d="M4 7a4 4 0 018 0c0 3 1 4 1.5 4.5h-11C3 11 4 10 4 7z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.3"
          strokeLinejoin="round"
        />
        <path d="M6.5 13a1.5 1.5 0 003 0" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" />
      </svg>
    );
  }
  if (value === "note") {
    // a small page with a folded corner + text lines
    return (
      <svg width="32" height="32" viewBox="0 0 16 16" aria-hidden>
        <path
          d="M3.5 2h6l3 3v9h-9z"
          fill="none"
          stroke="currentColor"
          strokeWidth="1.3"
          strokeLinejoin="round"
        />
        <path d="M9.5 2v3h3" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
        <path d="M5.5 8h5M5.5 10.5h5" fill="none" stroke="currentColor" strokeWidth="1.2" strokeLinecap="round" />
      </svg>
    );
  }
  if (value === "decision") {
    // a flowchart-style diamond with a check inside
    return (
      <svg width="32" height="32" viewBox="0 0 16 16" aria-hidden>
        <path d="M8 2l6 6-6 6-6-6z" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinejoin="round" />
        <path d="M5.6 8l1.6 1.6L10.8 6" fill="none" stroke="currentColor" strokeWidth="1.3" strokeLinecap="round" strokeLinejoin="round" />
      </svg>
    );
  }
  // action item — a checkbox (square with a check)
  return (
    <svg width="32" height="32" viewBox="0 0 16 16" aria-hidden>
      <rect x="2.5" y="2.5" width="11" height="11" rx="2.5" fill="none" stroke="currentColor" strokeWidth="1.3" />
      <path d="M5.2 8.2l1.8 1.8 3.6-4" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" strokeLinejoin="round" />
    </svg>
  );
}

// A small icon for a timeline node's `type` (doc/email/image/task/…), drawn at
// the given pixel size with `currentColor` so the caller picks the tint.
export function TypeGlyph({ type, size = 16 }: { type: string; size?: number }) {
  const props = {
    width: size,
    height: size,
    viewBox: "0 0 16 16",
    fill: "none",
    stroke: "currentColor",
    strokeWidth: 1.4,
    strokeLinejoin: "round" as const,
    strokeLinecap: "round" as const,
    "aria-hidden": true,
  };
  switch (type) {
    case "task":
      return (
        <svg {...props}>
          <rect x="2.5" y="2.5" width="11" height="11" rx="2.5" />
          <path d="M5.2 8.2l1.8 1.8 3.6-4" />
        </svg>
      );
    case "milestone":
      return (
        <svg {...props}>
          <path d="M3.5 1.5v13" />
          <path d="M3.5 2.5h8l-1.8 2.6 1.8 2.6h-8z" />
        </svg>
      );
    case "reminder":
      return (
        <svg {...props}>
          <path d="M4 7a4 4 0 018 0c0 3 1 4 1.5 4.5h-11C3 11 4 10 4 7z" />
          <path d="M6.5 13a1.5 1.5 0 003 0" />
        </svg>
      );
    case "note":
      return (
        <svg {...props}>
          <path d="M3.5 2h6l3 3v9h-9z" />
          <path d="M9.5 2v3h3" />
          <path d="M5.5 8.5h5M5.5 11h3" />
        </svg>
      );
    case "decision":
      return (
        <svg {...props}>
          <path d="M8 2l6 6-6 6-6-6z" />
          <path d="M5.6 8l1.6 1.6L10.8 6" />
        </svg>
      );
    case "shipment":
      // a parcel box
      return (
        <svg {...props}>
          <path d="M2.5 5L8 2.5 13.5 5v6L8 13.5 2.5 11z" />
          <path d="M2.5 5L8 7.5 13.5 5M8 7.5v6" />
        </svg>
      );
    case "change":
      // a list with one line rewritten
      return (
        <svg {...props}>
          <path d="M2.5 4h8M2.5 7.5h5M2.5 11h3" />
          <path d="M8 12.5l.4-2 4.2-4.2 1.6 1.6-4.2 4.2z" />
        </svg>
      );
    case "email":
      return (
        <svg {...props}>
          <rect x="2" y="3.5" width="12" height="9" rx="1.5" />
          <path d="M2.5 4.5l5.5 4 5.5-4" />
        </svg>
      );
    case "image":
      return (
        <svg {...props}>
          <rect x="2" y="3" width="12" height="10" rx="1.5" />
          <circle cx="5.5" cy="6.5" r="1.1" />
          <path d="M3 12l3.5-3.5 2 2 2.2-2.2 3.3 3.3" />
        </svg>
      );
    default:
      // doc / code / data / style / markup / other → a generic page.
      return (
        <svg {...props}>
          <path d="M4 2h5l3 3v9H4z" />
          <path d="M9 2v3h3" />
          <path d="M6 8.5h4M6 11h4" />
        </svg>
      );
  }
}

export function AskAnswer({
  accent,
  prompt,
  answer,
  busy,
  onClose,
}: {
  accent: string;
  prompt: string;
  answer: string;
  busy: boolean;
  onClose: () => void;
}) {
  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start justify-between gap-3 border-b border-line px-8 py-3">
        <div className="min-w-0">
          <div className="font-mono text-[9.5px] uppercase tracking-[0.12em] text-hint">You asked</div>
          <div className="mt-0.5 text-[14px] font-semibold text-ink">{prompt}</div>
        </div>
        <button onClick={onClose} className="shrink-0 font-mono text-[12px] text-hint hover:text-strong">
          ✕
        </button>
      </div>
      <div className="flex-1 overflow-y-auto px-8 py-4">
        {busy && !answer ? (
          <div className="flex items-center gap-2 text-[13px] text-hint">
            <span className="h-2 w-2 animate-orrery-pulse rounded-full" style={{ background: accent }} />
            <ThinkingLabel />
          </div>
        ) : (
          <div className="max-w-[760px] text-[14px] leading-relaxed text-strong [&_a]:underline [&_h1]:mt-3 [&_h1]:font-semibold [&_h2]:mt-3 [&_h2]:font-semibold [&_li]:ml-4 [&_li]:list-disc [&_p]:my-1.5">
            <ReactMarkdown remarkPlugins={[remarkGfm]}>{answer}</ReactMarkdown>
          </div>
        )}
      </div>
    </div>
  );
}

// A scrolling transcript of the persisted agent conversation: user turns and
// assistant turns stack newest-at-bottom, with the in-flight question shown
// optimistically while the agent is thinking.
export function Conversation({
  accent,
  agentName,
  messages,
  pending,
  busy,
  onClose,
  onDeleteTurn,
  embedded,
}: {
  accent: string;
  agentName: string;
  messages: Message[];
  pending: string | null;
  busy: boolean;
  onClose?: () => void;
  // Remove a whole exchange: a prompt plus its response(s). Receives every
  // message id in the turn.
  onDeleteTurn?: (ids: string[]) => void;
  // When hosted inside an accordion the parent supplies the header, so skip
  // the internal title bar + close ✕.
  embedded?: boolean;
}) {
  const scrollRef = useRef<HTMLDivElement>(null);
  useEffect(() => {
    const el = scrollRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [messages, pending, busy]);

  const empty = messages.length === 0 && !pending;
  // Group the flat message list into turns: each user message starts a new
  // turn; assistant replies attach to the turn above them.
  const turns: Message[][] = [];
  for (const m of messages) {
    if (m.role === "user" || turns.length === 0) turns.push([m]);
    else turns[turns.length - 1]!.push(m);
  }

  return (
    <div className="flex h-full flex-col">
      {!embedded && (
        <div className="flex h-[50px] items-center justify-between gap-3 border-b border-line px-6">
          <div className="text-[13px] font-semibold uppercase tracking-[0.08em] text-muted">
            {agentName} · conversation
          </div>
          <button
            onClick={onClose}
            className="grid h-[25px] w-[25px] shrink-0 cursor-pointer place-items-center rounded-full border bg-transparent text-[14px] leading-none text-ink/55 hover:text-[#8a4a3c]"
            style={{ borderColor: `${accent}80` }}
          >
            ✕
          </button>
        </div>
      )}
      <div ref={scrollRef} className="flex-1 space-y-4 overflow-y-auto px-6 py-4">
        {empty ? (
          <div className="grid h-full place-items-center text-[12.5px] text-hint">
            No messages yet — ask the agent below.
          </div>
        ) : (
          turns.map((turn, i) => {
            const ids = turn.map((m) => m.id);
            const del = onDeleteTurn ? () => onDeleteTurn(ids) : undefined;
            return (
              <div key={ids[0] ?? i} className="space-y-2">
                {turn.map((m, j) =>
                  m.role === "user" ? (
                    <UserTurn
                      key={m.id}
                      accent={accent}
                      content={m.content}
                      onDelete={j === 0 ? del : undefined}
                    />
                  ) : (
                    <AssistantTurn
                      key={m.id}
                      accent={accent}
                      content={m.content}
                      onDelete={j === 0 ? del : undefined}
                    />
                  ),
                )}
              </div>
            );
          })
        )}
        {pending && <UserTurn accent={accent} content={pending} />}
        {busy && (
          <div className="flex items-center gap-2 text-[13px] text-hint">
            <span className="h-2 w-2 animate-orrery-pulse rounded-full" style={{ background: accent }} />
            <ThinkingLabel agentName={agentName} />
          </div>
        )}
      </div>
    </div>
  );
}

// A vertical accordion for the canvas pane: every section's header bar is
// always visible; selecting one expands it (and collapses the others). With a
// single section it simply stays open. Used to switch a canvas pane between
// e.g. Projects and Conversation.
export function CanvasAccordion({
  sections,
  openId,
  onOpen,
}: {
  sections: { id: string; title: string; count?: number; body: React.ReactNode }[];
  openId: string;
  onOpen: (id: string) => void;
}) {
  const single = sections.length === 1;
  return (
    <div className="flex h-full min-h-0 flex-col bg-[#FAFAFA]">
      {sections.map((s) => {
        const open = single || s.id === openId;
        return (
          <div key={s.id} className={open ? "flex min-h-0 flex-1 flex-col" : "shrink-0"}>
            <button
              onClick={() => onOpen(s.id)}
              className="flex h-[50px] w-full shrink-0 items-center gap-2 border-b border-line bg-[#FAFAFA] px-5 text-left hover:bg-rowhover"
            >
              <span className="font-mono text-[10px] leading-none text-hint" aria-hidden>
                {open ? "▾" : "▸"}
              </span>
              <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
                {s.title}
              </span>
              {typeof s.count === "number" && s.count > 0 && (
                <span className="font-mono text-[10px] text-hint">· {s.count}</span>
              )}
            </button>
            {open && <div className="min-h-0 flex-1 overflow-hidden">{s.body}</div>}
          </div>
        );
      })}
    </div>
  );
}

function UserTurn({
  accent,
  content,
  onDelete,
}: {
  accent: string;
  content: string;
  onDelete?: () => void;
}) {
  return (
    <div className="flex justify-end">
      <div
        className="flex max-w-[80%] items-start gap-2 rounded-2xl rounded-br-sm px-3.5 py-2 text-[13.5px] text-ink"
        style={{ background: `${accent}1a` }}
      >
        <span className="min-w-0 flex-1 whitespace-pre-wrap">{content}</span>
        {onDelete && (
          <button
            onClick={onDelete}
            title="Remove this prompt and its response"
            aria-label="Remove this prompt and its response"
            className="mt-0.5 grid h-[25px] w-[25px] shrink-0 cursor-pointer place-items-center rounded-full border bg-transparent text-[14px] leading-none text-ink/55 hover:text-[#8a4a3c]"
            style={{ borderColor: `${accent}80` }}
          >
            ✕
          </button>
        )}
      </div>
    </div>
  );
}

function AssistantTurn({
  accent,
  content,
  onDelete,
}: {
  accent: string;
  content: string;
  onDelete?: () => void;
}) {
  return (
    <div className="group flex flex-col gap-1">
      <div className="flex items-center gap-2">
        <span className="font-mono text-[9px] uppercase tracking-[0.12em]" style={{ color: accent }}>
          Agent
        </span>
        {onDelete && (
          <button
            onClick={onDelete}
            title="Remove this prompt and its response"
            className="font-mono text-[11px] text-line-soft opacity-0 hover:text-[#8a4a3c] group-hover:opacity-100"
          >
            ✕
          </button>
        )}
      </div>
      <div className="max-w-[760px] text-[13.5px] leading-relaxed text-strong [&_a]:underline [&_h1]:mt-3 [&_h1]:font-semibold [&_h2]:mt-3 [&_h2]:font-semibold [&_li]:ml-4 [&_li]:list-disc [&_p]:my-1.5 [&_pre]:overflow-x-auto [&_pre]:rounded-lg [&_pre]:bg-paper [&_pre]:p-2 [&_table]:my-2 [&_td]:border-t [&_td]:border-line [&_td]:py-1 [&_td]:pr-4 [&_td]:align-top [&_th]:py-1 [&_th]:pr-4 [&_th]:text-left [&_th]:font-semibold">
        <ReactMarkdown remarkPlugins={[remarkGfm]}>{content}</ReactMarkdown>
      </div>
    </div>
  );
}

export function DetailPanel({
  node,
  accent,
  onClose,
  onSetNote,
  onSetDate,
  onSetStatus,
  onDelete,
}: {
  node: TimelineNode;
  accent: string;
  onClose: () => void;
  onSetNote: (note: string | null) => void;
  onSetDate: (date: string) => void;
  onSetStatus: (status: "todo" | "done") => void;
  onDelete: () => void;
}) {
  const [note, setNote] = useState(node.note ?? "");
  useEffect(() => setNote(node.note ?? ""), [node.id, node.note]);
  const canEdit = !!node.can_edit;
  // Files found by the folder scan ("file:") take a note but have no date or
  // timeline entry of their own to change.
  const editable =
    canEdit && (node.id.startsWith("doc:") || node.id.startsWith("task:"));
  // An approved change to the engineering records: history, for reading only.
  const isChange = node.id.startsWith("change:");
  // Only action items / milestones / reminders can be completed.
  const completable = node.id.startsWith("task:") && isActionable(node.type);
  const done = node.status === "done";
  const utcDate = new Date(node.time).toISOString().slice(0, 10);

  return (
    <div className="flex h-full flex-col">
      <div className="flex items-start justify-between gap-2 border-b border-line px-4 py-3">
        <div className="min-w-0">
          <div className="font-mono text-[9.5px] uppercase tracking-[0.12em]" style={{ color: accent }}>
            {typeLabel(node)}
          </div>
          <div className="mt-0.5 text-[14px] font-semibold text-ink" title={node.name}>
            {node.name}
          </div>
        </div>
        <button
          onClick={onClose}
          title="Close"
          aria-label="Close details"
          className="grid h-9 w-9 shrink-0 place-items-center rounded-full border border-line-soft bg-white text-[18px] leading-none text-hint hover:bg-rowhover hover:text-strong"
        >
          ✕
        </button>
      </div>

      <div className="flex-1 space-y-3 overflow-y-auto px-4 py-3 text-[12.5px] text-strong">
        <Row label="When">
          {editable ? (
            <span className="flex items-center gap-2">
              <input
                type="date"
                value={utcDate}
                onChange={(e) => e.target.value && onSetDate(e.target.value)}
                className="rounded-lg border border-line-soft bg-white px-2 py-1 text-[12.5px] text-ink outline-none"
              />
              <span className="font-mono text-[10px] text-hint">UTC</span>
            </span>
          ) : (
            <>
              {fmtDateY(node.time)}
              {/* only folder-scanned files carry a real time of day */}
              {node.id.startsWith("file:") && ` · ${fmtClock(node.time)} UTC`}
            </>
          )}
        </Row>
        <Row label="From now">
          <span style={{ color: accent }}>{daysFromNow(node.time)}</span>
        </Row>
        {node.facet && <Row label="Folder">{node.facet}</Row>}
        {completable && !canEdit && (
          <Row label="Status">{done ? "✓ Done" : "Open"}</Row>
        )}
        {completable && canEdit && (
          <Row label="Status">
            <button
              onClick={() => onSetStatus(done ? "todo" : "done")}
              className="inline-flex items-center gap-1.5 rounded-lg border px-2.5 py-1 text-[12px] font-medium hover:brightness-105"
              style={
                done
                  ? { borderColor: "#cfe0d8", background: "#eef4f1", color: "#2f6b57" }
                  : { borderColor: accent, background: accent, color: "#fff" }
              }
              title={done ? "Reopen this item" : "Mark this item done"}
            >
              {done ? "✓ Done · Reopen" : "Mark done"}
            </button>
          </Row>
        )}
        {node.desc && (
          <Row label="Detail">
            <span className="whitespace-pre-line">{node.desc}</span>
          </Row>
        )}
        {node.path && (
          <Row label="Path">
            <span className="break-all font-mono text-[11px] text-muted">
              files/{node.path}
            </span>
          </Row>
        )}
        {node.path && (
          <Row label="File">
            <a
              href={api.fileRawUrl(node.path)}
              target="_blank"
              rel="noreferrer"
              className="underline"
              style={{ color: accent }}
            >
              Open
            </a>
          </Row>
        )}

        {!isChange && <div>
          <div className="mb-1 font-mono text-[9.5px] uppercase tracking-[0.12em] text-faint">
            Note / link
          </div>
          {canEdit ? (
            <>
              <textarea
                value={note}
                rows={9}
                onChange={(e) => setNote(e.target.value)}
                placeholder="Add a note or URL…"
                className="min-h-[180px] w-full resize-y rounded-lg border border-line-soft bg-white px-2 py-1.5 text-[12.5px] text-ink outline-none placeholder:text-hint"
              />
              <button
                onClick={() => onSetNote(note.trim() || null)}
                className="mt-1.5 rounded-lg border border-line-soft bg-white px-3 py-1 text-[12px] text-strong-alt hover:bg-rowhover"
              >
                Save note
              </button>
            </>
          ) : (
            <p className="whitespace-pre-line break-words">{node.note || "None"}</p>
          )}
        </div>}
        {!canEdit && (
          <p className="text-[12px] text-hint">
            {isChange
              ? "This change has been made. To change it again, ask the engineering agent."
              : node.id.startsWith("task:")
                ? "Only an admin or the person who added this can change it."
                : "Only an admin can change files."}
          </p>
        )}
      </div>

      {editable && (
        <div className="border-t border-line px-4 py-3">
          <button
            onClick={onDelete}
            className="w-full rounded-lg border border-line-soft bg-white px-3 py-1.5 text-[12px] text-[#8a4a3c] hover:bg-[#f1e7e3]"
          >
            Remove from timeline
          </button>
        </div>
      )}
    </div>
  );
}

function Row({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex gap-2">
      <span className="w-14 shrink-0 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint">
        {label}
      </span>
      <span className="min-w-0 flex-1 break-words">{children}</span>
    </div>
  );
}
