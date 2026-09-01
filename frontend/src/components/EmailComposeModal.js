import React, { useState } from "react";
import client, { formatApiErrorDetail } from "../api";
import { PaperPlaneTilt } from "@phosphor-icons/react";
import { toast } from "sonner";

// kind: 'invoice' | 'quote' | 'reminder'
export function EmailComposeModal({ entityId, doc, kind, onClose, onSent }) {
  const number = doc.invoice_number || doc.quote_number;
  const isReminder = kind === "reminder";
  const defaults = {
    invoice: `Hi,\n\nYour invoice ${number} is ready — use the download button in the email to view it. Payment is due by ${doc.due_date}.\n\nThank you for your business.`,
    quote: `Hi,\n\nYour quote ${number} is ready for review — use the download button in the email to view it. This quote is valid until ${doc.expiry_date || doc.due_date}.\n\nWe look forward to working with you.`,
    reminder: `Hi,\n\nThis is a friendly reminder that invoice ${number} is now due (or overdue). Use the download button in the email to view your copy.\n\nPlease arrange payment at your earliest convenience. Thank you.`,
  };
  const [to, setTo] = useState("");
  const [message, setMessage] = useState(defaults[kind]);
  const [sending, setSending] = useState(false);

  const endpoint = isReminder
    ? `/entities/${entityId}/invoices/${doc.id}/reminder`
    : kind === "quote"
    ? `/entities/${entityId}/quotes/${doc.id}/email`
    : `/entities/${entityId}/invoices/${doc.id}/email`;

  const send = async () => {
    const t = to.trim();
    if (t && !/^[^\s@]+@[^\s@]+\.[^\s@]+$/.test(t)) return toast.error("Enter a valid email address");
    setSending(true);
    try {
      const { data } = await client.post(endpoint, { to: t || null, message });
      toast.success(`Emailed ${number} to ${data.to}`);
      onSent && onSent();
      onClose();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSending(false); }
  };

  const title = isReminder ? `Payment Reminder — ${number}` : `Email ${kind === "quote" ? "Quote" : "Invoice"} — ${number}`;

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg fade-up relative z-10" onClick={(e) => e.stopPropagation()} data-testid="email-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">{title}</h3><p className="text-xs text-[#52525B] mt-1">A secure PDF download button is included in the email.</p></div>
        <div className="p-6 space-y-4">
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Recipient</label>
            <input data-testid="email-to" type="email" value={to} onChange={(e) => setTo(e.target.value)} placeholder="Leave blank to use the contact's email on file" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </div>
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Message (editable)</label>
            <textarea data-testid="email-message" value={message} onChange={(e) => setMessage(e.target.value)} rows={6} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={send} disabled={sending} data-testid="email-send" className="flex items-center gap-2 px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50"><PaperPlaneTilt size={15} weight="bold" /> {sending ? "Sending…" : "Send Email"}</button>
        </div>
      </div>
    </div>
  );
}
