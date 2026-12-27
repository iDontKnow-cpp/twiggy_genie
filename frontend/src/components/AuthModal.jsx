import React, { useState } from "react";
import { loginUser, registerUser } from "../api.js";

export default function AuthModal({ onSuccess, onClose, required = false }) {
  const [mode, setMode] = useState("login"); // "login" or "register"
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleSubmit(e) {
    e.preventDefault();
    setError("");
    setLoading(true);
    try {
      let data;
      if (mode === "register") {
        data = await registerUser({ name, email, password });
      } else {
        data = await loginUser({ email, password });
      }
      onSuccess(data);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <div className={required ? "auth-form-wrap" : "modal-backdrop"}>
      <div className={required ? "panel auth-form-card" : "modal-card"}>
        <div className="auth-form-title-row">
          <div className="auth-form-heading">
            <span className="auth-form-eyebrow">{mode === "login" ? "WELCOME BACK" : "GET STARTED"}</span>
            <h2>{mode === "login" ? "Sign in" : "Create your account"}</h2>
            <p className="muted">
              {mode === "login"
                ? "Enter your details to continue."
                : "A delicious experience is just around the corner."}
            </p>
          </div>
          {!required && (
            <button className="btn-text" onClick={onClose}>
              ✕
            </button>
          )}
        </div>

        <div className="tabs auth-tabs">
          <button
            className={mode === "login" ? "tab active" : "tab"}
            type="button"
            aria-pressed={mode === "login"}
            onClick={() => {
              setMode("login");
              setError("");
            }}
          >
            Login
          </button>
          <button
            className={mode === "register" ? "tab active" : "tab"}
            type="button"
            aria-pressed={mode === "register"}
            onClick={() => {
              setMode("register");
              setError("");
            }}
          >
            Register
          </button>
        </div>

        <form onSubmit={handleSubmit} className="form auth-form" aria-busy={loading}>
          {mode === "register" && (
            <div className="auth-field">
              <input
                id="auth-name"
                type="text"
                value={name}
                onChange={(e) => setName(e.target.value)}
                required
                minLength={2}
                placeholder=" "
                autoComplete="name"
              />
              <label htmlFor="auth-name">Full name</label>
            </div>
          )}

          <div className="auth-field">
            <input
              id="auth-email"
              type="email"
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              required
              placeholder=" "
              autoComplete="email"
            />
            <label htmlFor="auth-email">Email address</label>
          </div>

          <div className="auth-field">
            <input
              id="auth-password"
              type="password"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              required
              minLength={mode === "register" ? 6 : 1}
              placeholder=" "
              autoComplete={mode === "register" ? "new-password" : "current-password"}
            />
            <label htmlFor="auth-password">Password</label>
          </div>

          {error && <p className="error" role="alert">{error}</p>}

          <button type="submit" className="btn-primary" disabled={loading}>
            {loading
              ? "Please wait..."
              : mode === "login"
              ? "Sign in"
              : "Create account"}
          </button>
        </form>
        <p className="auth-form-footnote">
          {mode === "login" ? "New to Twiggy Genie?" : "Already have an account?"}{" "}
          <button
            className="auth-inline-switch"
            type="button"
            onClick={() => {
              setMode(mode === "login" ? "register" : "login");
              setError("");
            }}
          >
            {mode === "login" ? "Create an account" : "Sign in"}
          </button>
        </p>
      </div>
    </div>
  );
}
