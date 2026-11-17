import client from "../api";
import { toast } from "sonner";
import { downloadFile } from "./downloadFile";

jest.mock("../api", () => ({
  __esModule: true,
  default: { get: jest.fn() },
  formatApiErrorDetail: (detail) => detail || "Request failed",
}));

jest.mock("sonner", () => ({ toast: { error: jest.fn() } }));

describe("downloadFile", () => {
  let createObjectURL;
  let revokeObjectURL;
  let anchorClick;
  let originalCreateObjectURL;
  let originalRevokeObjectURL;

  beforeEach(() => {
    jest.useFakeTimers();
    originalCreateObjectURL = URL.createObjectURL;
    originalRevokeObjectURL = URL.revokeObjectURL;
    createObjectURL = jest.fn().mockReturnValue("blob:test-download");
    revokeObjectURL = jest.fn();
    Object.defineProperty(URL, "createObjectURL", { configurable: true, value: createObjectURL });
    Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: revokeObjectURL });
    anchorClick = jest.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(() => {});
    client.get.mockReset();
    toast.error.mockReset();
  });

  afterEach(() => {
    jest.useRealTimers();
    if (originalCreateObjectURL) {
      Object.defineProperty(URL, "createObjectURL", { configurable: true, value: originalCreateObjectURL });
    } else {
      delete URL.createObjectURL;
    }
    if (originalRevokeObjectURL) {
      Object.defineProperty(URL, "revokeObjectURL", { configurable: true, value: originalRevokeObjectURL });
    } else {
      delete URL.revokeObjectURL;
    }
    anchorClick.mockRestore();
  });

  it("requests a blob with the authenticated client and triggers a named download", async () => {
    client.get.mockResolvedValue({ data: new Blob(["file"]) });

    await downloadFile("/entities/entity-1/export/journal-entries", "journal_entries.pdf", { format: "pdf" });

    expect(client.get).toHaveBeenCalledWith("/entities/entity-1/export/journal-entries", {
      params: { format: "pdf" },
      responseType: "blob",
    });
    expect(anchorClick).toHaveBeenCalledTimes(1);
    expect(createObjectURL).toHaveBeenCalledWith(expect.any(Blob));
    expect(revokeObjectURL).not.toHaveBeenCalled();

    jest.runOnlyPendingTimers();
    expect(revokeObjectURL).toHaveBeenCalledWith("blob:test-download");
  });

  it("shows a readable server error instead of leaving an unhandled fetch error", async () => {
    client.get.mockRejectedValue({
      response: { data: { text: async () => '{"detail":"Export failed"}' } },
    });

    await downloadFile("/entities/entity-1/export/journal-entries", "journal_entries.xlsx");

    expect(toast.error).toHaveBeenCalledWith("Export failed");
    expect(anchorClick).not.toHaveBeenCalled();
  });
});
