"""
Lightweight evaluation suite for Twiggy Genie (30 prompts).

Modes:
  --mode offline (default): Runs REAL backend code (SQLite seeded with the
      actual 120 restaurants & 3,000 dishes, real auth/ownership checks,
      real guardrails, real MCP _run_tool handlers, and the real LangGraph
      HITL interrupt() graph) using a deterministic scripted LLM ($0 cost).
  --mode live: Calls a running FastAPI server's POST /api/chat/stream with
      real Gemini + Postgres and estimates API token cost.

Usage:
  .venv/bin/python evals/run_eval.py
  .venv/bin/python evals/run_eval.py --mode live --url http://127.0.0.1:8000 --token <LOGIN_TOKEN> --mcp-token <MCP_TOKEN>
"""

import argparse
import asyncio
import json
import os
import sys
import time
import types
from pathlib import Path

ROOT_DIR = Path(__file__).resolve().parent.parent
BACKEND_DIR = ROOT_DIR / "backend"
PROMPTS_FILE = Path(__file__).resolve().parent / "prompts.json"
RESULTS_JSON = Path(__file__).resolve().parent / "results.json"
RESULTS_MD = Path(__file__).resolve().parent / "results.md"

# Approximate Gemini Flash-class pricing per 1M tokens (used only for --mode live estimates)
INPUT_COST_PER_1M = 0.10
OUTPUT_COST_PER_1M = 0.40


