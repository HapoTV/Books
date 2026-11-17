import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { Layout } from "./Layout";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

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
    activeEntity: null,
  }),
}));

jest.mock("./EntitySwitcher", () => ({ EntitySwitcher: () => null }));
jest.mock("../api", () => ({ entityLogoUrl: jest.fn() }));

describe("Layout navigation sections", () => {
  let container;
  let root;

  beforeEach(() => {
    localStorage.clear();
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

  it("restores collapsed sections from local storage", () => {
    localStorage.setItem("hapo_sidebar_collapsed_reports", "true");

    renderLayout();

    const reportsToggle = container.querySelector('[data-testid="nav-section-reports"]');
    const reportsItems = container.querySelector("#nav-section-reports-items");

    expect(reportsToggle.getAttribute("aria-expanded")).toBe("false");
    expect(reportsItems.hidden).toBe(true);
  });
});
