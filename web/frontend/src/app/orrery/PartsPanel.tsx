import { useCallback, useEffect, useState } from "react";

import {
  ApiError,
  api,
  type PartAttention,
  type PartDetail,
  type PartLine,
  type PartSearch,
} from "../../api/client";
import { Points } from "./ApprovalList";
import type { PreviewFile } from "./FileViewer";

// The Engineering function's Parts section: search the part registers, our
// datasheets and the components on our boards, look at one part, and see which
// ones need attention. Read-only: changes are asked of the engineering agent.

const CLASSES: [string, string][] = [
  ["100", "Top assemblies"],
  ["200", "Subassemblies"],
  ["300", "PCBAs"],
  ["400", "Custom parts"],
  ["500", "Purchased"],
  ["700", "Labels"],
  ["800", "Software"],
  ["900", "Fixtures"],
];
const STATUSES = ["Prototype", "Released", "Obsolete"];
const COLS = "82px 1fr 58px 78px 104px";

const errText = (e: unknown, fallback: string) =>
  e instanceof ApiError ? e.message : e instanceof Error ? e.message : fallback;

const asPreview = (path: string): PreviewFile => {
  const name = path.split("/").pop() ?? path;
  const dot = name.lastIndexOf(".");
  return { path, name, ext: dot > 0 ? name.slice(dot + 1).toLowerCase() : "" };
};

