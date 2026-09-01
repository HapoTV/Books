import React from "react";
import { useAuth } from "../context/AuthContext";
import { EntitySwitcher } from "./EntitySwitcher";
import { useNavigate, useLocation, Link } from "react-router-dom";
import { entityLogoUrl } from "../api";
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
  ReceiptX,
  Scales,
  TrendUp,
  ClockCounterClockwise,
  Bank,
  ImageSquare,
  ArrowsDownUp,
  ArrowsClockwise,
  Percent,
  FileText,
  Cube,
  Target,
  Package,
  Coins,
  Tag,
  Briefcase,
  ClipboardText,
  ShoppingCart,
  UploadSimple,
  Trash,
} from "@phosphor-icons/react";

const NAV_SECTIONS = [
  { label: null, items: [{ to: "/dashboard", label: "Dashboard", icon: SquaresFour }] },
  { label: "Sales", items: [
    { to: "/contacts", label: "Contacts", icon: AddressBook },
    { to: "/products", label: "Products & Services", icon: Tag },
    { to: "/quotes", label: "Quotes", icon: FileText },
    { to: "/sales-orders", label: "Sales Orders", icon: ClipboardText },
    { to: "/invoices", label: "Invoices", icon: Receipt },
    { to: "/recurring-invoices", label: "Recurring", icon: ArrowsClockwise },
  ] },
  { label: "Purchases", items: [
    { to: "/purchase-orders", label: "Purchase Orders", icon: ShoppingCart },
    { to: "/bills", label: "Bills", icon: ReceiptX },
    { to: "/recurring-bills", label: "Recurring Bills", icon: ArrowsClockwise },
  ] },
  { label: "Projects", items: [
    { to: "/projects", label: "Projects", icon: Briefcase },
  ] },
  { label: "Assets", items: [
    { to: "/fixed-assets", label: "Fixed Assets", icon: Cube },
    { to: "/inventory", label: "Inventory", icon: Package },
  ] },
  { label: "Banking", items: [
    { to: "/banking", label: "Bank & Reconcile", icon: Bank },
  ] },
  { label: "Ledger", items: [
    { to: "/accounts", label: "Chart of Accounts", icon: ListBullets },
    { to: "/journals", label: "Journal Entries", icon: BookOpen },
    { to: "/opening-balances", label: "Opening Balances", icon: UploadSimple },
  ] },
  { label: "Reports", items: [
    { to: "/trial-balance", label: "Trial Balance", icon: ChartPieSlice },
    { to: "/profit-loss", label: "Profit & Loss", icon: TrendUp },
    { to: "/balance-sheet", label: "Balance Sheet", icon: Scales },
    { to: "/cash-flow", label: "Cash Flow", icon: ArrowsDownUp },
    { to: "/vat-report", label: "VAT Summary", icon: Percent },
    { to: "/budget", label: "Budget vs Actual", icon: Target },
    { to: "/asset-disposals", label: "Asset Disposals", icon: Coins },
    { to: "/reorder-report", label: "Reorder Report", icon: Package },
    { to: "/aged-receivables", label: "Aged Receivables", icon: ClockCounterClockwise },
    { to: "/aged-payables", label: "Aged Payables", icon: ClockCounterClockwise },
  ] },
  { label: "Admin", items: [
    { to: "/audit-trail", label: "Audit Trail", icon: ClockCounterClockwise },
    { to: "/settings", label: "Company Branding", icon: ImageSquare },
    { to: "/team", label: "Team & Access", icon: UsersThree },
    { to: "/reset-data", label: "Reset Data", icon: Trash },
  ] },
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
            <div className="w-8 h-8 flex items-center justify-center" style={{ background: "var(--brand)" }}>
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
        <aside className="w-56 shrink-0 min-h-[calc(100vh-4rem)] bg-white border-r border-[#E4E4E7] py-6 hidden md:block overflow-y-auto">
          <nav className="flex flex-col gap-0.5 px-3">
            {NAV_SECTIONS.map((section, si) => (
              <div key={si} className={si > 0 ? "mt-4" : ""}>
                {section.label && (
                  <div className="px-3 pb-1 text-[10px] uppercase tracking-widest text-[#A1A1AA] font-semibold">{section.label}</div>
                )}
                {section.items.map((n) => {
                  const active = location.pathname === n.to || location.pathname.startsWith(n.to + "/");
                  const Icon = n.icon;
                  return (
                    <Link
                      key={n.to}
                      to={n.to}
                      data-testid={`nav-${n.label.toLowerCase().replace(/ & /g, "-").replace(/ /g, "-")}`}
                      className={`flex items-center gap-3 px-3 py-2 text-sm font-medium transition-colors duration-150 border-l-2 ${
                        active
                          ? "bg-[#F4F4F5] border-[#002FA7] text-[#002FA7]"
                          : "border-transparent text-[#52525B] hover:bg-[#F8F9FA]"
                      }`}
                    >
                      <Icon size={17} weight={active ? "fill" : "regular"} />
                      {n.label}
                    </Link>
                  );
                })}
              </div>
            ))}
            {activeEntity?.entity_type === "holding" && (
              <div className="mt-4">
                <div className="px-3 pb-1 text-[10px] uppercase tracking-widest text-[#002FA7] font-semibold">Group</div>
                <Link
                  to="/consolidation"
                  data-testid="nav-consolidation"
                  className={`flex items-center gap-3 px-3 py-2 text-sm font-medium transition-colors duration-150 border-l-2 ${
                    location.pathname.startsWith("/consolidation")
                      ? "bg-[#EEF2FF] border-[#002FA7] text-[#002FA7]"
                      : "border-transparent text-[#002FA7] hover:bg-[#F8F9FA]"
                  }`}
                >
                  <Bank size={17} weight="fill" />
                  Consolidation
                </Link>
              </div>
            )}
          </nav>
          {activeEntity && (
            <Link to="/settings" className="mt-8 mx-3 p-3 border border-[#E4E4E7] bg-[#F8F9FA] hover:border-[#002FA7] transition-colors duration-150 flex items-center gap-3" data-testid="active-entity-card">
              <div className="w-10 h-10 shrink-0 border border-[#E4E4E7] bg-white flex items-center justify-center overflow-hidden">
                {activeEntity.has_logo
                  ? <img src={entityLogoUrl(activeEntity.id, activeEntity.logo_version)} alt="" className="w-full h-full object-contain" />
                  : (activeEntity.entity_type === "holding" ? <Bank size={18} weight="bold" className="text-[#002FA7]" /> : <Buildings size={18} weight="bold" className="text-[#A1A1AA]" />)}
              </div>
              <div className="min-w-0">
                <div className="text-[10px] uppercase tracking-wider text-[#A1A1AA] font-semibold">Active Entity</div>
                <div className="text-sm font-chivo font-bold leading-tight truncate">{activeEntity.name}</div>
                <div className="text-xs text-[#52525B]">
                  {activeEntity.base_currency} · {activeEntity.entity_type === "holding" ? "Holding" : "Subsidiary"}
                </div>
              </div>
            </Link>
          )}
        </aside>

        <main className="flex-1 min-w-0">
          <div className="h-1" style={{ background: "var(--brand)" }} data-testid="brand-accent-bar" />
          {children}
        </main>
      </div>
    </div>
  );
}
