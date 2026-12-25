import React, { useState } from "react";
import { sendChatApproval, streamChatMessage } from "../api.js";

const CART_MUTATING_TOOLS = new Set(["add_to_cart", "remove_from_cart", "place_order"]);

export default function ChatPanel({
  cart,
  onUpdateQty,
  onRemove,
  onClearCart,
  onRefreshCart,
  onOrderChanged,
}) {
  const [mcpToken, setMcpToken] = useState("");
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [toolStatuses, setToolStatuses] = useState([]);
  const [pendingApproval, setPendingApproval] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [lastFailedPrompt, setLastFailedPrompt] = useState("");

  async function sendPrompt(promptText) {
    if (!promptText.trim()) return;
    if (!mcpToken.trim()) {
      setError("Paste your MCP bearer token from Settings first.");
      return;
    }

    setError("");
    setLastFailedPrompt("");
    setToolStatuses([]);
    setLoading(true);

    // Add the user message and an empty assistant bubble that fills as tokens arrive
    setMessages((prev) => [
      ...prev,
      { role: "user", text: promptText },
      { role: "assistant", text: "" },
    ]);

    try {
      await streamChatMessage(promptText, mcpToken.trim(), threadId, (event, data) => {
        if (event === "meta") {
          setThreadId(data.thread_id);
        } else if (event === "token") {
          setMessages((prev) => {
            const copy = [...prev];
            const last = copy[copy.length - 1];
            if (last && last.role === "assistant") {
              copy[copy.length - 1] = { ...last, text: last.text + data.text };
            }
            return copy;
          });
        } else if (event === "tool_start") {
          setToolStatuses((prev) => [...prev, { tool: data.tool, state: "running" }]);
        } else if (event === "tool_end") {
          setToolStatuses((prev) =>
            prev.map((item) =>
              item.tool === data.tool && item.state === "running"
                ? { ...item, state: data.ok ? "done" : "error" }
                : item
            )
          );
          // Keep the live cart view in sync automatically
          if (CART_MUTATING_TOOLS.has(data.tool) && onRefreshCart) {
            onRefreshCart();
          }
        } else if (event === "approval_required") {
          setPendingApproval(data.confirmation);
          // Remove empty assistant placeholder while waiting for Approve / Reject
          setMessages((prev) => {
            const last = prev[prev.length - 1];
            if (last && last.role === "assistant" && !last.text) {
              return prev.slice(0, -1);
            }
            return prev;
          });
        } else if (event === "done") {
          setMessages((prev) => {
            const copy = [...prev];
            const last = copy[copy.length - 1];
            if (last && last.role === "assistant" && !last.text && data.reply) {
              copy[copy.length - 1] = { ...last, text: data.reply };
            }
            return copy;
          });
        } else if (event === "error") {
          setError(data.message || "Something went wrong while streaming.");
          setLastFailedPrompt(promptText);
        }
      });
    } catch (err) {
      setError(err.message);
      setLastFailedPrompt(promptText);
    } finally {
      setLoading(false);
    }
  }

  function handleSubmit(e) {
    e.preventDefault();
    const text = input.trim();
    if (!text) return;
    setInput("");
    sendPrompt(text);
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
    <div className="split-layout">
      {/* Left column: Streaming Chat */}
      <section className="panel chat-column">
        <div className="panel-header">
          <h2>Twiggy Genie Chat</h2>
          <button
            className="btn-secondary btn-small"
            onClick={() => {
              setThreadId(null);
              setMessages([]);
              setToolStatuses([]);
              setPendingApproval(null);
              setError("");
              setLastFailedPrompt("");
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
                {m.text || (loading && m.role === "assistant" ? "..." : "")}
              </div>
            ))
          )}
        </div>

        {/* Inline tool-call status pills */}
        {toolStatuses.length > 0 && (
          <div className="tool-pills">
            {toolStatuses.map((t, idx) => (
              <span key={idx} className={`tool-pill pill-${t.state}`}>
                {t.state === "running" && "⏳ "}
                {t.state === "done" && "✓ "}
                {t.state === "error" && "✗ "}
                {t.tool}
              </span>
            ))}
          </div>
        )}

        {/* HITL Approval Card */}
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

        {/* Error + Retry state */}
        {error && (
          <div className="banner error" style={{ marginTop: "10px" }}>
            <span>{error}</span>
            {lastFailedPrompt && (
              <button
                className="btn-secondary btn-small"
                style={{ marginLeft: "10px" }}
                onClick={() => sendPrompt(lastFailedPrompt)}
                disabled={loading}
              >
                Retry
              </button>
            )}
          </div>
        )}

        <form className="search-bar" onSubmit={handleSubmit} style={{ marginTop: "12px" }}>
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

      {/* Right column: Live Cart */}
      <aside className="panel live-cart">
        <div className="panel-header">
          <h2>Live Cart ({cart.total_items})</h2>
          <button className="btn-secondary btn-small" onClick={onRefreshCart}>
            Refresh
          </button>
        </div>

        {cart.items.length === 0 ? (
          <p className="muted small">
            Your cart is empty. Ask Twiggy Genie to add dishes or browse Restaurants.
          </p>
        ) : (
          <>
            <div className="cart-list">
              {cart.items.map((item) => (
                <div className="cart-item" key={item.dish_id}>
                  <div>
                    <strong>{item.dish_name}</strong>
                    <div className="muted small">₹{item.unit_price.toFixed(2)} each</div>
                  </div>
                  <div className="qty-controls">
                    <button
                      className="btn-small"
                      onClick={() =>
                        item.quantity > 1
                          ? onUpdateQty(item.dish_id, item.quantity - 1)
                          : onRemove(item.dish_id)
                      }
                    >
                      −
                    </button>
                    <span>{item.quantity}</span>
                    <button
                      className="btn-small"
                      onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                    >
                      +
                    </button>
                    <button
                      className="btn-text danger"
                      onClick={() => onRemove(item.dish_id)}
                    >
                      Remove
                    </button>
                  </div>
                  <div className="line-total">₹{item.line_total.toFixed(2)}</div>
                </div>
              ))}
            </div>

            <div className="cart-summary" style={{ marginTop: "12px" }}>
              <div className="row">
                <span>Subtotal</span>
                <span>₹{cart.subtotal.toFixed(2)}</span>
              </div>
              <div className="row">
                <span>Delivery Fee</span>
                <span>₹{cart.delivery_fee.toFixed(2)}</span>
              </div>
              <div className="row total">
                <span>Total</span>
                <span>₹{cart.total_amount.toFixed(2)}</span>
              </div>
            </div>

            <button
              className="btn-secondary"
              style={{ marginTop: "10px", width: "100%" }}
              onClick={onClearCart}
            >
              Clear Cart
            </button>
          </>
        )}
      </aside>
    </div>
  );
}
