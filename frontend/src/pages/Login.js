import React, { useEffect, useRef, useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useNavigate } from "react-router-dom";
import client, { formatApiErrorDetail } from "../api";
import { ArrowRight } from "@phosphor-icons/react";

const BG =
  "https://images.unsplash.com/photo-1558591710-4b4a1ae0f04d?crop=entropy&cs=srgb&fm=jpg&q=85&w=1600";

const getPasswordRequirements = (value) => [
  { id: "length", label: "At least 8 characters", met: value.length >= 8 },
  { id: "uppercase", label: "At least one uppercase letter", met: /[A-Z]/.test(value) },
  { id: "number", label: "At least one number", met: /[0-9]/.test(value) },
  { id: "special", label: "At least one special character (for example, ! or #)", met: /[^A-Za-z0-9\s]/.test(value) },
];

function PasswordRequirements({ password, testIdPrefix }) {
  return (
    <ul
      data-testid={`${testIdPrefix}-requirements`}
      aria-label="Password requirements"
      className="space-y-1 text-xs"
    >
      {getPasswordRequirements(password).map(({ id, label, met }) => (
        <li
          key={id}
          data-testid={`${testIdPrefix}-requirement-${id}`}
          className={`flex items-center gap-2 ${met ? "text-[#009951]" : "text-[#71717A]"}`}
        >
          <span aria-hidden="true" className="w-4 text-center font-bold">
            {met ? "✓" : "○"}
          </span>
          {label}
        </li>
      ))}
    </ul>
  );
}

