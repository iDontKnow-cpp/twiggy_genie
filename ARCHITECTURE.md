# Twiggy Genie — Architecture

This document explains how Twiggy Genie's frontend, FastAPI backend, guardrails, LangGraph agent, MCP server, PostgreSQL database, and browser voice pipeline fit together.

---

## 1. High-Level System Overview

```mermaid
flowchart LR
    subgraph Browser["Browser (React + Vite)"]
        UI["ChatPanel + Live Cart + Orders + Settings"]
        STT["useVoiceInput (SpeechRecognition)"]
        TTS["useSpeechOutput (speechSynthesis)"]
        STT -->|"transcript -> input box"| UI
        UI -->|"final reply"| TTS
    end

    subgraph Backend["FastAPI Backend"]
        API["REST Routers (/api/auth, /restaurants, /cart, /orders)"]
        CHAT["Chat Router (/api/chat, /stream, /approve)"]
        GRD["Guardrails (guardrails.py)"]
        AGT["LangGraph Agent (agent.py)"]
        SVC["Shared Services (services.py)"]
        MCP["MCP Server (POST /mcp)"]
    end

    subgraph External["External & Persistence"]
        LLM["Google Gemini API"]
        PG[("PostgreSQL (App Tables + LangGraph Checkpoints)")]
    end

    UI -->|"Bearer login token"| API
    UI -->|"fetch() SSE + Bearer login token"| CHAT
    CHAT --> GRD
    GRD --> AGT
    AGT -->|"429 retry/backoff"| LLM
    AGT -->|"MCPAdapter + Bearer MCP token"| MCP
    AGT -->|"AsyncPostgresSaver"| PG
    API --> SVC
    MCP --> SVC
    SVC --> PG
```

**Design principle:** Keep business logic, authentication, ownership, and price calculation strictly on the backend (`services.py` + `auth.py` + `guardrails.py`), shared by both REST endpoints and MCP tools.

---

## 2. Core Components

| Layer | File(s) | Responsibility |
| --- | --- | --- |
| **React UI** | `frontend/src/App.jsx`, `frontend/src/components/*` | Login/Register modal, Restaurant/Menu browser, Live Cart drawer & split view, Order History, Settings modal (MCP token), Genie Chat with tool pills & HITL Approval card |
| **API / SSE Client** | `frontend/src/api.js` | Standard `fetch()` wrapper with `Authorization: Bearer` header plus `streamChatMessage()` using `response.body.getReader()` (since native `EventSource` cannot send custom Bearer headers) |
| **Voice Hooks** | `frontend/src/hooks/useVoiceInput.js`, `useSpeechOutput.js` | Browser-only Web Speech API STT & TTS (`en-IN` and `hi-IN`) with speech-only text cleanup (~0 MB backend RAM overhead) |
| **FastAPI App** | `backend/app/main.py` | CORS middleware, lifespan DB initialization (`Base.metadata.create_all`), router mounting |
| **Auth & Tokens** | `backend/app/auth.py`, `backend/routes/auth.py` | PBKDF2-SHA256 password hashing, SHA-256 hashed login tokens (`auth_tokens`), SHA-256 hashed per-user MCP tokens (`users.mcp_token_hash`) |
| **Shared Services** | `backend/app/services.py` | Cart & order CRUD, single-restaurant cart rule, server-side price/subtotal/delivery-fee computation, ownership & status transition enforcement |
| **MCP Server** | `backend/mcp_server/server.py` | Streamable HTTP JSON-RPC 2.0 endpoint (`POST /mcp`) exposing 9 tools scoped strictly to the user resolved from the MCP bearer token |
| **Guardrails** | `backend/app/guardrails.py` | Input injection/scope checks (EN/Hinglish/HI), deterministic tool-arg sanitization, output secret/prompt redaction |
| **LangGraph Agent** | `backend/app/agent.py` | `StateGraph` (`assistant` ↔ `tools`), dynamic `reply_mode` system prompt, Gemini 429 exponential backoff, structured JSON tool-error handling, HITL `interrupt()` gate, `AsyncPostgresSaver` checkpointing, SSE event generator |
| **Chat Routes** | `backend/routes/chat.py` | `POST /api/chat`, `POST /api/chat/stream` (SSE), `POST /api/chat/approve` with per-user `thread_id` prefix enforcement |

---

## 3. Authentication & Isolation Model

Twiggy Genie separates **two** bearer tokens, both stored exclusively as **SHA-256 hashes** in PostgreSQL:

1. **Login Token (`auth_tokens.token_hash`)**
   - Issued by `POST /api/auth/register` or `POST /api/auth/login`.
   - Sent by React in `Authorization: Bearer <access_token>` for `/api/*` routes.
   - Revoked immediately on `POST /api/auth/logout`.
