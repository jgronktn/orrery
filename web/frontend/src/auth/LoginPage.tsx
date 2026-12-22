import { useEffect, useState, type FormEvent } from "react";

import { api, ApiError } from "../api/client";
import { useAuth } from "./AuthContext";
import { AuthCard, Field } from "./AuthCard";

export default function LoginPage() {
  const { login, register } = useAuth();
  const [mode, setMode] = useState<"login" | "register">("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [displayName, setDisplayName] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  // Accounts are by invitation; Register only appears if the server allows it.
  const [canRegister, setCanRegister] = useState(false);

  useEffect(() => {
    api
      .authConfig()
      .then((c) => setCanRegister(c.allow_registration))
      .catch(() => setCanRegister(false));
  }, []);

  const submit = async (e: FormEvent) => {
    e.preventDefault();
    setError(null);
    setBusy(true);
    try {
      if (mode === "register") {
        await register({ email, password, display_name: displayName });
      } else {
        await login({ email, password });
      }
    } catch (err) {
      setError(
        err instanceof ApiError ? err.message : "Something went wrong",
      );
    } finally {
      setBusy(false);
    }
  };

  return (
    <AuthCard
      subtitle={mode === "login" ? "Sign in to continue" : "Create your account"}
      onSubmit={submit}
    >
      {mode === "register" && (
        <Field
          label="Name"
          value={displayName}
          onChange={setDisplayName}
          type="text"
          autoComplete="name"
        />
      )}
      <Field
        label="Email"
        value={email}
        onChange={setEmail}
        type="email"
        autoComplete="email"
      />
      <Field
        label="Password"
        value={password}
        onChange={setPassword}
        type="password"
        autoComplete={mode === "login" ? "current-password" : "new-password"}
      />

      {error && <p className="text-sm text-red-600">{error}</p>}

      <button
        type="submit"
        disabled={busy}
        className="w-full rounded-lg bg-slate-800 text-white py-2 font-medium hover:bg-slate-700 disabled:opacity-50"
      >
        {busy ? "…" : mode === "login" ? "Sign in" : "Create account"}
      </button>

      {canRegister && (
        <p className="text-sm text-slate-500 text-center">
          {mode === "login" ? "No account?" : "Have an account?"}{" "}
          <button
            type="button"
            className="text-slate-800 underline"
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError(null);
            }}
          >
            {mode === "login" ? "Register" : "Sign in"}
          </button>
        </p>
      )}
    </AuthCard>
  );
}
