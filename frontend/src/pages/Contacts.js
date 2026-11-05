import React, { useEffect, useState, useMemo, useRef } from "react";
import { useAuth } from "../context/AuthContext";
import client, { formatApiErrorDetail } from "../api";
import { Plus, PencilSimple, Trash, MagnifyingGlass, UserCircle, UploadSimple, Receipt } from "@phosphor-icons/react";
import { toast } from "sonner";

const TYPES = ["all", "customer", "supplier", "both"];
const EMPTY = { name: "", type: "customer", contact_person: "", email: "", phone: "", billing_address: "", postal_address: "", tax_number: "", default_currency: "ZAR" };

function parseContactsCsv(text) {
  const lines = text.split(/\r?\n/).filter((l) => l.trim());
  if (!lines.length) return [];
  const split = (l) => { const out = []; let cur = "", q = false; for (const ch of l) { if (ch === '"') q = !q; else if (ch === "," && !q) { out.push(cur); cur = ""; } else cur += ch; } out.push(cur); return out.map((x) => x.trim().replace(/^"|"$/g, "")); };
  const header = split(lines[0]).map((h) => h.toLowerCase().trim());
  const idx = (names) => header.findIndex((h) => names.some((n) => h.includes(n)));
  const ci = { name: idx(["company", "name"]), person: idx(["contact person", "contact", "person"]), email: idx(["email"]), phone: idx(["phone", "tel"]), billing: idx(["billing"]), postal: idx(["postal"]), vat: idx(["vat", "tax"]), type: idx(["type"]) };
  const get = (c, i) => (i >= 0 ? (c[i] || "") : "");
  const rows = [];
  for (const line of lines.slice(1)) {
    const c = split(line);
    const name = get(c, ci.name).trim();
    if (!name) continue;
    let type = get(c, ci.type).toLowerCase().trim();
    if (!["customer", "supplier", "both"].includes(type)) type = "customer";
    rows.push({ name, type, contact_person: get(c, ci.person), email: get(c, ci.email), phone: get(c, ci.phone), billing_address: get(c, ci.billing), postal_address: get(c, ci.postal), tax_number: get(c, ci.vat), default_currency: "ZAR" });
  }
  return rows;
}

