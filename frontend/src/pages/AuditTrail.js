import React, { useCallback, useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client from "../api";
import { MagnifyingGlass, ClockCounterClockwise } from "@phosphor-icons/react";

const TYPES = ["all", "invoices", "bills", "journal_entries", "quotes", "fixed_assets", "budgets", "inventory"];
const ACTION_COLOR = {
  create: "border-[#009951] text-[#009951]", update: "border-[#002FA7] text-[#002FA7]",
  void: "border-[#E11D48] text-[#E11D48]", dispose: "border-[#D97706] text-[#D97706]",
};

export default function AuditTrail() {
  const { activeEntityId, activeEntity } = useAuth();
  const [entries, setEntries] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [type, setType] = useState("all");
  const [dateFrom, setDateFrom] = useState("");
  const [dateTo, setDateTo] = useState("");
  const searchRef = useRef(search);
  searchRef.current = search;

  const load = useCallback(() => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = {};
    if (searchRef.current) params.search = searchRef.current;
    if (type !== "all") params.table_name = type;
    if (dateFrom) params.date_from = dateFrom;
    if (dateTo) params.date_to = dateTo;
    client.get(`/entities/${activeEntityId}/audit-log`, { params }).then((r) => { setEntries(r.data); setLoading(false); });
  }, [activeEntityId, type, dateFrom, dateTo]);
  const loadRef = useRef(load);
  loadRef.current = load;
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const t = setTimeout(() => loadRef.current(), 350);
    return () => clearTimeout(t);
  }, [search]);

  return (
    <div className="p-8">
      <div className="mb-6">
        <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Admin</div>
        <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Audit Trail</h1>
        <p className="text-[#52525B] text-sm mt-1">Who created, edited, voided or disposed records · {activeEntity?.name}</p>
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-end gap-3 flex-wrap">
        <div className="flex-1 min-w-[200px]">
          <label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">Search</label>
          <div className="relative mt-1">
            <MagnifyingGlass size={15} className="absolute left-2.5 top-2.5 text-[#A1A1AA]" />
            <input data-testid="audit-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Reference, user, action…" className="w-full pl-8 pr-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
          </div>
        </div>
        <div>
          <label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">Type</label>
          <select data-testid="audit-type" value={type} onChange={(e) => setType(e.target.value)} className="block mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein">
            {TYPES.map((t) => <option key={t} value={t}>{t.replace("_", " ")}</option>)}
          </select>
        </div>
        <div><label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">From</label><input data-testid="audit-from" type="date" value={dateFrom} onChange={(e) => setDateFrom(e.target.value)} className="block mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
        <div><label className="text-[10px] font-semibold uppercase tracking-wider text-[#52525B]">To</label><input data-testid="audit-to" type="date" value={dateTo} onChange={(e) => setDateTo(e.target.value)} className="block mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
      </div>

      <div
        className="bg-white border border-[#E4E4E7] overflow-x-auto focus-klein"
        role="region"
        aria-label="Audit trail activity"
        tabIndex={0}
        data-testid="audit-trail-table-scroll"
      >
        <table className="w-full min-w-[1050px]">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["When", "User", "Action", "Type", "Reference", "Detail"].map((h, i) => (
                <th key={i} className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : entries.length === 0 ? <tr><td colSpan={6} className="px-4 py-10 text-center text-sm text-[#A1A1AA]"><ClockCounterClockwise size={20} className="inline mr-2" />No matching activity.</td></tr>
            : entries.map((e) => (
              <tr key={e.id} data-testid={`audit-row-${e.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA]">
                <td className="px-4 py-2.5 text-sm tabular whitespace-nowrap">{(e.timestamp || "").slice(0, 16).replace("T", " ")}</td>
                <td className="px-4 py-2.5 text-sm">{e.user_name || "—"}</td>
                <td className="px-4 py-2.5"><span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border ${ACTION_COLOR[e.action] || "border-[#A1A1AA] text-[#A1A1AA]"}`}>{e.action}</span></td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{(e.table_name || "").replace("_", " ")}</td>
                <td className="px-4 py-2.5 text-sm font-medium font-mono-plex">{e.label || "—"}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{e.detail || ""}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
