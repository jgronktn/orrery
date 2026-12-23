import { useCallback, useEffect, useState, type FormEvent } from "react";

import {
  ApiError,
  api,
  type Account,
  type FunctionInfo,
} from "../../api/client";
import { useAuth } from "../../auth/AuthContext";
import { ROLES, roleLabel, type Role } from "../../auth/roles";
import { Shell } from "./Shell";

// The admin's People page: who has an account and what they can see, plus
// inviting, changing access, disabling, and issuing set-password links. Email
// isn't sent yet, so every link is shown here for the admin to pass on.

const BTN =
  "rounded-lg border border-line-soft bg-white px-2.5 py-1 text-[12px] text-strong-alt hover:bg-rowhover disabled:opacity-40";
const PRIMARY =
  "rounded-lg bg-ink px-3.5 py-1.5 text-[12.5px] font-medium text-[#f6f4ef] hover:bg-ink-soft disabled:opacity-40";
const INPUT =
  "w-full rounded-lg border border-line-soft bg-white px-2.5 py-1.5 text-[13px] text-ink outline-none placeholder:text-hint";
const LABEL = "mb-1 block text-[12px] text-muted";

const errText = (e: unknown) =>
  e instanceof ApiError ? e.message : "Something went wrong. Try again.";

interface IssuedLink {
  name: string;
  link: string;
  days: number;
}

