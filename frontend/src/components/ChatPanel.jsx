import React, { useState } from "react";
import { sendChatApproval, sendChatMessage } from "../api.js";

export default function ChatPanel({ onOrderChanged }) {
  const [mcpToken, setMcpToken] = useState("");
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [pendingApproval, setPendingApproval] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");

  async function handleSend(e) {
    e.preventDefault();
    if (!input.trim()) return;
    if (!mcpToken.trim()) {
      setError("Paste your MCP bearer token from Settings first.");
      return;
    }

    const userText = input.trim();
    setInput("");
    setError("");
    setMessages((prev) => [...prev, { role: "user", text: userText }]);
    setLoading(true);

    try {
      const data = await sendChatMessage(userText, mcpToken.trim(), threadId);
      setThreadId(data.thread_id);

      if (data.status === "approval_required") {
        setPendingApproval(data.confirmation);
      } else {
        setPendingApproval(null);
        setMessages((prev) => [...prev, { role: "assistant", text: data.reply }]);
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  async function handleDecision(approved) {
    if (!threadId || !mcpToken.trim()) return;
    setError("");
    setLoading(true);

    try {
      const data = await sendChatApproval(threadId, approved, mcpToken.trim());
      setPendingApproval(null);
      setMessages((prev) => [
        ...prev,
        {
          role: "system",
          text: approved ? "You approved this action." : "You rejected this action.",
        },
        ...(data.reply ? [{ role: "assistant", text: data.reply }] : []),
      ]);
      if (approved && onOrderChanged) {
        onOrderChanged();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  return (
    <section className="panel">
      <div className="panel-header">
        <h2>Twiggy Genie Chat</h2>
        <button
          className="btn-secondary btn-small"
          onClick={() => {
            setThreadId(null);
            setMessages([]);
            setPendingApproval(null);
            setError("");
          }}
        >
          New Chat
        </button>
      </div>

      <label className="address-box" style={{ marginBottom: "12px" }}>
        MCP Bearer Token (generate one in Settings)
        <input
          type="password"
          value={mcpToken}
          onChange={(e) => setMcpToken(e.target.value)}
          placeholder="twg_..."
        />
      </label>

      <div className="chat-log">
        {messages.length === 0 ? (
          <p className="muted small">
            Try: &quot;Find South Indian restaurants&quot;, &quot;Show my cart&quot;, or
            &quot;Place my order&quot;.
          </p>
        ) : (
          messages.map((m, idx) => (
            <div key={idx} className={`chat-bubble chat-${m.role}`}>
              {m.text}
            </div>
          ))
        )}
      </div>

      {pendingApproval && (
        <div className="approval-card">
          <h3>{pendingApproval.title || "Approval Required"}</h3>
          <p className="muted small">
            Please confirm before any changes are written to the database.
          </p>

          {pendingApproval.items && pendingApproval.items.length > 0 && (
            <ul className="order-items">
              {pendingApproval.items.map((item) => (
                <li key={item.dish_id}>
                  {item.quantity} × {item.dish_name} — ₹
                  {Number(item.line_total).toFixed(2)}
                </li>
              ))}
            </ul>
          )}

          <div className="info-box">
            <div>
              <strong>Server-verified total:</strong> ₹
              {Number(pendingApproval.total_amount || 0).toFixed(2)}
            </div>
            <div>
              <strong>Note:</strong> {pendingApproval.delivery_note}
            </div>
          </div>

          <div className="drawer-actions">
            <button
              className="btn-danger"
              disabled={loading}
              onClick={() => handleDecision(false)}
            >
              Reject
            </button>
            <button
              className="btn-primary"
              disabled={loading}
              onClick={() => handleDecision(true)}
            >
              Approve
            </button>
          </div>
        </div>
      )}

      {error && <p className="error">{error}</p>}

      <form className="search-bar" onSubmit={handleSend} style={{ marginTop: "12px" }}>
        <input
          type="text"
          value={input}
          onChange={(e) => setInput(e.target.value)}
          disabled={loading || Boolean(pendingApproval)}
          placeholder={
            pendingApproval
              ? "Click Approve or Reject above first..."
              : "Ask Twiggy Genie..."
          }
        />
        <button
          type="submit"
          className="btn-primary"
          disabled={loading || Boolean(pendingApproval)}
        >
          {loading ? "..." : "Send"}
        </button>
      </form>
    </section>
  );
}