2. **Per-User MCP Bearer Token (`users.mcp_token_hash`, prefixed `twg_`)**
   - Generated via `POST /api/auth/mcp-token` and shown once in the Settings modal.
   - Revoked via `DELETE /api/auth/mcp-token` (clears the hash so `/mcp` immediately returns `401`).
   - Passed per session to `MCPAdapter` inside `agent.py` so every MCP tool call resolves to `current_user` on the server — no `user_id` tool argument exists.

**Thread ownership:** Every chat thread ID is scoped with the prefix `user-{current_user.id}-<hex>`. Both `POST /api/chat/stream` and `POST /api/chat/approve` verify that the requested `thread_id` starts with the authenticated user's prefix (`403 Forbidden` otherwise).

---

## 4. Key Runtime Flows

### 4.1 SSE Streaming Chat + Voice I/O

```mermaid
sequenceDiagram
    actor User
    participant UI as React (ChatPanel)
    participant Chat as FastAPI (/api/chat/stream)
    participant GRD as guardrails.py
    participant Agent as LangGraph Agent
    participant MCP as /mcp Server
    participant DB as PostgreSQL

    User->>UI: Speak (EN/हिंदी) or type message
    Note over UI: Voice transcript fills input box only (no auto-send)
    User->>UI: Click Send
    UI->>Chat: POST /api/chat/stream {message, mcp_token, thread_id, preferred_lang}
    Chat->>GRD: check_user_input(message)
    alt Blocked (injection / off-topic)
        Chat-->>UI: SSE meta + token(refusal) + done
    else Allowed
        Chat->>Agent: stream_agent(..., preferred_lang)
        Agent-->>UI: SSE meta {thread_id}
        Agent->>Agent: resolve_reply_lang() -> dynamic SystemMessage
        Agent-->>UI: SSE tool_start {tool}
        Agent->>GRD: sanitize_tool_args()
        Agent->>MCP: JSON-RPC tools/call (Bearer MCP token)
        MCP->>DB: Scoped query / server-priced mutation
        DB-->>MCP: Result
        MCP-->>Agent: Tool output
        Agent-->>UI: SSE tool_end {tool, ok}
        Note over UI: Refreshes Live Cart if cart tool finished
        Agent-->>UI: SSE token {text} ...
        Agent-->>UI: SSE done {thread_id, reply}
        Note over UI: Calls speechSynthesis only after stream completes
    end
```

### 4.2 Human-in-the-Loop (HITL) Approval Gate

Read/cart tools execute automatically. Mutating financial actions (`place_order`, `cancel_order`) pause before writing to PostgreSQL:

```mermaid
sequenceDiagram
    actor User
    participant UI as React (ChatPanel)
    participant Chat as FastAPI (/api/chat/*)
    participant Agent as LangGraph (tools_node)
    participant PG as Postgres Checkpoints
    participant MCP as /mcp Server

    Agent->>MCP: Read-only get_cart / get_order_status
    MCP-->>Agent: Server-verified items & total
    Agent->>PG: interrupt(confirmation) saves checkpoint
    Chat-->>UI: SSE approval_required {thread_id, confirmation}
    Note over UI: Renders amber Approval Card (Approve / Reject)
    User->>UI: Clicks Approve or Reject
    UI->>Chat: POST /api/chat/approve {thread_id, approved, mcp_token}
    Chat->>Agent: resume_agent() -> Command(resume={approved})
    Agent->>PG: Load saved checkpoint (survives server restarts)
    alt approved == true
        Agent->>MCP: Execute place_order / cancel_order
        MCP-->>Agent: Created / cancelled order JSON
    else approved == false
        Agent-->>Agent: Skip tool call; return cancelled_by_user ToolMessage
    end
    Agent-->>Chat: {status: "completed", reply}
    Chat-->>UI: Final assistant reply (+ refresh Cart & Orders)
```

---

## 5. Guardrails & Safety Layers

1. **Input Guardrail (`check_user_input`)**
   - Blocks English, Hinglish, and Hindi prompt-injection/override/discount phrases (exact substrings + flexible regexes) and obvious off-topic prompts before calling Gemini.
2. **Deterministic Backend Policy (`sanitize_tool_args` + `services.py`)**
   - Strips forbidden LLM-supplied fields: `price`, `unit_price`, `total`, `total_amount`, `subtotal`, `delivery_fee`, `discount`, `user_id`, `customer_id`, `owner_id`, `status`, `role`.
   - `services.py` always reads prices from the `dishes` table, applies the server-side ₹40 delivery fee, enforces single-restaurant carts, and enforces `order.user_id == current_user.id`.
