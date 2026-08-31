import React, { useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import client, { entityLogoUrl, formatApiErrorDetail } from "../api";
import { UploadSimple, Trash, Buildings, Bank, Image as ImageIcon } from "@phosphor-icons/react";
import { toast } from "sonner";

export default function Settings() {
  const { entities, activeEntity, activeEntityId, loadEntities } = useAuth();
  const canEdit = activeEntity && ["owner", "admin"].includes(activeEntity.role);

  return (
    <div className="p-8 max-w-3xl">
      <div className="mb-6">
        <div className="text-xs uppercase tracking-widest text-[#A1A1AA] font-semibold">Administration</div>
        <h1 className="font-chivo font-black text-4xl tracking-tighter mt-1">Company Branding</h1>
        <p className="text-[#52525B] text-sm mt-1">Upload a logo for each business. The <b>Hapo Group</b> logo also appears on the sign-in page.</p>
      </div>

      {!canEdit && (
        <div className="mb-4 bg-[#FEF9E7] border border-[#FDE68A] text-[#92400E] px-4 py-3 text-sm">
          You need an owner or admin role on <b>{activeEntity?.name}</b> to change its logo. You can still view logos below.
        </div>
      )}

      <LogoUploader
        entity={activeEntity}
        entityId={activeEntityId}
        canEdit={canEdit}
        onChange={loadEntities}
        highlight
      />

      <BrandColorPicker entity={activeEntity} entityId={activeEntityId} canEdit={canEdit} onChange={loadEntities} />

      <h2 className="font-chivo font-bold text-lg tracking-tight mt-10 mb-3">All Entities</h2>
      <div className="grid sm:grid-cols-2 gap-3">
        {entities.map((e) => (
          <EntityLogoCard key={e.id} entity={e} />
        ))}
      </div>
    </div>
  );
}

function LogoUploader({ entity, entityId, canEdit, onChange, highlight }) {
  const inputRef = useRef(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);

  if (!entity) return null;
  const version = entity.logo_version || "";
  const currentSrc = preview || (entity.has_logo ? entityLogoUrl(entityId, version) : null);

  const onFile = async (ev) => {
    const file = ev.target.files?.[0];
    ev.target.value = "";
    if (!file) return;
    if (file.size > 2 * 1024 * 1024) return toast.error("Logo must be under 2 MB");
    setPreview(URL.createObjectURL(file));
    setBusy(true);
    const form = new FormData();
    form.append("file", file);
    try {
      await client.post(`/entities/${entityId}/logo`, form, { headers: { "Content-Type": "multipart/form-data" } });
      toast.success("Logo updated");
      await onChange();
      setPreview(null);
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
      setPreview(null);
    } finally {
      setBusy(false);
    }
  };

  const remove = async () => {
    if (!window.confirm(`Remove the logo for ${entity.name}?`)) return;
    setBusy(true);
    try {
      await client.delete(`/entities/${entityId}/logo`);
      toast.success("Logo removed");
      await onChange();
    } catch (e) {
      toast.error(formatApiErrorDetail(e.response?.data?.detail));
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className={`border p-6 flex items-center gap-6 ${highlight ? "bg-white border-[#002FA7]" : "bg-white border-[#E4E4E7]"}`} data-testid="logo-uploader">
      <div className="w-28 h-28 shrink-0 border border-[#E4E4E7] bg-[#F8F9FA] flex items-center justify-center overflow-hidden">
        {currentSrc ? (
          <img src={currentSrc} alt={`${entity.name} logo`} className="w-full h-full object-contain" data-testid="logo-preview" />
        ) : (
          <div className="flex flex-col items-center text-[#A1A1AA]">
            {entity.entity_type === "holding" ? <Bank size={28} weight="bold" /> : <Buildings size={28} weight="bold" />}
            <span className="text-[10px] mt-1 uppercase tracking-wider">No logo</span>
          </div>
        )}
      </div>
      <div className="flex-1">
        <div className="flex items-center gap-2">
          <span className="font-chivo font-bold text-lg tracking-tight">{entity.name}</span>
          <span className={`text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 border ${entity.entity_type === "holding" ? "border-[#002FA7] text-[#002FA7]" : "border-[#E4E4E7] text-[#A1A1AA]"}`}>
            {entity.entity_type === "holding" ? "Holding" : "Subsidiary"}
          </span>
        </div>
        <p className="text-xs text-[#52525B] mt-1">PNG, JPG, SVG or WEBP · up to 2 MB. Transparent PNG recommended.</p>
        {canEdit && (
          <div className="flex items-center gap-2 mt-3">
            <input ref={inputRef} type="file" accept="image/*" className="hidden" onChange={onFile} data-testid="logo-file-input" />
            <button onClick={() => inputRef.current?.click()} disabled={busy} data-testid="upload-logo-button" className="flex items-center gap-1.5 text-sm font-semibold px-4 py-2 bg-[#002FA7] hover:bg-[#00227A] text-white transition-colors duration-150 disabled:opacity-50">
              <UploadSimple size={16} weight="bold" /> {busy ? "Uploading…" : entity.has_logo ? "Replace Logo" : "Upload Logo"}
            </button>
            {entity.has_logo && (
              <button onClick={remove} disabled={busy} data-testid="remove-logo-button" className="flex items-center gap-1.5 text-sm font-medium px-3 py-2 border border-[#E4E4E7] hover:bg-[#FEE2E2] hover:text-[#E11D48] transition-colors duration-150">
                <Trash size={16} weight="bold" /> Remove
              </button>
            )}
          </div>
        )}
      </div>
    </div>
  );
}

function BrandColorPicker({ entity, entityId, canEdit, onChange }) {
  const PRESETS = ["#002FA7", "#0B7A4B", "#B91C1C", "#7C3AED", "#B45309", "#0E7490", "#BE185D", "#09090B"];
  const [color, setColor] = useState(entity?.brand_color || "#002FA7");
  const [busy, setBusy] = useState(false);
  React.useEffect(() => { setColor(entity?.brand_color || "#002FA7"); }, [entity?.id, entity?.brand_color]);
  if (!entity) return null;

  const save = async (c) => {
    setColor(c);
    if (!canEdit) return;
    setBusy(true);
    try {
      await client.put(`/entities/${entityId}/brand-color`, { brand_color: c });
      document.documentElement.style.setProperty("--brand", c);
      toast.success("Brand colour updated");
      await onChange();
    } catch (e) { toast.error(formatApiErrorDetail(e.response?.data?.detail)); }
    finally { setBusy(false); }
  };

  return (
    <div className="border border-[#E4E4E7] bg-white p-6 mt-4" data-testid="brand-color-picker">
      <div className="flex items-center gap-2">
        <span className="font-chivo font-bold text-lg tracking-tight">Brand Colour</span>
        <span className="w-6 h-6 border border-[#E4E4E7]" style={{ background: color }} data-testid="brand-color-swatch" />
      </div>
      <p className="text-xs text-[#52525B] mt-1">Accents this business's dashboard, buttons and PDF documents.</p>
      {canEdit ? (
        <div className="flex items-center gap-3 mt-4 flex-wrap">
          {PRESETS.map((c) => (
            <button key={c} onClick={() => save(c)} disabled={busy} data-testid={`brand-preset-${c.replace('#','')}`} className={`w-9 h-9 border-2 transition-transform hover:scale-110 ${color.toLowerCase() === c.toLowerCase() ? "border-[#09090B]" : "border-transparent"}`} style={{ background: c }} title={c} />
          ))}
          <label className="flex items-center gap-2 ml-2 text-sm text-[#52525B]">
            Custom
            <input type="color" value={color} onChange={(e) => save(e.target.value)} data-testid="brand-color-input" className="w-9 h-9 border border-[#E4E4E7] cursor-pointer bg-white" />
          </label>
        </div>
      ) : (
        <div className="text-xs text-[#A1A1AA] mt-3">Owner/admin can change this.</div>
      )}
    </div>
  );
}

function EntityLogoCard({ entity }) {
  const src = entity.has_logo ? entityLogoUrl(entity.id, entity.logo_version) : null;
  return (
    <div className="border border-[#E4E4E7] bg-white p-4 flex items-center gap-3">
      <div className="w-14 h-14 shrink-0 border border-[#E4E4E7] bg-[#F8F9FA] flex items-center justify-center overflow-hidden">
        {src ? <img src={src} alt="" className="w-full h-full object-contain" /> : <ImageIcon size={20} className="text-[#A1A1AA]" />}
      </div>
      <div className="min-w-0 flex-1">
        <div className="text-sm font-medium truncate">{entity.name}</div>
        <div className="text-xs text-[#A1A1AA]">{entity.has_logo ? "Logo set" : "No logo"}</div>
      </div>
      <span className="w-4 h-4 shrink-0 border border-[#E4E4E7]" style={{ background: entity.brand_color || "#002FA7" }} title="Brand colour" />
    </div>
  );
}
