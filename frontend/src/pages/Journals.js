import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { Link, useNavigate } from "react-router-dom";
import { Plus, FilePdf, FileXls, FunnelSimple, CaretRight } from "@phosphor-icons/react";

export default function Journals() {
  const { activeEntityId, activeEntity } = useAuth();
  const navigate = useNavigate();
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const [status, setStatus] = useState("all");
  const [expanded, setExpanded] = useState(null);

  const canPost = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = {};
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo) params.date_to = dateTo;
    if (status !== "all") params.status = status;
    client.get(`/entities/${activeEntityId}/journal-entries`, { params }).then((r) => {
      setEntries(r.data);
      setLoading(false);
    });
  };
  useEffect(load, [activeEntityId, dateFrom, dateTo, status]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    let url = `${API}/entities/${activeEntityId}/export/journal-entries?format=${format}`;
    if (dateFrom) url += `&date_from=${dateFrom}`;
    if (dateTo) url += `&date_to=${dateTo}`;
    fetch(url, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob())
      .then((blob) => {
        const a = document.createElement("a");
        a.href = URL.createObjectURL(blob);
        a.download = `journal_entries.${format === "excel" ? "xlsx" : "pdf"}`;
        a.click();
      });
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">General Ledger</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Journal Entries</h1>
          <p className="text-[#52525B] text-sm mt-1">{entries.length} entries · {activeEntity?.name}</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => exportFile("pdf")} data-testid="export-journals-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
            <FilePdf size={16} weight="bold" /> PDF
          </button>
          <button onClick={() => exportFile("excel")} data-testid="export-journals-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150">
            <FileXls size={16} weight="bold" /> Excel
          </button>
          {canPost && (
            <Link to="/journals/new" data-testid="new-journal-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
              <Plus size={16} weight="bold" /> New Entry
            </Link>
          )}
        </div>
      </div>

      {/* Filters */}
      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-end gap-4 flex-wrap">
        <div className="flex items-center gap-2 text-[#52525B]">
          <FunnelSimple size={16} weight="bold" />
          <span className="text-xs font-semibold uppercase tracking-wider">Filters</span>
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">From</label>
          <input type="date" data-testid="filter-date-from" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">To</label>
          <input type="date" data-testid="filter-date-to" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">Status</label>
          <select data-testid="filter-status" value={status} onChange={(e) => setStatus(e.target.value)} className="px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein capitalize">
            {["all", "posted", "draft", "void"].map((s) => <option key={s} value={s}>{s}</option>)}
          </select>
        </div>
        {(dateFrom || dateTo || status !== "all") && (
          <button onClick={() => { setDateFrom(""); setDateTo(""); setStatus("all"); }} data-testid="clear-filters" className="text-sm text-[#002FA7] font-medium hover:underline">
            Clear
          </button>
        )}
      </div>

      {/* Table */}
      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["", "Date", "Reference", "Narration", "Source", "Status", "Debit", "Credit"].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i >= 6 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? (
              <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            ) : entries.length === 0 ? (
              <tr><td colSpan={8} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No journal entries. Create your first entry.</td></tr>
            ) : (
              entries.map((e) => (
                <React.Fragment key={e.id}>
                  <tr
                    data-testid={`journal-row-${e.reference}`}
                    onClick={() => setExpanded(expanded === e.id ? null : e.id)}
                    className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 cursor-pointer"
                  >
                    <td className="px-4 py-2.5"><CaretRight size={14} weight="bold" className={`transition-transform duration-150 ${expanded === e.id ? "rotate-90" : ""}`} /></td>
                    <td className="px-4 py-2.5 text-sm tabular">{e.date}</td>
                    <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{e.reference}</td>
                    <td className="px-4 py-2.5 text-sm text-[#52525B] max-w-xs truncate">{e.narration || "—"}</td>
                    <td className="px-4 py-2.5 text-xs text-[#A1A1AA] capitalize">{e.source_type}</td>
                    <td className="px-4 py-2.5"><StatusBadge status={e.status} /></td>
                    <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(e.total_debit)}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(e.total_credit)}</td>
                  </tr>
                  {expanded === e.id && (
                    <tr className="bg-[#F8F9FA]">
                      <td></td>
                      <td colSpan={7} className="px-4 py-3">
                        <table className="w-full bg-white border border-[#E4E4E7]">
                          <thead>
                            <tr className="border-b border-[#E4E4E7]">
                              <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">Account</th>
                              <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">Description</th>
                              <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">Debit</th>
                              <th className="px-3 py-2 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">Credit</th>
                            </tr>
                          </thead>
                          <tbody>
                            {e.lines.map((l) => (
                              <tr key={l.id} className="border-b border-[#F4F4F5] last:border-0">
                                <td className="px-3 py-2 text-sm"><span className="font-mono-plex text-[#A1A1AA]">{l.account_code}</span> {l.account_name}</td>
                                <td className="px-3 py-2 text-sm text-[#52525B]">{l.description || "—"}</td>
                                <td className="px-3 py-2 text-sm text-right tabular">{l.debit ? zar(l.debit) : ""}</td>
                                <td className="px-3 py-2 text-sm text-right tabular">{l.credit ? zar(l.credit) : ""}</td>
                              </tr>
                            ))}
                          </tbody>
                        </table>
                        <div className="flex justify-end mt-2">
                          <Link to={`/journals/${e.id}`} data-testid={`edit-journal-${e.reference}`} className="text-xs text-[#002FA7] font-semibold hover:underline">Open / Edit entry →</Link>
                        </div>
                      </td>
                    </tr>
                  )}
                </React.Fragment>
              ))
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
}

function StatusBadge({ status }) {
  const map = {
    posted: "border-[#009951] text-[#009951]",
    draft: "border-[#A1A1AA] text-[#A1A1AA]",
    void: "border-[#E11D48] text-[#E11D48]",
  };
  return <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${map[status] || map.draft}`}>{status}</span>;
}
