import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, formatApiErrorDetail } from "../api";
import { Link } from "react-router-dom";
import { Plus, Briefcase } from "@phosphor-icons/react";
import { toast } from "sonner";

const STATUS = ["all", "active", "completed", "archived"];
const today = () => new Date().toISOString().slice(0, 10);

export default function Projects() {
  const { activeEntityId, activeEntity } = useAuth();
  const [projects, setProjects] = useState([]);
  const [loading, setLoading] = useState(true);
  const [status, setStatus] = useState("all");
  const [modal, setModal] = useState(false);
  const [contacts, setContacts] = useState([]);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    const params = status !== "all" ? { status } : {};
    client.get(`/entities/${activeEntityId}/projects`, { params }).then((r) => { setProjects(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId, status]);
  useEffect(() => { if (activeEntityId) client.get(`/entities/${activeEntityId}/contacts`, { params: { type: "customer" } }).then((r) => setContacts(r.data)); }, [activeEntityId]);

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Jobs</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Projects</h1>
          <p className="text-[#52525B] text-sm mt-1">{projects.length} projects · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <button onClick={() => setModal(true)} data-testid="new-project" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
            <Plus size={16} weight="bold" /> New Project
          </button>
        )}
      </div>

      <div className="bg-white border border-[#E4E4E7] p-4 mb-4 flex items-center gap-2 flex-wrap">
        <div className="flex border border-[#E4E4E7]">
          {STATUS.map((s) => (
            <button key={s} data-testid={`project-filter-${s}`} onClick={() => setStatus(s)} className={`px-3 py-2 text-xs font-semibold uppercase tracking-wider border-r border-[#E4E4E7] last:border-0 ${status === s ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{s}</button>
          ))}
        </div>
      </div>

      {loading ? <div className="text-center text-sm text-[#A1A1AA] py-10">Loading…</div>
      : projects.length === 0 ? <div className="bg-white border border-[#E4E4E7] py-16 text-center text-sm text-[#A1A1AA]">No projects yet. Create one to start tracking time and costs.</div>
      : (
        <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-4">
          {projects.map((p) => {
            const budget = p.budget_amount || 0;
            const pct = budget > 0 ? Math.min(100, Math.round((p.actual_cost / budget) * 100)) : 0;
            const over = budget > 0 && p.actual_cost > budget;
            return (
              <Link key={p.id} to={`/projects/${p.id}`} data-testid={`project-card-${p.id}`} className="bg-white border border-[#E4E4E7] p-5 hover:border-[#002FA7] transition-colors group">
                <div className="flex items-start justify-between gap-2">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2"><Briefcase size={16} weight="bold" className="text-[#002FA7] shrink-0" /><span className="font-chivo font-bold tracking-tight truncate">{p.name}</span></div>
                    <div className="text-xs text-[#52525B] mt-0.5 truncate">{p.contact_name}{p.code ? ` · ${p.code}` : ""}</div>
                  </div>
                  <span className={`text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border shrink-0 ${p.status === "active" ? "border-[#009951] text-[#009951]" : "border-[#A1A1AA] text-[#A1A1AA]"}`}>{p.status}</span>
                </div>
                <div className="mt-4 space-y-1.5 text-sm">
                  <div className="flex justify-between"><span className="text-[#52525B]">Budget</span><span className="tabular font-medium">{zar(budget)}</span></div>
                  <div className="flex justify-between"><span className="text-[#52525B]">Costs to date</span><span className={`tabular font-medium ${over ? "text-[#E11D48]" : ""}`}>{zar(p.actual_cost)}</span></div>
                  <div className="flex justify-between"><span className="text-[#52525B]">Billable value</span><span className="tabular font-medium text-[#009951]">{zar(p.billable_value)}</span></div>
                </div>
                {budget > 0 && (
                  <div className="mt-3">
                    <div className="h-1.5 bg-[#F4F4F5] overflow-hidden"><div className={`h-full ${over ? "bg-[#E11D48]" : "bg-[#002FA7]"}`} style={{ width: `${pct}%` }} /></div>
                    <div className="text-[10px] text-[#A1A1AA] mt-1">{pct}% of budget used</div>
                  </div>
                )}
              </Link>
            );
          })}
        </div>
      )}

      {modal && <ProjectModal entityId={activeEntityId} contacts={contacts} onClose={() => setModal(false)} onDone={() => { setModal(false); load(); }} />}
    </div>
  );
}

function ProjectModal({ entityId, contacts, onClose, onDone }) {
  const [form, setForm] = useState({ name: "", code: "", contact_id: "", status: "active", budget_amount: 0, start_date: today(), end_date: "", description: "" });
  const [saving, setSaving] = useState(false);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  const submit = async () => {
    if (!form.name.trim()) { toast.error("Enter a project name"); return; }
    setSaving(true);
    try {
      await client.post(`/entities/${entityId}/projects`, { ...form, budget_amount: parseFloat(form.budget_amount) || 0, contact_id: form.contact_id || null });
      toast.success("Project created"); onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="project-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">New Project</h3></div>
        <div className="p-6 space-y-4">
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Name</label><input data-testid="project-name" value={form.name} onChange={(e) => set("name", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div className="grid grid-cols-2 gap-4">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Code</label><input data-testid="project-code" value={form.code} onChange={(e) => set("code", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Budget (R)</label><input data-testid="project-budget" type="number" step="0.01" value={form.budget_amount} onChange={(e) => set("budget_amount", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein num" /></div>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Client</label>
            <select data-testid="project-contact" value={form.contact_id} onChange={(e) => set("contact_id", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein">
              <option value="">— none —</option>
              {contacts.map((c) => <option key={c.id} value={c.id}>{c.name}</option>)}
            </select>
          </div>
          <div className="grid grid-cols-2 gap-4">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Start</label><input type="date" value={form.start_date} onChange={(e) => set("start_date", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">End</label><input type="date" value={form.end_date} onChange={(e) => set("end_date", e.target.value)} className="w-full mt-1 px-3 py-2 border border-[#E4E4E7] text-sm focus-klein" /></div>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving} data-testid="project-save" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">{saving ? "Saving…" : "Create"}</button>
        </div>
      </div>
    </div>
  );
}