3. **HITL Gate (`APPROVAL_REQUIRED_TOOLS`)**
   - `place_order` and `cancel_order` always trigger `interrupt()` regardless of the user's language or phrasing.
4. **Output Hygiene (`clean_output_text`)**
   - Redacts `GOOGLE_API_KEY`, `DATABASE_URL`, `twg_...` MCP tokens, `Bearer ...` headers, and prevents verbatim leakage of `SYSTEM_PROMPT`.

---

## 6. Multilingual & Voice Pipeline

- **Zero backend ML dependencies**: STT and TTS run completely in the user's browser via `SpeechRecognition` and `speechSynthesis`.
- **Dynamic reply mode without mutating history**:
  - `resolve_reply_lang(message, preferred_lang)` returns `"hi"` if `preferred_lang == "hi"` or if Devanagari characters (`/[\u0900-\u097F]/`) are present.
  - `assistant_node()` prepends `SystemMessage(content=f"{SYSTEM_PROMPT}\n\nCurrent reply_mode: {reply_mode}")` per turn instead of storing system messages inside checkpointed `state["messages"]`.
  - Tool arguments are always sent in English matching the database schema.
- **Speech-only cleanup (`cleanTextForSpeech`)**:
  - Visible chat bubbles keep exact Markdown, `₹` prices, and IDs (`R001`, `D0001`).
  - Only the spoken utterance strips Markdown/code blocks/IDs and converts `₹250` to `"250 रुपये"` (Hindi) or `"250 rupees"` (English).
  - If no Hindi voice pack is installed, `utterance.voice` is left unset (never falling back to an English voice object) and the UI displays a non-blocking amber hint.

---

## 7. Database Schema

```mermaid
erDiagram
    USERS ||--o{ AUTH_TOKENS : has
    USERS ||--o{ CART_ITEMS : owns
    USERS ||--o{ ORDERS : places
    RESTAURANTS ||--o{ DISHES : serves
    RESTAURANTS ||--o{ ORDERS : fulfills
    DISHES ||--o{ CART_ITEMS : referenced_in
    DISHES ||--o{ ORDER_ITEMS : referenced_in
    ORDERS ||--o{ ORDER_ITEMS : contains

    USERS {
        int id PK
        string name
        string email UK
        string password_hash
        string address
        string mcp_token_hash UK "SHA-256 hex only, nullable"
        datetime mcp_token_created_at
        datetime created_at
    }
    AUTH_TOKENS {
        int id PK
        int user_id FK
        string token_hash UK "SHA-256 hex"
        datetime created_at
    }
    RESTAURANTS {
        string restaurant_id PK "R001-R120"
        string name
        string cuisine
        float rating
        int prep_minutes
        float distance_km
        bool is_open
    }
    DISHES {
        string dish_id PK "D0001-D3000"
        string restaurant_id FK
        string name
        numeric price
        string veg_type
        bool jain_friendly
        json allergens
        bool is_available
    }
    CART_ITEMS {
        int id PK
        int user_id FK
        string dish_id FK
        int quantity
    }
    ORDERS {
        string order_id PK "ORD-XXXXXXXX"
        int user_id FK
        string restaurant_id FK
        string customer_name
        string customer_address
        string status
        numeric total_amount
        string estimated_delivery_time
        datetime created_at
    }
    ORDER_ITEMS {
        int id PK
        string order_id FK
        string dish_id FK
        int quantity
        numeric unit_price
    }
```

In addition to these SQLAlchemy tables, LangGraph's `AsyncPostgresSaver.setup()` automatically creates and manages its checkpoint tables in the same PostgreSQL database (`get_postgres_url()` converts `postgresql+psycopg2://` or `postgresql+psycopg://` URLs to `postgresql://`).

---

## 8. Implementation Notes & Constraints

- **Import path when running FastAPI**: `backend/app/main.py` imports `app.*` / `routes.*` as well as `backend.mcp_server.server`, so run Uvicorn from the repo root with `PYTHONPATH=.:backend`.
- **Database seeding**: `backend/seed.py` provides `load_restaurants()` and `load_dishes()` for reading `backend/datasets/restaurants.json` (120 rows) and `dishes.json` (3,000 rows).
- **MCP token entry in UI**: Because only `users.mcp_token_hash` is persisted in PostgreSQL, the raw token cannot be retrieved later — users copy it once from **Settings** and paste it into the **Genie Chat** tab.
- **Browser compatibility**: `SpeechRecognition` with `hi-IN` requires an online browser session (do not set `processLocally = true`). Hindi TTS audio depends on the user's browser/OS having a Hindi voice pack installed.
- **Evals**: `evals/prompts.json` is not currently present in the repository; sample evaluation intents are located in `backend/datasets/intents.json`.