export default function Login() {
  const { login, verify2fa } = useAuth();
  const navigate = useNavigate();
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [notice, setNotice] = useState("");
  const [loading, setLoading] = useState(false);
  const [otpStep, setOtpStep] = useState(false);
  const [otpEmail, setOtpEmail] = useState("");
  const [code, setCode] = useState("");
  const [inviteToken, setInviteToken] = useState(() =>
    new URLSearchParams(window.location.hash.slice(1)).get("invite") || ""
  );
  const inviteValidationStarted = useRef(false);
  const [inviteName, setInviteName] = useState("");
  const [inviteReady, setInviteReady] = useState(false);
  const [inviteInvalid, setInviteInvalid] = useState(false);
  const [confirmPassword, setConfirmPassword] = useState("");
  const [forgotPassword, setForgotPassword] = useState(false);
  const [resetCodeSent, setResetCodeSent] = useState(false);
  const [resetCode, setResetCode] = useState("");
  const [resetPassword, setResetPassword] = useState("");
  const [resetConfirmPassword, setResetConfirmPassword] = useState("");
  const passwordMeetsRequirements = getPasswordRequirements(password).every(({ met }) => met);
  const resetPasswordMeetsRequirements = getPasswordRequirements(resetPassword).every(({ met }) => met);

  useEffect(() => {
    if (!inviteToken || inviteValidationStarted.current) return undefined;

    inviteValidationStarted.current = true;
    window.history.replaceState(null, "", `${window.location.pathname}${window.location.search}`);
    client.post("/auth/invites/validate", { token: inviteToken })
      .then(({ data }) => {
        setEmail(data.email);
        setInviteName(data.full_name || "");
        setInviteReady(true);
      })
      .catch((err) => {
        setInviteInvalid(true);
        setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
      });
  }, [inviteToken]);

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (inviteToken) {
        if (!inviteReady) {
          throw new Error("The invitation is still being checked. Please wait and try again.");
        }
        if (!passwordMeetsRequirements) {
          throw new Error("Your password must meet all the listed requirements.");
        }
        if (password !== confirmPassword) {
          throw new Error("Passwords do not match.");
        }
        const { data } = await client.post("/auth/invites/accept", {
          token: inviteToken,
          password,
          confirm_password: confirmPassword,
        });
        setOtpEmail(data.email || email);
        setInviteToken("");
        setPassword("");
        setConfirmPassword("");
        setOtpStep(true);
        return;
      }

      const res = await login(email, password);
      if (res?.twofa_required) {
        setOtpEmail(res.email || email);
        setOtpStep(true);
        setLoading(false);
        return;
      }
      navigate("/dashboard");
    } catch (err) {
      setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const submitOtp = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      await verify2fa(otpEmail, code.trim());
      navigate("/dashboard");
    } catch (err) {
      setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const requestPasswordReset = async (e) => {
    e.preventDefault();
    setError("");
    setNotice("");
    setLoading(true);
    try {
      await client.post("/auth/password/forgot", { email });
      setResetCodeSent(true);
      setNotice("If an account exists for that email, a verification code has been sent.");
    } catch (err) {
      setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const resendPasswordResetCode = async () => {
    setError("");
    setNotice("");
    setLoading(true);
    try {
      await client.post("/auth/password/forgot", { email });
      setNotice("If an account exists, check your inbox. You can request another code after 60 seconds.");
    } catch (err) {
      setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const submitPasswordReset = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (!resetPasswordMeetsRequirements) {
        throw new Error("Your password must meet all the listed requirements.");
      }
      if (resetPassword !== resetConfirmPassword) {
        throw new Error("Passwords do not match.");
      }
      const { data } = await client.post("/auth/password/reset", {
        email,
        code: resetCode.trim(),
        password: resetPassword,
        confirm_password: resetConfirmPassword,
      });
      localStorage.removeItem("hapo_token");
      setForgotPassword(false);
      setResetCodeSent(false);
      setResetCode("");
      setResetPassword("");
      setResetConfirmPassword("");
      setPassword("");
      setNotice(data.message || "Password updated. Sign in with your new password.");
    } catch (err) {
      setError(formatApiErrorDetail(err.response?.data?.detail) || err.message);
    } finally {
      setLoading(false);
    }
  };

  const backToSignIn = () => {
    setForgotPassword(false);
    setResetCodeSent(false);
    setResetCode("");
    setResetPassword("");
    setResetConfirmPassword("");
    setError("");
  };

  return (
    <div className="min-h-screen grid lg:grid-cols-2">
      {/* Left brand panel */}
      <div className="relative hidden lg:flex flex-col justify-between p-12 bg-[#002FA7] overflow-hidden">
        <img src={BG} alt="" className="absolute inset-0 w-full h-full object-cover opacity-20 mix-blend-overlay" />
        <div className="relative flex items-center gap-3" data-testid="landing-brand-side" />
        <div className="relative">
          <h1 className="font-chivo font-black text-white text-5xl tracking-tighter leading-[1.05]">
            Multi-entity<br />accounting,<br />consolidated.
          </h1>
          <p className="text-white/70 mt-6 text-base max-w-md">
            Double-entry books for all six Hapo subsidiaries and the Group holding — one ledger, one source of truth.
          </p>
        </div>
        <div className="relative text-white/50 text-xs uppercase tracking-widest">
          General Ledger · AR / AP · Consolidation
        </div>
      </div>

      {/* Right form panel */}
      <div className="flex items-center justify-center p-8 bg-[#F4F4F5]">
        <div className="w-full max-w-sm fade-up">
          <div className="flex items-center mb-8" data-testid="landing-logo-wrap">
            <img src="/hapo-logo.webp" alt="hapo" className="h-14 w-auto object-contain" data-testid="landing-logo" />
          </div>

          <h2 className="font-chivo font-black text-3xl tracking-tighter">
            {otpStep
              ? "Enter your code"
              : forgotPassword
                ? resetCodeSent ? "Choose a new password" : "Reset your password"
                : inviteToken ? "Accept invitation" : "Sign in"}
          </h2>
          <p className="text-[#52525B] text-sm mt-2">
            {otpStep
              ? `We emailed a 6-digit code to ${otpEmail}. It expires in 10 minutes.`
              : forgotPassword
                ? resetCodeSent
                  ? `If an account exists for ${email}, a verification code has been sent. Enter it below to reset your password.`
                  : "Enter your account email and we’ll send a verification code if an account exists."
              : inviteToken
                ? inviteName
                  ? `Welcome, ${inviteName}. Create your password to accept your invitation.`
                  : "Create your password to accept your invitation."
                : "Access the Hapo Group accounting platform. Sign in with your invited account."}
          </p>

          {inviteInvalid && !otpStep ? (
            <div className="mt-8 space-y-4">
              <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">{error}</div>
              <button
                type="button"
                onClick={() => { setInviteInvalid(false); setInviteToken(""); setEmail(""); setPassword(""); setError(""); }}
                className="w-full text-sm text-[#002FA7] hover:underline"
              >
                Back to sign in
              </button>
            </div>
          ) : otpStep ? (
            <form onSubmit={submitOtp} className="mt-8 space-y-4" data-testid="otp-form">
              <div>
                <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">6-digit code</label>
                <input
                  data-testid="otp-input"
                  value={code}
                  onChange={(e) => setCode(e.target.value.replace(/\D/g, "").slice(0, 6))}
                  required
                  inputMode="numeric"
                  autoFocus
                  className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-lg tracking-[0.5em] text-center focus-klein"
                  placeholder="______"
                />
              </div>
              {error && (
                <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">{error}</div>
              )}
              <button type="submit" disabled={loading || code.length < 6} data-testid="otp-submit-button" className="w-full bg-[#002FA7] hover:bg-[#00227A] text-white font-semibold text-sm py-3 flex items-center justify-center gap-2 transition-colors duration-150 disabled:opacity-60">
                {loading ? "Verifying…" : "Verify & sign in"}{!loading && <ArrowRight size={16} weight="bold" />}
              </button>
              <button type="button" onClick={() => { setOtpStep(false); setCode(""); setError(""); }} data-testid="otp-back" className="w-full text-sm text-[#52525B] hover:text-[#002FA7]">← Back to sign in</button>
            </form>
          ) : forgotPassword ? (
            resetCodeSent ? (
              <form onSubmit={submitPasswordReset} className="mt-8 space-y-4" data-testid="password-reset-form">
                <div>
                  <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">6-digit email code</label>
                  <input
                    data-testid="password-reset-code"
                    value={resetCode}
                    onChange={(event) => setResetCode(event.target.value.replace(/\D/g, "").slice(0, 6))}
                    required
                    inputMode="numeric"
                    autoComplete="one-time-code"
                    className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-lg tracking-[0.5em] text-center focus-klein"
                    placeholder="______"
                  />
                </div>
                <div>
                  <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">New password</label>
                  <input
                    data-testid="password-reset-new-password"
                    type="password"
                    value={resetPassword}
                    onChange={(event) => setResetPassword(event.target.value)}
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                    placeholder="Enter a strong password"
                  />
                </div>
                <PasswordRequirements password={resetPassword} testIdPrefix="reset-password" />
                <div>
                  <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Confirm new password</label>
                  <input
                    data-testid="password-reset-confirm-password"
                    type="password"
                    value={resetConfirmPassword}
                    onChange={(event) => setResetConfirmPassword(event.target.value)}
                    required
                    minLength={8}
                    maxLength={128}
                    autoComplete="new-password"
                    className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                    placeholder="Re-enter your new password"
                  />
                </div>
                {error && (
                  <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">{error}</div>
                )}
                {notice && (
                  <div data-testid="auth-notice" className="text-sm text-[#166534] bg-[#F0FDF4] border border-[#BBF7D0] px-3 py-2">{notice}</div>
                )}
                <button type="submit" disabled={loading || resetCode.length < 6} data-testid="password-reset-submit" className="w-full bg-[#002FA7] hover:bg-[#00227A] text-white font-semibold text-sm py-3 disabled:opacity-60">
                  {loading ? "Updating password…" : "Update password"}
                </button>
                <button type="button" onClick={resendPasswordResetCode} disabled={loading} data-testid="password-reset-resend" className="w-full text-sm text-[#002FA7] hover:underline disabled:opacity-50">
                  Didn’t get a code? Resend
                </button>
                <button type="button" onClick={backToSignIn} className="w-full text-sm text-[#52525B] hover:text-[#002FA7]">← Back to sign in</button>
              </form>
            ) : (
              <form onSubmit={requestPasswordReset} className="mt-8 space-y-4" data-testid="password-reset-request-form">
                <div>
                  <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Email</label>
                  <input
                    data-testid="password-reset-email"
                    type="email"
                    value={email}
                    onChange={(event) => setEmail(event.target.value)}
                    required
                    autoComplete="email"
                    className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                    placeholder="you@hapogroup.co.za"
                  />
                </div>
                {error && (
                  <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">{error}</div>
                )}
                {notice && (
                  <div data-testid="auth-notice" className="text-sm text-[#166534] bg-[#F0FDF4] border border-[#BBF7D0] px-3 py-2">{notice}</div>
                )}
                <button type="submit" disabled={loading} data-testid="password-reset-request-submit" className="w-full bg-[#002FA7] hover:bg-[#00227A] text-white font-semibold text-sm py-3 disabled:opacity-60">
                  {loading ? "Sending code…" : "Send verification code"}
                </button>
                <button type="button" onClick={backToSignIn} className="w-full text-sm text-[#52525B] hover:text-[#002FA7]">← Back to sign in</button>
              </form>
            )
          ) : (
          <form onSubmit={submit} className="mt-8 space-y-4">
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Email</label>
              <input
                data-testid="email-input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                readOnly={!!inviteToken}
                required
                className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                placeholder="you@hapogroup.co.za"
              />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">{inviteToken ? "Create password" : "Password"}</label>
              <input
                data-testid="password-input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                minLength={inviteToken ? 8 : undefined}
                autoComplete={inviteToken ? "new-password" : "current-password"}
                className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                placeholder={inviteToken ? "Enter a strong password" : "••••••••"}
              />
            </div>
            {inviteToken && (
              <PasswordRequirements password={password} testIdPrefix="password" />
            )}
            {inviteToken && (
              <div>
                <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Confirm password</label>
                <input
                  data-testid="confirm-password-input"
                  type="password"
                  value={confirmPassword}
                  onChange={(e) => setConfirmPassword(e.target.value)}
                  required
                  minLength={8}
                  autoComplete="new-password"
                  className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                  placeholder="Re-enter your password"
                />
              </div>
            )}

            {error && (
              <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">
                {error}
              </div>
            )}

            {notice && (
              <div data-testid="auth-notice" className="text-sm text-[#166534] bg-[#F0FDF4] border border-[#BBF7D0] px-3 py-2">
                {notice}
              </div>
            )}

            <button
              type="submit"
              disabled={loading || (!!inviteToken && !inviteReady)}
              data-testid="auth-submit-button"
              className="w-full bg-[#002FA7] hover:bg-[#00227A] text-white font-semibold text-sm py-3 flex items-center justify-center gap-2 transition-colors duration-150 disabled:opacity-60"
            >
              {loading ? "Please wait…" : inviteToken ? "Create password and continue" : "Sign in"}
              {!loading && <ArrowRight size={16} weight="bold" />}
            </button>
          </form>
          )}
          {!otpStep && !forgotPassword && !inviteToken && (
            <button
              type="button"
              data-testid="forgot-password-link"
              onClick={() => { setForgotPassword(true); setError(""); setNotice(""); }}
              className="mt-4 w-full text-sm text-[#002FA7] hover:underline"
            >
              Forgot password?
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
