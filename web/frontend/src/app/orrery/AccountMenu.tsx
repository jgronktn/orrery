import { useEffect, useState } from "react";
import { Link } from "react-router-dom";

import { useAuth } from "../../auth/AuthContext";
import { isAdmin, roleLabel } from "../../auth/roles";
import { initials } from "./time";

// The avatar in the topbar: who you're signed in as, People (admins), Sign out.
export function AccountMenu() {
  const { user, logout } = useAuth();
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => e.key === "Escape" && setOpen(false);
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  if (!user) return null;

  const signOut = async () => {
    setBusy(true);
    setFailed(false);
    try {
      await logout();
      // A full page load at the home page, so nothing this person had on screen
      // carries over to whoever signs in next.
      window.location.replace("/");
    } catch {
      setFailed(true);
      setBusy(false);
    }
  };

  return (
    <div className="relative">
      <button
        type="button"
        onClick={() => {
          setFailed(false);
          setOpen((o) => !o);
        }}
        aria-label={`Account: ${user.display_name}`}
        aria-expanded={open}
        title={user.display_name}
        className="grid h-8 w-8 cursor-pointer place-items-center rounded-full bg-ink text-[11px] font-semibold text-[#f6f4ef] hover:opacity-80"
      >
        {initials(user.display_name)}
      </button>

      {open && (
        <>
          {/* click anywhere else to close */}
          <div className="fixed inset-0 z-40" onClick={() => setOpen(false)} />
          <div className="absolute right-0 top-10 z-50 w-60 rounded-lg border border-line-soft bg-white py-1 shadow-[0_8px_24px_-8px_rgba(20,18,12,.3)]">
            <div className="border-b border-line px-3 pb-2 pt-1.5">
              <div className="truncate text-[13px] font-semibold text-ink">
                {user.display_name}
              </div>
              <div className="truncate text-[12px] text-hint" title={user.email}>
                {user.email}
              </div>
              <div className="mt-0.5 text-[12px] text-hint">
                {roleLabel(user.role)}
              </div>
            </div>
            {isAdmin(user) && (
              <Link
                to="/people"
                onClick={() => setOpen(false)}
                className="mt-1 block w-full px-3 py-1.5 text-left text-[13px] text-strong hover:bg-rowhover"
              >
                People
              </Link>
            )}
            <button
              type="button"
              onClick={() => void signOut()}
              disabled={busy}
              className="mt-1 block w-full cursor-pointer px-3 py-1.5 text-left text-[13px] text-strong hover:bg-rowhover disabled:opacity-50"
            >
              {busy ? "Signing out…" : "Sign out"}
            </button>
            {failed && (
              <p className="px-3 pb-1.5 text-[12px] text-[#8a4a3c]">
                Couldn't sign out. Try again.
              </p>
            )}
          </div>
        </>
      )}
    </div>
  );
}