export default function PeoplePage() {
  const { user } = useAuth();
  const [accounts, setAccounts] = useState<Account[] | null>(null);
  const [functions, setFunctions] = useState<FunctionInfo[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [issued, setIssued] = useState<IssuedLink | null>(null);
  const [inviting, setInviting] = useState(false);

  const load = useCallback(async () => {
    try {
      setAccounts(await api.listAccounts());
    } catch (e) {
      setError(errText(e));
    }
  }, []);
  useEffect(() => {
    void load();
    api
      .listFunctions()
      // Corporate can't be granted to a member (the backend refuses it too).
      .then((fs) => setFunctions(fs.filter((f) => f.key !== "corp")))
      .catch((e) => setError(errText(e)));
  }, [load]);

  // Run a change, then show the fresh list. False when it was refused.
  const run = async (change: () => Promise<unknown>): Promise<boolean> => {
    setError(null);
    try {
      await change();
      await load();
      return true;
    } catch (e) {
      setError(errText(e));
      return false;
    }
  };

  const newLink = (a: Account) =>
    run(async () => {
      const r = await api.accountLink(a.id);
      setIssued({ name: a.display_name, link: r.link, days: r.valid_days });
    });

  return (
    <Shell
      company="PPI"
      crumbs={[{ label: "Map", to: "/", back: true }, { label: "People" }]}
    >
      <div className="h-full overflow-y-auto bg-paper-alt">
        <div className="mx-auto max-w-[980px] px-6 py-6">
          <div className="mb-4 flex items-center justify-between gap-4">
            <div>
              <h1 className="text-[18px] font-semibold text-ink">People</h1>
              <p className="text-[13px] text-muted">
                Who can use Orrery, and what they can see.
              </p>
            </div>
            {!inviting && (
              <button onClick={() => setInviting(true)} className={PRIMARY}>
                Invite someone
              </button>
            )}
          </div>

          {error && (
            <p
              role="alert"
              className="mb-4 rounded-lg bg-[#f1e7e3] px-4 py-2 text-[12.5px] text-[#8a4a3c]"
            >
              {error}
            </p>
          )}

          {issued && <LinkCard issued={issued} onClose={() => setIssued(null)} />}

          {inviting && (
            <InviteForm
              functions={functions}
              onCancel={() => setInviting(false)}
              onInvite={async (body) => {
                const ok = await run(async () => {
                  const r = await api.inviteAccount(body);
                  setIssued({
                    name: r.user.display_name,
                    link: r.link,
                    days: r.valid_days,
                  });
                });
                if (ok) setInviting(false);
              }}
            />
          )}

          {accounts === null ? (
            !error && <p className="py-10 text-[13px] text-hint">Loading…</p>
          ) : (
            <ul className="overflow-hidden rounded-xl border border-line-soft bg-white">
              {accounts.map((a) => (
                <AccountRow
                  key={a.id}
                  account={a}
                  isSelf={a.id === user?.id}
                  functions={functions}
                  onUpdate={(body) => run(() => api.updateAccount(a.id, body))}
                  onNewLink={() => void newLink(a)}
                />
              ))}
            </ul>
          )}
        </div>
      </div>
    </Shell>
  );
}

// ── Role + functions, shared by the invite form and a row's edit form ──

function AccessFields({
  name,
  role,
  granted,
  functions,
  onRole,
  onGranted,
}: {
  name: string; // radio group name, unique per form
  role: Role;
  granted: string[];
  functions: FunctionInfo[];
  onRole: (r: Role) => void;
  onGranted: (keys: string[]) => void;
}) {
  return (
    <div className="space-y-3">
      <fieldset>
        <legend className={LABEL}>Role</legend>
        <div className="space-y-1.5">
          {ROLES.map((r) => (
            <label key={r.value} className="flex cursor-pointer items-start gap-2">
              <input
                type="radio"
                name={name}
                checked={role === r.value}
                onChange={() => onRole(r.value)}
                className="mt-[3px] accent-[#2b2a26]"
              />
              <span className="text-[13px] text-strong">
                <span className="font-medium text-ink">{r.label}</span>{" "}
                <span className="text-muted">{r.can}</span>
              </span>
            </label>
          ))}
        </div>
      </fieldset>
      {role === "member" && (
        <fieldset>
          <legend className={LABEL}>Functions they can see</legend>
          <div className="flex flex-wrap gap-x-5 gap-y-1.5">
            {functions.map((f) => (
              <label
                key={f.key}
                className="flex cursor-pointer items-center gap-2 text-[13px] text-strong"
              >
                <input
                  type="checkbox"
                  checked={granted.includes(f.key)}
                  onChange={(e) =>
                    onGranted(
                      e.target.checked
                        ? [...granted, f.key]
                        : granted.filter((k) => k !== f.key),
                    )
                  }
                  className="accent-[#2b2a26]"
                />
                {f.name}
              </label>
            ))}
          </div>
          {granted.length === 0 && (
            <p className="mt-1.5 text-[12px] text-hint">
              With nothing ticked, they can sign in but won't see anything.
            </p>
          )}
        </fieldset>
      )}
    </div>
  );
}

function InviteForm({
  functions,
  onInvite,
  onCancel,
}: {
  functions: FunctionInfo[];
  onInvite: (body: {
    email: string;
    display_name: string;
    role: Role;
    functions: string[];
  }) => Promise<void>;
  onCancel: () => void;
}) {
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [role, setRole] = useState<Role>("member");
  const [granted, setGranted] = useState<string[]>([]);
  const [busy, setBusy] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setBusy(true);
    await onInvite({
      email: email.trim(),
      display_name: name.trim(),
      role,
      functions: role === "member" ? granted : [],
    });
    setBusy(false);
  };

  return (
    <form
      onSubmit={(e) => void submit(e)}
      className="mb-5 space-y-3 rounded-xl border border-line-soft bg-white p-5"
    >
      <div className="grid gap-3 sm:grid-cols-2">
        <label>
          <span className={LABEL}>Name</span>
          <input
            autoFocus
            required
            maxLength={200}
            value={name}
            onChange={(e) => setName(e.target.value)}
            className={INPUT}
          />
        </label>
        <label>
          <span className={LABEL}>Email</span>
          <input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
            className={INPUT}
          />
        </label>
      </div>
      <AccessFields
        name="invite-role"
        role={role}
        granted={granted}
        functions={functions}
        onRole={setRole}
        onGranted={setGranted}
      />
      <div className="flex items-center gap-2 pt-1">
        <button
          type="submit"
          disabled={busy || !name.trim() || !email.trim()}
          className={PRIMARY}
        >
          {busy ? "Creating…" : "Create account"}
        </button>
        <button type="button" onClick={onCancel} className={BTN}>
          Cancel
        </button>
      </div>
    </form>
  );
}

function LinkCard({
  issued,
  onClose,
}: {
  issued: IssuedLink;
  onClose: () => void;
}) {
  const [copied, setCopied] = useState(false);
  useEffect(() => setCopied(false), [issued]);

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(issued.link);
      setCopied(true);
    } catch {
      /* clipboard blocked — the field below selects itself for a manual copy */
    }
  };

  return (
    <div className="mb-5 rounded-xl border border-[#c9d4dd] bg-[#e8edf1] p-5">
      <div className="flex items-start justify-between gap-3">
        <div className="text-[13px] text-steel-deep">
          <p className="font-semibold">Send this link to {issued.name}</p>
          <p>
            They use it to set their password. It works once and expires in{" "}
            {issued.days} days. Any earlier link has stopped working.
          </p>
        </div>
        <button onClick={onClose} className={BTN}>
          Close
        </button>
      </div>
      <div className="mt-3 flex items-center gap-2">
        <input
          readOnly
          aria-label="Set-password link"
          value={issued.link}
          onFocus={(e) => e.target.select()}
          className={`${INPUT} font-mono text-[12px]`}
        />
        <button onClick={() => void copy()} className={`${PRIMARY} shrink-0`}>
          {copied ? "Copied" : "Copy link"}
        </button>
      </div>
    </div>
  );
}

