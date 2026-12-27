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
    data = JSON.parse(text);
  }

  if (!response.ok) {
    const detail = data && data.detail;
    const message =
      detail && typeof detail === "object"
        ? detail.message || detail.code || `Request failed (${response.status})`
        : detail || `Request failed (${response.status})`;
    throw new Error(message);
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

export function generateMcpToken() {
  return request("/api/auth/mcp-token", { method: "POST" });
}

export function revokeMcpToken() {
  return request("/api/auth/mcp-token", { method: "DELETE" });
}

// ---------- Restaurants ----------

export function fetchRestaurants(query = "") {
  const params = query.trim() ? `?q=${encodeURIComponent(query.trim())}` : "";
  return request(`/api/restaurants${params}`);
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

export function placeOrder(deliveryAddress, previewToken) {
  return request("/api/orders", {
    method: "POST",
    body: JSON.stringify({ ...deliveryAddress, preview_token: previewToken }),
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

export function sendChatApproval(threadId, approved, mcpToken, previewToken) {
  return request("/api/chat/approve", {
    method: "POST",
    body: JSON.stringify({
      thread_id: threadId,
      approved,
      mcp_token: mcpToken,
      preview_token: previewToken,
    }),
  });
}

// Stream SSE events using fetch() so we can send the Authorization Bearer header.
export async function streamChatMessage(
  message,
  mcpToken,
  threadId,
  onEvent,
  preferredLang = "auto"
) {
  const token = getSavedToken();
  const headers = { "Content-Type": "application/json" };
  if (token) {
    headers.Authorization = `Bearer ${token}`;
  }

  const response = await fetch("/api/chat/stream", {
    method: "POST",
    headers,
    body: JSON.stringify({
      message,
      mcp_token: mcpToken,
      thread_id: threadId,
      preferred_lang: preferredLang,
    }),
  });

  if (!response.ok) {
    const errText = await response.text();
    throw new Error(errText || `Stream request failed (${response.status})`);
  }

  const reader = response.body.getReader();
  const decoder = new TextDecoder();
  let buffer = "";

  while (true) {
    const { done, value } = await reader.read();
    if (done) break;

    buffer += decoder.decode(value, { stream: true });
    const blocks = buffer.split("\n\n");
    buffer = blocks.pop() || "";

    for (const block of blocks) {
      let eventName = "message";
      let dataLine = "";

      for (const line of block.split("\n")) {
        if (line.startsWith("event:")) {
          eventName = line.slice(6).trim();
        } else if (line.startsWith("data:")) {
          dataLine += line.slice(5).trim();
        }
      }

      if (dataLine) {
        onEvent(eventName, JSON.parse(dataLine));
      }
    }
  }
}
