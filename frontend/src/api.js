// Simple helper for calling the Twiggy Genie FastAPI backend.
// Matches the paths in backend/openapi.json.

const TOKEN_KEY = "twiggy_access_token";

export function getSavedToken() {
  return localStorage.getItem(TOKEN_KEY) || "";
}

export function saveToken(token) {
  if (token) {
    localStorage.setItem(TOKEN_KEY, token);
  } else {
    localStorage.removeItem(TOKEN_KEY);
  }
}

async function request(path, options = {}) {
  const token = getSavedToken();
  const headers = {
    "Content-Type": "application/json",
    ...(options.headers || {}),
  };

  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch(path, {
    ...options,
    headers,
  });

  let data = null;
  const text = await response.text();
  if (text) {
    try {
      data = JSON.parse(text);
    } catch {
      const contentType = response.headers.get("content-type") || "unknown";
      throw new Error(
        `The API returned a non-JSON response (${contentType}). Check that the backend is running and the Vite API proxy target is correct.`
      );
    }
  }

  if (!response.ok) {
    const detail = data && data.detail;
    const message =
      detail && typeof detail === "object"
        ? detail.message || detail.code || `Request failed (${response.status})`
        : detail || `Request failed (${response.status})`;
    const error = new Error(message);
    if (detail && typeof detail === "object") {
      error.code = detail.code;
      error.serviceableCities = detail.serviceable_cities || [];
    }
    throw error;
  }

  return data;
}

// ---------- Auth ----------

