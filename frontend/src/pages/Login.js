import React, { useState } from "react";
import { useAuth } from "../context/AuthContext";
import { useNavigate } from "react-router-dom";
import { formatApiErrorDetail } from "../api";
import { ArrowRight } from "@phosphor-icons/react";

const BG =
  "https://images.unsplash.com/photo-1558591710-4b4a1ae0f04d?crop=entropy&cs=srgb&fm=jpg&q=85&w=1600";

export default function Login() {
  const { login, register, verify2fa } = useAuth();
  const navigate = useNavigate();
  const [mode, setMode] = useState("login");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [fullName, setFullName] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);
  const [otpStep, setOtpStep] = useState(false);
  const [otpEmail, setOtpEmail] = useState("");
  const [code, setCode] = useState("");

  const submit = async (e) => {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      if (mode === "login") {
        const res = await login(email, password);
        if (res?.twofa_required) {
          setOtpEmail(res.email || email);
          setOtpStep(true);
          setLoading(false);
          return;
        }
      } else {
        await register(email, password, fullName);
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
            {otpStep ? "Enter your code" : mode === "login" ? "Sign in" : "Create account"}
          </h2>
          <p className="text-[#52525B] text-sm mt-2">
            {otpStep ? `We emailed a 6-digit code to ${otpEmail}. It expires in 10 minutes.` : mode === "login" ? "Access the Hapo Group accounting platform." : "Register to view assigned entities."}
          </p>

          {otpStep ? (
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
          ) : (
          <form onSubmit={submit} className="mt-8 space-y-4">
            {mode === "register" && (
              <div>
                <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Full name</label>
                <input
                  data-testid="fullname-input"
                  value={fullName}
                  onChange={(e) => setFullName(e.target.value)}
                  required
                  className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                  placeholder="Jane Accountant"
                />
              </div>
            )}
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Email</label>
              <input
                data-testid="email-input"
                type="email"
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                required
                className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                placeholder="you@hapogroup.co.za"
              />
            </div>
            <div>
              <label className="text-xs font-semibold uppercase tracking-wider text-[#52525B]">Password</label>
              <input
                data-testid="password-input"
                type="password"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                required
                className="w-full mt-1 px-3 py-2.5 bg-white border border-[#E4E4E7] text-sm focus-klein"
                placeholder="••••••••"
              />
            </div>

            {error && (
              <div data-testid="auth-error" className="text-sm text-[#E11D48] bg-[#FEF2F2] border border-[#FECACA] px-3 py-2">
                {error}
              </div>
            )}

            <button
              type="submit"
              disabled={loading}
              data-testid="auth-submit-button"
              className="w-full bg-[#002FA7] hover:bg-[#00227A] text-white font-semibold text-sm py-3 flex items-center justify-center gap-2 transition-colors duration-150 disabled:opacity-60"
            >
              {loading ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
              {!loading && <ArrowRight size={16} weight="bold" />}
            </button>
          </form>
          )}

          <button
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError("");
            }}
            data-testid="toggle-auth-mode"
            className={`mt-6 text-sm text-[#52525B] hover:text-[#002FA7] transition-colors duration-150 ${otpStep ? "hidden" : ""}`}
          >
            {mode === "login" ? "No account? Register →" : "Already have an account? Sign in →"}
          </button>
        </div>
      </div>
    </div>
  );
}
