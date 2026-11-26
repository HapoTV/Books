import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Team from "./Team";
import client from "../api";
import { toast } from "sonner";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    user: { id: "super-admin", is_super_admin: true },
    entities: [{ id: "entity-1", name: "Hapo Electronics", role: "viewer" }],
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    get: jest.fn(),
    post: jest.fn(),
    put: jest.fn(),
    delete: jest.fn(),
  },
  formatApiErrorDetail: () => "Request failed",
}));

jest.mock("sonner", () => ({
  toast: { success: jest.fn(), error: jest.fn() },
}));

function setSelectValue(element, value) {
  const setter = Object.getOwnPropertyDescriptor(
    Object.getPrototypeOf(element),
    "value"
  ).set;
  setter.call(element, value);
  element.dispatchEvent(new Event("change", { bubbles: true }));
}

function setInputValue(element, value) {
  const setter = Object.getOwnPropertyDescriptor(
    Object.getPrototypeOf(element),
    "value"
  ).set;
  setter.call(element, value);
  element.dispatchEvent(new Event("input", { bubbles: true }));
}

describe("Team access", () => {
  let container;
  let root;
  let serverUsers;
  let confirmSpy;

  beforeEach(() => {
    serverUsers = [{
      id: "member-1",
      email: "member@example.com",
      full_name: "Team Member",
      roles: { "entity-1": "viewer" },
      is_super_admin: false,
    }];
    client.get.mockImplementation(() => Promise.resolve({ data: serverUsers }));
    client.post.mockResolvedValue({ data: { invitation_status: "pending" } });
    client.put.mockImplementation(async (_path, body) => {
      serverUsers = serverUsers.map((member) => (
        member.id === body.user_id
          ? { ...member, roles: { ...member.roles, [body.entity_id]: body.role } }
          : member
      ));
      return { data: { ok: true } };
    });
    client.delete.mockImplementation(async (path) => {
      if (path.startsWith("/team/users/")) {
        const deletedId = path.split("/").pop();
        serverUsers = serverUsers.filter((member) => member.id !== deletedId);
      }
      return { data: { ok: true } };
    });
    confirmSpy = jest.spyOn(window, "confirm").mockReturnValue(true);
    toast.success.mockClear();
    toast.error.mockClear();
    client.post.mockClear();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    confirmSpy.mockRestore();
  });

  it("lets a Super Admin change and persist a member's entity role", async () => {
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    act(() => {
      container.querySelector('[data-testid="manage-access-member-1"]').click();
    });

    const roleSelect = container.querySelector('[data-testid="role-member-1-entity-1"]');
    expect(roleSelect.disabled).toBe(false);

    await act(async () => {
      setSelectValue(roleSelect, "admin");
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.put).toHaveBeenCalledWith("/team/roles", {
      user_id: "member-1",
      entity_id: "entity-1",
      role: "admin",
    });
    expect(client.get).toHaveBeenCalledTimes(2);
    expect(container.querySelector(
      '[data-testid="role-member-1-entity-1"]'
    ).value).toBe("admin");
    expect(toast.success).toHaveBeenCalledWith("Access updated and saved");
  });

  it("filters the member list by name or email", async () => {
    serverUsers.push({
      id: "member-2",
      email: "other@example.com",
      full_name: "Another Person",
      roles: {},
      is_super_admin: false,
    });
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    act(() => {
      setInputValue(container.querySelector('[data-testid="team-search"]'), "other@");
    });

    expect(container.querySelector('[data-testid="team-row-member-1"]')).toBeNull();
    expect(container.querySelector('[data-testid="team-row-member-2"]')).not.toBeNull();
  });

  it("uses an icon for Super Admin and Owner status without promotion controls", async () => {
    serverUsers[0].is_super_admin = true;
    serverUsers.push({
      id: "owner-1",
      email: "owner@example.com",
      full_name: "Owner Member",
      roles: { "entity-1": "owner" },
      is_super_admin: false,
    });
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    expect(container.querySelector('[data-testid^="super-admin-toggle-"]')).toBeNull();
    expect(container.textContent).not.toContain("Make Super Admin");
    expect(container.textContent).not.toContain("Remove Super Admin");
    expect(container.querySelector('[data-testid="privilege-icon-member-1"]').getAttribute("aria-label")).toBe("Super Admin");
    expect(container.querySelector('[data-testid="privilege-icon-owner-1"]').getAttribute("aria-label")).toBe("Owner");
    expect(container.textContent).not.toContain("Super Admin");
  });

  it("shows and unlocks a temporarily locked member account", async () => {
    serverUsers[0].is_locked = true;
    client.post.mockImplementation(async (path, body) => {
      if (path === "/team/users/unlock") {
        serverUsers = serverUsers.map((member) => (
          member.id === body.user_id
            ? { ...member, is_locked: false, failed_login_attempts: 0 }
            : member
        ));
      }
      return { data: { ok: true } };
    });
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    expect(container.textContent).toContain("Account locked");
    await act(async () => {
      container.querySelector('[data-testid="unlock-member-member-1"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenCalledWith("/team/users/unlock", {
      user_id: "member-1",
    });
    expect(toast.success).toHaveBeenCalledWith("Account unlocked");
    expect(container.textContent).not.toContain("Account locked");
  });

  it("sends an invitation with the email and selected entity role", async () => {
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    await act(async () => {
      container.querySelector('[data-testid="invite-button"]').click();
    });
    act(() => {
      setInputValue(container.querySelector('[data-testid="invite-email"]'), "new@example.com");
      setSelectValue(container.querySelector('[data-testid="invite-role-entity-1"]'), "bookkeeper");
    });

    await act(async () => {
      container.querySelector('[data-testid="invite-submit"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenCalledWith("/team/invite", {
      email: "new@example.com",
      roles: [{ entity_id: "entity-1", role: "bookkeeper" }],
    });
    expect(toast.success).toHaveBeenCalledWith("Invitation email sent");
  });

  it("resends a pending member's invitation using their saved roles", async () => {
    serverUsers[0].invitation_status = "pending";
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    await act(async () => {
      container.querySelector('[data-testid="resend-invite-member-1"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenCalledWith("/team/invite", {
      email: "member@example.com",
      full_name: "Team Member",
      roles: [{ entity_id: "entity-1", role: "viewer" }],
    });
    expect(toast.success).toHaveBeenCalledWith("Invitation resent");
  });

  it("shows expired invitations and lets a Super Admin resend them", async () => {
    serverUsers[0].invitation_status = "expired";
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    expect(container.textContent).toContain("Invitation expired");
    await act(async () => {
      container.querySelector('[data-testid="resend-invite-member-1"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenCalledWith("/team/invite", {
      email: "member@example.com",
      full_name: "Team Member",
      roles: [{ entity_id: "entity-1", role: "viewer" }],
    });
    expect(toast.success).toHaveBeenCalledWith("Invitation resent");
  });

  it("confirms member deletion and removes the row after success", async () => {
    await act(async () => {
      root.render(<Team />);
      await Promise.resolve();
    });

    await act(async () => {
      container.querySelector('[data-testid="delete-member-member-1"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(confirmSpy).toHaveBeenCalledWith(
      "Delete Team Member's account and all entity access? Historical transactions and audit records will be kept."
    );
    expect(client.delete).toHaveBeenCalledWith("/team/users/member-1");
    expect(container.querySelector('[data-testid="team-row-member-1"]')).toBeNull();
    expect(toast.success).toHaveBeenCalledWith("Member deleted");
  });
});
