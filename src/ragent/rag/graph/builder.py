"""Edges, routing and the compiled graph."""

import logging
from functools import lru_cache

from langgraph.graph import END, START, StateGraph

import config
from rag.models import Filters

from . import nodes
from .state import RagState

from pathlib import Path

log = logging.getLogger(__name__)


def _should_split(s):
    return s["needs_decompose"] and config.ENABLE_DECOMPOSE


def after_understand(s):
    if s["needs_rewrite"] and config.ENABLE_REWRITE:
        return "rewrite_query"
    return "decompose_query" if _should_split(s) else "retrieve_documents"


def after_rewrite(s):
    return "decompose_query" if _should_split(s) else "retrieve_documents"


def _finish(s):
    if any(p["supported"] for p in s["parts"]):
        return "expand_context"
    return "generate_answer" if s["mode"] == "standalone" else END


def after_check(s):
    weak = not all(p["supported"] for p in s["parts"])
    if (weak and not s.get("retried") and config.QUERY_INTELLIGENCE
            and config.ENABLE_MULTI_QUERY):
        return "multi_query"
    return _finish(s)


def after_multi_query(s):
    return "retrieve_documents" if any(p["pending"] for p in s["parts"]) else _finish(s)


def after_compress(s):
    return "generate_answer" if s["mode"] == "standalone" else END


@lru_cache(maxsize=1)
def build_graph():
    g = StateGraph(RagState)
    for name in ("understand_query", "rewrite_query", "decompose_query", "retrieve_documents",
                 "fuse_results", "rerank_documents", "check_evidence", "multi_query",
                 "expand_context", "compress_context", "generate_answer"):
        g.add_node(name, getattr(nodes, name))
    finish = ["expand_context", "generate_answer", END]
    g.add_edge(START, "understand_query")
    g.add_conditional_edges("understand_query", after_understand,
                            ["rewrite_query", "decompose_query", "retrieve_documents"])
    g.add_conditional_edges("rewrite_query", after_rewrite,
                            ["decompose_query", "retrieve_documents"])
    g.add_edge("decompose_query", "retrieve_documents")
    g.add_edge("retrieve_documents", "fuse_results")
    g.add_edge("fuse_results", "rerank_documents")
    g.add_edge("rerank_documents", "check_evidence")
    g.add_conditional_edges("check_evidence", after_check, ["multi_query"] + finish)
    g.add_conditional_edges("multi_query", after_multi_query, ["retrieve_documents"] + finish)
    g.add_edge("expand_context", "compress_context")
    g.add_conditional_edges("compress_context", after_compress, ["generate_answer", END])
    g.add_edge("generate_answer", END)
    # Runs inside the agent's tool call, so it must not use the chat's checkpointer.
    return g.compile(checkpointer=False)


def run_graph(question, thread_id, k=None, history=None, filters=None, mode="tool") -> dict:
    """Run the graph and return its final state."""
    if not thread_id:
        raise ValueError("thread_id is required")
    default = config.RERANK_KEEP if config.ENABLE_RERANK else config.TOP_K
    state = build_graph().invoke({
        "question": question, "thread_id": thread_id, "k": k or default,
        "history": "\n".join((history or [])[-config.HISTORY_TURNS:]),
        "filters": filters or Filters(), "mode": mode, "retried": False,
        "ran": [], "trace": []})
    log.info("rag path: %s", " > ".join(f"{t['node']}({t['ms']}ms)" for t in state["trace"]))
    return state


def export_graph_png():
    """Compile the graph and export its Mermaid visualization as PNG."""

    graph = build_graph()

    # Generate Mermaid PNG from the compiled graph
    png_data = graph.get_graph().draw_mermaid_png()

    # Save beside this Python file
    output_path = Path(__file__).resolve().parent / "advanced_rag_graph.png"
    output_path.write_bytes(png_data)

    print("\n" + "=" * 50)
    print("LangGraph compiled successfully!")
    print(f"PNG saved at: {output_path}")
    print("=" * 50)

    return output_path


if __name__ == "__main__":
    export_graph_png()