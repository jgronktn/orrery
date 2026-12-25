import { useCallback, useEffect, useRef, useState } from "react";
import { useNavigate, useParams, useSearchParams } from "react-router-dom";

import {
  ApiError,
  api,
  type FunctionInfo,
  type Message,
  type Project,
  type ProposalRecord,
  type TimelineNode,
} from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { isAdmin } from "../../auth/roles";
import { FileViewer, type PreviewFile } from "./FileViewer";
import { FunctionFiles } from "./FunctionFiles";
import { FunctionTimeline } from "./FunctionTimeline";
import { PartsPanel } from "./PartsPanel";
import { AskBar, RailAccordion } from "./RightRail";
import { Shell } from "./Shell";
import { ShipmentsPanel } from "./ShipmentsPanel";
import { accentOf } from "./theme";
import { isActivity, nodeStorePath, shipmentIdOf, todayISO } from "./timelineScale";
import {
  CanvasAccordion,
  AddItemForm,
  Composer,
  Conversation,
  DetailPanel,
} from "./timelineSurface";

// The function page: a ~250px activity timeline + composer in the main area,
// and a 25% right sidebar with pending approvals over the agent ask.

// Operations domains shown as canvas sections on the ops page (one per domain;
// inventory, purchasing, … join this list as they come online).
const OPS_DOMAINS = [{ id: "shipments", title: "Shipments" }] as const;
const defaultPane = (key: string) => (key === "ops" ? "shipments" : "projects");
export default function FunctionStream() {
  const { key = "" } = useParams();
  const [searchParams] = useSearchParams();
  // Deep-link (?node=<id>) is applied once per node id.
  const deepLinkApplied = useRef<string | null>(null);
  const accent = accentOf(key);

  const [fn, setFn] = useState<FunctionInfo | null>(null);
  const [nodes, setNodes] = useState<TimelineNode[]>([]);
  const [approvals, setApprovals] = useState<ProposalRecord[]>([]);
  const [err, setErr] = useState<string | null>(null);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  // Timeline shows curated activity (the Show-all toggle's banner was removed).
  const [showAll] = useState(false);
  const [messages, setMessages] = useState<Message[]>([]);
  // Which canvas-pane accordion section is expanded.
  const [pane, setPane] = useState<string>(defaultPane(key));
  // A shipment to open in the Shipments section (from its timeline marker).
  const [shipFocus, setShipFocus] = useState<{ id: string; n: number } | null>(null);
  const focusShipment = (id: string) => {
    setPane("shipments");
    setPreview(null);
    setShipFocus((cur) => ({ id, n: (cur?.n ?? 0) + 1 }));
  };
  const [pending, setPending] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Composer: which kind icon is armed + the title/date being entered.
  const [addKind, setAddKind] = useState<string | null>(null);
  const [addTitle, setAddTitle] = useState("");
  const [addDetails, setAddDetails] = useState("");
  const [addDue, setAddDue] = useState("");
  const [addBusy, setAddBusy] = useState(false);
  // Filesystem panel (below the timeline) + open-file preview.
  const [folders, setFolders] = useState<string[]>([]);
  const [reloadToken, setReloadToken] = useState(0);
  const [preview, setPreview] = useState<PreviewFile | null>(null);
  // A just-dropped node: pan the timeline to its date so the drop is visible.
  const [revealTime, setRevealTime] = useState<number | null>(null);
  // Transient confirmation banner (e.g. after a drop). Auto-clears.
  const [notice, setNotice] = useState<string | null>(null);
  // A file currently uploading (its name) — sticky banner while the POST runs.
  const [uploading, setUploading] = useState<string | null>(null);

  const loadTimeline = useCallback(() => {
    api.functionTimeline(key).then(setNodes).catch(() => undefined);
  }, [key]);
  const loadApprovals = useCallback(() => {
    api.listApprovals().then(setApprovals).catch(() => undefined);
  }, []);
  // Refresh timeline + bump the file tree / folder list after a mutation.
  const refreshFiles = () => {
    loadTimeline();
    setReloadToken((n) => n + 1);
  };

  useEffect(() => {
    api.getFunction(key).then(setFn).catch((e) => setErr(String(e)));
  }, [key]);
  useEffect(() => loadTimeline(), [loadTimeline]);
  // Deep link from another page (e.g. a reminder clicked on the company map):
  // once the timeline has loaded, select + focus the linked node.
  useEffect(() => {
    const nodeId = searchParams.get("node");
    if (!nodeId || nodes.length === 0 || deepLinkApplied.current === nodeId)
      return;
    const n = nodes.find((x) => x.id === nodeId);
    if (n) {
      setSelectedId(n.id);
      setRevealTime(n.time);
      const sid = shipmentIdOf(n);
      if (sid) focusShipment(sid);
      deepLinkApplied.current = nodeId;
    }
  }, [searchParams, nodes]);
  useEffect(() => loadApprovals(), [loadApprovals]);
  // Auto-dismiss the transient confirmation banner.
  useEffect(() => {
    if (!notice) return;
    const t = setTimeout(() => setNotice(null), 4000);
    return () => clearTimeout(t);
  }, [notice]);
  useEffect(() => {
    let live = true;
    api
      .functionFolders(key)
      .then((f) => live && setFolders(f))
      .catch(() => live && setFolders([]));
    return () => {
      live = false;
    };
  }, [key, reloadToken]);

  const streamId = fn?.stream_id;

  // Load this function-stream's persisted conversation once the agent + stream
  // are known. Projects stays the default open pane; asking switches to it.
  useEffect(() => {
    setPane(defaultPane(key));
    setMessages([]);
    if (!fn?.agent || !fn.stream_id) return;
    api
      .getMessages(fn.agent, fn.stream_id)
      .then((ms) => {
        setMessages(ms);
      })
      .catch(() => undefined);
  }, [fn?.agent, fn?.stream_id, key]);

  // The opened file's timeline node (so we can zoom to it, even if curated out).
  const focusNode = preview ? nodes.find((n) => n.path === preview.path) ?? null : null;
  const shown = (() => {
    const base = showAll ? nodes : nodes.filter(isActivity);
    return focusNode && !base.some((n) => n.id === focusNode.id)
      ? [...base, focusNode]
      : base;
  })();
  const current = selectedId ? nodes.find((n) => n.id === selectedId) ?? null : null;
  // Shipments open in their own form (Shipments section), not the generic
  // detail panel.
  const detailNode = current && !shipmentIdOf(current) ? current : null;
  const fnApprovals = fn
    ? approvals.filter(
        (p) =>
          (p.project_id && p.project_id === fn.stream_id) ||
          (fn.agent && p.agent_id === fn.agent),
      )
    : [];

  const fail = (e: unknown) => setErr(e instanceof ApiError ? e.message : String(e));

  const onDropFile = async (file: File) => {
    setUploading(file.name);
    try {
      const node = await api.uploadFunctionDoc(key, file);
      refreshFiles();
      // Reveal the drop so it never reads as a no-op: select it (opens the
      // detail panel + auto-expands & highlights the file in the tree via
      // activePath), pan the timeline to its date, and confirm.
      setSelectedId(node.id);
      setRevealTime(node.time);
      const folder = node.path?.split("/").slice(-2, -1)[0];
      setNotice(
        folder
          ? `Added “${node.name}” to ${folder}/.`
          : `Added “${node.name}”.`,
      );
    } catch (e) {
      fail(e);
    } finally {
      setUploading(null);
    }
  };
  const onAddTask = async (
    title: string,
    kind: string,
    due: string | null,
    description: string | null,
  ) => {
    if (!streamId) return;
    try {
      await api.createTask(streamId, { title, kind, due_date: due, description });
      loadTimeline();
    } catch (e) {
      fail(e);
    }
  };
  const clearAdd = () => {
    setAddKind(null);
    setAddTitle("");
    setAddDetails("");
    setAddDue("");
  };
  const submitAdd = async () => {
    const t = addTitle.trim();
    if (!t || !addKind || !streamId) return;
    setAddBusy(true);
    await onAddTask(t, addKind, addDue || null, addDetails.trim() || null);
    setAddBusy(false);
    clearAdd();
  };
  // A kind icon dropped onto the timeline → arm that kind, dated at the drop
  // position (UTC day); the sidebar form opens to name it.
  const onDropKind = (kind: string, timeMs: number) => {
    if (!streamId) return;
    setAddKind(kind);
    setAddTitle("");
    setAddDetails("");
    setAddDue(new Date(timeMs).toISOString().slice(0, 10));
  };
  const onSetNote = async (node: TimelineNode, note: string | null) => {
    if (!streamId) return;
    try {
      await api.setTimelineNote(streamId, node.id, note);
      loadTimeline();
    } catch (e) {
      fail(e);
    }
  };
  const onSetDate = async (node: TimelineNode, date: string) => {
    if (!streamId) return;
    try {
      await api.setTimelineDate(streamId, node.id, date);
      loadTimeline();
    } catch (e) {
      fail(e);
    }
  };
  const onDelete = async (node: TimelineNode) => {
    try {
      if (node.id.startsWith("doc:")) await api.deleteFunctionDoc(key, node.id.slice(4));
      else if (node.id.startsWith("task:") && streamId)
        await api.deleteTask(streamId, node.id.slice(5));
      else return;
      setSelectedId(null);
      refreshFiles();
    } catch (e) {
      fail(e);
    }
  };
  const onSetStatus = async (node: TimelineNode, status: "todo" | "done") => {
    if (!streamId || !node.id.startsWith("task:")) return;
    try {
      await api.updateTask(streamId, node.id.slice(5), { status });
      loadTimeline(); // refresh the checkmark on the timeline
    } catch (e) {
      fail(e);
    }
  };

  // Filesystem panel ops (same handlers Company Home gives FunctionFiles).
  const afterFileOp = (path: string, res: { status: string }) => {
    if (res.status === "queued") setErr("Change queued for approval.");
    refreshFiles();
    setPreview((p) => (p?.path === path ? null : p));
  };
  const onFileRename = async (path: string, newName: string) => {
    try {
      afterFileOp(path, await api.renameFile(path, newName));
    } catch (e) {
      fail(e);
    }
  };
  const onFileMove = async (path: string, targetDir: string) => {
    try {
      afterFileOp(path, await api.moveFile(path, targetDir));
    } catch (e) {
      fail(e);
    }
  };
  const onFileDelete = async (path: string) => {
    try {
      afterFileOp(path, await api.deleteFile(path));
    } catch (e) {
      fail(e);
    }
  };
  const onAddFolder = async (parent: string, folderName: string) => {
    try {
      setFolders(await api.createFolder(key, parent, folderName));
      setReloadToken((n) => n + 1);
    } catch (e) {
      fail(e);
    }
  };
  const onDeleteFolder = async (path: string) => {
    try {
      const res = await api.deleteFolder(key, path);
      if (res.status === "queued") setErr("Folder delete queued for approval.");
      refreshFiles();
      const full = fn ? `${fn.folder}/${path}` : path;
      setPreview((p) =>
        p && (p.path === full || p.path.startsWith(full + "/")) ? null : p,
      );
    } catch (e) {
      fail(e);
    }
  };
  const resolve = async (id: string, okay: boolean) => {
    try {
      if (okay) await api.approveProposal(id);
      else await api.rejectProposal(id);
      loadApprovals();
      loadTimeline();
    } catch (e) {
      fail(e);
    }
  };
  const onAsk = async (prompt: string) => {
    if (!fn?.agent) return;
    setPane("conversation");
    setPreview(null); // surface the transcript over any open file
    setPending(prompt);
    setBusy(true);
    try {
      const pair = await api.sendMessage(fn.agent, {
        query: prompt,
        project_id: fn.stream_id,
      });
      setMessages((prev) => [...prev, ...pair]);
      // A turn may have produced proposals / tasks / files — refresh those too.
      loadApprovals();
      refreshFiles();
    } catch (e) {
      fail(e);
    } finally {
      setPending(null);
      setBusy(false);
    }
  };
  const onDeleteTurn = async (ids: string[]) => {
    if (!fn?.agent) return;
    try {
      for (const mid of ids) await api.deleteMessage(fn.agent, mid);
      setMessages((prev) => prev.filter((m) => !ids.includes(m.id)));
    } catch (e) {
      fail(e);
    }
  };

  return (
    <Shell
      company="PPI"
      crumbs={[
        { label: "Map", to: "/", back: true },
        { label: fn?.name ?? key, dot: accent },
        { label: "FUNCTION", mono: true },
      ]}
      status={`${(fn?.name ?? key).toUpperCase()} ACTIVITY`}
      toolbar={
        <Composer
          compact
          kind={addKind}
          disabled={!streamId}
          onChoose={(k) => {
            setAddTitle("");
            setAddDetails("");
            setAddDue(todayISO());
            setAddKind((cur) => (cur === k ? null : k));
          }}
        />
      }
    >
      <div className="flex h-full min-h-0 flex-col">
        {err && (
          <div className="border-b border-line bg-[#f1e7e3] px-6 py-2 text-[12px] text-[#8a4a3c]">
            {err}
          </div>
        )}
        {uploading && (
          <div className="flex items-center gap-2 border-b border-line bg-[#e8edf1] px-6 py-2 text-[12px] text-[#3c5670]">
            <span className="h-2 w-2 animate-orrery-pulse rounded-full bg-[#50708a]" />
            Uploading “{uploading}”…
          </div>
        )}
        {notice && !uploading && (
          <div className="border-b border-line bg-[#e8edf1] px-6 py-2 text-[12px] text-[#3c5670]">
            {notice}
          </div>
        )}

        {/* timeline band across the top, full width (like the main page) */}
        <div className="shrink-0">
          <div className="border-b border-line" style={{ height: 280 }}>
            <FunctionTimeline
              nodes={shown}
              accent={accent}
              selectedId={current?.id ?? null}
              focusTime={focusNode?.time ?? revealTime}
              onSelect={(n) => {
                setSelectedId(n ? n.id : null);
                // Selecting on the timeline drives the tree highlight; clear a
                // stale open-file preview so it doesn't keep winning activePath.
                if (n) setPreview(null);
                const sid = shipmentIdOf(n);
                if (sid) focusShipment(sid);
              }}
              onDropFile={(f) => void onDropFile(f)}
              onDropKind={onDropKind}
            />
          </div>
        </div>

        {/* content row below the timeline: file system + canvas + right sidebar */}
        <div className="flex min-h-0 flex-1">
          <div className="flex min-w-0 flex-1">
            <div className="flex w-[35%] min-w-0 border-r border-line">
              <FunctionFiles
                variant="fill"
                containerKey={key}
                title={`${fn?.name ?? key} files`}
                accent={accent}
                rootPrefix={fn?.folder ?? key}
                loadTree={() => api.functionTree(key)}
                upload={async (file, dir) => {
                  setUploading(file.name);
                  try {
                    return await api.uploadFunctionDoc(key, file, dir);
                  } catch (e) {
                    fail(e); // surface upload errors (e.g. "file too large")
                    throw e;
                  } finally {
                    setUploading(null);
                  }
                }}
                folders={folders}
                reloadToken={reloadToken}
                onOpenFile={setPreview}
                // Highlight in the tree: the previewed file, or — when a
                // file/email timeline item is selected — that item's file.
                activePath={preview?.path ?? nodeStorePath(current)}
                onUploaded={refreshFiles}
                onRename={onFileRename}
                onMove={onFileMove}
                onDelete={onFileDelete}
                onAddFolder={onAddFolder}
                onDeleteFolder={onDeleteFolder}
              />
            </div>
            <div className="flex min-w-0 flex-1 flex-col overflow-hidden">
              {preview ? (
                <FileViewer
                  file={preview}
                  folders={folders}
                  onClose={() => setPreview(null)}
                  onRename={onFileRename}
                  onMove={onFileMove}
                  onDelete={onFileDelete}
                />
              ) : (
                <CanvasAccordion
                  openId={pane}
                  onOpen={setPane}
                  sections={[
                    ...(key === "ops"
                      ? OPS_DOMAINS.map((d) => ({
                          id: d.id,
                          title: d.title,
                          body: (
                            <ShipmentsPanel
                              accent={accent}
                              focus={shipFocus}
                              onChanged={refreshFiles}
                            />
                          ),
                        }))
                      : []),
                    ...(key === "engr"
                      ? [
                          {
                            id: "parts",
                            title: "Parts",
                            body: <PartsPanel accent={accent} onOpenFile={setPreview} />,
                          },
                        ]
                      : []),
                    ...(fn?.agent
                      ? [
                          {
                            id: "conversation",
                            title: "Conversation",
                            count: messages.filter((m) => m.role === "user").length,
                            body: (
                              <Conversation
                                embedded
                                accent={accent}
                                agentName={fn?.name ?? "Agent"}
                                messages={messages}
                                pending={pending}
                                busy={busy}
                                onDeleteTurn={(ids) => void onDeleteTurn(ids)}
                              />
                            ),
                          },
                        ]
                      : []),
                    {
                      id: "projects",
                      title: "Projects",
                      body: <ProjectsList funcKey={key} accent={accent} embedded />,
                    },
                  ]}
                />
              )}
            </div>
          </div>
          {/* right sidebar — starts below the timeline: selected item's detail
              (else pending approvals), over the agent ask */}
          <aside className="flex w-[25%] min-w-[300px] flex-col border-l border-line bg-[#f1f1ef]">
          {addKind && (
            <AddItemForm
              kind={addKind}
              title={addTitle}
              details={addDetails}
              due={addDue}
              busy={addBusy}
              onTitle={setAddTitle}
              onDetails={setAddDetails}
              onDue={setAddDue}
              onSave={() => void submitAdd()}
              onCancel={clearAdd}
            />
          )}
          <div className="flex min-h-0 flex-1 flex-col overflow-y-auto">
            {detailNode ? (
              <DetailPanel
                node={detailNode}
                accent={accent}
                onClose={() => setSelectedId(null)}
                onSetNote={(note) => void onSetNote(detailNode, note)}
                onSetDate={(date) => void onSetDate(detailNode, date)}
                onSetStatus={(status) => void onSetStatus(detailNode, status)}
                onDelete={() => void onDelete(detailNode)}
              />
            ) : (
              <RailAccordion
                approvals={fnApprovals}
                funcOf={() => key}
                showFunc={false}
                scopeLabel={fn?.name ?? key}
                onApprove={(id) => void resolve(id, true)}
                onReject={(id) => void resolve(id, false)}
                reminderSource={nodes}
                onReminderSelect={(r) => setSelectedId(r.id)}
              />
            )}
          </div>
          {fn?.agent ? (
            <AskBar
              agentName={fn.name}
              scopeLabel={`${fn.name} agent`}
              suggestion={`What's moving in ${fn.name} right now?`}
              onAsk={(p) => void onAsk(p)}
              busy={busy}
            />
          ) : (
            <div className="border-t border-line bg-paper px-4 py-4 text-[12px] text-hint">
              No agent assigned to {fn?.name ?? key} yet.
            </div>
          )}
          </aside>
        </div>
      </div>
    </Shell>
  );
}

