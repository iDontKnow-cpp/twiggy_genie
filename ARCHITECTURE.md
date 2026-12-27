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
        SVC["Shared cart/order logic (services.py)"]
        DEL["Delivery validation & ETA (delivery.py)"]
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
    SVC --> DEL
    SVC --> PG
```

**Design principle:** REST routes handle HTTP concerns; shared cart/order operations in `services.py` and delivery policy in `delivery.py` are used by both REST endpoints and MCP tools. This avoids duplicating checkout rules or making MCP call HTTP route handlers.

---

## 2. Core Components

| Layer | File(s) | Responsibility |
| --- | --- | --- |
| **React UI** | `frontend/src/App.jsx`, `frontend/src/components/*` | Login/Register modal, Restaurant/Menu browser, Live Cart drawer & split view, Order History, account Settings, Genie Chat with tool pills & HITL Approval card |
| **API / SSE Client** | `frontend/src/api.js` | Standard `fetch()` wrapper with `Authorization: Bearer` header plus `streamChatMessage()` using `response.body.getReader()` (since native `EventSource` cannot send custom Bearer headers) |
| **Voice Hooks** | `frontend/src/hooks/useVoiceInput.js`, `useSpeechOutput.js` | Browser-only Web Speech API STT & TTS (`en-IN` and `hi-IN`) with speech-only text cleanup (~0 MB backend RAM overhead) |
| **FastAPI App** | `backend/app/main.py` | CORS middleware, table creation from current models, idempotent CSV seeding, router mounting |
| **Auth & Tokens** | `backend/app/auth.py`, `backend/routes/auth.py` | PBKDF2-SHA256 password hashing, SHA-256 hashed login tokens (`auth_tokens`), SHA-256 hashed per-user MCP tokens (`users.mcp_token_hash`) |
| **Shared Cart/Order Logic** | `backend/app/services.py` | Cart/order CRUD, signed preview snapshots, server-side price computation, ownership & status enforcement |
| **Delivery Logic** | `backend/app/delivery.py` | City/PIN validation, delivery coverage, ETA calculation, distance adapter |
| **MCP Server** | `backend/mcp_server/server.py` | Streamable HTTP JSON-RPC 2.0 endpoint (`POST /mcp`) exposing 10 tools scoped strictly to the user resolved from the MCP bearer token |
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
   - Provisioned automatically during registration/login and reproducibly derived from the stable `MCP_TOKEN_SECRET`, user ID, and persisted issuance timestamp.
   - Only its SHA-256 hash is stored in PostgreSQL. The frontend keeps the raw token in memory and passes it to chat; users never copy or manage it.
   - Revoked via `DELETE /api/auth/mcp-token` (clears the hash so `/mcp` immediately returns `401`); a later login provisions a fresh token.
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

Read/cart tools execute automatically. Mutating financial actions (`place_order`, `cancel_order`) pause before writing to PostgreSQL. Orders are first previewed by the delivery service; the signed snapshot travels with the approval and is revalidated before the write:

```mermaid
sequenceDiagram
    actor User
    participant UI as React (ChatPanel)
    participant Chat as FastAPI (/api/chat/*)
    participant Agent as LangGraph (tools_node)
    participant PG as Postgres Checkpoints
    participant MCP as /mcp Server

    Agent->>MCP: preview_order (address, city, PIN)
    MCP-->>Agent: Coverage, items, server total, ETA, signed snapshot
    Agent->>PG: interrupt(confirmation) saves checkpoint
    Chat-->>UI: SSE approval_required {thread_id, confirmation}
    Note over UI: Renders amber Approval Card (Approve / Reject)
    User->>UI: Clicks Approve or Reject
    UI->>Chat: POST /api/chat/approve {thread_id, approved, preview_token}
    Chat->>Agent: resume_agent() -> Command(resume={approved, preview_token})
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
2. **Deterministic Backend Policy (`sanitize_tool_args` + `services.py` / `delivery.py`)**
   - Strips forbidden LLM-supplied fields, including prices, totals, ownership fields, and order preview tokens.
   - Services always read prices/prep times from the `dishes` table, apply the server-side ₹40 delivery fee, enforce single-restaurant carts and city coverage, and revalidate signed order previews.
   - Restaurant descriptions are untrusted catalog data, sanitized before API responses and never used as agent instructions.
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
        string password_hash "nullable for OAuth-backed identities"
        string address "nullable optional default address; checkout supplies delivery address"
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
        string city
        string description "sanitized catalog text"
        float lat
        float lng
        float rating
        string open_hours
        int price_band
        bool is_open
    }
    DISHES {
        string dish_id PK "D0001-D3000"
        string restaurant_id FK
        string name
        numeric price
        int prep_minutes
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

- **Import path when running FastAPI**: Run Uvicorn from the repo root with `--app-dir backend`; backend-local modules (`app`, `routes`, `mcp_server`, `seed`) then resolve consistently.
- **Database setup and seeding**: `Base.metadata.create_all()` creates tables from `backend/app/models.py`; `backend/seed.py` idempotently upserts the 120 restaurant and 3,000 dish CSV rows. Restaurant city/coordinates come from `restaurants.csv`; prep time comes from `dishes.csv`. This setup expects a fresh database; `create_all()` does not upgrade existing tables.
- **MCP token lifecycle**: A stable `MCP_TOKEN_SECRET` is shared by every backend instance. The MCP credential is automatically restored from the authenticated account after login; only its hash is persisted in the database.
- **Browser compatibility**: `SpeechRecognition` with `hi-IN` requires an online browser session (do not set `processLocally = true`). Hindi TTS audio depends on the user's browser/OS having a Hindi voice pack installed.
- **Evals**: `evals/prompts.json` contains the deterministic 30-prompt suite; sample intents are also located in `backend/datasets/intents.json`.