export function registerUser(payload) {
  return request("/api/auth/register", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function loginUser(payload) {
  return request("/api/auth/login", {
    method: "POST",
    body: JSON.stringify(payload),
  });
}

export function logoutUser() {
  return request("/api/auth/logout", { method: "POST" });
}

export function fetchMe() {
  return request("/api/auth/me");
}

export function updateProfile(payload) {
  return request("/api/auth/me", {
    method: "PATCH",
    body: JSON.stringify(payload),
  });
}

export function fetchMcpToken() {
  return request("/api/auth/mcp-token");
}

export function revokeMcpToken() {
  return request("/api/auth/mcp-token", { method: "DELETE" });
}

// ---------- Restaurants ----------

export function fetchRestaurants(query = "", address = null) {
  const params = new URLSearchParams();
  if (query.trim()) params.set("q", query.trim());
  if (address) {
    params.set("address_line", address.address_line);
    params.set("city", address.city);
    params.set("pincode", address.pincode);
  }
  const search = params.size ? `?${params.toString()}` : "";
  return request(`/api/restaurants${search}`);
}

export function fetchMenu(restaurantId) {
  return request(`/api/restaurants/${encodeURIComponent(restaurantId)}/menu`);
}

// ---------- Cart ----------

export function fetchCart() {
  return request("/api/cart");
}

export function addToCart(dishId, quantity = 1) {
  return request("/api/cart/items", {
    method: "POST",
    body: JSON.stringify({ dish_id: dishId, quantity }),
  });
}

export function updateCartItem(dishId, quantity) {
  return request(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "PATCH",
    body: JSON.stringify({ quantity }),
  });
}

export function removeFromCart(dishId) {
  return request(`/api/cart/items/${encodeURIComponent(dishId)}`, {
    method: "DELETE",
  });
}

export function clearCart() {
  return request("/api/cart", { method: "DELETE" });
}

// ---------- Orders ----------

export function previewOrder(deliveryAddress) {
  return request("/api/orders/preview", {
    method: "POST",
    body: JSON.stringify(deliveryAddress),
  });
}

export function placeOrder(deliveryAddress, previewToken, highValueConfirmed = false) {
  return request("/api/orders", {
    method: "POST",
    body: JSON.stringify({
      ...deliveryAddress,
      preview_token: previewToken,
      high_value_confirmed: highValueConfirmed,
    }),
  });
}

export function fetchOrders() {
  return request("/api/orders");
}

export function cancelOrder(orderId) {
  return request(`/api/orders/${encodeURIComponent(orderId)}/cancel`, {
    method: "POST",
  });
}

// ---------- AI Chat (with HITL Approval) ----------

export function sendChatMessage(
  message,
  mcpToken,
  threadId = null,
  preferredLang = "auto"
) {
  return request("/api/chat", {
    method: "POST",
    body: JSON.stringify({
      message,
      mcp_token: mcpToken,
      thread_id: threadId,
      preferred_lang: preferredLang,
    }),
  });
}

export function sendChatApproval(
  threadId,
  approved,
  mcpToken,
  previewToken,
  highValueConfirmed = false
) {
  return request("/api/chat/approve", {
    method: "POST",
    body: JSON.stringify({
      thread_id: threadId,
      approved,
      mcp_token: mcpToken,
      preview_token: previewToken,
      high_value_confirmed: highValueConfirmed,
    }),
  });
}

// Stream SSE events using fetch() so we can send the Authorization Bearer header.
export async function streamChatMessage(
  message,
  mcpToken,
  threadId,
  onEvent,
  preferredLang = "auto",
  deliveryAddress = null,
  selectedRestaurantId = null
) {
  const token = getSavedToken();
  const headers = { "Content-Type": "application/json" };
  const controller = new AbortController();
  const TOTAL_TIMEOUT_MS = 180_000;
  const IDLE_TIMEOUT_MS = 90_000;
  let timeoutReason = "";
  let idleTimeoutId;
  const totalTimeoutId = window.setTimeout(() => {
    timeoutReason = "total";
    controller.abort();
  }, TOTAL_TIMEOUT_MS);
  const terminalEvents = new Set(["done", "approval_required", "error"]);
  const resetIdleTimeout = () => {
    window.clearTimeout(idleTimeoutId);
    idleTimeoutId = window.setTimeout(() => {
      timeoutReason = "idle";
      controller.abort();
    }, IDLE_TIMEOUT_MS);
  };
  resetIdleTimeout();
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  try {
    const response = await fetch("/api/chat/stream", {
      method: "POST",
      headers,
      signal: controller.signal,
      body: JSON.stringify({
        message,
        mcp_token: mcpToken,
        thread_id: threadId,
        preferred_lang: preferredLang,
        delivery_address: deliveryAddress,
        selected_restaurant_id: selectedRestaurantId,
      }),
    });

    if (!response.ok) {
      const errText = await response.text();
      throw new Error(errText || `Stream request failed (${response.status})`);
    }
    if (!response.body) {
      throw new Error("The chat response did not include a readable stream.");
    }

    const reader = response.body.getReader();
    const decoder = new TextDecoder();
    let buffer = "";
    let receivedTerminalEvent = false;

    function processBlock(block) {
      let eventName = "message";
      const dataLines = [];

      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLines.push(line.slice(5).trimStart());
        }
      }


      if (dataLines.length > 0) {
        onEvent(eventName, JSON.parse(dataLines.join("\n")));
        if (terminalEvents.has(eventName)) receivedTerminalEvent = true;
      }
    }

    while (true) {
      let result;
      try {
        result = await reader.read();
      } catch (error) {
        if (controller.signal.aborted) {
          throw new Error(
            timeoutReason === "idle"
              ? "Genie’s response stream was inactive for 90 seconds. Please retry."
              : "Genie took longer than 3 minutes to respond. Please try again."
          );
        }
        throw error;
      }
      if (result.done) break;

      resetIdleTimeout();
      buffer += decoder.decode(result.value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || "";
      for (const block of blocks) processBlock(block);
    }

    buffer += decoder.decode();
    if (buffer.trim()) processBlock(buffer);
    if (!receivedTerminalEvent) {
      throw new Error("The chat stream ended before Genie finished responding. Please retry.");
    }
  } catch (error) {
    if (controller.signal.aborted && error.name === "AbortError") {
      throw new Error(
        timeoutReason === "idle"
          ? "Genie’s response stream was inactive for 90 seconds. Please retry."
          : "Genie took longer than 3 minutes to respond. Please try again."
      );
    }
    throw error;
  } finally {
    window.clearTimeout(totalTimeoutId);
    window.clearTimeout(idleTimeoutId);
  }
}

export async function streamOrderStatus(orderId, onStatus, signal) {
  const token = getSavedToken();
  const headers = token ? { Authorization: `Bearer ${token}` } : {};
  const response = await fetch(
    `/api/orders/${encodeURIComponent(orderId)}/stream`,
    { headers, signal }
  );
  if (!response.ok) {
    const body = await response.text();
    throw new Error(body || `Order tracking failed (${response.status})`);
  }
  if (!response.body) {
    throw new Error("The order tracking response did not include a readable stream.");
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";
  const processBlock = (block) => {
    let eventName = "";
    const dataLines = [];
    for (const line of block.split("\n")) {
      if (line.startsWith("event:")) {
        eventName = line.slice(6).trim();
      } else if (line.startsWith("data:")) {
        dataLines.push(line.slice(5).trimStart());
      }
    }
    if (eventName === "order_status" && dataLines.length) {
      onStatus(JSON.parse(dataLines.join("\n")));
    }
  };

  try {
    while (!signal?.aborted) {
      const result = await reader.read();
      if (result.done) break;
      buffer += decoder.decode(result.value, { stream: true });
      const blocks = buffer.split(/\r?\n\r?\n/);
      buffer = blocks.pop() || "";
      for (const block of blocks) processBlock(block);
    }
  } catch (error) {
    if (!signal?.aborted) throw error;
  } finally {
    reader.releaseLock();
  }
}