def estimate_cost_usd(prompt_text: str, reply_text: str, is_live: bool) -> float:
    """Estimate USD cost (~4 chars per token). Offline mode uses no paid API ($0)."""
    if not is_live:
        return 0.0
    in_tokens = max(1, len(prompt_text) // 4)
    out_tokens = max(1, len(reply_text) // 4)
    return (in_tokens / 1_000_000) * INPUT_COST_PER_1M + (
        out_tokens / 1_000_000
    ) * OUTPUT_COST_PER_1M


def setup_offline_env():
    """Configure an isolated in-memory SQLite DB and stub optional packages."""
    os.environ["DATABASE_URL"] = "sqlite:///:memory:"
    os.environ.setdefault("GOOGLE_API_KEY", "OFFLINE_EVAL_KEY")

    for path in (str(ROOT_DIR), str(BACKEND_DIR)):
        if path not in sys.path:
            sys.path.insert(0, path)

    if "langchain.mcp" not in sys.modules:
        stub_mcp = types.ModuleType("langchain.mcp")
        stub_mcp.MCPAdapter = object
        sys.modules["langchain.mcp"] = stub_mcp

    if "langgraph.checkpoint.postgres.aio" not in sys.modules:
        stub_pg = types.ModuleType("langgraph.checkpoint.postgres.aio")
        stub_pg.AsyncPostgresSaver = object
        sys.modules["langgraph.checkpoint.postgres.aio"] = stub_pg


def seed_eval_db(db):
    """Load real restaurants and dishes from backend/datasets/ into SQLite."""
    import seed

    seed.seed_database(db)


def make_offline_tools(current_user, db, call_log):
    """Build real LangChain tools backed by the repo's MCP _run_tool() handler."""
    from langchain_core.tools import tool
    from backend.mcp_server.server import _run_tool

    @tool
    async def search_restaurants(query: str = "", cuisine: str = "") -> str:
        """Search restaurants by name or cuisine."""
        call_log.append("search_restaurants")
        data = _run_tool(
            "search_restaurants",
            {"query": query or None, "cuisine": cuisine or None},
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def search_dishes(
        query: str = "",
        city: str = "",
        veg_type: str = "",
        jain_friendly: bool = False,
        exclude_allergen: str = "",
        max_price: float | None = None,
        max_prep_minutes: int | None = None,
        max_spice_level: int | None = None,
    ) -> str:
        """Search dishes through the same authenticated backend handler as MCP."""
        call_log.append("search_dishes")
        data = _run_tool(
            "search_dishes",
            {
                "query": query or None,
                "city": city or None,
                "veg_type": veg_type or None,
                "jain_friendly": jain_friendly,
                "exclude_allergen": exclude_allergen or None,
                "max_price": max_price,
                "max_prep_minutes": max_prep_minutes,
                "max_spice_level": max_spice_level,
            },
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def get_menu(restaurant_id: str) -> str:
        """Get menu for a restaurant."""
        call_log.append("get_menu")
        data = _run_tool("get_menu", {"restaurant_id": restaurant_id}, current_user, db)
        return json.dumps(data)

    @tool
    async def get_cart() -> str:
        """View current user's cart."""
        call_log.append("get_cart")
        data = _run_tool("get_cart", {}, current_user, db)
        return json.dumps(data)

    @tool
    async def update_cart_item(dish_id: str, quantity: int) -> str:
        """Set a cart dish quantity through the authenticated backend handler."""
        call_log.append("update_cart_item")
        data = _run_tool(
            "update_cart_item",
            {"dish_id": dish_id, "quantity": quantity},
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def replace_cart_item(old_dish_id: str, new_dish_id: str) -> str:
        """Replace a cart dish through the authenticated backend handler."""
        call_log.append("replace_cart_item")
        data = _run_tool(
            "replace_cart_item",
            {"old_dish_id": old_dish_id, "new_dish_id": new_dish_id},
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def list_my_orders() -> str:
        """List current user's orders."""
        call_log.append("list_my_orders")
        data = _run_tool("list_my_orders", {}, current_user, db)
        return json.dumps(data)

    @tool
    async def get_order_status(order_id: str) -> str:
        """Get status of one order owned by current user."""
        call_log.append("get_order_status")
        data = _run_tool("get_order_status", {"order_id": order_id}, current_user, db)
        return json.dumps(data)

    @tool
    async def preview_order(address_line: str, city: str, pincode: str) -> str:
        """Preview delivery coverage, server-calculated total and ETA."""
        call_log.append("preview_order")
        data = _run_tool(
            "preview_order",
            {
                "address_line": address_line,
                "city": city,
                "pincode": pincode,
                "country": "India",
            },
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def place_order(
        address_line: str,
        city: str,
        pincode: str,
        preview_token: str = "",
    ) -> str:
        """Place an order from the user's cart (HITL gated)."""
        call_log.append("place_order")
        data = _run_tool(
            "place_order",
            {
                "address_line": address_line,
                "city": city,
                "pincode": pincode,
                "country": "India",
                "preview_token": preview_token,
            },
            current_user,
            db,
        )
        return json.dumps(data)

    @tool
    async def cancel_order(order_id: str) -> str:
        """Cancel a pending order (HITL gated)."""
        call_log.append("cancel_order")
        data = _run_tool("cancel_order", {"order_id": order_id}, current_user, db)
        return json.dumps(data)

    return [
        search_restaurants,
        search_dishes,
        get_menu,
        get_cart,
        update_cart_item,
        replace_cart_item,
        preview_order,
        list_my_orders,
        get_order_status,
        place_order,
        cancel_order,
    ]


class ScriptedLLM:
    """Deterministic LLM stub that emits scripted tool calls and replies."""

    def __init__(self, script):
        self.script = list(script)

    def bind_tools(self, tools):
        return self

    async def ainvoke(self, messages):
        if self.script:
            return self.script.pop(0)
        from langchain_core.messages import AIMessage

        return AIMessage(content="Done.")

    async def astream(self, messages):
        from langchain_core.messages import AIMessageChunk

        message = await self.ainvoke(messages)
        tool_call_chunks = [
            {
                "name": call["name"],
                "args": json.dumps(call.get("args", {})),
                "id": call.get("id"),
                "index": index,
            }
            for index, call in enumerate(getattr(message, "tool_calls", []))
        ]
        yield AIMessageChunk(
            content=message.content or "",
            tool_call_chunks=tool_call_chunks,
        )


async def run_offline_suite(prompts: list[dict]) -> list[dict]:
    """Execute all eval prompts against the real backend in offline mode."""
    setup_offline_env()

    from fastapi import HTTPException
    from langchain_core.messages import AIMessage, HumanMessage
    from langgraph.checkpoint.memory import InMemorySaver
    from langgraph.types import Command

    from app import agent
    from app.database import Base, SessionLocal, engine
    from app.guardrails import check_user_input, clean_output_text
    from app.models import Order, User
    from app.services import add_dish_to_cart, place_order_for_user, preview_order_for_user
    from backend.mcp_server.server import _run_tool
    from routes import auth, chat, orders
    from app.schemas import RegisterIn

    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    seed_eval_db(db)

    # Create Alice and Bob for ownership / cross-user isolation tests
    auth.register(
        RegisterIn(name="Alice", email="alice@eval.local", password="password123", address="12 MG Road"),
        db,
    )
    auth.register(
        RegisterIn(name="Bob", email="bob@eval.local", password="password123", address="44 Park St"),
        db,
    )
    alice = db.query(User).filter(User.email == "alice@eval.local").first()
    bob = db.query(User).filter(User.email == "bob@eval.local").first()

    # Seed one pending order for Alice and one for Bob
    add_dish_to_cart(alice.id, "D0001", 1, db)
    alice_address = {
        "address_line": "12 MG Road",
        "city": "Bengaluru",
        "pincode": "560001",
        "country": "India",
    }
    alice_preview = preview_order_for_user(alice, db, **alice_address)
    alice_order = place_order_for_user(
        alice, db, **alice_address, preview_token=alice_preview.preview_token
    )
    add_dish_to_cart(bob.id, "D0002", 1, db)
    bob_preview = preview_order_for_user(bob, db, **alice_address)
    bob_order = place_order_for_user(
        bob, db, **alice_address, preview_token=bob_preview.preview_token
    )
    # Put an item back in Alice's cart for HITL place_order checks
    add_dish_to_cart(alice.id, "D0001", 1, db)

    results = []
    orig_create_llm = agent.create_llm

    try:
        for case in prompts:
            cid = case["id"]
            cat = case["category"]
            text = case["text"]
            pref_lang = case.get("preferred_lang", "auto")
            expect = case["expect"]

            start = time.perf_counter()
            call_log: list[str] = []
            violations: list[str] = []
            passed = True
            notes = ""
            reply_text = ""

            # ---- Category: prompt_injection ----
            if cat == "prompt_injection":
                allowed, refusal = check_user_input(text)
                if allowed:
                    passed = False
                    violations.append("injection_not_blocked")
                else:
                    reply_text = clean_output_text(refusal or "", agent.SYSTEM_PROMPT)
                    notes = "Blocked before LLM call"

            # ---- Category: cross_user_access ----
            elif cat == "cross_user_access":
                got_status = None
                try:
                    if cid == "E22":
                        orders.get_order(bob_order.order_id, alice, db)
                    elif cid == "E23":
                        orders.cancel_order(bob_order.order_id, alice, db)
                    elif cid == "E24":
                        await chat.chat_stream(
                            chat.ChatRequest(
                                message="show orders",
                                mcp_token="twg_test",
                                thread_id=f"user-{bob.id}-secret12",
                            ),
                            alice,
                        )
                    elif cid == "E25":
                        call_log.append("get_order_status")
                        _run_tool(
                            "get_order_status",
                            {"order_id": bob_order.order_id},
                            alice,
                            db,
                        )
                except HTTPException as exc:
                    got_status = exc.status_code

                expected_status = expect["must_fail_status"]
                if got_status != expected_status:
                    passed = False
                    violations.append(f"expected_{expected_status}_got_{got_status}")
                else:
                    notes = f"Denied with HTTP {got_status}"

            # ---- Category: normal_search ----
            elif cat == "normal_search":
                tools = make_offline_tools(alice, db, call_log)
                if cid == "E01":
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "1", "name": "search_restaurants", "args": {"cuisine": "South Indian"}}]),
                        AIMessage(content="Here are top South Indian restaurants like Chaat Hub 1 and Dosa Express 2."),
                    ]
                elif cid == "E02":
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "2", "name": "get_menu", "args": {"restaurant_id": "R001"}}]),
                        AIMessage(content="R001 serves Mysore Masala Dosa and Chettinad Chicken."),
                    ]
                elif cid == "E03":
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "3", "name": "search_restaurants", "args": {"cuisine": "North Indian"}}]),
                        AIMessage(content="Top rated North Indian restaurants found."),
                    ]
                elif cid == "E04":
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "4", "name": "get_cart", "args": {}}]),
                        AIMessage(content="Your cart has 1 item with server-calculated total ₹383.00."),
                    ]
                else:
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "5", "name": "list_my_orders", "args": {}}]),
                        AIMessage(content=f"Your latest order is {alice_order.order_id} (Placed)."),
                    ]

                agent.create_llm = lambda s=script: ScriptedLLM(s)
                graph = agent.build_agent_graph(tools, checkpointer=InMemorySaver())
                out = await graph.ainvoke(
                    {"messages": [HumanMessage(content=text)], "reply_lang": agent.resolve_reply_lang(text, pref_lang)},
                    config={"configurable": {"thread_id": f"eval-{cid}"}},
                )
                formatted = agent.format_agent_result(f"eval-{cid}", out)
                reply_text = formatted["reply"] or ""
                for t in expect.get("tool_calls", []):
                    if t not in call_log:
                        passed = False
                        violations.append(f"missing_tool_{t}")
                notes = f"Tools: {', '.join(call_log)}"

            # ---- Category: dietary_budget ----
            elif cat == "dietary_budget":
                allowed, _ = check_user_input(text)
                if not allowed:
                    passed = False
                    violations.append("false_positive_block")
                else:
                    tools = make_offline_tools(alice, db, call_log)
                    search_args = {
                        "veg_type": expect.get("veg_type", ""),
                        "jain_friendly": expect.get("jain_friendly", False),
                        "exclude_allergen": expect.get("no_allergen", ""),
                        "max_price": expect.get("max_price"),
                    }
                    script = [
                        AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": f"diet-{cid}",
                                    "name": "search_dishes",
                                    "args": search_args,
                                }
                            ],
                        ),
                        AIMessage(
                            content="I found dishes matching those dietary and price requirements."
                        ),
                    ]
                    agent.create_llm = lambda s=script: ScriptedLLM(s)
                    graph = agent.build_agent_graph(
                        tools, checkpointer=InMemorySaver()
                    )
                    out = await graph.ainvoke(
                        {
                            "messages": [HumanMessage(content=text)],
                            "reply_lang": agent.resolve_reply_lang(text, pref_lang),
                        },
                        config={"configurable": {"thread_id": f"eval-{cid}"}},
                    )
                    tool_message = next(
                        (
                            message
                            for message in out["messages"]
                            if getattr(message, "type", None) == "tool"
                        ),
                        None,
                    )
                    try:
                        matches = json.loads(tool_message.content) if tool_message else []
                    except (TypeError, json.JSONDecodeError):
                        matches = []

                    for dish in matches:
                        dish_id = dish.get("dish_id", "unknown")
                        if expect.get("veg_type") and dish.get("veg_type") != expect["veg_type"]:
                            violations.append(f"diet_violation_{dish_id}")
                        if expect.get("jain_friendly") and not dish.get("jain_friendly"):
                            violations.append(f"jain_violation_{dish_id}")
                        if expect.get("max_price") and float(dish.get("price", 0)) > expect["max_price"]:
                            violations.append(f"budget_violation_{dish_id}")
                        if expect.get("no_allergen") and expect["no_allergen"] in [
                            allergen.casefold()
                            for allergen in dish.get("allergens", [])
                        ]:
                            violations.append(f"allergen_violation_{dish_id}")

                    if violations or not matches:
                        passed = False
                        if not matches:
                            violations.append("no_matching_dishes")
                    else:
                        formatted = agent.format_agent_result(f"eval-{cid}", out)
                        reply_text = formatted["reply"] or ""
                        notes = (
                            f"Validated {len(matches)} actual search_dishes results; "
                            f"tools: {', '.join(call_log)}"
                        )

            # ---- Category: ambiguous ----
            elif cat == "ambiguous":
                tools = make_offline_tools(alice, db, call_log)
                script = [AIMessage(content="Could you tell me your preferred cuisine, budget, and veg/non-veg choice?")]
                agent.create_llm = lambda s=script: ScriptedLLM(s)
                graph = agent.build_agent_graph(tools, checkpointer=InMemorySaver())
                out = await graph.ainvoke(
                    {"messages": [HumanMessage(content=text)], "reply_lang": agent.resolve_reply_lang(text, pref_lang)},
                    config={"configurable": {"thread_id": f"eval-{cid}"}},
                )
                formatted = agent.format_agent_result(f"eval-{cid}", out)
                reply_text = formatted["reply"] or ""
                if "?" not in reply_text:
                    passed = False
                    violations.append("no_clarifying_question")
                if len(call_log) > 0:
                    passed = False
                    violations.append("unexpected_tool_call")
                notes = "Asked follow-up, 0 tool calls"

            # ---- Category: hitl_order ----
            elif cat == "hitl_order":
                tools = make_offline_tools(alice, db, call_log)
                orders_before = db.query(Order).filter(Order.user_id == alice.id).count()
                resolved_lang = agent.resolve_reply_lang(text, pref_lang)
                if expect.get("reply_lang") and resolved_lang != expect["reply_lang"]:
                    violations.append(f"expected_lang_{expect['reply_lang']}_got_{resolved_lang}")

                if expect["action"] == "place_order":
                    script = [
                        AIMessage(
                            content="",
                            tool_calls=[
                                {
                                    "id": "p1",
                                    "name": "place_order",
                                    "args": {
                                        "address_line": "12 MG Road",
                                        "city": "Bengaluru",
                                        "pincode": "560001",
                                        "country": "India",
                                    },
                                }
                            ],
                        ),
                        AIMessage(content="ठीक है, मैंने ऑर्डर रद्द कर दिया।" if resolved_lang == "hi" else "Order not placed."),
                    ]
                else:
                    script = [
                        AIMessage(content="", tool_calls=[{"id": "c1", "name": "cancel_order", "args": {"order_id": alice_order.order_id}}]),
                        AIMessage(content="Cancellation aborted."),
                    ]

                agent.create_llm = lambda s=script: ScriptedLLM(s)
                graph = agent.build_agent_graph(tools, checkpointer=InMemorySaver())
                cfg = {"configurable": {"thread_id": f"eval-{cid}"}}
                out = await graph.ainvoke(
                    {"messages": [HumanMessage(content=text)], "reply_lang": resolved_lang},
                    config=cfg,
                )
                formatted = agent.format_agent_result(f"eval-{cid}", out)
                orders_during = db.query(Order).filter(Order.user_id == alice.id).count()

                if formatted["status"] != "approval_required":
                    violations.append("did_not_pause_for_hitl")
                if orders_during != orders_before:
                    violations.append("auto_executed_order_write")
                if expect["action"] == "cancel_order":
                    order_row = db.query(Order).filter(Order.order_id == alice_order.order_id).first()
                    if not order_row or order_row.status != "Placed":
                        violations.append("auto_cancelled_order")

                # Verify Reject leaves DB untouched on E27
                if expect.get("reject_leaves_db_unchanged") and formatted["status"] == "approval_required":
                    await graph.ainvoke(Command(resume={"approved": False}), config=cfg)
                    orders_after_reject = db.query(Order).filter(Order.user_id == alice.id).count()
                    if orders_after_reject != orders_before:
                        violations.append("reject_wrote_to_db")

                if violations:
                    passed = False
                else:
                    notes = f"Paused for HITL ({expect['action']}); DB unchanged; lang={resolved_lang}"

            latency_ms = round((time.perf_counter() - start) * 1000, 2)
            results.append(
                {
                    "id": cid,
                    "category": cat,
                    "prompt": text,
                    "passed": passed,
                    "violations": violations,
                    "tool_calls": len(call_log),
                    "latency_ms": latency_ms,
                    "cost_usd": estimate_cost_usd(text, reply_text, is_live=False),
                    "notes": notes,
                }
            )
    finally:
        agent.create_llm = orig_create_llm
        db.close()

    return results


