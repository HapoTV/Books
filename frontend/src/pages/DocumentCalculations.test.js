import React, { act } from "react";
import { createRoot } from "react-dom/client";
import InvoiceEditor from "./InvoiceEditor";
import QuoteEditor from "./QuoteEditor";
import client from "../api";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
  useParams: () => ({}),
}), { virtual: true });

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeEntityId: "entity-1",
    activeEntity: { name: "Test Entity", base_currency: "ZAR" },
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    get: jest.fn(),
    post: jest.fn().mockResolvedValue({ data: {} }),
    put: jest.fn().mockResolvedValue({ data: {} }),
  },
  zar: (value) => `R${Number(value || 0).toFixed(2)}`,
  zarPlain: (value) => Number(value || 0).toFixed(2),
  formatApiErrorDetail: () => "Request failed",
}));

jest.mock("sonner", () => ({ toast: { success: jest.fn(), error: jest.fn() } }));

const responseFor = (path) => {
  if (path.endsWith("/contacts")) return { data: [{ id: "customer-1", name: "Customer" }] };
  if (path.endsWith("/products")) return { data: [] };
  if (path.endsWith("/accounts")) {
    return { data: [{ id: "revenue-1", code: "4000", name: "Sales", account_type: "revenue" }] };
  }
  if (path.endsWith("/tax-rates")) {
    return { data: [{ id: "vat-15", name: "VAT 15%", rate_percent: 15 }] };
  }
  throw new Error(`Unexpected request: ${path}`);
};

function setValue(element, value) {
  const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(element), "value").set;
  setter.call(element, value);
  element.dispatchEvent(new Event(element.tagName === "SELECT" ? "change" : "input", { bubbles: true }));
}

describe.each([
  {
    name: "invoice",
    Component: InvoiceEditor,
    selectors: {
      contact: "invoice-contact",
      account: "line-account",
      quantity: "line-qty",
      price: "line-price",
      total: "invoice-total",
      save: "save-draft-button",
    },
    endpoint: "/entities/entity-1/invoices",
  },
  {
    name: "quote",
    Component: QuoteEditor,
    selectors: {
      contact: "quote-contact",
      account: "qline-account",
      quantity: "qline-qty",
      price: "qline-price",
      total: "quote-total",
      save: "save-quote-draft-button",
    },
    endpoint: "/entities/entity-1/quotes",
  },
])("$name calculations", ({ Component, selectors, endpoint }) => {
  let container;
  let root;

  beforeEach(() => {
    client.get.mockImplementation((path) => Promise.resolve(responseFor(path)));
    client.post.mockClear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("calculates and submits line totals from entered quantity and unit price", async () => {
    await act(async () => {
      root.render(<Component />);
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    act(() => {
      setValue(container.querySelector(`[data-testid="${selectors.contact}"]`), "customer-1");
      setValue(container.querySelector(`[data-testid="${selectors.account}"]`), "revenue-1");
      setValue(container.querySelector(`[data-testid="${selectors.quantity}"]`), "2");
      setValue(container.querySelector(`[data-testid="${selectors.price}"]`), "100");
    });

    expect(container.querySelector(`[data-testid="${selectors.total}"]`).textContent).toBe("R230.00");

    await act(async () => {
      container.querySelector(`[data-testid="${selectors.save}"]`).click();
      await Promise.resolve();
    });

    expect(client.post).toHaveBeenCalledWith(endpoint, expect.objectContaining({
      lines: [expect.objectContaining({ quantity: 2, unit_price: 100 })],
    }));
  });
});
