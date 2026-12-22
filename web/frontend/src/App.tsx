import { Navigate, Route, Routes, useLocation } from "react-router-dom";

import CompanyHome from "./app/orrery/CompanyHome";
import FunctionStream from "./app/orrery/FunctionStream";
import ProjectView from "./app/orrery/ProjectView";
import { useAuth } from "./auth/AuthContext";
import LoginPage from "./auth/LoginPage";
import SetPasswordPage from "./auth/SetPasswordPage";

export default function App() {
  const { user, loading } = useAuth();
  const { pathname } = useLocation();

  // Public: opened from an invite or reset link, signed in or not.
  if (pathname === "/reset-password") return <SetPasswordPage />;

  if (loading) {
    return (
      <div className="grid min-h-full place-items-center bg-page text-hint">
        Loading…
      </div>
    );
  }

  if (!user) return <LoginPage />;

  return (
    <Routes>
      <Route path="/" element={<CompanyHome />} />
      <Route path="/fn/:key" element={<FunctionStream />} />
      <Route path="/project/:id" element={<ProjectView />} />
      <Route path="*" element={<Navigate to="/" replace />} />
    </Routes>
  );
}
