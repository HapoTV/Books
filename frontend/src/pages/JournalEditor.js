import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { zar, zarPlain, formatApiErrorDetail } from "../api";
import { useNavigate, useParams } from "react-router-dom";
import { Plus, Trash, ArrowLeft, CheckCircle, Warning, FloppyDisk } from "@phosphor-icons/react";
import { toast } from "sonner";

const today = () => new Date().toISOString().slice(0, 10);
const blankLine = () => ({ key: Math.random().toString(36).slice(2), account_id: "", debit: "", credit: "", description: "" });

export default function JournalEditor() {
  const { activeEntityId, activeEntity } = useAuth();
  const navigate = useNavigate();
  const { id } = useParams();
  const isEdit = id && id !== "new";

  const [accounts, setAccounts] = useState([]);
  const [date, setDate] = useState(today());
  const [reference, setReference] = useState("");
  const [narration, setNarration] = useState("");
  const [status, setStatus] = useState("posted");
  const [lines, setLines] = useState([blankLine(), blankLine()]);
  const [loading, setLoading] = useState(false);
  const [existingStatus, setExistingStatus] = useState(null);

  useEffect(() => {
    if (!activeEntityId) return;
    client.get(`/entities/${activeEntityId}/accounts`, { params: { include_inactive: false } }).then((r) => setAccounts(r.data));
  }, [activeEntityId]);

  useEffect(() => {
    if (!isEdit || !activeEntityId) return;
    client.get(`/entities/${activeEntityId}/journal-entries/${id}`).then((r) => {
      const e = r.data;
      setDate(e.date);
      setReference(e.reference);
      setNarration(e.narration || "");
      setStatus(e.status === "void" ? "posted" : e.status);
      setExistingStatus(e.status);
      setLines(e.lines.map((l) => ({ key: l.id, account_id: l.account_id, debit: l.debit || "", credit: l.credit || "", description: l.description || "" })));
    });
  }, [isEdit, id, activeEntityId]);

  const updateLine = (key, field, value) => {
    setLines((ls) =>
      ls.map((l) => {
        if (l.key !== key) return l;
        const next = { ...l, [field]: value };
        // ensure only one of debit/credit
        if (field === "debit" && value) next.credit = "";
        if (field === "credit" && value) next.debit = "";
        return next;
      })
    );
  };

  const addLine = () => setLines((ls) => [...ls, blankLine()]);
  const removeLine = (key) => setLines((ls) => (ls.length <= 2 ? ls : ls.filter((l) => l.key !== key)));

  const totalDebit = lines.reduce((s, l) => s + (parseFloat(l.debit) || 0), 0);
  const totalCredit = lines.reduce((s, l) => s + (parseFloat(l.credit) || 0), 0);
  const diff = Math.round((totalDebit - totalCredit) * 100) / 100;
  const balanced = diff === 0 && totalDebit > 0;

  const save = async () => {
    const payloadLines = lines
      .filter((l) => l.account_id && ((parseFloat(l.debit) || 0) > 0 || (parseFloat(l.credit) || 0) > 0))
      .map((l) => ({ account_id: l.account_id, debit: parseFloat(l.debit) || 0, credit: parseFloat(l.credit) || 0, description: l.description }));

    if (payloadLines.length < 2) return toast.error("Add at least two lines with amounts");
    if (!balanced) return toast.error("Debits must equal Credits before posting");

    setLoading(true);
    try {
      const body = { date, reference, narration, status, lines: payloadLines };
      if (isEdit) {
        await client.put(`/entities/${activeEntityId}/journal-entries/${id}`, body);
        toast.success("Journal entry updated");
      } else {
        await client.post(`/entities/${activeEntityId}/journal-entries`, body);
        toast.success("Journal entry posted");
      }
      navigate("/journals");
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="p-8 pb-28">
      <button onClick={() => navigate("/journals")} data-testid="back-to-journals" className="flex items-center gap-1.5 text-sm text-[#52525B] hover:text-[#002FA7] transition-colors duration-150 mb-4">
        <ArrowLeft size={16} weight="bold" /> Back to journal entries
      </button>

      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">General Ledger</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">{isEdit ? "Edit Journal Entry" : "New Journal Entry"}</h1>
          <p className="text-[#52525B] text-sm mt-1">{activeEntity?.name} · double-entry · {activeEntity?.base_currency}</p>
        </div>
      </div>

      {existingStatus === "void" && (
        <div className="mb-4 text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-4 py-2">This entry was voided. Saving will re-activate it.</div>
      )}

      {/* Header fields */}
      <div className="bg-white border border-[#E4E4E7] p-6 grid grid-cols-1 md:grid-cols-4 gap-4">
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Date</label>
          <input type="date" data-testid="journal-date" value={date} onChange={(e) => setDate(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
        <div>
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Reference</label>
          <input data-testid="journal-reference" value={reference} onChange={(e) => setReference(e.target.value)} placeholder="Auto (JE-…)" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein font-mono-plex" />
        </div>
        <div className="md:col-span-2">
          <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Narration</label>
          <input data-testid="journal-narration" value={narration} onChange={(e) => setNarration(e.target.value)} placeholder="Description of this entry" className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" />
        </div>
      </div>

      {/* Line grid */}
      <div className="bg-white border border-[#E4E4E7] border-t-0 mt-0">
        <table className="w-full">
          <thead>
            <tr className="border-b border-[#E4E4E7] bg-[#F8F9FA]">
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left w-[32%]">Account</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left">Description</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[16%]">Debit</th>
              <th className="px-3 py-2.5 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-right w-[16%]">Credit</th>
              <th className="w-10"></th>
            </tr>
          </thead>
          <tbody>
            {lines.map((l) => (
              <tr key={l.key} data-testid="journal-line" className="border-b border-[#F4F4F5]">
                <td className="border-r border-[#F4F4F5]">
                  <select
                    data-testid="line-account"
                    value={l.account_id}
                    onChange={(e) => updateLine(l.key, "account_id", e.target.value)}
                    className="cell-input"
                  >
                    <option value="">Select account…</option>
                    {accounts.map((a) => (
                      <option key={a.id} value={a.id}>{a.code} — {a.name}</option>
                    ))}
                  </select>
                </td>
                <td className="border-r border-[#F4F4F5]">
                  <input data-testid="line-description" value={l.description} onChange={(e) => updateLine(l.key, "description", e.target.value)} placeholder="Line note" className="cell-input" />
                </td>
                <td className="border-r border-[#F4F4F5]">
                  <input data-testid="line-debit" type="number" step="0.01" min="0" value={l.debit} onChange={(e) => updateLine(l.key, "debit", e.target.value)} placeholder="0.00" className="cell-input num" />
                </td>
                <td className="border-r border-[#F4F4F5]">
                  <input data-testid="line-credit" type="number" step="0.01" min="0" value={l.credit} onChange={(e) => updateLine(l.key, "credit", e.target.value)} placeholder="0.00" className="cell-input num" />
                </td>
                <td className="text-center">
                  <button onClick={() => removeLine(l.key)} data-testid="remove-line" disabled={lines.length <= 2} className="p-1.5 text-[#A1A1AA] hover:text-[#E11D48] disabled:opacity-30 transition-colors duration-150">
                    <Trash size={15} weight="bold" />
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
        <div className="p-3">
          <button onClick={addLine} data-testid="add-line" className="flex items-center gap-1.5 text-sm font-medium text-[#002FA7] hover:text-[#00227A] transition-colors duration-150">
            <Plus size={15} weight="bold" /> Add line
          </button>
        </div>
      </div>

      {/* Sticky balance bar */}
      <div className="fixed bottom-0 left-0 md:left-56 right-0 bg-white border-t border-[#E4E4E7] px-8 py-3 flex items-center justify-between z-30">
        <div className="flex items-center gap-8">
          <div>
            <div className="text-[10px] uppercase tracking-wider text-[#A1A1AA] font-semibold">Total Debit</div>
            <div className="font-chivo font-bold text-lg tabular" data-testid="total-debit">R {zarPlain(totalDebit)}</div>
          </div>
          <div>
            <div className="text-[10px] uppercase tracking-wider text-[#A1A1AA] font-semibold">Total Credit</div>
            <div className="font-chivo font-bold text-lg tabular" data-testid="total-credit">R {zarPlain(totalCredit)}</div>
          </div>
          <div className="h-10 w-px bg-[#E4E4E7]" />
          {balanced ? (
            <div className="flex items-center gap-2 text-[#009951]" data-testid="balance-status-ok">
              <CheckCircle size={20} weight="fill" />
              <span className="text-sm font-semibold">Balanced</span>
            </div>
          ) : (
            <div className="flex items-center gap-2 text-[#E11D48]" data-testid="balance-status-error">
              <Warning size={20} weight="fill" />
              <span className="text-sm font-semibold">
                Out of balance by R {zarPlain(Math.abs(diff))}
              </span>
            </div>
          )}
        </div>
        <div className="flex items-center gap-3">
          <select data-testid="journal-status" value={status} onChange={(e) => setStatus(e.target.value)} className="px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein capitalize">
            <option value="posted">Posted</option>
            <option value="draft">Draft</option>
          </select>
          <button
            onClick={save}
            disabled={loading || (status === "posted" && !balanced)}
            data-testid="save-journal-button"
            className="flex items-center gap-2 bg-[#002FA7] hover:bg-[#00227A] text-white text-sm font-semibold px-5 py-2.5 transition-colors duration-150 disabled:opacity-50"
          >
            <FloppyDisk size={16} weight="bold" />
            {loading ? "Saving…" : isEdit ? "Update Entry" : "Save Entry"}
          </button>
        </div>
      </div>
    </div>
  );
}