export default function Contacts() {
  const { activeEntityId, activeEntity } = useAuth();
  const [contacts, setContacts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [search, setSearch] = useState("");
  const [typeFilter, setTypeFilter] = useState("all");
  const [modal, setModal] = useState(null);
  const [sending, setSending] = useState(null);
  const sendStatement = async (c) => {
    if (!window.confirm(`Email a statement of outstanding invoices to ${c.email || c.name}?`)) return;
    setSending(c.id);
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/contacts/${c.id}/statement/email`, {});
      toast.success(`Statement (${data.invoice_count} invoice${data.invoice_count === 1 ? "" : "s"}) sent to ${data.to}`);
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSending(null); }
  };
  const csvRef = useRef(null);

  const canEdit = activeEntity && ["owner", "admin", "accountant", "bookkeeper"].includes(activeEntity.role);

  const load = () => {
    if (!activeEntityId) return;
    setLoading(true);
    client.get(`/entities/${activeEntityId}/contacts`).then((r) => { setContacts(r.data); setLoading(false); });
  };
  useEffect(load, [activeEntityId]);

  const downloadTemplate = () => {
    const header = "Company Name,Contact Person,Type,Email,Phone,Billing Address,Postal Address,VAT Number";
    const sample = 'Acme (Pty) Ltd,Jane Smith,customer,jane@acme.co.za,011 555 0100,"12 Main Rd, Sandton","PO Box 1, Sandton 2196",4900123456';
    const blob = new Blob([header + "\n" + sample + "\n"], { type: "text/csv;charset=utf-8;" });
    const a = document.createElement("a");
    a.href = URL.createObjectURL(blob); a.download = "contacts_template.csv"; a.click();
  };

  const onCsv = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = "";
    if (!f) return;
    const rows = parseContactsCsv(await f.text());
    if (!rows.length) return toast.error("No contacts found. CSV needs a header row with a Company Name column.");
    try {
      const { data } = await client.post(`/entities/${activeEntityId}/contacts/import`, { contacts: rows });
      toast.success(`Imported ${data.created} new, updated ${data.updated}`);
      load();
    } catch (err) { toast.error(formatApiErrorDetail(err.response?.data?.detail)); }
  };

  const filtered = useMemo(() => contacts.filter((c) => {
    const s = search.toLowerCase();
    const ms = !s || c.name.toLowerCase().includes(s) || (c.email || "").toLowerCase().includes(s);
    const mt = typeFilter === "all" || c.type === typeFilter || c.type === "both";
    return ms && mt;
  }), [contacts, search, typeFilter]);

  const save = async (form) => {
    try {
      if (modal.mode === "edit") await client.put(`/entities/${activeEntityId}/contacts/${modal.data.id}`, form);
      else await client.post(`/entities/${activeEntityId}/contacts`, form);
      toast.success(modal.mode === "edit" ? "Contact updated" : "Contact created");
      setModal(null); load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  const remove = async (c) => {
    if (!window.confirm(`Delete contact ${c.name}?`)) return;
    try { await client.delete(`/entities/${activeEntityId}/contacts/${c.id}`); toast.success("Contact deleted"); load(); }
    catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Sales & Purchases</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Contacts</h1>
          <p className="text-[#52525B] text-sm mt-1">{contacts.length} contacts · {activeEntity?.name}</p>
        </div>
        {canEdit && (
          <div className="flex items-center gap-2">
            <input ref={csvRef} type="file" accept=".csv,text/csv" className="hidden" onChange={onCsv} data-testid="contact-csv-input" />
            <button onClick={downloadTemplate} data-testid="download-template-button" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2.5 border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150">
              Template
            </button>
            <button onClick={() => csvRef.current?.click()} data-testid="import-contacts-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 border border-[#002FA7] text-[#002FA7] hover:bg-[#EEF2FF] transition-colors duration-150">
              <UploadSimple size={16} weight="bold" /> Import CSV
            </button>
            <button onClick={() => setModal({ mode: "create", data: EMPTY })} data-testid="add-contact-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
              <Plus size={16} weight="bold" /> Add Contact
            </button>
          </div>
        )}
      </div>

      <div className="flex items-center gap-3 mb-4 flex-wrap">
        <div className="relative flex-1 min-w-[220px] max-w-sm">
          <MagnifyingGlass size={16} className="absolute left-3 top-1/2 -translate-y-1/2 text-[#A1A1AA]" />
          <input data-testid="contact-search" value={search} onChange={(e) => setSearch(e.target.value)} placeholder="Search name or email…" className="w-full pl-9 pr-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div className="flex border border-[#E4E4E7] bg-white">
          {TYPES.map((t) => (
            <button key={t} data-testid={`contact-filter-${t}`} onClick={() => setTypeFilter(t)} className={`px-3 py-2.5 text-xs font-semibold uppercase tracking-wider transition-colors duration-150 border-r border-[#E4E4E7] last:border-0 ${typeFilter === t ? "bg-[#002FA7] text-white" : "text-[#52525B] hover:bg-[#F8F9FA]"}`}>{t}</button>
          ))}
        </div>
      </div>

      <div className="bg-white border border-[#E4E4E7]">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              {["Company", "Contact Person", "Type", "Email", "Phone", "VAT No.", ""].map((h, i) => (
                <th key={i} className={`px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left ${i === 6 ? "text-right" : ""}`}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : filtered.length === 0 ? <tr><td colSpan={7} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">No contacts yet.</td></tr>
            : filtered.map((c) => (
              <tr key={c.id} data-testid={`contact-row-${c.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150 group">
                <td className="px-4 py-2.5 text-sm font-medium flex items-center gap-2"><UserCircle size={18} className="text-[#A1A1AA]" weight="fill" />{c.name}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{c.contact_person || "—"}</td>
                <td className="px-4 py-2.5"><span className="text-[10px] uppercase font-bold tracking-wider px-2 py-0.5 border border-[#E4E4E7] text-[#52525B] capitalize">{c.type}</span></td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{c.email || "—"}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B]">{c.phone || "—"}</td>
                <td className="px-4 py-2.5 text-sm text-[#52525B] font-mono-plex">{c.tax_number || "—"}</td>
                <td className="px-4 py-2.5 text-right">
                  {canEdit && (
                    <div className="inline-flex items-center gap-1 opacity-0 group-hover:opacity-100 transition-opacity duration-150">
                      {c.type !== "supplier" && <button onClick={() => sendStatement(c)} disabled={sending === c.id} data-testid={`statement-contact-${c.id}`} title="Email statement of outstanding invoices" className="p-1.5 hover:bg-[#DBEAFE] text-[#002FA7] disabled:opacity-40"><Receipt size={15} weight="bold" /></button>}
                      <button onClick={() => setModal({ mode: "edit", data: c })} data-testid={`edit-contact-${c.id}`} className="p-1.5 hover:bg-[#E4E4E7]"><PencilSimple size={15} weight="bold" /></button>
                      <button onClick={() => remove(c)} data-testid={`delete-contact-${c.id}`} className="p-1.5 hover:bg-[#FEE2E2] text-[#E11D48]"><Trash size={15} weight="bold" /></button>
                    </div>
                  )}
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      {modal && <ContactModal modal={modal} onClose={() => setModal(null)} onSave={save} />}
    </div>
  );
}

function ContactModal({ modal, onClose, onSave }) {
  const [form, setForm] = useState(modal.data);
  const set = (k, v) => setForm((f) => ({ ...f, [k]: v }));
  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-md fade-up" onClick={(e) => e.stopPropagation()} data-testid="contact-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">{modal.mode === "edit" ? "Edit Contact" : "New Contact"}</h3></div>
        <div className="p-6 space-y-4">
          <Field label="Company Name"><input data-testid="contact-name-input" value={form.name} onChange={(e) => set("name", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Contact Person"><input data-testid="contact-person-input" value={form.contact_person} onChange={(e) => set("contact_person", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
            <Field label="Type">
              <select data-testid="contact-type-select" value={form.type} onChange={(e) => set("type", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein capitalize">
                {["customer", "supplier", "both"].map((t) => <option key={t} value={t}>{t}</option>)}
              </select>
            </Field>
          </div>
          <div className="grid grid-cols-2 gap-3">
            <Field label="Email"><input data-testid="contact-email-input" value={form.email} onChange={(e) => set("email", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
            <Field label="Phone"><input data-testid="contact-phone-input" value={form.phone} onChange={(e) => set("phone", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          </div>
          <Field label="Billing Address"><textarea data-testid="contact-address-input" value={form.billing_address} onChange={(e) => set("billing_address", e.target.value)} rows={2} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          <Field label="Postal Address"><textarea data-testid="contact-postal-input" value={form.postal_address} onChange={(e) => set("postal_address", e.target.value)} rows={2} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></Field>
          <Field label="VAT Number"><input data-testid="contact-tax-input" value={form.tax_number} onChange={(e) => set("tax_number", e.target.value)} className="w-full px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" /></Field>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA] transition-colors duration-150">Cancel</button>
          <button onClick={() => onSave(form)} disabled={!form.name} data-testid="contact-save" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150 disabled:opacity-50">Save</button>
        </div>
      </div>
    </div>
  );
}

function Field({ label, children }) {
  return <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{label}</label><div className="mt-1">{children}</div></div>;
}
