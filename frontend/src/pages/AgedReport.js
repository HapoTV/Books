import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { API, zar } from "../api";
import { FilePdf, FileXls } from "@phosphor-icons/react";

// Reusable aged report for both receivables and payables
export function AgedReport({ kind }) {
  const { activeEntityId, activeEntity } = useAuth();
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);

  const isAR = kind === "receivables";
  const who = isAR ? "Customer" : "Supplier";
  const endpoint = isAR ? "aged-receivables" : "aged-payables";
  const title = isAR ? "Aged Receivables" : "Aged Payables";
  const sub = isAR ? "Accounts Receivable" : "Accounts Payable";

  useEffect(() => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/${endpoint}`, { params: { as_of: asOf } })
      .then((r) => { setData(r.data); setLoading(false); });
  }, [activeEntityId, asOf, endpoint]);

  const exportFile = (format) => {
    const token = localStorage.getItem("hapo_token");
    fetch(`${API}/entities/${activeEntityId}/reports/${endpoint}/export?format=${format}&as_of=${asOf}`, { headers: { Authorization: `Bearer ${token}` }, credentials: "include" })
      .then((r) => r.blob()).then((blob) => { const a = document.createElement("a"); a.href = URL.createObjectURL(blob); a.download = `${endpoint}.${format === "excel" ? "xlsx" : "pdf"}`; a.click(); });
  };

  const cols = [["current", "Current"], ["d30", "1–30 days"], ["d60", "31–60 days"], ["d90", "61–90 days"], ["d90plus", "90+ days"]];

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">{sub}</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{title}</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name}</p>
        </div>
        <div className="flex items-end gap-2">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">As of date</label><input type="date" data-testid="aged-date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <button onClick={() => exportFile("pdf")} data-testid="export-aged-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="export-aged-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7] overflow-x-auto">
        <table className="w-full min-w-[800px]">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">{who}</th>
              {cols.map(([, label]) => <th key={label} className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">{label}</th>)}
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right">Total</th>
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : !data || data.rows.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Nothing outstanding as of this date.</td></tr>
            : data.rows.map((r, i) => (
              <tr key={i} data-testid={`aged-row-${i}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                <td className="px-4 py-2.5 text-sm font-medium">{r.contact_name}</td>
                {cols.map(([k]) => <td key={k} className={`px-4 py-2.5 text-sm text-right tabular ${k === "d90plus" && r[k] > 0 ? "text-[#E11D48] font-medium" : ""}`}>{r[k] ? zar(r[k]) : "—"}</td>)}
                <td className="px-4 py-2.5 text-sm text-right tabular font-semibold">{zar(r.total)}</td>
              </tr>
            ))}
          </tbody>
          {data && data.rows.length > 0 && (
            <tfoot>
              <tr className="border-t-2 border-[#002FA7] font-chivo font-bold">
                <td className="px-4 py-3 text-sm">TOTAL</td>
                {cols.map(([k]) => <td key={k} className="px-4 py-3 text-sm text-right tabular">{zar(data.totals[k])}</td>)}
                <td className="px-4 py-3 text-sm text-right tabular text-[#002FA7]" data-testid="aged-grand-total">{zar(data.totals.total)}</td>
              </tr>
            </tfoot>
          )}
        </table>
      </div>
    </div>
  );
}

export function AgedReceivables() { return <AgedReport kind="receivables" />; }
export function AgedPayables() { return <AgedReport kind="payables" />; }
export default AgedReceivables;
