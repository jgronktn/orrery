// What each role is shown. The backend enforces the rules (permissions.py); this
// only keeps people from seeing controls that would be refused.
import type { AccountInviteIn, User } from "../api/client";

export type Role = AccountInviteIn["role"];

export const ROLES: { value: Role; label: string; can: string }[] = [
  {
    value: "member",
    label: "Member",
    can: "Sees only the functions you tick. Adds things and edits their own items, but can't change or delete files.",
  },
  {
    value: "partner",
    label: "Partner",
    can: "Sees everything, Corporate included. Adds things and edits their own items, but can't change or delete files.",
  },
  {
    value: "admin",
    label: "Admin",
    can: "Sees and changes everything, approves requests, and manages people.",
  },
];

export const roleLabel = (role: string): string =>
  ROLES.find((r) => r.value === role)?.label ?? role;

/** Can change and delete anything, approve requests, and manage accounts. */
export const isAdmin = (user: User | null): boolean => user?.role === "admin";

/** Sees every function, so can use the executive assistant. */
export const seesEverything = (user: User | null): boolean =>
  user?.role === "admin" || user?.role === "partner";
