import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Banking from "./Banking";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mockGet = jest.fn();

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeEntityId: "entity-1",
    activeEntity: { id: "entity-1", name: "Hapo Electronics", role: "admin" },
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    get: (...args) => mockGet(...args),
    post: jest.fn(),
    delete: jest.fn(),
  },
  zar: (value) => `R${value}`,
  formatApiErrorDetail: (detail) => detail || "Something went wrong.",
}));

describe("bank account loading state", () => {
  let container;
  let root;

  beforeEach(() => {
    mockGet.mockReset().mockImplementation(() => new Promise(() => {}));
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("does not show the empty state before bank accounts finish loading", () => {
    act(() => root.render(<Banking />));

    expect(container.querySelector('[data-testid="bank-accounts-loading"]')).not.toBeNull();
    expect(container.textContent).not.toContain("No bank accounts yet.");
    expect(container.textContent).toContain("Loading accounts");
  });
});
