import { useState } from "react";
import { Navigate } from "react-router-dom";
import { useAuth } from "../context/AuthContext";

export function Loading() {
  return (
    <div className="min-h-screen flex items-center justify-center bg-[#F4F4F5]">
      <div className="font-chivo font-black text-2xl tracking-tighter text-[#A1A1AA]">HAPO…</div>
    </div>
  );
}

export function PublicOnly({ children }) {
  const { user } = useAuth();
  const [acceptingInvite] = useState(
    () => new URLSearchParams(window.location.hash.slice(1)).has("invite")
  );
  if (user === null) return <Loading />;
  if (user && !acceptingInvite) return <Navigate to="/dashboard" replace />;
  return children;
}

export function InviteLanding({ children }) {
  const [acceptingInvite] = useState(
    () => new URLSearchParams(window.location.hash.slice(1)).has("invite")
  );
  if (!acceptingInvite) return <Navigate to="/dashboard" replace />;
  return children;
}
