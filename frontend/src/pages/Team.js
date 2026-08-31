import React, { useEffect, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { formatApiErrorDetail } from "../api";
import { UserPlus, ShieldCheck } from "@phosphor-icons/react";
import { toast } from "sonner";

const ROLES = ["owner", "admin", "accountant", "bookkeeper", "viewer"];

export default function Team() {
  const { entities, user } = useAuth();
  const [users, setUsers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState("");
  const [invite, setInvite] = useState(false);

  const manageable = entities.filter((e) => ["owner", "admin"].includes(e.role));

  const load = () => {
    setLoading(true);
    client.get("/team/users").then((r) => { setUsers(r.data); setLoading(false); })
      .catch((e) => { setError(formatApiErrorDetail(e.response?.data?.detail)); setLoading(false); });
  };
  useEffect(load, []);

  const changeRole = async (uid, entityId, role) => {
    try {
      if (role === "none") { await client.delete("/team/roles", { params: { user_id: uid, entity_id: entityId } }); }
      else { await client.put("/team/roles", { user_id: uid, entity_id: entityId, role }); }
      toast.success("Access updated");
      load();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
  };

  if (error) return <div className="p-8"><div className="bg-[#FEF2F2] border border-[#FECACA] text-[#E11D48] px-4 py-3 text-sm">{error}</div></div>;

  return (
    <div className="p-8">
      <div className="flex items-end justify-between mb-6 flex-wrap gap-4">
        <div>
          <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Administration</div>
          <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Team & Access</h1>
          <p className="text-[#52525B] text-sm mt-1">Assign each colleague a role per entity. You manage {manageable.length} of {entities.length} entities.</p>
        </div>
        <button onClick={() => setInvite(true)} data-testid="invite-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2.5 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150">
          <UserPlus size={16} weight="bold" /> Invite Colleague
        </button>
      </div>

      <div className="bg-white border border-[#E4E4E7] overflow-x-auto">
        <table className="w-full min-w-[900px]">
          <thead>
            <tr className="border-b border-[#E4E4E7]">
              <th className="px-4 py-3 text-xs font-semibold uppercase tracking-wider text-[#A1A1AA] text-left sticky left-0 bg-white">Member</th>
              {entities.map((e) => (
                <th key={e.id} className="px-3 py-3 text-[10px] font-semibold uppercase tracking-wider text-[#A1A1AA] text-center whitespace-nowrap">{e.name.replace("Hapo ", "")}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {loading ? <tr><td colSpan={entities.length + 1} className="px-4 py-10 text-center text-sm text-[#A1A1AA]">Loading…</td></tr>
            : users.map((u) => (
              <tr key={u.id} data-testid={`team-row-${u.id}`} className="border-b border-[#F4F4F5] hover:bg-[#F8F9FA] transition-colors duration-150">
                <td className="px-4 py-2.5 sticky left-0 bg-white">
                  <div className="text-sm font-medium flex items-center gap-2">
                    {u.full_name || u.email}
                    {u.id === user?.id && <span className="text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 border border-[#002FA7] text-[#002FA7]">You</span>}
                  </div>
                  <div className="text-xs text-[#A1A1AA]">{u.email}</div>
                </td>
                {entities.map((e) => {
                  const canManage = manageable.some((m) => m.id === e.id);
                  const cur = u.roles[e.id] || "none";
                  return (
                    <td key={e.id} className="px-2 py-2.5 text-center">
                      <select
                        data-testid={`role-${u.id}-${e.id}`}
                        value={cur}
                        disabled={!canManage}
                        onChange={(ev) => changeRole(u.id, e.id, ev.target.value)}
                        className={`text-xs px-2 py-1.5 border capitalize ${cur === "none" ? "text-[#A1A1AA] border-[#E4E4E7]" : "text-[#09090B] border-[#E4E4E7] bg-white"} ${canManage ? "focus-klein cursor-pointer" : "opacity-60 cursor-not-allowed"}`}
                      >
                        <option value="none">—</option>
                        {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                      </select>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 flex items-start gap-2 text-xs text-[#52525B]">
        <ShieldCheck size={16} weight="bold" className="text-[#002FA7] shrink-0 mt-0.5" />
        <span>Roles: <b>owner/admin</b> manage access & void entries · <b>accountant</b> full ledger · <b>bookkeeper</b> post entries/invoices · <b>viewer</b> read-only. You can only edit columns for entities you own or administer.</span>
      </div>

      {invite && <InviteModal entities={manageable} onClose={() => setInvite(false)} onDone={() => { setInvite(false); load(); }} />}
    </div>
  );
}

function InviteModal({ entities, onClose, onDone }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [roles, setRoles] = useState({});
  const [saving, setSaving] = useState(false);

  const submit = async () => {
    const roleList = Object.entries(roles).filter(([, r]) => r && r !== "none").map(([entity_id, role]) => ({ entity_id, role }));
    if (!email || !name || !password) return toast.error("Fill in name, email and a temporary password");
    if (roleList.length === 0) return toast.error("Assign at least one entity role");
    setSaving(true);
    try {
      await client.post("/team/invite", { email, full_name: name, password, roles: roleList });
      toast.success("Colleague added");
      onDone();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setSaving(false); }
  };

  return (
    <div className="fixed inset-0 z-50 bg-black/40 flex items-center justify-center p-4" onClick={onClose}>
      <div className="bg-white border border-[#E4E4E7] w-full max-w-lg fade-up max-h-[90vh] overflow-auto" onClick={(e) => e.stopPropagation()} data-testid="invite-modal">
        <div className="px-6 py-4 border-b border-[#E4E4E7]"><h3 className="font-chivo font-bold text-lg tracking-tight">Invite Colleague</h3></div>
        <div className="p-6 space-y-4">
          <div className="grid grid-cols-2 gap-3">
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Full name</label><input data-testid="invite-name" value={name} onChange={(e) => setName(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
            <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Temp password</label><input data-testid="invite-password" value={password} onChange={(e) => setPassword(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          </div>
          <div><label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Email</label><input data-testid="invite-email" type="email" value={email} onChange={(e) => setEmail(e.target.value)} className="w-full mt-1 px-3 py-2 bg-white border border-[#E4E4E7] text-sm focus-klein" /></div>
          <div>
            <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Entity roles</label>
            <div className="mt-2 border border-[#E4E4E7] divide-y divide-[#F4F4F5]">
              {entities.map((e) => (
                <div key={e.id} className="flex items-center justify-between px-3 py-2">
                  <span className="text-sm">{e.name}</span>
                  <select data-testid={`invite-role-${e.id}`} value={roles[e.id] || "none"} onChange={(ev) => setRoles((r) => ({ ...r, [e.id]: ev.target.value }))} className="text-xs px-2 py-1.5 border border-[#E4E4E7] capitalize focus-klein">
                    <option value="none">No access</option>
                    {ROLES.map((r) => <option key={r} value={r}>{r}</option>)}
                  </select>
                </div>
              ))}
            </div>
          </div>
        </div>
        <div className="px-6 py-4 border-t border-[#E4E4E7] flex justify-end gap-2">
          <button onClick={onClose} className="px-4 py-2 text-sm font-medium border border-[#E4E4E7] hover:bg-[#F8F9FA]">Cancel</button>
          <button onClick={submit} disabled={saving} data-testid="invite-submit" className="px-4 py-2 text-sm font-semibold bg-[#002FA7] hover:bg-[#00227A] text-white disabled:opacity-50">Send Invite</button>
        </div>
      </div>
    </div>
  );
}
