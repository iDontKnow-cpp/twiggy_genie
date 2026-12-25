import asyncio
import json
import os
from typing import Annotated, TypedDict

from dotenv import load_dotenv
from langchain.mcp import MCPAdapter
from langchain_core.messages import HumanMessage, SystemMessage, ToolMessage
from langchain_google_genai import ChatGoogleGenerativeAI
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

# Load values from the .env file (GOOGLE_API_KEY, MCP_SERVER_URL, GEMINI_MODEL)
load_dotenv()

GOOGLE_API_KEY = os.getenv("GOOGLE_API_KEY")
MCP_SERVER_URL = os.getenv("MCP_SERVER_URL", "http://127.0.0.1:8000/mcp")
GEMINI_MODEL = os.getenv("GEMINI_MODEL", "gemini-4")

SYSTEM_PROMPT = (
    "You are Twiggy Genie, a helpful food ordering assistant. "
    "Use the available MCP tools to search restaurants, read menus, manage the "
    "user's cart, place orders, and check order status. "
    "Never invent prices or order totals; always use the values returned by the tools."
)


# 1. State shared between nodes in the LangGraph graph
class AgentState(TypedDict):
    messages: Annotated[list, add_messages]


# 2. Create the Gemini LLM
def create_llm() -> ChatGoogleGenerativeAI:
    if not GOOGLE_API_KEY:
        raise ValueError("GOOGLE_API_KEY is not set in .env")
    return ChatGoogleGenerativeAI(model=GEMINI_MODEL, google_api_key=GOOGLE_API_KEY)


# 3. Retry with exponential backoff when Gemini hits 429 RESOURCE_EXHAUSTED
def is_rate_limit_error(error: Exception) -> bool:
    text = str(error).upper()
    return "429" in text or "RESOURCE_EXHAUSTED" in text


async def call_gemini_with_retry(llm_with_tools, messages: list, max_retries: int = 4):
    """Call Gemini and wait longer between retries if we hit a 429 limit."""
    for attempt in range(max_retries):
        try:
            return await llm_with_tools.ainvoke(messages)
        except Exception as error:
            is_last_try = attempt == max_retries - 1
            if not is_rate_limit_error(error) or is_last_try:
                raise

            # Exponential backoff: 1s, 2s, 4s, ...
            wait_seconds = 2**attempt
            print(
                f"Gemini rate limit hit (429). Retrying in {wait_seconds}s "
                f"(attempt {attempt + 1}/{max_retries})..."
            )
            await asyncio.sleep(wait_seconds)


# 4. Build the LangGraph agent for one user session using their MCP bearer token
def build_agent_graph(tools: list):
    llm = create_llm()
    llm_with_tools = llm.bind_tools(tools)

    # Put tools in a dict so we can find any tool easily by its name
    tools_by_name = {tool.name: tool for tool in tools}

    # Node 1: Ask Gemini what to do next
    async def assistant_node(state: AgentState):
        messages = [SystemMessage(content=SYSTEM_PROMPT)] + state["messages"]
        ai_message = await call_gemini_with_retry(llm_with_tools, messages)
        return {"messages": [ai_message]}

    # Node 2: Run the tools Gemini asked for, with structured error handling
    async def tools_node(state: AgentState):
        last_message = state["messages"][-1]
        tool_messages = []

        for tool_call in last_message.tool_calls:
            tool_name = tool_call["name"]
            tool_args = tool_call["args"]
            tool_call_id = tool_call["id"]

            tool = tools_by_name.get(tool_name)
            if tool is None:
                payload = {
                    "ok": False,
                    "tool": tool_name,
                    "error": f"Unknown tool: {tool_name}",
                }
                tool_messages.append(
                    ToolMessage(
                        content=json.dumps(payload),
                        tool_call_id=tool_call_id,
                    )
                )
                continue

            try:
                result = await tool.ainvoke(tool_args)
                tool_messages.append(
                    ToolMessage(
                        content=str(result),
                        tool_call_id=tool_call_id,
                    )
                )
            except Exception as error:
                # Return a structured JSON error so Gemini can recover nicely
                payload = {
                    "ok": False,
                    "tool": tool_name,
                    "error": str(error),
                }
                tool_messages.append(
                    ToolMessage(
                        content=json.dumps(payload),
                        tool_call_id=tool_call_id,
                    )
                )

        return {"messages": tool_messages}

    # Decide whether to run tools or finish
    def should_continue(state: AgentState):
        last_message = state["messages"][-1]
        if getattr(last_message, "tool_calls", None):
            return "tools"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("assistant", assistant_node)
    graph.add_node("tools", tools_node)

    graph.add_edge(START, "assistant")
    graph.add_conditional_edges(
        "assistant",
        should_continue,
        {"tools": "tools", END: END},
    )
    graph.add_edge("tools", "assistant")

    return graph.compile()


# 5. Connect to the authenticated /mcp server for this user's session and run the agent
async def run_agent(
    user_message: str,
    mcp_token: str,
    history: list | None = None,
) -> dict:
    """
    Run the LangGraph + Gemini agent for a logged-in user.

    The user's MCP bearer token is sent in the Authorization header so every
    tool call on /mcp runs strictly as that user.
    """
    if not mcp_token:
        raise ValueError("mcp_token is required to call the authenticated /mcp server")

    # Pass the user's bearer token per session to MCPAdapter
    mcp_config = {
        "mcpServers": {
            "twiggy": {
                "url": MCP_SERVER_URL,
                "transport": "http",
                "headers": {
                    "Authorization": f"Bearer {mcp_token}",
                },
            }
        }
    }

    messages = list(history) if history else []
    messages.append(HumanMessage(content=user_message))

    async with MCPAdapter(mcp_config) as adapter:
        tools = await adapter.list_tools()
        agent = build_agent_graph(tools)
        result = await agent.ainvoke({"messages": messages})

    final_message = result["messages"][-1]
    return {
        "reply": final_message.content,
        "messages": result["messages"],
    }
