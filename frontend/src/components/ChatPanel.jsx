import React, { useState } from "react";
import { sendChatApproval, streamChatMessage } from "../api.js";
import { useSpeechOutput } from "../hooks/useSpeechOutput.js";
import { useVoiceInput } from "../hooks/useVoiceInput.js";

const CART_MUTATING_TOOLS = new Set(["add_to_cart", "remove_from_cart", "place_order"]);
const DEVANAGARI_RE = /[\u0900-\u097F]/;

function hasDevanagari(text) {
  return DEVANAGARI_RE.test(text || "");
}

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

  // Voice input / output state (English, Hinglish, and Hindi)
  const [voiceLang, setVoiceLang] = useState("en-IN");
  const [usedHindiSpeech, setUsedHindiSpeech] = useState(false);
  const [ttsEnabled, setTtsEnabled] = useState(false);

  const {
    isSupported: sttSupported,
    isListening,
    interimTranscript,
    error: voiceError,
    toggleListening,
    clearError: clearVoiceError,
  } = useVoiceInput({
    lang: voiceLang,
    onTranscript: (spokenText, sessionLang) => {
      // Populate the input box only — never auto-send or auto-execute actions
      setInput((prev) => {
        const trimmedPrev = prev.trim();
        return trimmedPrev ? `${trimmedPrev} ${spokenText}` : spokenText;
      });
      if (sessionLang === "hi-IN") {
        setUsedHindiSpeech(true);
      }
    },
  });

  const {
    isSupported: ttsSupported,
    isSpeaking,
    hasHindiVoice,
    speak,
    stop: stopSpeaking,
  } = useSpeechOutput();

  async function sendPrompt(promptText) {
    if (!promptText.trim()) return;
    if (!mcpToken.trim()) {
      setError("Paste your MCP bearer token from Settings first.");
      return;
    }

    // Save this turn's Hindi speech flag before resetting it for the next turn
    const autoSpeakHindi = usedHindiSpeech;
    const messageHasHindi = hasDevanagari(promptText);
    const preferredLang = autoSpeakHindi || messageHasHindi ? "hi" : "auto";
    setUsedHindiSpeech(false);

    setError("");
    setLastFailedPrompt("");
    setToolStatuses([]);
    setLoading(true);
    clearVoiceError();

    // Add the user message and an empty assistant bubble that fills as tokens arrive
    setMessages((prev) => [
      ...prev,
      { role: "user", text: promptText },
      { role: "assistant", text: "" },
    ]);

    let streamedText = "";
    let doneReply = "";
    let hadError = false;
    let pausedForApproval = false;

    try {
      await streamChatMessage(
        promptText,
        mcpToken.trim(),
        threadId,
        (event, data) => {
          if (event === "meta") {
            setThreadId(data.thread_id);
          } else if (event === "token") {
            streamedText += data.text || "";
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
            pausedForApproval = true;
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
            doneReply = data.reply || "";
            setMessages((prev) => {
              const copy = [...prev];
              const last = copy[copy.length - 1];
              if (last && last.role === "assistant" && !last.text && data.reply) {
                copy[copy.length - 1] = { ...last, text: data.reply };
              }
              return copy;
            });
          } else if (event === "error") {
            hadError = true;
            setError(data.message || "Something went wrong while streaming.");
            setLastFailedPrompt(promptText);
          }
        },
        preferredLang
      );

      // Speak ONLY after the SSE stream finishes with the complete reply text
      const finalReplyText = (streamedText || doneReply).trim();
      if (!hadError && !pausedForApproval && finalReplyText && ttsSupported) {
        if (autoSpeakHindi || (ttsEnabled && hasDevanagari(finalReplyText))) {
          speak(finalReplyText, "hi-IN");
        } else if (ttsEnabled) {
          speak(finalReplyText, "en-IN");
        }
      }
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

  function handleInputChange(e) {
    const value = e.target.value;
    setInput(value);
    if (!value.trim()) {
      setUsedHindiSpeech(false);
    }
  }

  async function handleDecision(approved) {
    if (!threadId || !mcpToken.trim()) return;
    setError("");
    setLoading(true);

    try {
      const data = await sendChatApproval(
        threadId,
        approved,
        mcpToken.trim(),
        pendingApproval?.preview_token
      );
      setPendingApproval(null);
      setMessages((prev) => [
        ...prev,
        {
          role: "system",
          text: approved ? "You approved this action." : "You rejected this action.",
        },
        ...(data.reply ? [{ role: "assistant", text: data.reply }] : []),
      ]);
      if (data.reply && ttsSupported && ttsEnabled) {
        const replyLang = hasDevanagari(data.reply) ? "hi-IN" : "en-IN";
        speak(data.reply, replyLang);
      }
      if (approved && onOrderChanged) {
        onOrderChanged();
      }
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  }

  function getInputPlaceholder() {
    if (pendingApproval) {
      return "Click Approve or Reject above first...";
    }
    if (isListening) {
      return voiceLang === "hi-IN" ? "सुन रहे हैं..." : "Listening...";
    }
    return "Type in English, Hinglish, or Hindi...";
  }

  return (
    <div className="split-layout">
      {/* Left column: Streaming Chat */}
      <section className="panel chat-column">
        <div className="panel-header">
          <h2>Twiggy Genie Chat</h2>
          <div className="header-controls">
            {ttsSupported && (
              <button
                type="button"
                className={ttsEnabled ? "btn-small tts-on" : "btn-secondary btn-small"}
                onClick={() => {
                  if (ttsEnabled) {
                    stopSpeaking();
                  }
                  setTtsEnabled((prev) => !prev);
                }}
              >
                {ttsEnabled ? "TTS On" : "TTS Off"}
              </button>
            )}
            {isSpeaking && (
              <button
                type="button"
                className="btn-danger btn-small"
                onClick={stopSpeaking}
              >
                Stop Audio
              </button>
            )}
            <button
              type="button"
              className="btn-secondary btn-small"
              onClick={() => {
                stopSpeaking();
                setThreadId(null);
                setMessages([]);
                setToolStatuses([]);
                setPendingApproval(null);
                setUsedHindiSpeech(false);
                setError("");
                setLastFailedPrompt("");
                clearVoiceError();
              }}
            >
              New Chat
            </button>
          </div>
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

        {/* Non-blocking warning if Hindi TTS voice pack is missing */}
        {ttsSupported && voiceLang === "hi-IN" && !hasHindiVoice && (
          <div className="voice-warning" role="note">
            This browser/OS does not have a Hindi voice pack installed, so Hindi replies
            will appear as text.
          </div>
        )}

        <div className="chat-log">
          {messages.length === 0 ? (
            <p className="muted small">
              Try: &quot;Find South Indian restaurants&quot;, &quot;bhai 250 ke andar veg
              dish batao&quot;, or &quot;मेरा कार्ट दिखाओ&quot;.
            </p>
          ) : (
            messages.map((m, idx) => (
              <div key={idx} className={`chat-bubble chat-${m.role}`}>
                <div className="chat-bubble-text">
                  {m.text || (loading && m.role === "assistant" ? "..." : "")}
                </div>
                {m.role === "assistant" && m.text && ttsSupported && (
                  <button
                    type="button"
                    className="btn-replay"
                    aria-label="Play message audio"
                    title="Replay audio"
                    onClick={() =>
                      speak(m.text, hasDevanagari(m.text) ? "hi-IN" : "en-IN")
                    }
                  >
                    🔊
                  </button>
                )}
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
              {pendingApproval.estimated_delivery_time && (
                <div>
                  <strong>Estimated delivery:</strong>{" "}
                  {pendingApproval.estimated_delivery_time}
                </div>
              )}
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

        {/* Live interim transcript preview while recording */}
        {isListening && (
          <div className="voice-interim" aria-live="polite">
            {voiceLang === "hi-IN" ? "सुन रहे हैं…" : "Hearing:"}
            {interimTranscript ? ` "${interimTranscript}"` : ""}
          </div>
        )}

        {/* Inline voice error message */}
        {voiceError && (
          <div className="voice-error" role="alert">
            <span>{voiceError}</span>
            <button
              type="button"
              className="btn-text"
              aria-label="Dismiss voice error"
              onClick={clearVoiceError}
            >
              ✕
            </button>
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

        {/* Input row with EN/हिंदी toggle and Mic button */}
        <form className="search-bar chat-input-row" onSubmit={handleSubmit}>
          {sttSupported && (
            <div className="voice-controls">
              <div className="lang-toggle" role="group" aria-label="Voice language">
                <button
                  type="button"
                  className={voiceLang === "en-IN" ? "lang-btn active" : "lang-btn"}
                  onClick={() => setVoiceLang("en-IN")}
                  disabled={loading}
                >
                  EN
                </button>
                <button
                  type="button"
                  className={voiceLang === "hi-IN" ? "lang-btn active" : "lang-btn"}
                  onClick={() => setVoiceLang("hi-IN")}
                  disabled={loading}
                >
                  हिंदी
                </button>
              </div>
              <button
                type="button"
                className={
                  isListening ? "btn-mic listening animate-pulse" : "btn-mic"
                }
                aria-label={isListening ? "Stop voice input" : "Start voice input"}
                disabled={loading || Boolean(pendingApproval)}
                onClick={toggleListening}
              >
                {isListening ? "Stop" : "🎤"}
              </button>
            </div>
          )}
          <input
            type="text"
            value={input}
            onChange={handleInputChange}
            disabled={loading || Boolean(pendingApproval)}
            placeholder={getInputPlaceholder()}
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