export function PartsPanel({
  accent,
  onOpenFile,
}: {
  accent: string;
  onOpenFile: (file: PreviewFile) => void;
}) {
  const [q, setQ] = useState("");
  const [cls, setCls] = useState("");
  const [status, setStatus] = useState("");
  const [found, setFound] = useState<PartSearch | null>(null);
  const [openPart, setOpenPart] = useState<string | null>(null);
  const [attention, setAttention] = useState(false); // showing what needs attention
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let stale = false; // a slower earlier search must not replace a newer one
    const t = setTimeout(() => {
      api
        .searchParts({ q: q.trim(), part_class: cls, status })
        .then((r) => {
          if (stale) return;
          setFound(r);
          setError(null);
        })
        .catch((e) => !stale && setError(errText(e, "Couldn't search the parts")));
    }, 200);
    return () => {
      stale = true;
      clearTimeout(t);
    };
  }, [q, cls, status]);

  const select =
    "rounded-lg border border-line-soft bg-white px-2 py-1 text-[12px] text-ink outline-none";
  const nothing =
    found && !found.parts?.length && !found.on_boards?.length && !found.datasheets?.length;

  return (
    <div className="flex h-full min-h-0 flex-col">
      <div className="flex flex-wrap items-center gap-2 border-b border-line px-5 py-2.5">
        <input
          value={q}
          onChange={(e) => {
            setQ(e.target.value);
            setOpenPart(null);
            setAttention(false);
          }}
          placeholder="Search by number, name, spec, maker…"
          aria-label="Search parts"
          className="min-w-[160px] flex-1 rounded-lg border border-line-soft bg-white px-2.5 py-1 text-[12px] text-ink outline-none placeholder:text-hint"
        />
        <select
          value={cls}
          onChange={(e) => {
            setCls(e.target.value);
            setOpenPart(null);
            setAttention(false);
          }}
          aria-label="Class"
          className={select}
        >
          <option value="">All classes</option>
          {CLASSES.map(([id, name]) => (
            <option key={id} value={id}>
              {id} {name}
            </option>
          ))}
        </select>
        <select
          value={status}
          onChange={(e) => {
            setStatus(e.target.value);
            setOpenPart(null);
            setAttention(false);
          }}
          aria-label="Status"
          className={select}
        >
          <option value="">Any status</option>
          {STATUSES.map((s) => (
            <option key={s}>{s}</option>
          ))}
        </select>
        <button
          onClick={() => {
            setAttention((v) => !v || openPart !== null);
            setOpenPart(null);
          }}
          aria-pressed={attention}
          className={`rounded-lg border px-2.5 py-1 text-[12px] ${
            attention
              ? "border-ink bg-ink text-[#f6f4ef]"
              : "border-line-soft bg-white text-strong-alt hover:bg-rowhover"
          }`}
        >
          Needs attention
        </button>
      </div>

      {openPart ? (
        <PartView
          key={openPart}
          number={openPart}
          accent={accent}
          onBack={() => setOpenPart(null)}
          backTo={attention ? "Needs attention" : "All parts"}
          onOpenPart={setOpenPart}
          onOpenFile={onOpenFile}
        />
      ) : attention ? (
        <AttentionList onOpenPart={setOpenPart} />
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto">
          {error && <p className="px-5 py-2.5 text-[12px] text-[#8a4a3c]">{error}</p>}
          {!found ? (
            !error && <Empty>Loading…</Empty>
          ) : !found.ready ? (
            <Empty>The part registers haven't been set up yet.</Empty>
          ) : nothing ? (
            <Empty>
              No parts match. Try fewer words, or describe what you need to the
              engineering agent.
            </Empty>
          ) : (
            <>
              {!!found.parts?.length && (
                <div
                  className="grid items-center gap-3 border-b border-hairline px-5 py-2 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint-alt"
                  style={{ gridTemplateColumns: COLS }}
                >
                  <span>Number</span>
                  <span>Description</span>
                  <span>Rev</span>
                  <span>Status</span>
                  <span>Used in</span>
                </div>
              )}
              {found.parts?.map((p) => (
                <button
                  key={p.part_number}
                  onClick={() => setOpenPart(p.part_number)}
                  className="grid w-full items-center gap-3 border-b border-hairline px-5 py-2.5 text-left text-[12.5px] text-strong hover:bg-rowhover"
                  style={{ gridTemplateColumns: COLS }}
                >
                  <span className="font-mono text-[11.5px]">{p.part_number}</span>
                  <span className="min-w-0">
                    <span className="block truncate font-medium text-ink" title={p.description}>
                      {p.description}
                    </span>
                    {(p.material_spec || p.manufacturer) && (
                      <span className="block truncate text-[11px] text-hint">
                        {[p.material_spec, p.manufacturer, p.manufacturer_pn]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    )}
                  </span>
                  <span className="font-mono text-[11.5px] text-muted">
                    {p.print_iteration || p.rev || "—"}
                  </span>
                  <StatusText status={p.status} accent={accent} />
                  <span
                    className="truncate font-mono text-[11px] text-muted"
                    title={p.used_in.join(", ")}
                  >
                    {p.used_in.length > 1
                      ? `${p.used_in[0]} +${p.used_in.length - 1}`
                      : (p.used_in[0] ?? "—")}
                  </span>
                </button>
              ))}

              {!!found.on_boards?.length && (
                <>
                  <Heading>On our boards</Heading>
                  {found.on_boards.map((c, i) => (
                    <button
                      key={`${c.path}-${i}`}
                      onClick={() => setOpenPart(c.board)}
                      className="block w-full border-b border-hairline px-5 py-2 text-left hover:bg-rowhover"
                    >
                      <span className="block truncate text-[12.5px] font-medium text-ink">
                        {[c.mpn || c.value, c.mpn ? c.value : ""].filter(Boolean).join(" · ")}
                      </span>
                      <span className="block truncate text-[11px] text-hint">
                        {[
                          `${c.board} rev ${c.board_rev}`,
                          c.refs,
                          c.manufacturer,
                          c.footprint,
                          c.supplier_number,
                        ]
                          .filter(Boolean)
                          .join(" · ")}
                      </span>
                    </button>
                  ))}
                </>
              )}

              {!!found.datasheets?.length && (
                <>
                  <Heading>In our documents</Heading>
                  {found.datasheets.map((d) => (
                    <button
                      key={d.path}
                      onClick={() => onOpenFile(asPreview(d.path))}
                      className="block w-full border-b border-hairline px-5 py-2 text-left hover:bg-rowhover"
                    >
                      <span className="block truncate text-[12.5px] font-medium text-ink">
                        {d.name}
                        {d.part_number && (
                          <span className="ml-2 font-mono text-[11px] font-normal text-muted">
                            {d.part_number}
                          </span>
                        )}
                      </span>
                      <span className="block truncate text-[11px] text-hint">{d.snippet}</span>
                    </button>
                  ))}
                </>
              )}
            </>
          )}
        </div>
      )}
    </div>
  );
}

/** Parts whose register, BOM, drawing or folder doesn't add up yet, worst first. */
function AttentionList({ onOpenPart }: { onOpenPart: (number: string) => void }) {
  const [parts, setParts] = useState<PartAttention[] | null>(null);
  const [error, setError] = useState<string | null>(null);
  useEffect(() => {
    api
      .partsNeedingAttention()
      .then(setParts)
      .catch((e) => setError(errText(e, "Couldn't check the parts")));
  }, []);

  if (error) return <Empty>{error}</Empty>;
  if (!parts) return <Empty>Checking…</Empty>;
  if (!parts.length) return <Empty>Nothing needs attention.</Empty>;
  return (
    <div className="min-h-0 flex-1 overflow-y-auto">
      <p className="border-b border-hairline px-5 py-2 text-[12px] text-hint">
        {parts.length} {parts.length === 1 ? "part has" : "parts have"} something missing or out of
        step. Ask the engineering agent to go through them with you.
      </p>
      {parts.map((p) => (
        <button
          key={p.part_number}
          onClick={() => onOpenPart(p.part_number)}
          className="block w-full border-b border-hairline px-5 py-2.5 text-left hover:bg-rowhover"
        >
          <span className="flex items-baseline gap-3 text-[12.5px]">
            <span className="shrink-0 font-mono text-[11.5px] text-strong">{p.part_number}</span>
            <span className="min-w-0 truncate font-medium text-ink">{p.description}</span>
          </span>
          {p.points.map((x) => (
            <span key={x} className="mt-0.5 block break-words text-[11.5px] text-muted">
              {x}
            </span>
          ))}
        </button>
      ))}
    </div>
  );
}

