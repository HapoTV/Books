import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { EntitySwitcher } from "./EntitySwitcher";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mockSwitchEntity = jest.fn();
const mockEntities = [
  { id: "electronics", name: "Hapo Electronics", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "technology", name: "Hapo Technology", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "media", name: "Hapo Media", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "payment", name: "Hapo Payment Solutions", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "cloud", name: "Hapo Cloud Solutions", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "energy", name: "Hapo Energy Solutions", role: "admin", base_currency: "ZAR", entity_type: "subsidiary", has_logo: true },
  { id: "group", name: "Hapo Group", role: "owner", base_currency: "ZAR", entity_type: "holding", has_logo: true },
];
const mockUseAuth = jest.fn();

jest.mock("../context/AuthContext", () => ({
  useAuth: () => mockUseAuth(),
}));

jest.mock("../api", () => ({
  entityLogoUrl: (id) => `/uploaded/${id}.svg`,
}));

describe("EntitySwitcher company logos", () => {
  let container;
  let root;

  beforeEach(() => {
    mockUseAuth.mockReturnValue({ entities: mockEntities, activeEntity: mockEntities[0], switchEntity: mockSwitchEntity });
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
  });

  it("shows each company's matching static logo in the selector", () => {
    act(() => root.render(<EntitySwitcher />));
    const switcherButton = container.querySelector('[data-testid="entity-switcher-button"]');
    expect(switcherButton.getAttribute("aria-expanded")).toBe("false");
    expect(switcherButton.className).toContain("w-full");
    expect(switcherButton.className).toContain("md:min-w-[280px]");
    act(() => switcherButton.click());
    expect(switcherButton.getAttribute("aria-expanded")).toBe("true");

    expect(container.querySelector('[data-testid="entity-switcher-dropdown"]').className)
      .toContain("entity-switcher-dropdown");
    const activeLogo = container.querySelector('[data-testid="entity-switcher-button"] img');
    expect(activeLogo.parentElement.style.width).toBe("68px");
    expect(activeLogo.parentElement.style.height).toBe("34px");
    const electronicsLogo = container.querySelector('[data-testid="entity-option-electronics"] img');
    expect(electronicsLogo.getAttribute("src")).toBe("/logos/electonics.svg");
    expect(electronicsLogo.parentElement.style.width).toBe("60px");
    expect(electronicsLogo.parentElement.style.height).toBe("30px");
    expect(electronicsLogo.parentElement.className).not.toContain("border");
    expect(electronicsLogo.parentElement.className).not.toContain("bg-white");
    expect(container.querySelector('[data-testid="entity-option-technology"] img').getAttribute("src")).toBe("/logos/HapoTech.svg");
    expect(container.querySelector('[data-testid="entity-option-media"] img').getAttribute("src")).toBe("/logos/HapoMedia.svg");
    expect(container.querySelector('[data-testid="entity-option-payment"] img').getAttribute("src")).toBe("/logos/pay.svg");
    expect(container.querySelector('[data-testid="entity-option-cloud"] img').getAttribute("src")).toBe("/logos/HapoCloud.svg");
    expect(container.querySelector('[data-testid="entity-option-energy"] img').getAttribute("src")).toBe("/logos/Hapo.svg");
    expect(container.querySelector('[data-testid="entity-option-group"] img').getAttribute("src")).toBe("/logos/Hapo2.svg");
  });

  it("uses the supplied logo for mapped entities even if an uploaded logo exists", () => {
    act(() => root.render(<EntitySwitcher />));
    expect(container.querySelector('[data-testid="entity-switcher-button"] img').getAttribute("src")).toBe("/logos/electonics.svg");
  });

  it("uses an uploaded logo for an entity without a supplied static logo", () => {
    const entityWithUpload = { ...mockEntities[0], id: "other", name: "Other Company" };
    mockUseAuth.mockReturnValue({ entities: [entityWithUpload], activeEntity: entityWithUpload, switchEntity: mockSwitchEntity });

    act(() => root.render(<EntitySwitcher />));

    expect(container.querySelector('[data-testid="entity-switcher-button"] img').getAttribute("src")).toBe("/uploaded/other.svg");
  });

  it("falls back to the entity icon when an uploaded logo fails to load", () => {
    const entityWithUpload = { ...mockEntities[0], id: "other", name: "Other Company" };
    mockUseAuth.mockReturnValue({ entities: [entityWithUpload], activeEntity: entityWithUpload, switchEntity: mockSwitchEntity });

    act(() => root.render(<EntitySwitcher />));
    const image = container.querySelector('[data-testid="entity-switcher-button"] img');
    act(() => image.dispatchEvent(new Event("error")));

    expect(container.querySelector('[data-testid="entity-switcher-button"] img')).toBeNull();
    expect(container.querySelector('[data-testid="entity-switcher-button"] svg')).not.toBeNull();
  });
});
