import React from "react";

export default function SettingsModal({
  user,
  darkMode,
  onToggleDarkMode,
  onClose,
}) {
  return (
    <div className="modal-backdrop">
      <div className="modal-card">
        <div className="modal-header">
          <h2>Account Settings</h2>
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
        </div>

        <div className="setting-row">
          <div>
            <strong>Dark mode</strong>
            <div className="muted small">Use a darker appearance across the app.</div>
          </div>
          <button
            className={`theme-toggle${darkMode ? " enabled" : ""}`}
            type="button"
            role="switch"
            aria-checked={darkMode}
            aria-label="Dark mode"
            onClick={onToggleDarkMode}
          >
            <span />
          </button>
        </div>

        <p className="muted small">
          Your secure Genie Chat connection is provisioned automatically and is
          available whenever you sign in. No token setup is required.
        </p>
      </div>
    </div>
  );
}
