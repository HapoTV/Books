import React, { act } from "react";
import { createRoot } from "react-dom/client";
import Login from "./Login";

globalThis.IS_REACT_ACT_ENVIRONMENT = true;

const mockLogin = jest.fn();
const mockVerify2fa = jest.fn();

jest.mock("../context/AuthContext", () => ({
  useAuth: () => ({
    login: (...args) => mockLogin(...args),
    verify2fa: (...args) => mockVerify2fa(...args),
  }),
}));

jest.mock("../api", () => ({
  __esModule: true,
  default: {
    post: jest.fn(),
  },
  formatApiErrorDetail: (detail) => detail,
}));

jest.mock("react-router-dom", () => ({
  useNavigate: () => jest.fn(),
}), { virtual: true });

import client from "../api";

function expectAssociatedLabels(root) {
  const labels = Array.from(root.querySelectorAll("label"));
  expect(labels.length).toBeGreaterThan(0);
  labels.forEach((label) => {
    expect(label.htmlFor).not.toBe("");
    expect(label.control).not.toBeNull();
    expect(label.control.id).toBe(label.htmlFor);
  });
}

describe("sign-in page", () => {
  let container;
  let root;

  beforeEach(() => {
    window.history.replaceState(null, "", "/login");
    mockLogin.mockReset();
    mockVerify2fa.mockReset();
    client.post.mockReset();
    container = document.createElement("div");
    document.body.appendChild(container);
    root = createRoot(container);
  });

  afterEach(() => {
    act(() => root.unmount());
    container.remove();
    window.history.replaceState(null, "", "/");
  });

  it("does not offer public registration", () => {
    act(() => {
      root.render(<Login />);
    });

    expect(container.querySelector('[data-testid="toggle-auth-mode"]')).toBeNull();
    expect(container.querySelector('[data-testid="fullname-input"]')).toBeNull();
    expect(container.textContent).not.toContain("Register");
  });

  it("uses the standalone Books brand mark on the visual panel", () => {
    act(() => {
      root.render(<Login />);
    });

    const brand = container.querySelector('[data-testid="landing-brand-side"]');
    expect(brand.textContent.trim()).toBe("Books");
    expect(brand.querySelector("img").getAttribute("src")).toBe("/hapo-logo.webp");
    expect(brand.querySelector(".auth-brand-mark")).toBeNull();
  });

  it("uses a clear login card with consistent field and action sizing", () => {
    act(() => {
      root.render(<Login />);
    });

    const loginCard = container.querySelector('[data-testid="login-card"]');
    expect(loginCard.className).toContain("bg-white");
    expect(loginCard.className).toContain("border");
    expect(container.querySelector('[data-testid="email-input"]').className).toContain("h-12 px-4");
    expect(container.querySelector('[data-testid="auth-submit-button"]').className).toContain("h-12");
    expectAssociatedLabels(container);
  });

  it("allows users to show and hide their password", () => {
    act(() => {
      root.render(<Login />);
    });

    const password = container.querySelector('[data-testid="password-input"]');
    const toggle = container.querySelector('[data-testid="password-input-visibility-toggle"]');

    expect(password.type).toBe("password");
    act(() => toggle.click());
    expect(password.type).toBe("text");
    expect(toggle.getAttribute("aria-label")).toBe("Hide password");

    act(() => toggle.click());
    expect(password.type).toBe("password");
    expect(toggle.getAttribute("aria-label")).toBe("Show password");
  });

  it("resends a fresh login code and clears the previous code", async () => {
    mockLogin.mockResolvedValueOnce({ twofa_required: true, email: "member@example.com" });
    client.post.mockResolvedValueOnce({
      data: { message: "A new sign-in code was sent. It expires in 5 minutes." },
    });

    await act(async () => {
      root.render(<Login />);
    });

    const setInput = (input, value) => {
      const setter = Object.getOwnPropertyDescriptor(
        Object.getPrototypeOf(input),
        "value"
      ).set;
      setter.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };

    act(() => {
      setInput(container.querySelector('[data-testid="email-input"]'), "member@example.com");
      setInput(container.querySelector('[data-testid="password-input"]'), "Strong-pass1");
    });

    await act(async () => {
      container.querySelector('[data-testid="auth-submit-button"]').click();
      await Promise.resolve();
    });

    const code = container.querySelector('[data-testid="otp-input"]');
    expectAssociatedLabels(container);
    act(() => setInput(code, "111111"));

    await act(async () => {
      container.querySelector('[data-testid="otp-resend-button"]').click();
      await Promise.resolve();
    });

    expect(client.post).toHaveBeenCalledWith("/auth/2fa/resend", { email: "member@example.com" });
    expect(code.value).toBe("");
    expect(document.activeElement).toBe(code);
    expect(container.textContent).toContain("It expires in 5 minutes.");
    expect(container.querySelector('[data-testid="auth-notice"]').textContent)
      .toContain("A new sign-in code was sent");
    expect(container.querySelector('[data-testid="otp-resend-button"]').disabled).toBe(true);
    expect(container.querySelector('[data-testid="otp-resend-button"]').textContent)
      .toContain("Resend code in 60s");
  });

  it("resets a password only after submitting the emailed verification code", async () => {
    client.post.mockResolvedValueOnce({
      data: { message: "If an account exists for that email, a verification code has been sent." },
    }).mockResolvedValueOnce({
      data: { message: "Password updated. Sign in with your new password." },
    });

    await act(async () => {
      root.render(<Login />);
    });

    act(() => {
      container.querySelector('[data-testid="forgot-password-link"]').click();
    });
    expect(container.querySelector('[data-testid="login-card"]').className).toContain("shadow-sm");
    expect(container.querySelector('[data-testid="password-reset-email"]').className).toContain("h-12");
    expect(container.querySelector('[data-testid="password-reset-request-submit"]').className).toContain("h-12");
    act(() => {
      const email = container.querySelector('[data-testid="password-reset-email"]');
      const setter = Object.getOwnPropertyDescriptor(Object.getPrototypeOf(email), "value").set;
      setter.call(email, "member@example.com");
      email.dispatchEvent(new Event("input", { bubbles: true }));
    });

    await act(async () => {
      container.querySelector('[data-testid="password-reset-request-submit"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });
    expect(client.post).toHaveBeenNthCalledWith(1, "/auth/password/forgot", {
      email: "member@example.com",
    });
    expect(container.querySelector('[data-testid="password-reset-form"]')).not.toBeNull();
    expectAssociatedLabels(container);
    expect(container.querySelector('[data-testid="password-reset-code"]').className).toContain("h-12");
    expect(container.querySelector('[data-testid="password-reset-submit"]').className).toContain("h-12");

    const setInput = (input, value) => {
      const setter = Object.getOwnPropertyDescriptor(
        Object.getPrototypeOf(input),
        "value"
      ).set;
      setter.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    act(() => {
      setInput(container.querySelector('[data-testid="password-reset-code"]'), "123456");
      setInput(container.querySelector('[data-testid="password-reset-new-password"]'), "Strong-pass1");
      setInput(container.querySelector('[data-testid="password-reset-confirm-password"]'), "Strong-pass1");
    });

    await act(async () => {
      container.querySelector('[data-testid="password-reset-submit"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenNthCalledWith(2, "/auth/password/reset", {
      email: "member@example.com",
      code: "123456",
      password: "Strong-pass1",
      confirm_password: "Strong-pass1",
    });
    expect(localStorage.getItem("hapo_token")).toBeNull();
    expect(container.querySelector('[data-testid="auth-notice"]').textContent).toContain("Password updated");
    expect(container.querySelector('[data-testid="forgot-password-link"]')).not.toBeNull();
  });

  it("prefills an invited email and asks for a password confirmation before OTP", async () => {
    client.post.mockResolvedValueOnce({
      data: { email: "invitee@example.com", full_name: "Invitee" },
    }).mockResolvedValueOnce({
      data: { twofa_required: true, email: "invitee@example.com" },
    });
    window.history.replaceState(null, "", "/login#invite=single-use-token-value-1234567890");

    await act(async () => {
      root.render(
        <React.StrictMode>
          <Login />
        </React.StrictMode>
      );
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    const email = container.querySelector('[data-testid="email-input"]');
    expect(email.value).toBe("invitee@example.com");
    expect(email.readOnly).toBe(true);
    expect(client.post).toHaveBeenCalledTimes(1);
    expect(client.post).toHaveBeenCalledWith("/auth/invites/validate", {
      token: "single-use-token-value-1234567890",
    });
    expect(container.querySelector('[data-testid="confirm-password-input"]')).not.toBeNull();
    expectAssociatedLabels(container);

    const setInput = (input, value) => {
      const setter = Object.getOwnPropertyDescriptor(
        Object.getPrototypeOf(input),
        "value"
      ).set;
      setter.call(input, value);
      input.dispatchEvent(new Event("input", { bubbles: true }));
    };
    const passwordInput = container.querySelector('[data-testid="password-input"]');
    act(() => {
      setInput(passwordInput, "password");
    });
    expect(container.querySelector('[data-testid="password-requirement-length"]').className).toContain("text-[#009951]");
    expect(container.querySelector('[data-testid="password-requirement-uppercase"]').className).toContain("text-[#71717A]");
    expect(container.querySelector('[data-testid="password-requirement-number"]').className).toContain("text-[#71717A]");
    expect(container.querySelector('[data-testid="password-requirement-special"]').className).toContain("text-[#71717A]");

    act(() => {
      setInput(passwordInput, "Strong-pass1");
      setInput(container.querySelector('[data-testid="confirm-password-input"]'), "Strong-pass1");
    });
    for (const requirement of container.querySelectorAll('[data-testid^="password-requirement-"]')) {
      expect(requirement.className).toContain("text-[#009951]");
    }

    await act(async () => {
      container.querySelector('[data-testid="auth-submit-button"]').click();
      await new Promise((resolve) => setTimeout(resolve, 0));
    });

    expect(client.post).toHaveBeenLastCalledWith("/auth/invites/accept", {
      token: "single-use-token-value-1234567890",
      password: "Strong-pass1",
      confirm_password: "Strong-pass1",
    });
    expect(container.querySelector('[data-testid="otp-form"]')).not.toBeNull();
  });
});