function ProjectsList({
  funcKey,
  accent,
  embedded,
}: {
  funcKey: string;
  accent: string;
  embedded?: boolean;
}) {
  const [projects, setProjects] = useState<Project[]>([]);
  const [name, setName] = useState("");
  const [editing, setEditing] = useState<Project | null>(null);
  const navigate = useNavigate();
  const canChange = isAdmin(useAuth().user); // start and edit projects

  const load = useCallback(() => {
    api
      .listProjects()
      .then((ps) =>
        setProjects(
          ps.filter((p) => p.kind === "project" && p.function === funcKey),
        ),
      )
      .catch(() => undefined);
  }, [funcKey]);
  useEffect(() => load(), [load]);

  const create = async () => {
    const n = name.trim();
    if (!n) return;
    try {
      const p = await api.createProject({ name: n, function: funcKey });
      setName("");
      load();
      navigate(`/project/${p.id}`);
    } catch {
      /* surfaced elsewhere */
    }
  };

  const saveEdit = async (id: string, vals: { name: string; description: string }) => {
    const n = vals.name.trim();
    if (!n) return;
    try {
      await api.updateProject(id, { name: n, description: vals.description.trim() });
      setEditing(null);
      load();
    } catch {
      /* surfaced elsewhere */
    }
  };

  return (
    <div className="flex h-full flex-col">
      {!embedded && (
        <div className="flex items-center justify-between border-b border-line px-5 py-3.5">
          <span className="font-mono text-[10px] uppercase tracking-[0.14em] text-faint">
            Projects · {projects.length}
          </span>
          <span className="font-mono text-[9.5px] uppercase tracking-[0.12em] text-hint">
            Bounded work
          </span>
        </div>
      )}

      <div className="min-h-0 flex-1 overflow-y-auto py-1">
        {projects.length === 0 ? (
          <p className="px-5 py-6 text-[12.5px] leading-relaxed text-hint">
            {canChange ? "No projects yet — start one below." : "No projects yet."}
          </p>
        ) : (
          projects.map((p) =>
            editing?.id === p.id ? (
              <ProjectEditRow
                key={p.id}
                project={p}
                accent={accent}
                onSave={(vals) => void saveEdit(p.id, vals)}
                onCancel={() => setEditing(null)}
              />
            ) : (
              <div
                key={p.id}
                className="group flex w-full items-center gap-2 px-5 py-2 hover:bg-rowhover"
              >
                <button
                  onClick={() => navigate(`/project/${p.id}`)}
                  className="flex min-w-0 flex-1 items-center gap-3 text-left"
                >
                  <span
                    className="h-1.5 w-1.5 shrink-0 rounded-full"
                    style={{ background: accent }}
                  />
                  <span className="min-w-0 flex-1">
                    <span className="block truncate text-[13px] font-medium text-strong">
                      {p.name}
                    </span>
                    {p.description && (
                      <span className="block truncate text-[11.5px] text-hint">
                        {p.description}
                      </span>
                    )}
                  </span>
                </button>
                {canChange && (
                  <button
                    onClick={() => setEditing(p)}
                    title="Edit project details"
                    aria-label="Edit project details"
                    className="grid h-6 w-6 shrink-0 place-items-center rounded text-hint opacity-0 hover:bg-line hover:text-strong group-hover:opacity-100"
                  >
                    <PencilGlyph />
                  </button>
                )}
                <span className="font-mono text-[14px] text-line-soft group-hover:text-hint">
                  ›
                </span>
              </div>
            ),
          )
        )}
      </div>

      {canChange && (
        <div className="flex items-center gap-2 border-t border-line px-5 py-3">
          <input
            value={name}
            onChange={(e) => setName(e.target.value)}
            onKeyDown={(e) => e.key === "Enter" && void create()}
            placeholder="New project…"
            className="min-w-0 flex-1 rounded-lg border border-line-soft bg-white px-3 py-1.5 text-[13px] text-ink outline-none placeholder:text-hint"
          />
          <button
            onClick={() => void create()}
            disabled={!name.trim()}
            className="rounded-lg px-3 py-1.5 text-[12.5px] font-medium text-white disabled:opacity-40"
            style={{ background: accent }}
          >
            Add
          </button>
        </div>
      )}
    </div>
  );
}

