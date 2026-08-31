import React from "react";
import { useAuth } from "../context/AuthContext";
import { EntitySwitcher } from "./EntitySwitcher";
import { useNavigate, useLocation, Link } from "react-router-dom";
import {
  SquaresFour,
  ListBullets,
  BookOpen,
  SignOut,
  Buildings,
  UsersThree,
  Receipt,
  AddressBook,
  ChartPieSlice,
} from "@phosphor-icons/react";

const NAV = [
  { to: "/dashboard", label: "Dashboard", icon: SquaresFour },
  { to: "/contacts", label: "Contacts", icon: AddressBook },
  { to: "/invoices", label: "Invoices", icon: Receipt },
  { to: "/accounts", label: "Chart of Accounts", icon: ListBullets },
  { to: "/journals", label: "Journal Entries", icon: BookOpen },
  { to: "/trial-balance", label: "Trial Balance", icon: ChartPieSlice },
  { to: "/team", label: "Team & Access", icon: UsersThree },
];

export function Layout({ children }) {
  const { user, logout, activeEntity } = useAuth();
  const navigate = useNavigate();
  const location = useLocation();

  const initials = (user?.full_name || user?.email || "U")
    .split(" ")
    .map((s) => s[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <div className="min-h-screen bg-[#F4F4F5]">
      {/* Top nav */}
      <header className="sticky top-0 z-40 bg-white border-b border-[#E4E4E7]">
        <div className="flex items-center h-16 px-6 gap-6">
          <Link to="/dashboard" className="flex items-center gap-2 shrink-0" data-testid="brand-logo">
            <div className="w-8 h-8 bg-[#002FA7] flex items-center justify-center">
              <Buildings size={20} weight="bold" color="#fff" />
            </div>
            <span className="font-chivo font-black text-lg tracking-tighter">HAPO</span>
          </Link>

          <div className="flex-1 flex justify-center">
            <EntitySwitcher />
          </div>

          <div className="flex items-center gap-3 shrink-0">
            <div className="text-right hidden sm:block">
              <div className="text-sm font-semibold leading-tight">{user?.full_name || "User"}</div>
              <div className="text-xs text-[#A1A1AA] leading-tight">{user?.email}</div>
            </div>
            <div className="w-9 h-9 bg-[#09090B] text-white flex items-center justify-center text-xs font-bold">
              {initials}
            </div>
            <button
              onClick={async () => {
                await logout();
                navigate("/login");
              }}
              className="p-2 hover:bg-[#F4F4F5] transition-colors duration-150 border border-transparent hover:border-[#E4E4E7]"
              data-testid="logout-button"
              title="Sign out"
            >
              <SignOut size={18} weight="bold" />
            </button>
          </div>
        </div>
      </header>

      <div className="flex">
        {/* Sidebar */}
        <aside className="w-56 shrink-0 min-h-[calc(100vh-4rem)] bg-white border-r border-[#E4E4E7] py-6 hidden md:block">
          <nav className="flex flex-col gap-1 px-3">
            {NAV.map((n) => {
              const active = location.pathname.startsWith(n.to);
              const Icon = n.icon;
              return (
                <Link
                  key={n.to}
                  to={n.to}
                  data-testid={`nav-${n.label.toLowerCase().replace(/ /g, "-")}`}
                  className={`flex items-center gap-3 px-3 py-2.5 text-sm font-medium transition-colors duration-150 border-l-2 ${
                    active
                      ? "bg-[#F4F4F5] border-[#002FA7] text-[#002FA7]"
                      : "border-transparent text-[#52525B] hover:bg-[#F8F9FA]"
                  }`}
                >
                  <Icon size={18} weight={active ? "fill" : "regular"} />
                  {n.label}
                </Link>
              );
            })}
          </nav>
          {activeEntity && (
            <div className="mt-8 mx-3 p-3 border border-[#E4E4E7] bg-[#F8F9FA]">
              <div className="text-[10px] uppercase tracking-wider text-[#A1A1AA] font-semibold">Active Entity</div>
              <div className="text-sm font-chivo font-bold mt-1 leading-tight">{activeEntity.name}</div>
              <div className="text-xs text-[#52525B] mt-1">
                {activeEntity.base_currency} · {activeEntity.entity_type === "holding" ? "Holding" : "Subsidiary"}
              </div>
            </div>
          )}
        </aside>

        <main className="flex-1 min-w-0">{children}</main>
      </div>
    </div>
  );
}
