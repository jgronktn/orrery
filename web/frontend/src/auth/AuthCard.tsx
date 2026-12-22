import type { FormEvent, ReactNode } from "react";

// The centered card + labelled input shared by the signed-out pages
// (sign in, set password).

export function AuthCard(props: {
  subtitle: string;
  onSubmit?: (e: FormEvent) => void;
  children: ReactNode;
}) {
  return (
    <div className="min-h-screen flex items-center justify-center bg-slate-100">
      <form
        onSubmit={props.onSubmit}
        className="w-full max-w-sm bg-white rounded-xl shadow-sm border border-slate-200 p-8 space-y-5"
      >
        <div>
          <h1 className="text-2xl font-semibold text-slate-800">Orrery</h1>
          <p className="text-sm text-slate-500">{props.subtitle}</p>
        </div>
        {props.children}
      </form>
    </div>
  );
}

export function Field(props: {
  label: string;
  value: string;
  onChange: (v: string) => void;
  type: string;
  autoComplete?: string;
  minLength?: number;
}) {
  return (
    <label className="block">
      <span className="text-sm font-medium text-slate-700">{props.label}</span>
      <input
        className="mt-1 w-full rounded-lg border border-slate-300 px-3 py-2 focus:outline-none focus:ring-2 focus:ring-slate-400"
        type={props.type}
        value={props.value}
        autoComplete={props.autoComplete}
        minLength={props.minLength}
        onChange={(e) => props.onChange(e.target.value)}
        required
      />
    </label>
  );
}
