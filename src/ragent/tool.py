"""The tools the agent can call."""

import ast
import logging
import math
import operator
import os
from typing import Annotated

from langchain_core.runnables import RunnableConfig
from langchain_core.tools import tool
from langgraph.prebuilt import InjectedState

from database import save_memory, search_memory
from rag import retrieve_from_rag

logger = logging.getLogger(__name__)


def get_thread_id(config: RunnableConfig | None) -> str:
    """The chat's thread_id, from the config LangGraph passes to every tool."""
    return ((config or {}).get("configurable") or {}).get("thread_id", "default")


# --------------------------------------------------------------------------
# Calculator: walks the syntax tree. No eval(), so text from a document or a
# web page can never run code through it.
# --------------------------------------------------------------------------
_BINARY = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul,
           ast.Div: operator.truediv, ast.FloorDiv: operator.floordiv,
           ast.Mod: operator.mod, ast.Pow: operator.pow}
_UNARY = {ast.UAdd: operator.pos, ast.USub: operator.neg}
_FUNCTIONS = {name: getattr(math, name) for name in
              ("sqrt", "log", "log10", "log2", "exp", "sin", "cos", "tan", "floor", "ceil",
               "fabs", "radians", "degrees")}
_FUNCTIONS.update(abs=abs, round=round, min=min, max=max, sum=sum)
_CONSTANTS = {"pi": math.pi, "e": math.e}


def _evaluate(node):
    if isinstance(node, ast.Constant) and not isinstance(node.value, bool) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        return [_evaluate(n) for n in node.elts]
    if isinstance(node, ast.BinOp) and type(node.op) in _BINARY:
        left, right = _evaluate(node.left), _evaluate(node.right)
        if not all(isinstance(v, (int, float)) for v in (left, right)):
            raise ValueError("operators work on numbers only")
        if isinstance(node.op, ast.Pow) and (abs(right) > 1000 or abs(left) > 10**6):
            raise ValueError("power is too large")
        return _BINARY[type(node.op)](left, right)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _UNARY:
        return _UNARY[type(node.op)](_evaluate(node.operand))
    if isinstance(node, ast.Name) and node.id in _CONSTANTS:
        return _CONSTANTS[node.id]
    if isinstance(node, ast.Attribute) and getattr(node.value, "id", "") == "math" \
            and node.attr in _CONSTANTS:
        return _CONSTANTS[node.attr]
    if isinstance(node, ast.Call) and not node.keywords:
        f = node.func
        name = f.id if isinstance(f, ast.Name) else (
            f.attr if isinstance(f, ast.Attribute) and getattr(f.value, "id", "") == "math" else None)
        if name in _FUNCTIONS:
            return _FUNCTIONS[name](*[_evaluate(a) for a in node.args])
    raise ValueError("unsupported expression")


@tool
def calculator(expression: str) -> str:
    """Simple math calculations. Examples: 2 + 2, math.sqrt(16), 10 * 5"""
    try:
        if len(expression) > 200:
            raise ValueError("expression is too long")
        return str(_evaluate(ast.parse(expression.strip(), mode="eval").body))
    except Exception as e:
        return f"Calculation error: {e}"


@tool
def remember_this(memory: str, config: RunnableConfig) -> str:
    """Save an important user preference or fact into long-term memory.
    Use this when the user asks you to remember something."""
    return save_memory(thread_id=get_thread_id(config), memory=memory)


@tool
def recall_memory(query: str, config: RunnableConfig) -> str:
    """Recall saved long-term memories about the user or this conversation."""
    return search_memory(thread_id=get_thread_id(config), query=query)


def _history(messages: list | None) -> list[str]:
    """The turns before the current question, for rewriting follow-ups."""
    if not messages:
        return []
    turns = []
    for message in messages:
        msg_type = getattr(message, "type", None)
        if msg_type not in ("human", "ai"):
            continue
        content = getattr(message, "content", "")
        if isinstance(content, list):
            content = " ".join(
                block if isinstance(block, str)
                else str((block or {}).get("text") or "")
                for block in content
                if isinstance(block, (str, dict))
            )
        text = str(content or "").strip()
        if text:
            turns.append((msg_type, text[:500]))
    last = max((i for i, (kind, _) in enumerate(turns) if kind == "human"), default=len(turns))
    return [f"{'user' if kind == 'human' else 'assistant'}: {text}" for kind, text in turns[:last]]


@tool
def search_documents(query: str, config: RunnableConfig,
                     state: Annotated[dict | None, InjectedState] = None) -> str:
    """Search the documents (PDF or TXT files) the user uploaded in THIS chat.
    Use it whenever the question could be answered by an uploaded document or file.
    Pass a short, specific search query in plain words.
    Returns passages labelled with their source file and page."""
    messages = (state or {}).get("messages", [])
    return retrieve_from_rag(query, get_thread_id(config), history=_history(messages))


tools = [calculator, remember_this, recall_memory, search_documents]

if os.getenv("TAVILY_API_KEY"):
    from langchain_tavily import TavilySearch
    tools.append(TavilySearch(max_results=5, topic="general", search_depth="advanced"))
else:
    logger.warning("TAVILY_API_KEY is not set: web search is disabled")
