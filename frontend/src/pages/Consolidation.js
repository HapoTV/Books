import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar } from "../api";
import { Bank, Buildings, Warning, ChartBar } from "@phosphor-icons/react";
import { BarChart, Bar, XAxis, YAxis, ResponsiveContainer, Cell, Tooltip } from "recharts";

const TABS = [["summary", "Group Summary"], ["pl", "Consolidated P&L"], ["bs", "Consolidated Balance Sheet"], ["cf", "Consolidated Cash Flow"]];
const YEAR_START = new Date(new Date().getFullYear(), 0, 1).toISOString().slice(0, 10);

export default function Consolidation() {
  const { entities } = useAuth();
  const group = entities.find((e) => e.entity_type === "holding");
  const [tab, setTab] = useState("summary");
  const [asOf, setAsOf] = useState(new Date().toISOString().slice(0, 10));
  const [summary, setSummary] = useState(null);
  const [pl, setPl] = useState(null);
  const [bs, setBs] = useState(null);
  const [cf, setCf] = useState(null);
  const [error, setError] = useState("");

  useEffect(() => {
    if (!group) return;
    setError("");
    const gid = group.id;
    client.get(`/entities/${gid}/consolidation/summary`, { params: { as_of: asOf, date_from: YEAR_START } })
      .then((r) => setSummary(r.data)).catch((e) => setError(e.response?.data?.detail || "Access denied"));
    client.get(`/entities/${gid}/consolidation/profit-loss`, { params: { as_of: asOf, date_from: YEAR_START } }).then((r) => setPl(r.data));
    client.get(`/entities/${gid}/consolidation/balance-sheet`, { params: { as_of: asOf } }).then((r) => setBs(r.data));
    client.get(`/entities/${gid}/consolidation/cash-flow`, { params: { date_from: YEAR_START, date_to: asOf } }).then((r) => setCf(r.data));
  }, [group, asOf]);

  if (!group) return <div className="p-8"><Msg>Group consolidation is only available if you have access to the Hapo Group holding entity.</Msg></div>;
  if (error) return <div className="p-8"><Msg>{error}</Msg></div>;

  const chartData = summary ? summary.subsidiaries.map((s) => ({ name: s.name.replace("Hapo ", ""), Revenue: s.total_revenue, Expenses: s.total_expense })) : [];

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="flex items-center gap-2 text-xs uppercase tracking-widest text-[#002FA7] font-semibold"><Bank size={14} weight="bold" /> Hapo Group · Holding</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Group Consolidation</h1>
          <p className="text-[#52525B] text-sm mt-1">Live rollup of all 6 operating subsidiaries</p>
        </div>
        <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B] block mb-1">As of date</label><input type="date" data-testid="consol-date" value={asOf} onChange={(e) => setAsOf(e.target.value)} className="px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
      </div>

      <div className="flex border border-[#E4E4E7] bg-white mb-4 w-fit">
        {TABS.map(([k, label]) => (
          <button key={k} data-testid={`consol-tab-${k}`} onClick={() => setTab(k)} className={`px-4 py-2.5 text-sm font-semibold transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${tab === k ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{label}</button>
        ))}
      </div>

      {tab === "summary" && summary && (
        <div className="space-y-4">
          <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
            <Metric label="Group Revenue" value={summary.totals.total_revenue} />
            <Metric label="Group Expenses" value={summary.totals.total_expense} />
            <Metric label="Group Net Income" value={summary.totals.net_income} highlight />
            <Metric label="Group Assets" value={summary.totals.total_assets} />
          </div>

          <div className="bg-white border border-[#E4E4E7] p-6">
            <div className="flex items-center gap-2 mb-4"><ChartBar size={18} weight="bold" className="text-[#002FA7]" /><span className="text-xs uppercase tracking-wider text-[#A1A1AA] font-semibold">Revenue vs Expenses by Subsidiary</span></div>
            <ResponsiveContainer width="100%" height={240}>
              <BarChart data={chartData} margin={{ left: -10 }}>
                <XAxis dataKey="name" tick={{ fontSize: 11, fill: "#52525B" }} axisLine={{ stroke: "#E4E4E7" }} tickLine={false} />
                <YAxis tick={{ fontSize: 11, fill: "#A1A1AA" }} axisLine={false} tickLine={false} width={70} tickFormatter={(v) => (Math.abs(v) >= 1000 ? `${(v / 1000).toFixed(0)}k` : v)} />
                <Tooltip formatter={(v) => zar(v)} contentStyle={{ fontSize: 12, border: "1px solid #E4E4E7" }} />
                <Bar dataKey="Revenue" fill="#009951" radius={[2, 2, 0, 0]} />
                <Bar dataKey="Expenses" fill="#E11D48" radius={[2, 2, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>

          <div
            className="bg-white border border-[#E4E4E7] overflow-x-auto focus-klein"
            role="region"
            aria-label="Group results by subsidiary"
            tabIndex={0}
          >
            <table className="w-full min-w-[820px]">
              <thead>
                <tr className="border-b border-[#E4E4E7]">
                  {["Subsidiary", "Revenue", "Expenses", "Net Income", "Assets", "Liabilities", "Equity"].map((h, i) => (
                    <th key={h} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 0 ? "text-left" : "text-right"}`}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {summary.subsidiaries.map((s) => (
                  <tr key={s.entity_id} data-testid={`consol-sub-${s.entity_id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                    <td className="px-4 py-2.5 text-sm font-medium flex items-center gap-2"><Buildings size={15} className="text-[#A1A1AA]" weight="fill" />{s.name}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.total_revenue)}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.total_expense)}</td>
                    <td className={`px-4 py-2.5 text-sm text-right tabular font-medium ${s.net_income >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{zar(s.net_income)}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.total_assets)}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.total_liabilities)}</td>
                    <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.total_equity)}</td>
                  </tr>
                ))}
              </tbody>
              <tfoot>
                <tr className="border-t-2 border-[#002FA7] font-chivo font-bold" data-testid="consol-totals">
                  <td className="px-4 py-3 text-sm">GROUP TOTAL</td>
                  <td className="px-4 py-3 text-sm text-right tabular">{zar(summary.totals.total_revenue)}</td>
                  <td className="px-4 py-3 text-sm text-right tabular">{zar(summary.totals.total_expense)}</td>
                  <td className="px-4 py-3 text-sm text-right tabular text-[#002FA7]">{zar(summary.totals.net_income)}</td>
                  <td className="px-4 py-3 text-sm text-right tabular">{zar(summary.totals.total_assets)}</td>
                  <td className="px-4 py-3 text-sm text-right tabular">{zar(summary.totals.total_liabilities)}</td>
                  <td className="px-4 py-3 text-sm text-right tabular">{zar(summary.totals.total_equity)}</td>
                </tr>
              </tfoot>
            </table>
          </div>
          <p className="text-xs text-[#A1A1AA]">Straight aggregation across subsidiaries. Intercompany eliminations are a planned enhancement.</p>
        </div>
      )}

      {tab === "pl" && pl && <ConsolTable data={pl} sections={[["Revenue", pl.revenue, pl.revenue_totals], ["Expenses", pl.expense, pl.expense_totals]]} />}
      {tab === "bs" && bs && <ConsolTable data={bs} sections={[["Assets", bs.assets, bs.asset_totals], ["Liabilities", bs.liabilities, bs.liability_totals], ["Equity", bs.equity, bs.equity_totals]]} />}
      {tab === "cf" && cf && (
        <div
          className="bg-white border border-[#E4E4E7] overflow-x-auto focus-klein"
          role="region"
          aria-label="Consolidated cash flow by subsidiary"
          tabIndex={0}
          data-testid="consol-cash-flow"
        >
          <table className="w-full min-w-[820px]">
            <thead>
              <tr className="border-b border-[#E4E4E7]">
                {["Subsidiary", "Operating", "Investing", "Financing", "Net Change", "Closing Cash"].map((h, i) => (
                  <th key={h} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] ${i === 0 ? "text-left" : "text-right"}`}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {cf.subsidiaries.map((s) => (
                <tr key={s.entity_id} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                  <td className="px-4 py-2.5 text-sm font-medium">{s.name}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.operating)}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.investing)}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.financing)}</td>
                  <td className={`px-4 py-2.5 text-sm text-right tabular font-medium ${s.net_change >= 0 ? "text-[#009951]" : "text-[#E11D48]"}`}>{zar(s.net_change)}</td>
                  <td className="px-4 py-2.5 text-sm text-right tabular">{zar(s.closing)}</td>
                </tr>
              ))}
            </tbody>
            <tfoot>
              <tr className="border-t-2 font-chivo font-bold" style={{ borderColor: "var(--brand)" }}>
                <td className="px-4 py-3 text-sm">GROUP TOTAL</td>
                <td className="px-4 py-3 text-sm text-right tabular">{zar(cf.totals.operating)}</td>
                <td className="px-4 py-3 text-sm text-right tabular">{zar(cf.totals.investing)}</td>
                <td className="px-4 py-3 text-sm text-right tabular">{zar(cf.totals.financing)}</td>
                <td className="px-4 py-3 text-sm text-right tabular" style={{ color: "var(--brand)" }}>{zar(cf.totals.net_change)}</td>
                <td className="px-4 py-3 text-sm text-right tabular">{zar(cf.totals.closing)}</td>
              </tr>
            </tfoot>
          </table>
        </div>
      )}
    </div>
  );
}

function ConsolTable({ data, sections }) {
  const subs = data.subsidiaries;
  return (
    <div
      className="bg-white border border-[#E4E4E7] overflow-x-auto focus-klein"
      role="region"
      aria-label="Consolidated financial data by subsidiary"
      tabIndex={0}
    >
      <table className="w-full min-w-[900px]">
        <thead>
          <tr className="border-b border-[#E4E4E7]">
            <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left sticky left-0 bg-white">Account</th>
            {subs.map((s) => <th key={s.id} className="px-3 py-3 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-right whitespace-nowrap">{s.name.replace("Hapo ", "")}</th>)}
            <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#002FA7] text-right">Consolidated</th>
          </tr>
        </thead>
        <tbody>
          {sections.map(([title, rows, totals]) => (
            <React.Fragment key={title}>
              <tr className="bg-[#F8F9FA]"><td className="px-4 py-2 text-xs font-semibold uppercase tracking-wider text-[#52525B]" colSpan={subs.length + 2}>{title}</td></tr>
              {rows.map((r) => (
                <tr key={title + r.code} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                  <td className="px-4 py-2 text-sm sticky left-0 bg-white"><span className="font-mono-plex text-[#A1A1AA] mr-2">{r.code}</span>{r.name}</td>
                  {subs.map((s) => <td key={s.id} className="px-3 py-2 text-sm text-right tabular text-[#52525B]">{r.values[s.id] ? zar(r.values[s.id]) : "—"}</td>)}
                  <td className="px-4 py-2 text-sm text-right tabular font-medium">{zar(r.total)}</td>
                </tr>
              ))}
              <tr className="border-b border-[#E4E4E7] font-semibold bg-[#FAFAFA]">
                <td className="px-4 py-2 text-sm sticky left-0 bg-[#FAFAFA]">Total {title}</td>
                {subs.map((s) => <td key={s.id} className="px-3 py-2 text-sm text-right tabular">{zar(totals[s.id])}</td>)}
                <td className="px-4 py-2 text-sm text-right tabular text-[#002FA7]">{zar(totals.total)}</td>
              </tr>
            </React.Fragment>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Metric({ label, value, highlight }) {
  return (
    <div className={`p-6 border ${highlight ? "bg-[#09090B] text-white border-[#09090B]" : "bg-white border-[#E4E4E7]"}`}>
      <div className={`text-xs uppercase tracking-wider font-semibold ${highlight ? "text-white/60" : "text-[#A1A1AA]"}`}>{label}</div>
      <div className="font-chivo font-black text-2xl tracking-tighter mt-2 tabular">{zar(value)}</div>
    </div>
  );
}

function Msg({ children }) {
  return <div className="bg-[#FEF9E7] border border-[#FDE68A] text-[#92400E] px-4 py-3 text-sm flex items-center gap-2"><Warning size={18} weight="fill" />{children}</div>;
}
