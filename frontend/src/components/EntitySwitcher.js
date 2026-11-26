import React, { useState, useRef, useEffect } from "react";
import { useAuth } from "../context/AuthContext";
import { entityLogoUrl } from "../api";
import { CaretDown, Check, Buildings, Bank } from "@phosphor-icons/react";

const staticEntityLogos = {
  "hapo electronics": "electonics.svg",
  "hapo technology": "HapoTech.svg",
  "hapo media": "HapoMedia.svg",
  "hapo payment solutions": "pay.svg",
  "hapo cloud": "HapoCloud.svg",
  "hapo cloud solutions": "HapoCloud.svg",
  "hapo energy solutions": "Hapo.svg",
  "hapo group": "Hapo2.svg",
};

export function EntityMark({ entity, size = 28, compact = false }) {
  const px = `${size}px`;
  const markWidth = compact ? px : `${size * 2}px`;
  const staticLogo = staticEntityLogos[entity.name?.trim().toLowerCase()];
  const logo = staticLogo
    ? `/logos/${staticLogo}`
    : entity.has_logo
      ? entityLogoUrl(entity.id, entity.logo_version)
      : null;
  const [logoFailed, setLogoFailed] = useState(false);

  useEffect(() => {
    setLogoFailed(false);
  }, [logo]);

  if (logo && !logoFailed) {
    return (
      <div className="shrink-0 overflow-hidden flex items-center justify-center" style={{ width: markWidth, height: px }}>
        <img src={logo} alt="" className="w-full h-full object-contain" onError={() => setLogoFailed(true)} />
      </div>
    );
  }
  return (
    <div className="shrink-0 flex items-center" style={{ width: markWidth, height: px }}>
      <div className={`flex items-center justify-center ${entity.entity_type === "holding" ? "bg-[#002FA7]" : "bg-[#09090B]"}`} style={{ width: px, height: px }}>
        {entity.entity_type === "holding" ? <Bank size={size * 0.55} weight="bold" color="#fff" /> : <Buildings size={size * 0.55} weight="bold" color="#fff" />}
      </div>
    </div>
  );
}

export function EntitySwitcher() {
  const { entities, activeEntity, switchEntity } = useAuth();
  const [open, setOpen] = useState(false);
  const ref = useRef(null);

  useEffect(() => {
    const h = (e) => {
      if (ref.current && !ref.current.contains(e.target)) setOpen(false);
    };
    document.addEventListener("mousedown", h);
    return () => document.removeEventListener("mousedown", h);
  }, []);

  if (!activeEntity) return null;

  return (
    <div className="relative w-full md:w-auto" ref={ref}>
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        data-testid="entity-switcher-button"
        className="flex w-full items-center gap-3 px-4 py-2 bg-white border border-[#E4E4E7] hover:border-[#002FA7] transition-colors duration-150 md:w-auto md:min-w-[280px]"
        aria-label={`Switch company. Current company: ${activeEntity.name}`}
        aria-expanded={open}
        aria-controls="entity-switcher-dropdown"
      >
        <EntityMark entity={activeEntity} size={34} />
        <div className="flex-1 min-w-0 text-left">
          <div className="font-chivo font-bold text-sm leading-tight tracking-tight truncate">{activeEntity.name}</div>
          <div className="text-[9px] uppercase tracking-wider text-[#A1A1AA] truncate">
            {activeEntity.entity_type === "holding" ? "Holding · Consolidation" : "Subsidiary"}
          </div>
        </div>
        <CaretDown size={16} weight="bold" className={`transition-transform duration-150 ${open ? "rotate-180" : ""}`} />
      </button>

      {open && (
        <div
          className="entity-switcher-dropdown absolute top-full left-0 z-50 mt-1 max-h-[70vh] w-full overflow-auto"
          id="entity-switcher-dropdown"
          data-testid="entity-switcher-dropdown"
        >
          {entities.map((e) => {
            const active = e.id === activeEntity.id;
            return (
              <button
                key={e.id}
                data-testid={`entity-option-${e.id}`}
                onClick={() => {
                  switchEntity(e.id);
                  setOpen(false);
                }}
                className={`w-full flex items-center gap-3 px-4 py-2.5 text-left transition-colors duration-150 border-b border-[#F4F4F5] last:border-0 ${
                  active ? "bg-[#F4F4F5]" : "hover:bg-[#F8F9FA]"
                }`}
              >
                <EntityMark entity={e} size={30} />
                <div className="flex-1">
                  <div className="text-sm font-medium leading-tight">{e.name}</div>
                  <div className="text-[10px] text-[#A1A1AA]">
                    {e.role} · {e.base_currency}
                  </div>
                </div>
                <span
                  className={`text-[9px] uppercase font-bold tracking-wider px-1.5 py-0.5 border ${
                    e.entity_type === "holding"
                      ? "border-[#002FA7] text-[#002FA7]"
                      : "border-[#E4E4E7] text-[#A1A1AA]"
                  }`}
                >
                  {e.entity_type === "holding" ? "Holding" : "Sub"}
                </span>
                {active && <Check size={16} weight="bold" className="text-[#002FA7]" />}
              </button>
            );
          })}
        </div>
      )}
    </div>
  );
}
