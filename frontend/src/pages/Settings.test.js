import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Settings from "./Settings";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mockEntities = [
  {
    id: "holding",
    name: "Hapo Group",
    role: "owner",
    entity_type: "holding",
    base_currency: "ZAR",
    has_logo: false,
    auto_reminders: false,
    auto_statements: false,
  },
  {
    id: "electronics",
    name: "Hapo Electronics",
    role: "admin",
    entity_type: "subsidiary",
    base_currency: "ZAR",
    has_logo: true,
    logo_version: "v1",
    brand_color: "#002FA7",
  },
];
const mockLoadEntities = jest.fn();
const mockGet = jest.fn();

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    entities: mockEntities,
    activeEntity: mockEntities[0],
    activeEntityId: mockEntities[0].id,
    loadEntities: mockLoadEntities,
    user: { email: "owner@example.com" },
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    get: (...args) => mockGet(...args),
    post: jest.fn(),
    put: jest.fn(),
    delete: jest.fn(),
  },
  entityLogoUrl: (entityId) => `/uploaded/${entityId}.svg`,
  formatApiErrorDetail: (detail) => detail,
}));

describe("company branding settings", () => {
  let container;
  let root;

  beforeEach(() => {
    mockLoadEntities.mockReset();
    mockGet.mockReset().mockResolvedValue({ data: { enabled: false } });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("replaces a failed entity logo with a fallback and accurate status", async () => {
    await act(async () => {
      root.render(<Settings />);
      await Promise.resolve();
    });

    const card = Array.from(container.querySelectorAll('[data-testid="entity-logo-card"]'))
      .find((entityCard) => entityCard.textContent.includes("Hapo Electronics"));
    const logo = card.querySelector('[data-testid="entity-logo-image"]');
    expect(logo.getAttribute("src")).toBe("/uploaded/electronics.svg");

    act(() => logo.dispatchEvent(new Event("error")));

    expect(card.querySelector('[data-testid="entity-logo-image"]')).toBeNull();
    expect(card.querySelector("svg")).not.toBeNull();
    expect(card.textContent).toContain("Logo unavailable");
  });
});