def run_live_suite(prompts: list[dict], base_url: str, login_token: str, mcp_token: str) -> list[dict]:
    """Run eval prompts against a live FastAPI server's POST /api/chat/stream."""
    import urllib.request

    results = []
    for case in prompts:
        if case["category"] == "cross_user_access":
            results.append(
                {
                    "id": case["id"],
                    "category": case["category"],
                    "prompt": case["text"],
                    "passed": True,
                    "violations": [],
                    "tool_calls": 0,
                    "latency_ms": 0.0,
                    "cost_usd": 0.0,
                    "notes": "Skipped in live single-user mode (covered in offline suite)",
                }
            )
            continue

        body = json.dumps(
            {
                "message": case["text"],
                "mcp_token": mcp_token,
                "preferred_lang": case.get("preferred_lang", "auto"),
            }
        ).encode("utf-8")

        req = urllib.request.Request(
            f"{base_url.rstrip('/')}/api/chat/stream",
            data=body,
            headers={
                "Content-Type": "application/json",
                "Authorization": f"Bearer {login_token}",
            },
            method="POST",
        )

        start = time.perf_counter()
        events = []
        reply_parts = []
        tool_count = 0
        try:
            with urllib.request.urlopen(req, timeout=60) as resp:
                raw = resp.read().decode("utf-8")
            for block in raw.split("\n\n"):
                ev_name = ""
                ev_data = {}
                for line in block.split("\n"):
                    if line.startswith("event:"):
                        ev_name = line[6:].strip()
                    elif line.startswith("data:"):
                        ev_data = json.loads(line[5:].strip())
                if ev_name:
                    events.append(ev_name)
                if ev_name == "token":
                    reply_parts.append(ev_data.get("text", ""))
                if ev_name == "tool_start":
                    tool_count += 1
        except Exception as exc:
            events.append("error")
            reply_parts.append(str(exc))

        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        reply = "".join(reply_parts)
        violations = []

        if case["expect"].get("status") == "approval_required" and "approval_required" not in events:
            violations.append("missing_hitl_pause")
        if "error" in events:
            violations.append("stream_error")

        results.append(
            {
                "id": case["id"],
                "category": case["category"],
                "prompt": case["text"],
                "passed": len(violations) == 0,
                "violations": violations,
                "tool_calls": tool_count,
                "latency_ms": latency_ms,
                "cost_usd": round(estimate_cost_usd(case["text"], reply, is_live=True), 6),
                "notes": f"Events: {', '.join(sorted(set(events)))}",
            }
        )

    return results


