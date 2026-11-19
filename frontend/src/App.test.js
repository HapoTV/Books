import React, { act } from "react";
import { createRoot } from "react-dom/client";
import { InviteLanding, PublicOnly } from "./components/PublicOnly";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

jest.mock("./context/AuthContext", () => ({
  useAuth: () => ({ user: { id: "inviter" } }),
}));

jest.mock("react-router-dom", () => {
  const React = require("react");
  return {
    BrowserRouter: ({ children }) => children,
    Routes: ({ children }) => children,
    Route: () => null,
    Navigate: ({ to }) => React.createElement("div", { "data-testid": "redirect" }, to),
  };
}, { virtual: true });

describe("PublicOnly invite routing", () => {
  let container;
  let root;

  beforeEach(() => {
    window.history.replaceState(null, "", "/login#invite=single-use-token");
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.history.replaceState(null, "", "/");
  });

  it("keeps an authenticated invitee on the invite page after the token is scrubbed", () => {
    const page = (
      <InviteLanding>
        <PublicOnly>
          <div data-testid="invite-page">Set invitee password</div>
        </PublicOnly>
      </InviteLanding>
    );

    act(() => root.render(page));
    expect(container.querySelector('[data-testid="invite-page"]')).not.toBeNull();

    window.history.replaceState(null, "", "/login");
    act(() => root.render(page));

    expect(container.querySelector('[data-testid="invite-page"]')).not.toBeNull();
    expect(container.querySelector('[data-testid="redirect"]')).toBeNull();
  });
});
