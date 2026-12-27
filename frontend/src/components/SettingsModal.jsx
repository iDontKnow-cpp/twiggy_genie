import React, { useEffect, useState } from "react";

export default function SettingsModal({
  user,
  darkMode,
  onToggleDarkMode,
  onSaveProfile,
  onClose,
}) {
  const [dietPreference, setDietPreference] = useState(user.diet_preference || "any");
  const [allergens, setAllergens] = useState((user.allergens || []).join(", "));
  const [defaultBudget, setDefaultBudget] = useState(user.default_budget || 2000);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState("");

  useEffect(() => {
    setDietPreference(user.diet_preference || "any");
    setAllergens((user.allergens || []).join(", "));
    setDefaultBudget(user.default_budget || 2000);
  }, [user]);

  async function saveProfile(event) {
    event.preventDefault();
    setSaving(true);
    setError("");
    try {
      await onSaveProfile({
        diet_preference: dietPreference,
        allergens: allergens.split(",").map((item) => item.trim()).filter(Boolean),
        default_budget: Number(defaultBudget),
      });
    } catch (saveError) {
      setError(saveError.message);
    } finally {
      setSaving(false);
    }
  }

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

        <form className="form" onSubmit={saveProfile}>
          <label>
            Diet preference
            <select
              value={dietPreference}
              onChange={(event) => setDietPreference(event.target.value)}
            >
              <option value="any">No restriction</option>
              <option value="veg">Vegetarian</option>
              <option value="non_veg">Non-vegetarian</option>
              <option value="jain">Jain</option>
            </select>
          </label>
          <label>
            Allergens to avoid
            <input
              value={allergens}
              onChange={(event) => setAllergens(event.target.value)}
              placeholder="e.g. peanut, dairy"
              maxLength={500}
            />
          </label>
          <label>
            Default budget (₹)
            <input
              type="number"
              min="1"
              max="100000"
              step="1"
              required
              value={defaultBudget}
              onChange={(event) => setDefaultBudget(event.target.value)}
            />
          </label>
          {error && <div className="banner error">{error}</div>}
          <button className="btn-primary" type="submit" disabled={saving}>
            {saving ? "Saving..." : "Save food preferences"}
          </button>
        </form>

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
