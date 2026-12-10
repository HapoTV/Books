import { publicDocumentUrl } from "./PublicDocumentDownload";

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
