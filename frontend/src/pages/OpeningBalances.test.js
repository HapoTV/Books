import React, { act } from "react";
import { createRoot } from "react-dom/client";
import OpeningBalances from "./OpeningBalances";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mockGet = jest.fn();
const mockPost = jest.fn();

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeEntityId: "entity-1",
    activeEntity: { id: "entity-1", name: "Hapo Electronics", role: "owner" },
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    get: (...args) => mockGet(...args),
    post: (...args) => mockPost(...args),
  },
  zar: (value) => `R${value}`,
  formatApiErrorDetail: (detail) => detail || "Something went wrong.",
}));

describe("opening balance posting guard", () => {
  let container;
  let root;

  beforeEach(() => {
    mockGet.mockImplementation((url) => {
      if (url.endsWith("/accounts")) {
        return Promise.resolve({ data: [{ id: "cash", code: "1000", name: "Bank" }] });
      }
      return Promise.resolve({ data: {} });
    });
    mockPost.mockReset();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("disables posting until a non-zero account balance is entered", async () => {
    await act(async () => {
      root.render(<OpeningBalances />);
      await Promise.resolve();
    });

    act(() => container.querySelector('[data-testid="ob-add-row"]').click());

    const saveButton = container.querySelector('[data-testid="ob-save"]');
    expect(saveButton.disabled).toBe(true);
    expect(container.querySelector('[data-testid="ob-save-hint"]').textContent)
      .toContain("non-zero balance");
    expect(mockPost).not.toHaveBeenCalled();
  });
});
