import React, { useCallback, useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { useParams, useNavigate, Link } from "react-router-dom";
import { ArrowLeft, Plus, Trash, Receipt, Clock, CurrencyCircleDollar } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);

export default function ProjectDetail() {
  const { id } = useParams();
  const navigate = useNavigate();
  const { activeEntityId, activeEntity } = useAuth();
  const [data, setData] = useState(null);
  const [timeForm, setTimeForm] = useState({ date: today(), description: "", hours: "", rate: "", billable: true });
  const [costForm, setCostForm] = useState({ date: today(), description: "", amount: "", billable: true });
  const [invModal, setInvModal] = useState(false);
  const [revenueAccounts, setRevenueAccounts] = useState([]);
  const [taxRates, setTaxRates] = useState([]);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = useCallback(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/projects/${id}/summary`).then((r) => setData(r.data)).catch(() => navigate("/projects"));
  }, [activeEntityId, id, navigate]);
  useEffect(() => { load(); }, [load, navigate]);
  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }).then((r) => setRevenueAccounts(r.data.filter((a) => a.account_type === "revenue")));
    client.get(`/entities/${activeEntityId}/tax-rates`).then((r) => setTaxRates(r.data));
  }, [activeEntityId]);

  const addTime = async () => {
    if (!timeForm.description.trim() || !timeForm.hours) { toast.error("Description and hours required"); return; }
    try {
      await client.post(`/entities/${activeEntityId}/projects/${id}/time`, { ...timeForm, hours: parseFloat(timeForm.hours) || 0, rate: parseFloat(timeForm.rate) || 0 });
      setTimeForm({ date: today(), description: "", hours: "", rate: "", billable: true }); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const addCost = async () => {
    if (!costForm.description.trim() || !costForm.amount) { toast.error("Description and amount required"); return; }
    try {
      await client.post(`/entities/${activeEntityId}/projects/${id}/costs`, { ...costForm, amount: parseFloat(costForm.amount) || 0 });
      setCostForm({ date: today(), description: "", amount: "", billable: true }); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };
  const delTime = async (eid) => { try { await client.delete(`/entities/${activeEntityId}/projects/${id}/time/${eid}`); load(); } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); } };
  const delCost = async (cid) => { try { await client.delete(`/entities/${activeEntityId}/projects/${id}/costs/${cid}`); load(); } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); } };

  if (!data) return <div className="p-8 text-sm text-[#A1A1AA]">Loading…</div>;
  const p = data.project;

  return (
    <div className="p-8">
      <Link to="/projects" className="inline-flex items-center gap-1 text-sm text-[#52525B] hover:text-[#002FA7] mb-4"><ArrowLeft size={15} weight="bold" /> Projects</Link>
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Project</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{p.name}</h1>
          <p className="text-[#52525B] text-sm mt-1">{p.contact_name || "No client"}{p.code ? ` · ${p.code}` : ""}</p>
        </div>
        {canEdit && data.unbilled_value > 0 && (
          <button onClick={() => setInvModal(true)} data-testid="project-invoice-btn" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white">
            <Receipt size={16} weight="bold" /> Invoice unbilled ({zar(data.unbilled_value)})
          </button>
        )}
      </div>

      {/* Insights */}
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4 mb-8">
        <Stat label="Budget" value={zar(data.budget)} />
        <Stat label="Actual (time + cost)" value={zar(data.actual)} accent={data.variance < 0 ? "#E11D48" : undefined} />
        <Stat label="Variance" value={zar(data.variance)} accent={data.variance < 0 ? "#E11D48" : "#009951"} />
        <Stat label="Unbilled value" value={zar(data.unbilled_value)} accent="#002FA7" />
      </div>

      <div className="grid grid-cols-1 lg:grid-cols-2 gap-6">
        {/* Time entries */}
        <section className="bg-white border border-[#E4E4E7]">
          <div className="px-5 py-3 border-b border-[#E4E4E7] flex items-center gap-2"><Clock size={16} weight="bold" className="text-[#002FA7]" /><span className="font-chivo font-bold tracking-tight">Time · {data.total_hours}h · {zar(data.time_value)}</span></div>
          {canEdit && (
            <div className="p-4 border-b border-[#F4F4F5] grid grid-cols-12 gap-2 items-end">
              <input type="date" value={timeForm.date} onChange={(e) => setTimeForm({ ...timeForm, date: e.target.value })} className="col-span-4 px-2 py-1.5 border border-[#E4E4E7] text-xs focus-klein" />
              <input data-testid="time-desc" placeholder="What was done" value={timeForm.description} onChange={(e) => setTimeForm({ ...timeForm, description: e.target.value })} className="col-span-8 px-2 py-1.5 border border-[#E4E4E7] text-xs focus-klein" />
              <input data-testid="time-hours" type="number" step="0.25" placeholder="Hrs" value={timeForm.hours} onChange={(e) => setTimeForm({ ...timeForm, hours: e.target.value })} className="col-span-3 px-2 py-1.5 border border-[#E4E4E7] text-xs text-right focus-klein num" />
              <input data-testid="time-rate" type="number" step="0.01" placeholder="Rate/hr" value={timeForm.rate} onChange={(e) => setTimeForm({ ...timeForm, rate: e.target.value })} className="col-span-4 px-2 py-1.5 border border-[#E4E4E7] text-xs text-right focus-klein num" />
              <label className="col-span-3 flex items-center gap-1 text-[11px] text-[#52525B]"><input type="checkbox" checked={timeForm.billable} onChange={(e) => setTimeForm({ ...timeForm, billable: e.target.checked })} /> Billable</label>
              <button onClick={addTime} data-testid="time-add" className="col-span-2 px-2 py-1.5 bg-[#002FA7] text-white text-xs font-semibold flex items-center justify-center"><Plus size={13} weight="bold" /></button>
            </div>
          )}
          <table className="w-full">
            <tbody>
              {data.time_entries.length === 0 ? <tr><td className="px-5 py-6 text-center text-xs text-[#A1A1AA]">No time logged</td></tr>
              : data.time_entries.map((t) => (
                <tr key={t.id} className="border-b border-[#F4F4F5] group text-sm">
                  <td className="px-4 py-2 tabular text-xs text-[#52525B]">{t.date}</td>
                  <td className="px-2 py-2">{t.description}{t.invoiced && <span className="ml-1 text-[10px] text-[#009951]">billed</span>}{!t.billable && <span className="ml-1 text-[10px] text-[#A1A1AA]">non-billable</span>}</td>
                  <td className="px-2 py-2 text-right tabular">{t.hours}h</td>
                  <td className="px-2 py-2 text-right tabular">{zar(t.hours * t.rate)}</td>
                  <td className="px-2 py-2 text-right w-8">{canEdit && !t.invoiced && <button onClick={() => delTime(t.id)} className="p-1 text-[#E11D48] opacity-0 group-hover:opacity-100"><Trash size={13} weight="bold" /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>

        {/* Costs */}
        <section className="bg-white border border-[#E4E4E7]">
          <div className="px-5 py-3 border-b border-[#E4E4E7] flex items-center gap-2"><CurrencyCircleDollar size={16} weight="bold" className="text-[#002FA7]" /><span className="font-chivo font-bold tracking-tight">Costs · {zar(data.cost_total)}</span></div>
          {canEdit && (
            <div className="p-4 border-b border-[#F4F4F5] grid grid-cols-12 gap-2 items-end">
              <input type="date" value={costForm.date} onChange={(e) => setCostForm({ ...costForm, date: e.target.value })} className="col-span-4 px-2 py-1.5 border border-[#E4E4E7] text-xs focus-klein" />
              <input data-testid="cost-desc" placeholder="Cost description" value={costForm.description} onChange={(e) => setCostForm({ ...costForm, description: e.target.value })} className="col-span-8 px-2 py-1.5 border border-[#E4E4E7] text-xs focus-klein" />
              <input data-testid="cost-amount" type="number" step="0.01" placeholder="Amount" value={costForm.amount} onChange={(e) => setCostForm({ ...costForm, amount: e.target.value })} className="col-span-5 px-2 py-1.5 border border-[#E4E4E7] text-xs text-right focus-klein num" />
              <label className="col-span-5 flex items-center gap-1 text-[11px] text-[#52525B]"><input type="checkbox" checked={costForm.billable} onChange={(e) => setCostForm({ ...costForm, billable: e.target.checked })} /> Billable</label>
              <button onClick={addCost} data-testid="cost-add" className="col-span-2 px-2 py-1.5 bg-[#002FA7] text-white text-xs font-semibold flex items-center justify-center"><Plus size={13} weight="bold" /></button>
            </div>
          )}
          <table className="w-full">
            <tbody>
              {data.costs.length === 0 ? <tr><td className="px-5 py-6 text-center text-xs text-[#A1A1AA]">No costs recorded</td></tr>
              : data.costs.map((c) => (
                <tr key={c.id} className="border-b border-[#F4F4F5] group text-sm">
                  <td className="px-4 py-2 tabular text-xs text-[#52525B]">{c.date}</td>
                  <td className="px-2 py-2">{c.description}{c.invoiced && <span className="ml-1 text-[10px] text-[#009951]">billed</span>}{!c.billable && <span className="ml-1 text-[10px] text-[#A1A1AA]">non-billable</span>}</td>
                  <td className="px-2 py-2 text-right tabular">{zar(c.amount)}</td>
                  <td className="px-2 py-2 text-right w-8">{canEdit && !c.invoiced && <button onClick={() => delCost(c.id)} className="p-1 text-[#E11D48] opacity-0 group-hover:opacity-100"><Trash size={13} weight="bold" /></button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </section>
      </div>

      {invModal && <InvoiceModal entityId={activeEntityId} projectId={id} accounts={revenueAccounts} taxRates={taxRates} unbilled={data.unbilled_value} onClose={() => setInvModal(false)} onDone={(inv) => { setInvModal(false); load(); toast.success(`Draft invoice ${inv.invoice_number} created`); navigate("/invoices"); }} />}
    </div>
  );
}

function Stat({ label, value, accent }) {
  return (
    <div className="bg-white border border-[#E4E4E7] p-4">
      <div className="text-[10px] uppercase tracking-wider text-[#A1A1AA] font-semibold">{label}</div>
      <div className="text-xl font-chivo font-bold tabular mt-1" style={accent ? { color: accent } : undefined}>{value}</div>
    </div>
  );
}

function InvoiceModal({ entityId, projectId, accounts, taxRates, unbilled, onClose, onDone }) {
  const [account, setAccount] = useState(accounts[0]?.id || "");
  const [tax, setTax] = useState(taxRates.find((t) => t.rate_percent > 0)?.id || "");
  const [issue, setIssue] = useState(today());
  const [due, setDue] = useState(today());
  const [saving, setSaving] = useState(false);
  useEffect(() => { if (accounts[0] && !account) setAccount(accounts[0].id); }, [accounts]); // eslint-disable-line
  const submit = async () => {
    if (!account) { toast.error("Choose a revenue account"); return; }
    setSaving(true);
    try {
      const r = await client.post(`/entities/${entityId}/projects/${projectId}/invoice`, { account_id: account, tax_rate_id: tax || null, issue_date: issue, due_date: due });
      onDone(r.data);
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="project-invoice-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Invoice unbilled work</h3><p className="text-xs text-[#52525B] mt-1">Creates a draft invoice for {zar(unbilled)} of billable time and costs.</p></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Revenue account</label>
            <select data-testid="project-invoice-account" value={account} onChange={(e) => setAccount(e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein">
              {accounts.map((a) => <option key={a.id} value={a.id}>{a.code} — {a.name}</option>)}
            </select>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Tax</label>
            <select data-testid="project-invoice-tax" value={tax} onChange={(e) => setTax(e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein">
              <option value="">No tax</option>
              {taxRates.map((t) => <option key={t.id} value={t.id}>{t.name || `${t.rate_percent}%`}</option>)}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Issue date</label><input type="date" value={issue} onChange={(e) => setIssue(e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Due date</label><input type="date" value={due} onChange={(e) => setDue(e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving} data-testid="project-invoice-create" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">{saving ? "Creating…" : "Create Draft Invoice"}</button>
        </div>
      </div>
    </div>
  );
}
