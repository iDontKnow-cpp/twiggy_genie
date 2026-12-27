import React, { useEffect, useRef, useState } from "react";
import {
  sendChatApproval,
  streamChatMessage,
  streamOrderStatus,
} from "../api.js";
import { useSpeechOutput } from "../hooks/useSpeechOutput.js";
import { useVoiceInput } from "../hooks/useVoiceInput.js";

const CART_MUTATING_TOOLS = new Set(["add_to_cart", "remove_from_cart", "place_order"]);
const DEVANAGARI_RE = /[\u0900-\u097F]/;

function hasDevanagari(text) {
  return DEVANAGARI_RE.test(text || "");
}

function describeChatError(error) {
  if (/API_KEY_INVALID|API key not valid/i.test(error)) {
    const model = error.match(/Error calling model ['"]([^'"]+)['"]/i)?.[1];
    const status = error.match(/\bHTTP\s+(\d{3})\b/i)?.[1];
    return {
      title: "Genie couldn't connect to its AI provider.",
      message: "The configured Google AI API key was rejected.",
      action: "Check GOOGLE_API_KEY in the backend environment, then restart the backend.",
      technicalDetails: [
        "Google Generative Language API",
        status ? `HTTP ${status}` : null,
        "API_KEY_INVALID",
        model ? `Model: ${model}` : null,
      ]
        .filter(Boolean)
        .join(" · "),
    };
  }

  const status = error.match(/\bHTTP\s+(\d{3})\b/i)?.[1];
  const code = error.match(
    /\b(RESOURCE_EXHAUSTED|PERMISSION_DENIED|NOT_FOUND|UNAUTHENTICATED|INTERNAL)\b/i
  )?.[1];
  return {
    title: "Genie couldn't complete that request.",
    message: "Please try again. If the problem continues, review the technical details.",
    action: "",
    technicalDetails: [
      status ? `HTTP ${status}` : null,
      code ? code.toUpperCase() : null,
      "Check backend logs for the full diagnostic.",
    ]
      .filter(Boolean)
      .join(" · "),
  };
}

function describeToolActivity(tool) {
  const activityByTool = {
    search_restaurants: "Searching restaurants for a good match...",
    get_menu: "Checking the restaurant menu...",
    get_cart: "Checking your live cart...",
    add_to_cart: "Adding that dish to your cart...",
    remove_from_cart: "Updating your cart...",
    preview_order: "Checking delivery and calculating your order total...",
    place_order: "Placing your confirmed order...",
    list_my_orders: "Fetching your orders...",
    get_order_status: "Checking your order status...",
    cancel_order: "Cancelling your confirmed order...",
  };
  return activityByTool[tool] || "Working on your request...";
}

