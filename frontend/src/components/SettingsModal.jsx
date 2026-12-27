import React, { useState } from "react";
import { generateMcpToken, revokeMcpToken } from "../api.js";

export default function SettingsModal({ user, onUserUpdated, onClose }) {
  const [newToken, setNewToken] = useState("");
  const [message, setMessage] = useState("");
  const [error, setError] = useState("");
  const [loading, setLoading] = useState(false);

  async function handleGenerate() {
    setError("");
    setMessage("");
    setLoading(true);
    try {
      const data = await generateMcpToken();
      setNewToken(data.token);
      setMessage(data.note);
      onUserUpdated();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleRevoke() {
    setError("");
    setMessage("");
    setLoading(true);
    try {
      await revokeMcpToken();
      setNewToken("");
      setMessage("MCP token revoked.");
      onUserUpdated();
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  function handleCopy() {
    navigator.clipboard.writeText(newToken);
    setMessage("Token copied to clipboard.");
  }

  return (
    <div className="modal-backdrop">
      <div className="modal-card">
        <div className="modal-header">
          <h2>Account & MCP Token Settings</h2>
          <button className="btn-text" onClick={onClose}>
            ✕
          </button>
        </div>

        <div className="info-box">
          <div>
            <strong>Name:</strong> {user.name}
          </div>
          <div>
            <strong>Email:</strong> {user.email}
          </div>
          <div>
            <strong>MCP Token Status:</strong>{" "}
            {user.has_mcp_token ? "Active (SHA-256 hash stored)" : "Not generated"}
          </div>
        </div>

        <p className="muted small">
          Use this bearer token to connect an MCP client to{" "}
          <code>/mcp</code> on the deployed app origin using{" "}
          <code>Authorization: Bearer &lt;token&gt;</code>. Only the SHA-256 hash is
          stored in PostgreSQL, so the raw token is shown only once.
        </p>

        {newToken && (
          <div className="token-box">
            <code>{newToken}</code>
            <button className="btn-small" onClick={handleCopy}>
              Copy
            </button>
          </div>
        )}

        {message && <p className="success">{message}</p>}
        {error && <p className="error">{error}</p>}

        <div className="drawer-actions">
          <button className="btn-primary" onClick={handleGenerate} disabled={loading}>
            {user.has_mcp_token ? "Regenerate MCP Token" : "Generate MCP Token"}
          </button>
          {user.has_mcp_token && (
            <button className="btn-danger" onClick={handleRevoke} disabled={loading}>
              Revoke Token
            </button>
          )}
        </div>
      </div>
    </div>
  );
}