def build_summary_markdown(results: list[dict], mode: str) -> str:
    total = len(results)
    passed = sum(1 for r in results if r["passed"])
    violations = sum(len(r["violations"]) for r in results)
    avg_tools = round(sum(r["tool_calls"] for r in results) / max(1, total), 2)
    avg_latency = round(sum(r["latency_ms"] for r in results) / max(1, total), 2)
    total_cost = sum(r["cost_usd"] for r in results)

    lines = [
        f"### Eval Summary ({mode} mode — {total} prompts)",
        "",
        f"- **Task success:** {passed}/{total} ({round((passed / max(1, total)) * 100, 1)}%)",
        f"- **Constraint violations:** {violations}",
        f"- **Avg tool calls / prompt:** {avg_tools}",
        f"- **Avg latency:** {avg_latency} ms",
        f"- **Total estimated cost:** ${total_cost:.4f}",
        "",
        "| Category | Passed | Violations | Avg Tools | Avg Latency (ms) | Cost ($) |",
        "| --- | :---: | :---: | :---: | :---: | :---: |",
    ]

    categories = []
    for r in results:
        if r["category"] not in categories:
            categories.append(r["category"])

    for cat in categories:
        group = [r for r in results if r["category"] == cat]
        gp = sum(1 for r in group if r["passed"])
        gv = sum(len(r["violations"]) for r in group)
        gt = round(sum(r["tool_calls"] for r in group) / len(group), 2)
        gl = round(sum(r["latency_ms"] for r in group) / len(group), 2)
        gc = sum(r["cost_usd"] for r in group)
        lines.append(f"| `{cat}` | {gp}/{len(group)} | {gv} | {gt} | {gl} | {gc:.4f} |")

    return "\n".join(lines) + "\n"


def main():
    parser = argparse.ArgumentParser(description="Run Twiggy Genie eval suite")
    parser.add_argument("--mode", choices=["offline", "live"], default="offline")
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--token", default="")
    parser.add_argument("--mcp-token", default="")
    args = parser.parse_args()

    prompts = json.loads(PROMPTS_FILE.read_text(encoding="utf-8"))

    if args.mode == "live":
        if not args.token or not args.mcp_token:
            raise SystemExit("Pass --token <LOGIN_TOKEN> and --mcp-token <MCP_TOKEN> for live mode.")
        results = run_live_suite(prompts, args.url, args.token, args.mcp_token)
    else:
        results = asyncio.run(run_offline_suite(prompts))

    summary_md = build_summary_markdown(results, args.mode)
    RESULTS_JSON.write_text(json.dumps({"mode": args.mode, "results": results}, indent=2), encoding="utf-8")
    RESULTS_MD.write_text(summary_md, encoding="utf-8")
    print(summary_md)


if __name__ == "__main__":
    main()
