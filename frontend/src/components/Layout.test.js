import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { Layout } from "./Layout";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

let mockActiveEntity = null;
let mockTheme = "light";
let mockSetTheme;

jest.mock("react-router-dom", () => {
  const React = require("react");
  return {
    useNavigate: () => jest.fn(),
    useLocation: () => ({ pathname: "/dashboard" }),
    Link: ({ to, children, ...props }) => React.createElement("a", { href: to, ...props }, children),
  };
}, { virtual: true });

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: { full_name: "Test User", email: "test@example.com" },
    logout: jest.fn(),
    activeEntity: mockActiveEntity,
  }),
}));

jest.mock("next-themes", () => ({
  useTheme: () => ({ resolvedTheme: mockTheme, setTheme: mockSetTheme }),
}));

jest.mock("./EntitySwitcher", () => ({
  ...jest.requireActual("./EntitySwitcher"),
  EntitySwitcher: () => null,
}));
jest.mock("../api", () => ({ entityLogoUrl: jest.fn() }));

describe("Layout navigation sections", () => {
  let container;
  let root;

  beforeEach(() => {
    localStorage.clear();
    mockActiveEntity = null;
    mockTheme = "light";
    mockSetTheme = jest.fn();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    localStorage.clear();
  });

  const renderLayout = () => {
    act(() => {
      root.render(<Layout><div>Dashboard content</div></Layout>);
    });
  };

  it("allows sections to be collapsed and expanded", () => {
    renderLayout();

    const salesToggle = container.querySelector('[data-testid="nav-section-sales"]');
    const salesItems = container.querySelector("#nav-section-sales-items");

    expect(salesToggle.getAttribute("aria-expanded")).toBe("true");
    expect(salesItems.hidden).toBe(false);

    act(() => salesToggle.click());
    expect(salesToggle.getAttribute("aria-expanded")).toBe("false");
    expect(salesItems.hidden).toBe(true);
    expect(localStorage.getItem("hapo_sidebar_collapsed_sales")).toBe("true");

    act(() => salesToggle.click());
    expect(salesToggle.getAttribute("aria-expanded")).toBe("true");
    expect(salesItems.hidden).toBe(false);
    expect(localStorage.getItem("hapo_sidebar_collapsed_sales")).toBe("false");
  });

  it("shows the Books brand and Hapo logo in the top navigation", () => {
    renderLayout();

    const brand = container.querySelector('[data-testid="brand-logo"]');
    expect(brand.textContent).toBe("Books");
    const logo = brand.querySelector("img");
    expect(logo.getAttribute("src")).toBe("/logos/Hapo2-transparent.svg");
    expect(logo.className).toContain("w-20 h-10");
  });

  it("labels the sign-out control for assistive technology", () => {
    renderLayout();

    expect(container.querySelector('[data-testid="logout-button"]').getAttribute("aria-label")).toBe("Sign out");
  });

  it("offers a persistent theme control beside the user identity", () => {
    renderLayout();

    const themeToggle = container.querySelector('[data-testid="theme-toggle"]');
    const user = container.querySelector(".app-topbar__user");
    expect(themeToggle.nextElementSibling).toBe(user);
    expect(themeToggle.getAttribute("aria-label")).toBe("Switch to dark mode");
    expect(themeToggle.getAttribute("aria-pressed")).toBe("false");

    act(() => themeToggle.click());
    expect(mockSetTheme).toHaveBeenCalledWith("dark");

    mockTheme = "dark";
    renderLayout();
    expect(themeToggle.getAttribute("aria-label")).toBe("Switch to light mode");
    expect(themeToggle.getAttribute("aria-pressed")).toBe("true");
  });

  it("shows the active company's logo in the sidebar card", () => {
    mockActiveEntity = {
      id: "electronics",
      name: "Hapo Electronics",
      entity_type: "subsidiary",
      base_currency: "ZAR",
      has_logo: true,
    };

    renderLayout();

    const logo = container.querySelector('[data-testid="active-entity-card"] img');
    expect(logo.getAttribute("src")).toBe("/logos/electonics.svg");
    expect(logo.parentElement.style.width).toBe("56px");
    expect(logo.parentElement.style.height).toBe("56px");
    expect(logo.parentElement.className).not.toContain("border");
    expect(logo.parentElement.parentElement.className).not.toContain("border");
  });

  it("uses a smaller wrapping label for the selected project name", () => {
    mockActiveEntity = {
      id: "payment",
      name: "Hapo Payment Solutions",
      entity_type: "subsidiary",
      base_currency: "ZAR",
      has_logo: true,
    };

    renderLayout();

    const entityName = container.querySelector('[data-testid="active-entity-card"] .font-chivo');
    expect(entityName.textContent).toBe("Hapo Payment Solutions");
    expect(entityName.className).toContain("text-xs");
    expect(entityName.className).toContain("break-words");
    expect(entityName.className).not.toContain("truncate");
  });

  it("restores collapsed sections from local storage", () => {
    localStorage.setItem("hapo_sidebar_collapsed_reports", "true");

    renderLayout();

    const reportsToggle = container.querySelector('[data-testid="nav-section-reports"]');
    const reportsItems = container.querySelector("#nav-section-reports-items");

    expect(reportsToggle.getAttribute("aria-expanded")).toBe("false");
    expect(reportsItems.hidden).toBe(true);
  });

  it("persists the compact sidebar state", () => {
    renderLayout();

    const collapseToggle = container.querySelector('[data-testid="sidebar-collapse-toggle"]');
    const sidebar = container.querySelector('[data-testid="app-sidebar"]');

    act(() => collapseToggle.click());

    expect(collapseToggle.getAttribute("aria-expanded")).toBe("false");
    expect(sidebar.className).toContain("is-collapsed");
    expect(localStorage.getItem("hapo_sidebar_collapsed")).toBe("true");
  });

  it("opens and closes the mobile navigation", () => {
    renderLayout();

    const openToggle = container.querySelector('[data-testid="mobile-sidebar-toggle"]');
    const sidebar = container.querySelector('[data-testid="app-sidebar"]');

    act(() => openToggle.click());
    expect(openToggle.getAttribute("aria-expanded")).toBe("true");
    expect(sidebar.className).toContain("is-open");
    expect(container.querySelector('[data-testid="mobile-sidebar-backdrop"]')).not.toBeNull();

    act(() => {
      window.dispatchEvent(new KeyboardEvent("keydown", { key: "Escape", bubbles: true }));
    });
    expect(container.querySelector('[data-testid="app-sidebar"]').className).not.toContain("is-open");

    act(() => openToggle.click());
    act(() => container.querySelector('[data-testid="mobile-sidebar-close"]').click());
    expect(container.querySelector('[data-testid="app-sidebar"]').className).not.toContain("is-open");
  });
});