function AccountRow({
  account: a,
  isSelf,
  functions,
  onUpdate,
  onNewLink,
}: {
  account: Account;
  isSelf: boolean;
  functions: FunctionInfo[];
  onUpdate: (body: {
    role?: Role;
    functions?: string[];
    status?: "active" | "disabled";
  }) => Promise<boolean>;
  onNewLink: () => void;
}) {
  const [mode, setMode] = useState<"idle" | "edit" | "disable">("idle");
  const [role, setRole] = useState<Role>(a.role as Role);
  const [granted, setGranted] = useState<string[]>(a.functions);
  const [busy, setBusy] = useState(false);
  const disabled = a.status === "disabled";

  const sees =
    a.role !== "member"
      ? "Sees everything"
      : a.functions.length === 0
        ? "Sees nothing yet"
        : `Sees ${a.functions
            .map((k) => functions.find((f) => f.key === k)?.name ?? k)
            .join(", ")}`;

  const update = async (body: Parameters<typeof onUpdate>[0]) => {
    setBusy(true);
    const ok = await onUpdate(body);
    setBusy(false);
    if (ok) setMode("idle");
  };

  return (
    <li className="border-t border-hairline px-5 py-3.5 first:border-t-0">
      <div className="flex flex-wrap items-center gap-x-4 gap-y-2">
        <div className={`min-w-0 flex-1 ${disabled ? "opacity-60" : ""}`}>
          <div className="truncate text-[13.5px] font-semibold text-ink">
            {a.display_name}
            {isSelf && <span className="font-normal text-hint"> (you)</span>}
          </div>
          <div className="truncate text-[12.5px] text-muted" title={a.email}>
            {a.email}
          </div>
        </div>
        <div className={`w-[250px] text-[12.5px] ${disabled ? "opacity-60" : ""}`}>
          <div className="font-medium text-strong">{roleLabel(a.role)}</div>
          <div className="text-muted">{sees}</div>
        </div>
        <div className="w-[120px] text-[12.5px] text-muted">
          {disabled ? "Disabled" : a.pending ? "No password yet" : "Active"}
        </div>
        <div className="flex w-[230px] justify-end gap-2">
          {/* Your own access stays put, so you can't lock yourself out here. */}
          {isSelf ? null : mode === "disable" ? (
            <>
              <button onClick={() => setMode("idle")} className={BTN}>
                Cancel
              </button>
              <button
                disabled={busy}
                onClick={() => void update({ status: "disabled" })}
                className="rounded-lg bg-[#8a4a3c] px-2.5 py-1 text-[12px] text-white hover:opacity-90 disabled:opacity-40"
              >
                Disable account
              </button>
            </>
          ) : disabled ? (
            <button
              disabled={busy}
              onClick={() => void update({ status: "active" })}
              className={BTN}
            >
              Enable
            </button>
          ) : (
            <>
              <button
                onClick={() => {
                  setRole(a.role as Role);
                  setGranted(a.functions);
                  setMode(mode === "edit" ? "idle" : "edit");
                }}
                className={BTN}
              >
                Edit
              </button>
              <button onClick={onNewLink} className={BTN}>
                {a.pending ? "New invite link" : "Password link"}
              </button>
              <button onClick={() => setMode("disable")} className={BTN}>
                Disable
              </button>
            </>
          )}
        </div>
      </div>

      {mode === "disable" && (
        <p className="mt-2 text-[12.5px] text-muted">
          {a.display_name} will be signed out everywhere and can't sign in again
          until you enable the account. Everything they added stays.
        </p>
      )}

      {mode === "edit" && (
        <div className="mt-3 rounded-lg border border-line bg-paper-alt p-4">
          <AccessFields
            name={`role-${a.id}`}
            role={role}
            granted={granted}
            functions={functions}
            onRole={setRole}
            onGranted={setGranted}
          />
          <div className="mt-3 flex gap-2">
            <button
              disabled={busy}
              onClick={() =>
                void update({
                  role,
                  ...(role === "member" ? { functions: granted } : {}),
                })
              }
              className={PRIMARY}
            >
              Save
            </button>
            <button onClick={() => setMode("idle")} className={BTN}>
              Cancel
            </button>
          </div>
        </div>
      )}
    </li>
  );
}
