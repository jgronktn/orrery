import { useEffect, useRef, useState } from "react";

import {
  ApiError,
  api,
  type ChangePreview,
  type ProposalRecord,
  type RowChange,
} from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { isAdmin } from "../../auth/roles";
import { funcLabel, risk } from "./theme";
import { relAgo } from "./time";

// Requests waiting for a decision. An admin sees everyone's and decides here;
// anyone else sees their own, waiting. A change to the engineering records shows
// every row and file it would touch, and what came of it once it's approved.

const ROWS_SHOWN = 8;

export function ApprovalList({
  approvals,
  funcOf,
  onDecided,
}: {
  approvals: ProposalRecord[];
  /** Give this to show which function each request belongs to. */
  funcOf?: (p: ProposalRecord) => string;
  onDecided: () => void;
}) {
  const canDecide = isAdmin(useAuth().user);
  const [open, setOpen] = useState<string | null>(null);
  const [busy, setBusy] = useState<string | null>(null);
  const [outcomes, setOutcomes] = useState<ProposalRecord[]>([]);
  const [error, setError] = useState<string | null>(null);

  // A request that has just come in opens by itself, so its details are in view.
  const arrived = useNewest(approvals);
  useEffect(() => {
    if (arrived) setOpen(arrived);
  }, [arrived]);

  const decide = async (p: ProposalRecord, approve: boolean) => {
    setBusy(p.id);
    setError(null);
    try {
      const done = await (approve ? api.approveProposal(p.id) : api.rejectProposal(p.id));
      if (approve && (done.status === "failed" || done.change))
        setOutcomes((all) => [done, ...all]);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : String(e));
    } finally {
      setBusy(null);
      onDecided();
    }
  };

  const columns = funcOf ? "44px 46px 1fr" : "46px 1fr";
  return (
    <div>
      {error && <p className="px-5 py-2.5 text-[12px] text-[#8a4a3c]">{error}</p>}
      {outcomes.map((p) => (
        <Outcome
          key={p.id}
          proposal={p}
          onClose={() => setOutcomes((all) => all.filter((x) => x.id !== p.id))}
        />
      ))}
      {approvals.map((p) => {
        const isOpen = open === p.id;
        return (
          <div key={p.id} className="border-t border-hairline">
            <button
              onClick={() => setOpen(isOpen ? null : p.id)}
              aria-expanded={isOpen}
              className="grid w-full items-start gap-2 px-5 py-2 text-left hover:bg-rowhover"
              style={{ gridTemplateColumns: columns }}
            >
              {funcOf && (
                <span className="pt-0.5 font-mono text-[10px] text-muted-alt">
                  {funcLabel(funcOf(p))}
                </span>
              )}
              <RiskTag level={p.risk} />
              <span
                className={`text-[12.5px] text-strong ${isOpen ? "break-words" : "line-clamp-2"}`}
              >
                {p.summary}
              </span>
            </button>
            {isOpen && (
              <div className="bg-paper px-5 py-2.5">
                {p.change && <ChangeDetails change={p.change} />}
                <div className="flex flex-wrap items-center justify-between gap-x-3 gap-y-2">
                  <span className="min-w-0 text-[11px] text-hint">
                    {canDecide && `Requested by ${p.requested_by} · `}
                    {relAgo(Date.parse(p.created_at))}
                  </span>
                  {canDecide ? (
                    <span className="flex shrink-0 gap-2">
                      <button
                        onClick={() => void decide(p, false)}
                        disabled={busy !== null}
                        className="rounded-lg border border-line-soft bg-white px-3 py-1 text-[12px] text-strong-alt hover:bg-rowhover disabled:opacity-50"
                      >
                        Reject
                      </button>
                      <button
                        onClick={() => void decide(p, true)}
                        disabled={busy !== null}
                        className="rounded-lg bg-ink px-3 py-1 text-[12px] text-[#f6f4ef] hover:bg-ink-soft disabled:opacity-50"
                      >
                        {busy === p.id ? "Working…" : "Approve"}
                      </button>
                    </span>
                  ) : (
                    <span className="shrink-0 text-[12px] text-muted">Waiting for an admin</span>
                  )}
                </div>
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/** The id of a request that came in while this page was open, else null. */
export function useNewest(approvals: ProposalRecord[]): string | null {
  const since = useRef(Date.now() - 10_000); // allows for clocks that differ a little
  const newest = approvals.reduce<ProposalRecord | null>(
    (a, b) => (!a || b.created_at > a.created_at ? b : a),
    null,
  );
  return newest && Date.parse(newest.created_at) > since.current ? newest.id : null;
}

function Outcome({ proposal, onClose }: { proposal: ProposalRecord; onClose: () => void }) {
  const failed = proposal.status === "failed";
  const issued = proposal.change?.issued ?? [];
  const found = proposal.findings ?? [];
  return (
    <div
      role="status"
      className="border-t border-hairline px-5 py-2.5 text-[12px] leading-relaxed text-strong"
      style={{ background: failed ? "#f3e6e2" : "#eef4f1" }}
    >
      <div className="flex items-start justify-between gap-3">
        <span className="font-semibold" style={{ color: failed ? "#8a4a3c" : "#2f6b57" }}>
          {failed ? "Not made" : "Done"}
        </span>
        <button onClick={onClose} aria-label="Dismiss" className="text-hint hover:text-strong">
          ✕
        </button>
      </div>
      <p className="break-words">{proposal.summary}</p>
      {failed && <p className="mt-1 break-words">{proposal.error}</p>}
      {!failed && issued.length > 0 && (
        <p className="mt-1">
          Numbers issued: <span className="font-mono text-[11.5px]">{issued.join(", ")}</span>
        </p>
      )}
      {!failed && found.length > 0 && <Points title="Still to sort out" points={found} />}
    </div>
  );
}

export function Points({ title, points }: { title: string; points: string[] }) {
  return (
    <div className="mt-1">
      <p className="text-muted">{title}</p>
      <ul className="ml-4 list-disc">
        {points.map((x) => (
          <li key={x} className="break-words">
            {x}
          </li>
        ))}
      </ul>
    </div>
  );
}

function ChangeDetails({ change }: { change: ChangePreview }) {
  const [all, setAll] = useState(false);
  const rows = change.rows ?? [];
  const files = change.files ?? [];
  const shown = all ? rows : rows.slice(0, ROWS_SHOWN);
  const registers = [...new Set(shown.map((r) => r.register_name))];
  return (
    <div className="mb-2.5 space-y-2.5 border-b border-hairline pb-2.5 text-[12px] text-strong">
      {registers.map((name) => (
        <div key={name}>
          <Caption>{name}</Caption>
          {shown
            .filter((r) => r.register_name === name)
            .map((r, i) => (
              <Row key={i} row={r} />
            ))}
        </div>
      ))}
      {rows.length > ROWS_SHOWN && (
        <button onClick={() => setAll((v) => !v)} className="text-muted underline hover:text-ink">
          {all ? "Show fewer" : `Show all ${rows.length} rows`}
        </button>
      )}
      {files.length > 0 && (
        <div>
          <Caption>Files and folders</Caption>
          {files.map((f) => (
            <p key={f.path} className="break-all py-0.5">
              {f.action === "create_folder" && `New folder ${last(f.path)}`}
              {f.action === "archive" && `${last(f.path)} moves to archive`}
              {f.action === "rename" && `${last(f.path)} is renamed ${last(f.to)}`}
            </p>
          ))}
        </div>
      )}
      {!!change.issued?.length && (
        <p className="text-muted">
          {change.issued.join(", ")} {change.issued.length > 1 ? "are" : "is"} provisional until
          approved.
        </p>
      )}
      {!!change.notices?.length && <Points title="To know" points={change.notices} />}
    </div>
  );
}

const last = (path: string) => path.split("/").pop() ?? path;

/** Already in the row's title, or worked out by the system. */
const IMPLIED = new Set(["part_number", "parent", "child", "number", "title", "folder", "supplier"]);

function Row({ row }: { row: RowChange }) {
  const changed = row.change === "changed";
  const fields =
    row.change === "removed" ? [] : row.fields.filter((f) => changed || !IMPLIED.has(f.name));
  return (
    <div className="py-1">
      <p className="break-words font-medium text-ink">
        {row.change === "removed" ? <s>{row.title}</s> : row.title}
        {!changed && (
          <span className="ml-1.5 font-mono text-[9.5px] font-normal uppercase tracking-[0.08em] text-muted">
            {row.change === "added" ? "new" : "removed"}
          </span>
        )}
      </p>
      {fields.map((f) => (
        <p key={f.name} className="break-words pl-2.5 text-[11.5px]">
          <span className="text-muted">{f.name.replace(/_/g, " ")}: </span>
          {changed && (
            <>
              <span className={f.before ? "text-muted line-through" : "text-hint"}>
                {f.before || "blank"}
              </span>
              <span aria-label="becomes"> → </span>
            </>
          )}
          <span className={f.after ? "text-ink" : "text-hint"}>{f.after || "blank"}</span>
        </p>
      ))}
    </div>
  );
}

function Caption({ children }: { children: React.ReactNode }) {
  return (
    <p className="font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint-alt">{children}</p>
  );
}

function RiskTag({ level }: { level: string }) {
  const r = risk(level);
  return (
    <span
      className="inline-block rounded px-1.5 py-0.5 text-center font-mono text-[9.5px] font-medium tracking-wide"
      style={{ background: r.bg, color: r.fg }}
    >
      {r.label}
    </span>
  );
}
