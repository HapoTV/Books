import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { FilePdf, FileXls, Package } from "@phosphor-icons/react";
import { toast } from "sonner";

export default function ReorderReport() {
  const { activeEntityId, activeEntity } = useAuth();
  const [rows, setRows] = useState([]);
  const [totalCost, setTotalCost] = useState(0);
  const [loading, setLoading] = useState(true);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/reports/reorder`).then((r) => {
      setRows(r.data.rows); setTotalCost(r.data.total_est_cost); setLoading(false);
    });
  };
  useEffect(load, [activeEntityId]);

  const exportFile = async (format) => {
    try {
      const res = await client.get(`/entities/${activeEntityId}/reports/reorder/export`, { params: { format }, responseType: "blob" });
      const url = window.URL.createObjectURL(new Blob([res.data]));
      const a = document.createElement("a");
      a.href = url; a.download = `reorder-report.${format === "excel" ? "xlsx" : "pdf"}`; a.click();
      window.URL.revokeObjectURL(url);
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Reports</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Reorder Report</h1>
          <p className="text-[#52525B] text-sm mt-1">{rows.length} item(s) at or below reorder level · est. restock {zar(totalCost)} · {activeEntity?.name}</p>
        </div>
        <div className="flex items-center gap-2">
          <button onClick={() => exportFile("pdf")} data-testid="reorder-export-pdf" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2 border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150"><FilePdf size={16} weight="bold" /> PDF</button>
          <button onClick={() => exportFile("excel")} data-testid="reorder-export-excel" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2 border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150"><FileXls size={16} weight="bold" /> Excel</button>
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Item", "SKU", "On Hand", "Reorder Level", "Suggested Qty", "Unit Cost", "Est. Cost"].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i >= 2 ? "text-right" : "text-left"}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : rows.length === 0 ? <tr><td colSpan={7} className="px-4 py-12 text-center text-sm text-[#A1A1AA]"><Package size={28} className="mx-auto mb-2 text-[#D4D4D8]" weight="light" />All stock is above its reorder level. Nothing to restock.</td></tr>
            : rows.map((r) => (
              <tr key={r.id} data-testid={`reorder-row-${r.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                <td className="px-4 py-2.5 text-sm font-medium">{r.name}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B] font-mono-plex">{r.sku || "—"}</td>
                <td className={`px-4 py-2.5 text-sm text-right tabular ${r.quantity_on_hand <= 0 ? "text-[#E11D48] font-semibold" : ""}`}>{r.quantity_on_hand}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{r.reorder_level}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-semibold text-[#002FA7]">{r.suggested_qty}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular">{zar(r.unit_cost)}</td>
                <td className="px-4 py-2.5 text-sm text-right tabular font-medium">{zar(r.est_cost)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
