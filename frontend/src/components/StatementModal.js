import React, { useEffect, useState } from "react";
import { X, DownloadSimple, PaperPlaneTilt, CircleNotch } from "@phosphor-icons/react";
import { toast } from "sonner";
import client, { formatApiErrorDetail } from "../api";

export function StatementModal({ entityId, contact, onClose }) {
  const [pages, setPages] = useState(null);
  const [error, setError] = useState(null);
  const [to, setTo] = useState(contact.email || "");
  const [sending, setSending] = useState(false);
  const [downloading, setDownloading] = useState(false);
  const base = `/entities/${entityId}/contacts/${contact.id}/statement/pdf`;

  useEffect(() => {
    client.get(base, { params: { preview: true } })
      .then((r) => setPages(r.data))
      .catch((e) => setError(formatApiErrorDetail(e.response?.data?.detail)));
  }, [base]);

  const download = async () => {
    setDownloading(true);
    try {
      const r = await client.get(base, { responseType: "blob" });
      const href = URL.createObjectURL(r.data);
      const a = document.createElement("a");
      a.href = href; a.download = pages?.filename || "Statement.pdf"; a.click();
      setTimeout(() => URL.revokeObjectURL(href), 2000);
    } catch (e) { toast.error("Could not download the statement"); }
    finally { setDownloading(false); }
  };

  const send = async () => {
    setSending(true);
    try {
      const { data } = await client.post(`/entities/${entityId}/contacts/${contact.id}/statement/email`, { to: to || null });
      toast.success(`Statement (${data.invoice_count} invoice${data.invoice_count === 1 ? "" : "s"}) sent to ${data.to}`);
      onClose();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSending(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/50 flex items-center justify-center p-3 sm:p-6" data-testid="statement-modal">
      <div className="bg-white w-full max-w-4xl h-[92vh] flex flex-col border border-[#E4E4E7]">
        <div className="flex items-center justify-between px-5 py-3 border-b border-[#E4E4E7]">
          <div className="min-w-0">
            <div className="font-chivo font-bold text-lg tracking-tight">Statement Preview</div>
            <div className="text-xs text-[#52525B] truncate">{contact.name}</div>
          </div>
          <button onClick={onClose} data-testid="statement-modal-close" className="p-2 hover:bg-[#F4F4F5]"><X size={18} weight="bold" /></button>
        </div>
        <div className="flex-1 bg-[#F4F4F5] min-h-0 overflow-auto">
          {error ? <div className="h-full flex items-center justify-center text-sm text-[#E11D48] p-6 text-center" data-testid="statement-preview-error">{error}</div>
            : pages ? <div className="p-3 sm:p-6 space-y-4" data-testid="statement-preview-pages">{pages.pages.map((src, i) => <img key={i} src={src} alt={`Statement page ${i + 1}`} className="w-full max-w-[720px] mx-auto bg-white shadow-sm border border-[#E4E4E7]" />)}</div>
            : <div className="h-full flex items-center justify-center text-sm text-[#52525B] gap-2"><CircleNotch size={18} className="animate-spin" /> Building statement…</div>}
        </div>
        <div className="flex flex-col sm:flex-row sm:items-center gap-3 px-5 py-3 border-t border-[#E4E4E7]">
          <input value={to} onChange={(e) => setTo(e.target.value)} placeholder="customer@email.com" data-testid="statement-recipient-input" className="flex-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" />
          <div className="flex gap-2">
            <button onClick={download} disabled={!pages || downloading} data-testid="statement-download-btn" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2 border border-[#E4E4E7] hover:bg-[#F4F4F5] transition-colors duration-150 disabled:opacity-40">
              <DownloadSimple size={16} weight="bold" /> {downloading ? "Preparing…" : "Download"}
            </button>
            <button onClick={send} disabled={!pages || !to || sending} data-testid="statement-send-btn" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150 disabled:opacity-40">
              <PaperPlaneTilt size={16} weight="bold" /> {sending ? "Sending…" : "Send Statement"}
            </button>
          </div>
        </div>
      </div>
    </div>
  );
}