function ProjectEditRow({
  project,
  accent,
  onSave,
  onCancel,
}: {
  project: Project;
  accent: string;
  onSave: (vals: { name: string; description: string }) => void;
  onCancel: () => void;
}) {
  const [name, setName] = useState(project.name);
  const [description, setDescription] = useState(project.description ?? "");
  const submit = () => onSave({ name, description });

  return (
    <div className="flex flex-col gap-2 border-y border-line bg-paper px-5 py-3">
      <input
        autoFocus
        value={name}
        onChange={(e) => setName(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") submit();
          else if (e.key === "Escape") onCancel();
        }}
        placeholder="Project name"
        className="w-full rounded-lg border border-line-soft bg-white px-3 py-1.5 text-[13px] font-medium text-ink outline-none placeholder:text-hint"
      />
      <input
        value={description}
        onChange={(e) => setDescription(e.target.value)}
        onKeyDown={(e) => {
          if (e.key === "Enter") submit();
          else if (e.key === "Escape") onCancel();
        }}
        placeholder="Description (optional)"
        className="w-full rounded-lg border border-line-soft bg-white px-3 py-1.5 text-[12.5px] text-ink outline-none placeholder:text-hint"
      />
      <div className="flex items-center justify-between gap-2">
        <span className="truncate font-mono text-[10px] text-faint" title={`files/projects/${project.slug}/`}>
          files/projects/{project.slug}/ · unchanged
        </span>
        <div className="flex shrink-0 items-center gap-2">
          <button
            onClick={onCancel}
            className="rounded-lg border border-line-soft bg-white px-3 py-1 text-[12px] text-strong-alt hover:bg-rowhover"
          >
            Cancel
          </button>
          <button
            onClick={submit}
            disabled={!name.trim()}
            className="rounded-lg px-3 py-1 text-[12px] font-medium text-white disabled:opacity-40"
            style={{ background: accent }}
          >
            Save
          </button>
        </div>
      </div>
    </div>
  );
}

function PencilGlyph() {
  return (
    <svg width="13" height="13" viewBox="0 0 16 16" aria-hidden>
      <path
        d="M11 2.5l2.5 2.5L6 12.5 3 13l.5-3z"
        fill="none"
        stroke="currentColor"
        strokeWidth="1.3"
        strokeLinejoin="round"
      />
    </svg>
  );
}

