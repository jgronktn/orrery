import { useState, type FormEvent } from "react";
import { useSearchParams } from "react-router-dom";

import { api, ApiError } from "../api/client";
import { AuthCard, Field } from "./AuthCard";

const MIN_LENGTH = 8; // the backend enforces the same minimum

// Opened from an invite (or password-reset) link: /reset-password?token=…
export default function SetPasswordPage() {
  const [params] = useSearchParams();
  const token = params.get("token") ?? "";
  const [password, setPassword] = useState("");
  const [repeat, setRepeat] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [done, setDone] = useState(false);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    if (password !== repeat) {
      setError("The two passwords don't match.");
      return;
    }
    setError(null);
    setBusy(true);
    try {
      await api.setPassword({ token, new_password: password });
      setDone(true);
    } catch (err) {
      setError(
        err instanceof ApiError && err.status === 400
          ? "This link has expired or was already used. Ask for a new one."
          : "Something went wrong. Try again.",
      );
    } finally {
      setBusy(false);
    }
  };

  // A full page load, not a route change, so the app re-checks who's signed in.
  const signIn = (
    <a
      href="/"
      className="block w-full rounded-lg bg-slate-800 text-white py-2 text-center font-medium hover:bg-slate-700"
    >
      Go to sign in
    </a>
  );

  if (done) {
    return <AuthCard subtitle="Your password is set.">{signIn}</AuthCard>;
  }
  if (!token) {
    return (
      <AuthCard subtitle="This link is incomplete. Copy the whole link, or ask for a new one.">
        {signIn}
      </AuthCard>
    );
  }
  return (
    <AuthCard subtitle="Choose a password for your account" onSubmit={submit}>
      <Field
        label={`New password (at least ${MIN_LENGTH} characters)`}
        value={password}
        onChange={setPassword}
        type="password"
        autoComplete="new-password"
        minLength={MIN_LENGTH}
      />
      <Field
        label="Repeat password"
        value={repeat}
        onChange={setRepeat}
        type="password"
        autoComplete="new-password"
        minLength={MIN_LENGTH}
      />
      {error && <p className="text-sm text-red-600">{error}</p>}
      <button
        type="submit"
        disabled={busy}
        className="w-full rounded-lg bg-slate-800 text-white py-2 font-medium hover:bg-slate-700 disabled:opacity-50"
      >
        {busy ? "…" : "Set password"}
      </button>
    </AuthCard>
  );
}