export default function ChatPanel({
  mcpToken,
  cart,
  onUpdateQty,
  onRemove,
  onClearCart,
  onRefreshCart,
  onOrderChanged,
  deliveryAddress,
  selectedRestaurantId,
  onChangeAddress,
}) {
  const [input, setInput] = useState("");
  const [threadId, setThreadId] = useState(null);
  const [messages, setMessages] = useState([]);
  const [toolStatuses, setToolStatuses] = useState([]);
  const [activityText, setActivityText] = useState("");
  const [pendingApproval, setPendingApproval] = useState(null);
  const [trackingOrderId, setTrackingOrderId] = useState(null);
  const latestOrderStatus = useRef(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState("");
  const [errorDiagnostics, setErrorDiagnostics] = useState("");
  const [lastFailedPrompt, setLastFailedPrompt] = useState("");
  const threadEndRef = useRef(null);

  useEffect(() => {
    if (messages.length > 0) {
      const thread = threadEndRef.current?.parentElement;
      if (thread) thread.scrollTop = thread.scrollHeight;
    }
  }, [messages]);

  useEffect(() => {
    if (!trackingOrderId || !mcpToken) return undefined;
    const controller = new AbortController();
    latestOrderStatus.current = null;
    streamOrderStatus(
      trackingOrderId,
      (update) => {
        if (latestOrderStatus.current === update.status) return;
        latestOrderStatus.current = update.status;
        setMessages((prev) => [
          ...prev,
          {
            role: "system",
            text: `Live update for order ${update.order_id}: ${update.status}.`,
          },
        ]);
      },
      controller.signal
    ).catch((err) => {
      if (!controller.signal.aborted) {
        setError(`Live order tracking stopped: ${err.message}`);
      }
    });
    return () => controller.abort();
  }, [trackingOrderId, mcpToken]);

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
    if (!mcpToken) {
      setError("Your secure assistant connection is not ready. Please sign in again.");
      return;
    }

    // Save this turn's Hindi speech flag before resetting it for the next turn
    const autoSpeakHindi = usedHindiSpeech;
    const messageHasHindi = hasDevanagari(promptText);
    const preferredLang = autoSpeakHindi || messageHasHindi ? "hi" : "auto";
    setUsedHindiSpeech(false);

    setError("");
    setErrorDiagnostics("");
    setLastFailedPrompt("");
    setToolStatuses([]);
    setActivityText("Getting Genie ready to help...");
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
        mcpToken,
        threadId,
        (event, data) => {
          if (event === "meta") {
            setThreadId(data.thread_id);
          } else if (event === "activity") {
            setActivityText(data.message || "Working on your request...");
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
            setActivityText(describeToolActivity(data.tool));
            setToolStatuses((prev) => [...prev, { tool: data.tool, state: "running" }]);
          } else if (event === "tool_end") {
            setActivityText(
              data.ok
                ? "Got it. Putting together your response..."
                : "A step ran into a problem. Preparing an update..."
            );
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
            setActivityText("");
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
            setActivityText("");
            doneReply = data.reply || "";
            if (!streamedText && !doneReply) {
              hadError = true;
              setError("Genie finished without returning a response. Please retry.");
              setLastFailedPrompt(promptText);
              setMessages((prev) => {
                const last = prev[prev.length - 1];
                return last?.role === "assistant" && !last.text
                  ? prev.slice(0, -1)
                  : prev;
              });
            } else {
              setMessages((prev) => {
                const copy = [...prev];
                const last = copy[copy.length - 1];
                if (last && last.role === "assistant" && !last.text && doneReply) {
                  copy[copy.length - 1] = { ...last, text: doneReply };
                }
                return copy;
              });
            }
          } else if (event === "error") {
            hadError = true;
            setError(data.message || "Something went wrong while streaming.");
            setErrorDiagnostics(
              data.diagnostics
                ? JSON.stringify(data.diagnostics, null, 2)
                : data.message || "No diagnostic details were provided."
            );
            setLastFailedPrompt(promptText);
            setActivityText("");
            setMessages((prev) => {
              const last = prev[prev.length - 1];
              return last?.role === "assistant" && !last.text
                ? prev.slice(0, -1)
                : prev;
            });
          }
        },
        preferredLang,
        deliveryAddress,
        selectedRestaurantId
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
      setErrorDiagnostics(err.message);
      setLastFailedPrompt(promptText);
      setActivityText("");
      setMessages((prev) => {
        const last = prev[prev.length - 1];
        return last?.role === "assistant" && !last.text
          ? prev.slice(0, -1)
          : prev;
      });
    } finally {
      setActivityText("");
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
    if (!threadId || !mcpToken) return false;
    if (
      approved &&
      pendingApproval?.action === "place_order" &&
      Number(pendingApproval.total_amount || 0) > 2000 &&
      !window.confirm(
        `This order total is ₹${Number(pendingApproval.total_amount).toFixed(2)}, above ₹2,000. Confirm that you want to continue.`
      )
    ) {
      return false;
    }
    const highValueConfirmed =
      approved &&
      pendingApproval?.action === "place_order" &&
      Number(pendingApproval.total_amount || 0) > 2000;
    setError("");
    setErrorDiagnostics("");
    setLoading(true);

    try {
      const data = await sendChatApproval(
        threadId,
        approved,
        mcpToken,
        pendingApproval?.preview_token,
        highValueConfirmed
      );
      setPendingApproval(null);
      if (
        approved &&
        pendingApproval?.action === "place_order" &&
        typeof data.order_id === "string"
      ) {
        setTrackingOrderId(data.order_id);
      }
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
      return true;
    } catch (err) {
      setError(err.message);
      setErrorDiagnostics(err.message);
      return false;
    } finally {
      setLoading(false);
    }
  }

  async function handleChangeAddressFromApproval() {
    if (await handleDecision(false)) {
      onChangeAddress();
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

  const errorDescription = error ? describeChatError(error) : null;

  return (
    <div className="split-layout genie-workspace">
      <section className="panel chat-column genie-chat">
        <div className="panel-header genie-header">
          <div className="genie-heading">
            <div className="genie-avatar" aria-hidden="true">✦</div>
            <div>
              <h2>Genie</h2>
              <span className="genie-status"><span /> Ready to help you order</span>
            </div>
          </div>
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
                setActivityText("");
                setPendingApproval(null);
                setUsedHindiSpeech(false);
                setError("");
                setErrorDiagnostics("");
                setLastFailedPrompt("");
                clearVoiceError();
              }}
            >
              New Chat
            </button>
          </div>
        </div>

        <div className="genie-delivery-address">
          <span>
            {deliveryAddress ? (
              <>
                <strong>Delivering to:</strong>{" "}
                {deliveryAddress.address_line}, {deliveryAddress.city}{" "}
                {deliveryAddress.pincode}
              </>
            ) : (
              "Delivery address is collected at checkout."
            )}
          </span>
          {deliveryAddress && (
            <button
              type="button"
              className="btn-text"
              onClick={onChangeAddress}
              disabled={Boolean(pendingApproval)}
              title={pendingApproval ? "Reject the order confirmation to change address" : ""}
            >
              Change address
            </button>
          )}
        </div>

        {/* Non-blocking warning if Hindi TTS voice pack is missing */}
        {ttsSupported && voiceLang === "hi-IN" && !hasHindiVoice && (
          <div className="voice-warning" role="note">
            This browser/OS does not have a Hindi voice pack installed, so Hindi replies
            will appear as text.
          </div>
        )}

        <div className="chat-log genie-thread" aria-live="polite">
          {messages.length === 0 ? (
            <div className="chat-empty-state">
              <div className="genie-welcome-mark" aria-hidden="true">✦</div>
              <span className="genie-eyebrow">YOUR FOOD, YOUR WAY</span>
              <h1>What sounds<br />good today?</h1>
              <p>Ask me to find a dish, explore a cuisine, or build your cart.</p>
              <div className="genie-suggestions">
                {[
                  "Find South Indian restaurants",
                  "Suggest a veg meal under ₹250",
                  "Show my cart",
                ].map((prompt) => (
                  <button
                    className="genie-suggestion"
                    key={prompt}
                    type="button"
                    disabled={loading}
                    onClick={() => setInput(prompt)}
                  >
                    {prompt}<span aria-hidden="true">↗</span>
                  </button>
                ))}
              </div>
            </div>
          ) : (
            messages.map((m, idx) => (
              <div key={idx} className={`chat-bubble chat-${m.role}`}>
                {m.role === "assistant" && (
                  <span className="message-avatar" aria-hidden="true">✦</span>
                )}
                <div className="chat-bubble-text">
                  {m.role === "assistant" && m.text ? (
                    <ReactMarkdown className="chat-markdown">
                      {m.text}
                    </ReactMarkdown>
                  ) : m.text || (loading && m.role === "assistant" ? (
                    <span className="genie-activity" role="status" aria-live="polite">
                      <span className="genie-activity-spinner" aria-hidden="true" />
                      {activityText || "Preparing your response..."}
                    </span>
                  ) : "")}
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
          <div ref={threadEndRef} />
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
            {pendingApproval.high_value_warning && (
              <div className="banner warning" role="alert">
                {pendingApproval.high_value_warning}
              </div>
            )}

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
              {pendingApproval.action === "cancel_order" ? (
                <>
                  <div>
                    <strong>Current status:</strong>{" "}
                    {pendingApproval.current_status}
                  </div>
                  <div>
                    <strong>Action:</strong> {pendingApproval.delivery_note}
                  </div>
                </>
              ) : (
                <div>
                  <strong>Deliver to:</strong> {pendingApproval.delivery_note}
                </div>
              )}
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
            {pendingApproval.action === "place_order" && (
              <button
                type="button"
                className="btn-text"
                disabled={loading}
                onClick={handleChangeAddressFromApproval}
              >
                Reject order and change address
              </button>
            )}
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
          <div className="chat-error-card" role="alert">
            <div className="chat-error-main">
              <span className="chat-error-icon" aria-hidden="true">!</span>
              <div className="chat-error-copy">
                <strong>{errorDescription.title}</strong>
                <span>{errorDescription.message}</span>
                {errorDescription.action && (
                  <span>{errorDescription.action}</span>
                )}
              </div>
              {lastFailedPrompt && (
                <button
                  className="btn-secondary btn-small"
                  onClick={() => sendPrompt(lastFailedPrompt)}
                  disabled={loading}
                >
                  Retry
                </button>
              )}
            </div>
            <details className="chat-error-details">
              <summary>Technical details</summary>
              <pre>{errorDiagnostics || errorDescription.technicalDetails}</pre>
            </details>
          </div>
        )}

        {/* Input row with EN/हिंदी toggle and Mic button */}
        <form className="search-bar chat-input-row genie-composer" onSubmit={handleSubmit}>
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
            aria-label="Message Genie"
          />
          <button
            type="submit"
            className="btn-primary"
            disabled={loading || Boolean(pendingApproval)}
            aria-label="Send message"
          >
            {loading ? "…" : "↑"}
          </button>
        </form>
        <p className="genie-disclaimer">Genie can make mistakes. Review your cart before placing an order.</p>
      </section>

      <aside className="panel live-cart genie-cart">
        <div className="genie-cart-header">
          <div>
            <span className="genie-eyebrow">YOUR ORDER</span>
            <h2>Live cart <span className="genie-cart-count">{cart.total_items}</span></h2>
          </div>
          <button
            className="btn-secondary btn-small"
            onClick={onRefreshCart}
            aria-label="Refresh cart"
          >
            ↻
          </button>
        </div>

        {cart.items.length === 0 ? (
          <div className="genie-cart-empty">
            <span aria-hidden="true">🛍️</span>
            <strong>Your cart is waiting</strong>
            <p className="muted small">Ask Genie to find something delicious and add it here.</p>
          </div>
        ) : (
          <>
            <div className="cart-list genie-cart-list">
              {cart.items.map((item) => (
                <div className="cart-item" key={item.dish_id}>
                  <div className="genie-cart-item-main">
                    <div className="genie-cart-item-title">
                      <strong>{item.dish_name}</strong>
                      <span>₹{item.line_total.toFixed(2)}</span>
                    </div>
                    <div className="genie-cart-item-controls">
                      <div className="qty-controls">
                        <button
                          className="btn-small"
                          aria-label={`Decrease ${item.dish_name} quantity`}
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
                          aria-label={`Increase ${item.dish_name} quantity`}
                          onClick={() => onUpdateQty(item.dish_id, item.quantity + 1)}
                        >
                          +
                        </button>
                      </div>
                      <span className="muted small">₹{item.unit_price.toFixed(2)} each</span>
                      <button
                        className="btn-text danger"
                        onClick={() => onRemove(item.dish_id)}
                      >
                        Remove
                      </button>
                    </div>
                  </div>
                </div>
              ))}
            </div>

            <div className="cart-summary genie-cart-summary">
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
              className="btn-secondary genie-clear-cart"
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
import ReactMarkdown from "react-markdown";
