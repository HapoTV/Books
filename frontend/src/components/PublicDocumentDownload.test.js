import { downloadPublicDocument, publicDocumentUrl } from "./PublicDocumentDownload";

jest.mock("react-router-dom", () => ({
  useParams: () => ({}),
}));

jest.mock("../api", () => ({
  API: "https://hapo-books-staging.example.run.app/api",
}));

describe("publicDocumentUrl", () => {
  it("sends a valid document token directly to the backend PDF endpoint", () => {
    const token = "a".repeat(64);

    expect(publicDocumentUrl(token)).toBe(
      `https://hapo-books-staging.example.run.app/api/public/documents/${token}`
    );
  });

  it("rejects malformed tokens rather than building a redirect URL", () => {
    expect(publicDocumentUrl("not-a-document-token")).toBeNull();
    expect(publicDocumentUrl("a".repeat(64) + "/dashboard")).toBeNull();
  });
});

describe("downloadPublicDocument", () => {
  let click;
  let createObjectURL;

  beforeEach(() => {
    click = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function () {
      expect(this.download).toBe("INV-001.pdf");
    });
    createObjectURL = jest.fn(() => "blob:invoice-pdf");
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: jest.fn() });
  });

  afterEach(() => {
    click.mockRestore();
  });

  it("fetches the PDF without credentials and triggers a named file download", async () => {
    const fetchDocument = jest.fn().mockResolvedValue({
      ok: true,
      status: 200,
      headers: {
        get: (name) => {
          if (name === "content-type") return "application/pdf";
          if (name === "content-disposition") return 'attachment; filename="INV-001.pdf"';
          return null;
        },
      },
      blob: async () => new Blob(["pdf"], { type: "application/pdf" }),
    });

    await downloadPublicDocument("a".repeat(64), fetchDocument);

    expect(fetchDocument).toHaveBeenCalledWith(
      "https://hapo-books-staging.example.run.app/api/public/documents/" + "a".repeat(64),
      { credentials: "omit", headers: { Accept: "application/pdf" } }
    );
    expect(createObjectURL).toHaveBeenCalledTimes(1);
    expect(click).toHaveBeenCalledTimes(1);
  });

  it("shows a clear error for expired download links", async () => {
    const fetchDocument = jest.fn().mockResolvedValue({
      ok: false,
      status: 410,
      headers: { get: () => "application/json" },
    });

    await expect(downloadPublicDocument("a".repeat(64), fetchDocument)).rejects.toThrow(
      "This document link has expired."
    );
    expect(click).not.toHaveBeenCalled();
  });
});
