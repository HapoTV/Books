import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar, formatApiErrorDetail } from "../api";
import { Link, useNavigate } from "react-router-dom";
import { Plus, FilePdf, PaperPlaneTilt, CheckCircle, XCircle, ArrowRight, FunnelSimple, Trash, EnvelopeSimple } from "@phosphor-icons/react";
import { toast } from "sonner";
import { EmailComposeModal } from "../components/EmailComposeModal";

const STATUS = ["all", "draft", "sent", "accepted", "declined", "invoiced"];

export default function Quotes() {
  const { activeEntityId, activeEntity } = useAuth();
  const navigate = useNavigate();
  const [quotes, setQuotes] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("all");
  const [emailModal, setEmailModal] = useState(null);
  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = status !== "all" ? { status } : {};
    client.get(`/entities/${activeEntityId}/quotes`, { params }).then((r) => { setQuotes(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId, status]);

  const openPdf = (q) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/quotes/${q.id}/pdf`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((b) => { const u = URL.createObjectURL(b); const a = document.createElement("a"); a.href = u; a.download = `${q.quote_number}.pdf`; document.body.appendChild(a); a.click(); a.remove(); setTimeout(() => URL.revokeObjectURL(u), 1500); });
  };
  const act = async (q, action, msg) => {
    try { await client.post(`/entities/${activeEntityId}/quotes/${q.id}/${action}`); toast.success(msg); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const convert = async (q) => {
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/quotes/${q.id}/convert`);
      toast.success(`Created draft ${data.invoice_number}`);
      navigate(`/invoices/${data.invoice_id}`);
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const del = async (q) => {
    if (!window.confirm(`Delete ${q.quote_number}?`)) return;
    try { await client.delete(`/entities/${activeEntityId}/quotes/${q.id}`); toast.success("Quote deleted"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Sales</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Quotes</h1>
          <p className="text-[#52525B] text-sm mt-1">{quotes.length} quotes · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <Link to="/quotes/new" data-testid="new-quote-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> New Quote
          </Link>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-center gap-4 flex-wrap">
        <div className="flex items-center gap-2 text-[#52525B]"><FunnelSimple size={16} weight="bold" /><span className="text-xs font-semibold uppercase tracking-wider">Status</span></div>
        <div className="flex border border-[#E4E4E7]">
          {STATUS.map((s) => (
            <button key={s} data-testid={`quote-filter-${s}`} onClick={() => setStatus(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${status === s ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{s}</button>
          ))}
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Quote #", "Customer", "Issue", "Valid Until", "Status", "Total", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i >= 5 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : quotes.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No quotes. Create one and convert it to an invoice when accepted.</td></tr>
            : quotes.map((q) => (
              <tr key={q.id} data-testid={`quote-row-${q.quote_number}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{q.quote_number}</td>
                <td className="px-4 py-2.5 text-sm">{q.contact_name}</td>
                <td className="px-4 py-2.5 text-sm tabular">{q.issue_date}</td>
                <td className="px-4 py-2.5 text-sm tabular">{q.expiry_date}</td>
                <td className="px-4 py-2.5"><StatusBadge status={q.status_display || q.status} /></td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(q.total)}</td>
                <td className="px-4 py-2.5 text-right">
                  <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                    <button onClick={() => openPdf(q)} data-testid={`quote-pdf-${q.quote_number}`} className="p-1.5 hover:bg-[#E4E4E7]" title="PDF"><FilePdf size={15} weight="bold" /></button>
                    {canEdit && !["invoiced"].includes(q.status) && (
                      <button onClick={() => setEmailModal({ doc: q, kind: "quote" })} data-testid={`email-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#EEF2FF] text-[#002FA7]" title="Email quote"><EnvelopeSimple size={15} weight="bold" /></button>
                    )}
                    {canEdit && ["draft", "sent"].includes(q.status) && (
                      <Link to={`/quotes/${q.id}`} data-testid={`edit-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7] text-xs font-semibold">Edit</Link>
                    )}
                    {canEdit && q.status === "draft" && (
                      <button onClick={() => act(q, "send", `${q.quote_number} marked sent`)} data-testid={`send-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#E4E4E7] text-[#002FA7]" title="Mark sent"><PaperPlaneTilt size={15} weight="bold" /></button>
                    )}
                    {canEdit && ["draft", "sent"].includes(q.status) && (
                      <>
                        <button onClick={() => act(q, "accept", `${q.quote_number} accepted`)} data-testid={`accept-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#DCFCE7] text-[#009951]" title="Accept"><CheckCircle size={15} weight="bold" /></button>
                        <button onClick={() => act(q, "decline", `${q.quote_number} declined`)} data-testid={`decline-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Decline"><XCircle size={15} weight="bold" /></button>
                      </>
                    )}
                    {canEdit && q.status === "accepted" && (
                      <button onClick={() => convert(q)} data-testid={`convert-quote-${q.quote_number}`} className="flex items-center gap-1 px-2 py-1.5 bg-[#002FA7] hover:bg-[#00227A] text-white text-xs font-semibold" title="Convert to invoice">Convert <ArrowRight size={13} weight="bold" /></button>
                    )}
                    {canEdit && ["draft", "declined"].includes(q.status) && (
                      <button onClick={() => del(q)} data-testid={`delete-quote-${q.quote_number}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]" title="Delete"><Trash size={15} weight="bold" /></button>
                    )}
                  </div>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      {emailModal && <EmailComposeModal entityId={activeEntityId} doc={emailModal.doc} kind={emailModal.kind} onClose={() => setEmailModal(null)} onSent={load} />}
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    accepted: "border-[#009951] text-[#009951]", sent: "border-[#002FA7] text-[#002FA7]",
    invoiced: "border-[#009951] text-[#009951]", draft: "border-[#A1A1AA] text-[#A1A1AA]",
    expired: "border-[#D97706] text-[#D97706]", declined: "border-[#E11D48] text-[#E11D48]",
  };
  return <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>{status}</span>;
}