function PartView({
  number,
  accent,
  backTo,
  onBack,
  onOpenPart,
  onOpenFile,
}: {
  number: string;
  accent: string;
  backTo: string;
  onBack: () => void;
  onOpenPart: (number: string) => void;
  onOpenFile: (file: PreviewFile) => void;
}) {
  const [part, setPart] = useState<PartDetail | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [showOld, setShowOld] = useState(false);

  const load = useCallback(() => {
    api
      .getPart(number)
      .then(setPart)
      .catch((e) => setError(errText(e, "Couldn't open the part")));
  }, [number]);
  useEffect(load, [load]);

  const current = part?.files.filter((f) => !f.archived) ?? [];
  const old = part?.files.filter((f) => f.archived) ?? [];

  return (
    <div className="min-h-0 flex-1 overflow-y-auto px-5 py-3">
      <button onClick={onBack} className="text-[12px] text-muted hover:text-ink">
        ← {backTo}
      </button>
      {error && <p className="py-3 text-[12px] text-[#8a4a3c]">{error}</p>}
      {part && (
        <>
          <div className="mt-2 flex flex-wrap items-baseline gap-x-3">
            <span className="font-mono text-[13px] text-muted">{part.part_number}</span>
            <h2 className="text-[16px] font-semibold text-ink">{part.description}</h2>
            <StatusText status={part.status} accent={accent} />
          </div>

          <dl className="mt-3 grid grid-cols-[130px_1fr] gap-x-3 gap-y-1.5 text-[12.5px]">
            <Field name="Rev" value={part.rev} />
            <Field name="Print iteration" value={part.print_iteration} />
            <Field name="Class" value={part.class_name} />
            <Field name="Make or buy" value={part.make_buy} />
            <Field name="Material or spec" value={part.material_spec} />
            <Field
              name="Manufacturer"
              value={[part.manufacturer, part.manufacturer_pn].filter(Boolean).join(" · ")}
            />
            <Field name="Folder" value={part.live_folder ?? part.folder} />
            <Field name="Notes" value={part.notes} />
            {part.on_hand && (
              <Field
                name="In stock"
                value={[
                  `${part.on_hand.qty} ${part.on_hand.unit}`.trim(),
                  `counted ${part.on_hand.counted}`,
                  part.on_hand.notes,
                ]
                  .filter(Boolean)
                  .join(" · ")}
              />
            )}
            <Field name="Last checked" value={part.checked || "Not yet"} />
          </dl>

          {!!part.open_points?.length && (
            <div className="mt-3 rounded-lg bg-paper-alt px-3 py-2 text-[12px] text-strong">
              <Points title="Needs attention" points={part.open_points} />
            </div>
          )}

          {!!part.bom.length && (
            <Block title="Made from">
              {part.bom.map((l, i) => (
                <Line key={i} line={l} onOpen={onOpenPart} showItem />
              ))}
            </Block>
          )}

          <Block title="Used in">
            {part.parents.length ? (
              part.parents.map((l, i) => <Line key={i} line={l} onOpen={onOpenPart} />)
            ) : (
              <p className="text-[12px] text-hint">Not on any BOM yet.</p>
            )}
          </Block>

          {!!part.sources.length && (
            <Block title="Where to buy">
              {part.sources.map((s, i) => (
                <p key={i} className="py-1 text-[12.5px] text-strong">
                  {s.link.startsWith("http") ? (
                    <a
                      href={s.link}
                      target="_blank"
                      rel="noreferrer"
                      className="underline"
                      style={{ color: accent }}
                    >
                      {s.supplier}
                    </a>
                  ) : (
                    s.supplier
                  )}
                  {s.supplier_order_number && (
                    <span className="font-mono text-[11.5px]"> {s.supplier_order_number}</span>
                  )}
                  <span className="text-muted">
                    {s.unit_price && ` · $${s.unit_price} ${s.pack_unit ? "per " + s.pack_unit : "each"}`}
                    {s.pack_price &&
                      s.pack_qty &&
                      ` ($${s.pack_price} for ${[s.pack_qty, s.pack_unit].filter(Boolean).join(" ")})`}
                    {s.preferred.toLowerCase() === "yes" && " · preferred"}
                    {s.last_checked && ` · checked ${s.last_checked}`}
                  </span>
                </p>
              ))}
            </Block>
          )}

          {!!part.bought_ahead.length && (
            <Block title="Components bought ahead">
              {part.bought_ahead.map((c, i) => (
                <p key={i} className="py-1 text-[12.5px] text-strong">
                  {c.component}
                  <span className="text-muted">
                    {c.description && ` · ${c.description}`}
                    {` · ${c.qty_left} left of ${c.qty_bought} · ${c.per_board} per board`}
                    {c.unit_cost && ` · $${c.unit_cost} each`}
                    {c.supplier && ` · ${c.supplier}`}
                    {` · bought ${c.bought}`}
                  </span>
                </p>
              ))}
            </Block>
          )}

          {!!part.history.length && (
            <Block title="Rev history">
              {part.history.map((h, i) => (
                <p key={i} className="py-1 text-[12.5px] text-strong">
                  <span className="font-mono text-[11.5px]">
                    {h.from_rev} → {h.to_rev}
                  </span>{" "}
                  {[h.what_changed, h.why].filter(Boolean).join(". ")}
                  {h.date && <span className="text-muted"> · {h.date}</span>}
                </p>
              ))}
            </Block>
          )}

          <Block title="Files">
            {!current.length && <p className="text-[12px] text-hint">The folder is empty.</p>}
            {current.map((f) => (
              <FileRow key={f.path} name={f.name} onOpen={() => onOpenFile(asPreview(f.path))} />
            ))}
            {!!old.length && (
              <button
                onClick={() => setShowOld((v) => !v)}
                className="py-1 text-[11.5px] text-muted hover:text-ink"
              >
                {showOld ? "▾" : "▸"} Earlier revs ({old.length})
              </button>
            )}
            {showOld &&
              old.map((f) => (
                <FileRow key={f.path} name={f.name} onOpen={() => onOpenFile(asPreview(f.path))} />
              ))}
          </Block>
        </>
      )}
    </div>
  );
}

