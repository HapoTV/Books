import React from "react";
import { useAuth } from "../context/AuthContext";
import { EntityMark, EntitySwitcher } from "./EntitySwitcher";
import { useNavigate, useLocation, Link } from "react-router-dom";
import {
  SquaresFour,
  ListBullets,
  BookOpen,
  SignOut,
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
  CaretDown,
  CaretDoubleLeft,
  CaretDoubleRight,
  List,
  X,
  Sun,
  Moon,
} from "@phosphor-icons/react";
import { useTheme } from "next-themes";
import { toast } from "sonner";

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

const GROUP_SECTION = {
  label: "Group",
  accent: true,
  items: [{ to: "/consolidation", label: "Consolidation", icon: Bank }],
};

const sectionStorageKey = (label) => `hapo_sidebar_collapsed_${label.toLowerCase()}`;

function getCollapsedSections() {
  return [...NAV_SECTIONS, GROUP_SECTION].reduce((collapsed, section) => {
    if (section.label) {
      collapsed[section.label] = localStorage.getItem(sectionStorageKey(section.label)) === "true";
    }
    return collapsed;
  }, {});
}

export function Layout({ children }) {
  const { user, logout, activeEntity } = useAuth();
  const { resolvedTheme, setTheme } = useTheme();
  const isDark = resolvedTheme === "dark";
  const navigate = useNavigate();
  const location = useLocation();
  const [collapsedSections, setCollapsedSections] = React.useState(getCollapsedSections);
  const [sidebarCollapsed, setSidebarCollapsed] = React.useState(
    () => localStorage.getItem("hapo_sidebar_collapsed") === "true"
  );
  const [mobileSidebarOpen, setMobileSidebarOpen] = React.useState(false);
  const sidebarRef = React.useRef(null);
  const mobileMenuToggleRef = React.useRef(null);

  React.useEffect(() => {
    setMobileSidebarOpen(false);
  }, [location.pathname]);

  React.useEffect(() => {
    if (!mobileSidebarOpen) {
      if (sidebarRef.current?.contains(document.activeElement)) {
        mobileMenuToggleRef.current?.focus();
      }
      return undefined;
    }

    const focusableElements = () => Array.from(
      sidebarRef.current?.querySelectorAll('a[href], button:not([disabled])') || []
    );
    const firstFocusable = focusableElements()[0];
    firstFocusable?.focus();

    const handleKeyDown = (event) => {
      if (event.key === "Escape") {
        setMobileSidebarOpen(false);
        return;
      }
      if (event.key !== "Tab") return;

      const elements = focusableElements();
      if (elements.length === 0) return;
      const first = elements[0];
      const last = elements[elements.length - 1];
      if (event.shiftKey && (document.activeElement === first || !sidebarRef.current?.contains(document.activeElement))) {
        event.preventDefault();
        last.focus();
      } else if (!event.shiftKey && (document.activeElement === last || !sidebarRef.current?.contains(document.activeElement))) {
        event.preventDefault();
        first.focus();
      }
    };

    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [mobileSidebarOpen]);

  const toggleSection = (label) => {
    const collapsed = !collapsedSections[label];
    localStorage.setItem(sectionStorageKey(label), String(collapsed));
    setCollapsedSections((current) => ({ ...current, [label]: collapsed }));
  };
  const toggleSidebar = () => {
    setSidebarCollapsed((current) => {
      const collapsed = !current;
      localStorage.setItem("hapo_sidebar_collapsed", String(collapsed));
      return collapsed;
    });
  };
  const companySections = activeEntity?.entity_type === "holding"
    ? [...NAV_SECTIONS, GROUP_SECTION]
    : NAV_SECTIONS;
  const navSections = companySections
    .map((section) => section.label === "Admin" && !user?.is_super_admin
      ? { ...section, items: section.items.filter((item) => item.to !== "/team") }
      : section)
    .filter((section) => section.items.length > 0);

  const initials = (user?.full_name || user?.email || "U")
    .split(" ")
    .map((s) => s[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();

  return (
    <div className="app-shell">
      {mobileSidebarOpen && (
        <button
          type="button"
          className="app-sidebar-backdrop"
          onClick={() => setMobileSidebarOpen(false)}
          aria-label="Close navigation"
          data-testid="mobile-sidebar-backdrop"
        />
      )}

      <aside
        ref={sidebarRef}
        id="primary-navigation"
        className={`app-sidebar${sidebarCollapsed ? " is-collapsed" : ""}${mobileSidebarOpen ? " is-open" : ""}`}
        role={mobileSidebarOpen ? "dialog" : undefined}
        aria-modal={mobileSidebarOpen ? "true" : undefined}
        aria-label={mobileSidebarOpen ? "Application navigation" : undefined}
        data-testid="app-sidebar"
      >
        <div className="app-sidebar__brand">
          <Link to="/dashboard" onClick={() => setMobileSidebarOpen(false)} className="app-sidebar__brand-link" data-testid="brand-logo">
            <img src="/logos/Hapo2-transparent.svg" alt="" className="w-20 h-10 shrink-0 object-contain" />
            <span className="app-sidebar__brand-name font-chivo font-black">Books</span>
          </Link>
          <button
            type="button"
            className="app-sidebar__collapse"
            onClick={toggleSidebar}
            aria-label={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            aria-expanded={!sidebarCollapsed}
            title={sidebarCollapsed ? "Expand sidebar" : "Collapse sidebar"}
            data-testid="sidebar-collapse-toggle"
          >
            {sidebarCollapsed
              ? <CaretDoubleRight size={18} weight="bold" />
              : <CaretDoubleLeft size={18} weight="bold" />}
          </button>
          <button
            type="button"
            className="app-sidebar__mobile-close"
            onClick={() => setMobileSidebarOpen(false)}
            aria-label="Close navigation"
            data-testid="mobile-sidebar-close"
          >
            <X size={20} weight="bold" />
          </button>
        </div>

        <nav className="app-sidebar__nav" aria-label="Main navigation">
          {navSections.map((section, si) => {
            const isCollapsed = Boolean(collapsedSections[section.label]);
            const sectionId = `nav-section-${section.label?.toLowerCase() || "dashboard"}`;
            return (
              <div key={section.label || "dashboard"} className={`app-nav-section${si > 0 ? " has-spacing" : ""}`}>
                {section.label && (
                  <button
                    type="button"
                    data-testid={`nav-section-${section.label.toLowerCase()}`}
                    aria-label={`Toggle ${section.label} navigation`}
                    aria-expanded={!isCollapsed}
                    aria-controls={`${sectionId}-items`}
                    onClick={() => toggleSection(section.label)}
                    className={`app-nav-section__toggle${section.accent ? " is-accent" : ""}`}
                  >
                    <span>{section.label}</span>
                    <CaretDown
                      size={14}
                      weight="bold"
                      className={`app-nav-section__caret${isCollapsed ? " is-collapsed" : ""}`}
                    />
                  </button>
                )}
                <div
                  id={`${sectionId}-items`}
                  className="app-nav-section__items"
                  hidden={isCollapsed && !sidebarCollapsed}
                >
                  {section.items.map((n) => {
                    const active = location.pathname === n.to || location.pathname.startsWith(n.to + "/");
                    const Icon = n.icon;
                    return (
                      <Link
                        key={n.to}
                        to={n.to}
                        onClick={() => setMobileSidebarOpen(false)}
                        aria-label={n.label}
                        title={sidebarCollapsed ? n.label : undefined}
                        data-testid={`nav-${n.label.toLowerCase().replace(/ & /g, "-").replace(/ /g, "-")}`}
                        className={`app-nav-link${active ? " is-active" : ""}${section.accent ? " is-accent" : ""}`}
                      >
                        <Icon size={19} weight={section.accent || active ? "fill" : "regular"} />
                        <span className="app-nav-link__label">{n.label}</span>
                      </Link>
                    );
                  })}
                </div>
              </div>
            );
          })}
        </nav>

        <div className="app-sidebar__footer">
          {activeEntity && (
            <Link
              to="/settings"
              onClick={() => setMobileSidebarOpen(false)}
              title={sidebarCollapsed ? activeEntity.name : undefined}
              className="app-entity-card"
              data-testid="active-entity-card"
            >
              <div className="app-entity-card__mark">
                <EntityMark entity={activeEntity} size={sidebarCollapsed ? 38 : 56} compact />
              </div>
              <div className="app-entity-card__details">
                <div className="app-entity-card__eyebrow">Active Entity</div>
                <div className="app-entity-card__name font-chivo text-xs break-words">{activeEntity.name}</div>
                <div className="app-entity-card__meta">
                  {activeEntity.base_currency} · {activeEntity.entity_type === "holding" ? "Holding" : "Subsidiary"}
                </div>
              </div>
            </Link>
          )}
          <div className="app-sidebar__profile" title={user?.email || undefined}>
            <div className="app-avatar" aria-hidden="true">{initials}</div>
            <div className="app-sidebar__profile-details">
              <div className="app-sidebar__profile-name">{user?.full_name || "User"}</div>
              <div className="app-sidebar__profile-email">{user?.email}</div>
            </div>
          </div>
        </div>
      </aside>

      <div className="app-workspace">
        <header className="app-topbar">
          <button
            ref={mobileMenuToggleRef}
            type="button"
            className="app-mobile-menu"
            onClick={() => setMobileSidebarOpen(true)}
            aria-label="Open navigation"
            aria-expanded={mobileSidebarOpen}
            aria-controls="primary-navigation"
            data-testid="mobile-sidebar-toggle"
          >
            <List size={21} weight="bold" />
          </button>
          <div className="app-topbar__entity">
            <EntitySwitcher />
          </div>
          <div className="app-topbar__account">
            <button
              type="button"
              onClick={() => setTheme(isDark ? "light" : "dark")}
              className="app-theme-toggle"
              data-testid="theme-toggle"
              title={`Switch to ${isDark ? "light" : "dark"} mode`}
              aria-label={`Switch to ${isDark ? "light" : "dark"} mode`}
              aria-pressed={isDark}
            >
              {isDark
                ? <Sun size={19} weight="bold" aria-hidden="true" />
                : <Moon size={19} weight="bold" aria-hidden="true" />}
            </button>
            <div className="app-topbar__user">
              <div className="app-topbar__user-name">{user?.full_name || "User"}</div>
              <div className="app-topbar__user-email">{user?.email}</div>
            </div>
            <div className="app-avatar app-avatar--top" aria-hidden="true">{initials}</div>
            <button
              onClick={async () => {
                try {
                  await logout();
                } catch {
                  toast.error("Signed out here, but the server could not revoke your session. Check your connection and sign out again.");
                } finally {
                  navigate("/login", { replace: true });
                }
              }}
              className="app-sign-out"
              data-testid="logout-button"
              title="Sign out"
              aria-label="Sign out"
            >
              <SignOut size={18} weight="bold" />
            </button>
          </div>
        </header>

        <main className="app-main">
          <div className="app-brand-accent" style={{ background: "var(--brand)" }} data-testid="brand-accent-bar" />
          {children}
        </main>
      </div>
    </div>
  );
}
