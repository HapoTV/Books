import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Journals from "./Journals";
import client from "../api";
import { downloadFile } from "../lib/downloadFile";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    activeEntityId: "entity-1",
    activeEntity: { name: "Test Entity", role: "viewer" },
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
  zar: (value) => `R${Number(value || 0).toFixed(2)}`,
}));

jest.mock("react-router-dom", () => ({
  Link: ({ to, children }) => <a href={to}>{children}</a>,
  useNavigate: () => jest.fn(),
}), { virtual: true });

jest.mock("../lib/downloadFile", () => ({ downloadFile: jest.fn() }));

describe("journal exports", () => {
  let container;
  let root;

  beforeEach(() => {
    client.get.mockResolvedValue({ data: [] });
    downloadFile.mockClear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("requests downloadable PDF and Excel files through the shared downloader", async () => {
    await act(async () => {
      root.render(<Journals />);
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    act(() => {
      container.querySelector('[data-testid="export-journals-pdf"]').click();
      container.querySelector('[data-testid="export-journals-excel"]').click();
    });

    expect(downloadFile).toHaveBeenNthCalledWith(
      1,
      "/entities/entity-1/export/journal-entries",
      "journal_entries.pdf",
      { format: "pdf" }
    );
    expect(downloadFile).toHaveBeenNthCalledWith(
      2,
      "/entities/entity-1/export/journal-entries",
      "journal_entries.xlsx",
      { format: "excel" }
    );
  });
});