function Empty({ children }: { children: React.ReactNode }) {
  return <p className="px-5 py-10 text-center text-[13px] text-hint">{children}</p>;
}

function Heading({ children }: { children: React.ReactNode }) {
  return (
    <p className="border-b border-hairline px-5 pb-2 pt-4 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint-alt">
      {children}
    </p>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return (
    <section className="mt-4 border-t border-hairline pt-3">
      <h3 className="mb-1 font-mono text-[9.5px] uppercase tracking-[0.1em] text-faint-alt">
        {title}
      </h3>
      {children}
    </section>
  );
}

function Field({ name, value }: { name: string; value: string }) {
  return value ? (
    <>
      <dt className="text-muted">{name}</dt>
      <dd className="min-w-0 break-words text-ink">{value}</dd>
    </>
  ) : null;
}

/** "Released" is what makes a part qualified, so it's the one that stands out. */
function StatusText({ status, accent }: { status: string; accent: string }) {
  return (
    <span
      className={`text-[11.5px] ${status === "Released" ? "font-semibold" : "text-muted"}`}
      style={status === "Released" ? { color: accent } : undefined}
    >
      {status || "—"}
    </span>
  );
}

function Line({
  line,
  onOpen,
  showItem,
}: {
  line: PartLine;
  onOpen: (number: string) => void;
  showItem?: boolean;
}) {
  return (
    <button
      onClick={() => onOpen(line.part_number)}
      className="flex w-full items-baseline gap-3 rounded px-1 py-1 text-left text-[12.5px] text-strong hover:bg-rowhover"
    >
      {showItem && (
        <span className="w-5 shrink-0 font-mono text-[11px] text-hint">{line.item}</span>
      )}
      <span className="shrink-0 font-mono text-[11.5px]">{line.part_number}</span>
      <span className="min-w-0 flex-1 truncate">{line.description || "Not in the register"}</span>
      <span className="shrink-0 font-mono text-[11.5px] text-muted">
        {line.qty === "AR"
          ? "as required" + (line.estimate && `, about ${line.estimate}`)
          : line.qty && `× ${[line.qty, line.unit].filter(Boolean).join(" ")}`}
      </span>
    </button>
  );
}

function FileRow({ name, onOpen }: { name: string; onOpen: () => void }) {
  return (
    <button
      onClick={onOpen}
      className="block w-full truncate rounded px-1 py-1 text-left text-[12.5px] text-strong hover:bg-rowhover"
    >
      {name}
    </button>
  );
}
