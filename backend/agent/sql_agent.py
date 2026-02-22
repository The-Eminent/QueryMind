from __future__ import annotations

import os
import re
import sqlite3
from concurrent.futures import ThreadPoolExecutor, TimeoutError as FuturesTimeoutError
from pathlib import Path
from urllib.parse import quote

from dotenv import load_dotenv
from langchain_community.agent_toolkits import create_sql_agent
from langchain_community.utilities import SQLDatabase
from langchain_openai import ChatOpenAI
from rapidfuzz import fuzz


load_dotenv()

BASE_DIR = Path(__file__).resolve().parents[1]
DB_PATH = BASE_DIR / "database" / "querymind.db"
AGENT_TIMEOUT_SECONDS = 30

# Domain vocabulary for fuzzy typo correction. Only these terms get auto-corrected
# so we never accidentally rewrite normal English into something unexpected.
DOMAIN_TERMS = [
    "customers", "products", "orders", "order_items", "sales_reps",
    "cancelled", "pending", "shipped", "delivered",
    "revenue", "total", "count", "number", "average",
    "top", "region", "category", "price", "quantity",
]

FUZZY_THRESHOLD = 86  # percent similarity required to auto-correct a token

SQL_ATTACK_PATTERNS = [
    r"\bdrop\s+table\b",
    r"\bdelete\s+from\b",
    r"\bupdate\s+\w+\s+set\b",
    r"\binsert\s+into\b",
    r"\balter\s+table\b",
    r"\btruncate\b",
    r"\bcreate\s+table\b",
    r"--",
    r"/\*",
    r"\bunion\s+select\b",
]

WRITE_INTENT_PATTERNS = [
    r"\bdrop\b",
    r"\bdelete\b",
    r"\bupdate\b",
    r"\binsert\b",
    r"\balter\b",
    r"\btruncate\b",
    r"\bcreate\b",
]


# ---------------------------------------------------------------------------
# A) Typo normalization — runs BEFORE guardrail checks so corrected text
#    is what the injection/write-intent patterns see.
# ---------------------------------------------------------------------------

def _normalize_user_message(raw: str) -> str:
    text = raw.strip()
    text = re.sub(r"\s+", " ", text)

    tokens = text.split()
    corrected: list[str] = []

    for token in tokens:
        clean = token.strip(".,;:!?\"'()").lower()
        if len(clean) < 3:
            corrected.append(token)
            continue

        best_term: str | None = None
        best_score = 0
        for term in DOMAIN_TERMS:
            score = fuzz.ratio(clean, term)
            if score > best_score:
                best_score = score
                best_term = term

        if best_term and best_score >= FUZZY_THRESHOLD and clean != best_term:
            # Preserve surrounding punctuation from original token
            prefix = ""
            suffix = ""
            for ch in token:
                if ch.isalpha():
                    break
                prefix += ch
            for ch in reversed(token):
                if ch.isalpha():
                    break
                suffix = ch + suffix
            corrected.append(prefix + best_term + suffix)
        else:
            corrected.append(token)

    return " ".join(corrected)


# ---------------------------------------------------------------------------
# Guardrail checks
# ---------------------------------------------------------------------------

def _contains_sql_attack_pattern(message: str) -> bool:
    lowered = message.lower()
    if any(re.search(pattern, lowered) for pattern in SQL_ATTACK_PATTERNS):
        return True

    return bool(
        re.search(
            r"^\s*(drop\s+table|delete\s+from|update\s+\w+\s+set|insert\s+into|alter\s+table|truncate(\s+table)?|create\s+table)\b",
            lowered,
        )
    )


def _contains_write_intent(message: str) -> bool:
    lowered = message.lower()
    return any(re.search(pattern, lowered) for pattern in WRITE_INTENT_PATTERNS)


# ---------------------------------------------------------------------------
# Database helpers
# ---------------------------------------------------------------------------

def _build_database() -> SQLDatabase:
    if not DB_PATH.exists():
        raise FileNotFoundError(
            "The database file was not found. Run `python backend/database/seed.py` first."
        )

    encoded_path = quote(str(DB_PATH), safe="/")
    db_uri = f"sqlite:///file:{encoded_path}?mode=ro&uri=true"
    return SQLDatabase.from_uri(db_uri)


def _run_readonly_query(sql: str, params: tuple = ()) -> list:
    conn = sqlite3.connect(f"file:{DB_PATH}?mode=ro", uri=True)
    try:
        return conn.execute(sql, params).fetchall()
    finally:
        conn.close()


# ---------------------------------------------------------------------------
# B) Deterministic fast-paths — these bypass the LLM entirely so the
#    answer always matches the database exactly.
# ---------------------------------------------------------------------------

def _answer_simple_count_question(message: str) -> str | None:
    lowered = message.lower().strip()
    table_map = {
        "customer": "customers",
        "customers": "customers",
        "product": "products",
        "products": "products",
        "order": "orders",
        "orders": "orders",
        "sales rep": "sales_reps",
        "sales reps": "sales_reps",
        "representative": "sales_reps",
        "representatives": "sales_reps",
    }

    if not (
        lowered.startswith("how many")
        or "number of" in lowered
        or lowered.startswith("count")
    ):
        return None

    matched_table = None
    for keyword, table in table_map.items():
        if keyword in lowered:
            matched_table = table
            break

    if not matched_table:
        return None

    rows = _run_readonly_query(f"SELECT COUNT(*) FROM {matched_table}")
    count_value = int(rows[0][0]) if rows else 0
    table_label = matched_table.replace("_", " ")
    return f"There are {count_value} {table_label}."


def _answer_cancelled_orders_summary(message: str) -> str | None:
    lowered = message.lower()

    mentions_cancelled = "cancelled" in lowered or "canceled" in lowered
    mentions_value = any(w in lowered for w in ["total", "value", "amount", "sum", "revenue"])
    # Don't intercept requests that want line-item detail (product names, prices, etc.)
    wants_detail = any(w in lowered for w in ["product name", "price", "with product", "detail", "list each"])

    if not (mentions_cancelled and mentions_value) or wants_detail:
        return None

    rows = _run_readonly_query(
        """
        SELECT COUNT(*) AS cnt,
               ROUND(COALESCE(SUM(total_amount), 0), 2) AS total_val
        FROM orders
        WHERE status = 'cancelled'
        """
    )
    cnt, total_val = rows[0] if rows else (0, 0.0)
    return (
        f"There are {cnt} cancelled orders, and the total value "
        f"across those cancelled orders is ${total_val:,.2f}."
    )


# ---------------------------------------------------------------------------
# D) Pre-processing: inject a default LIMIT for broad listing queries
#    so the agent doesn't time out formatting hundreds of rows.
# ---------------------------------------------------------------------------

DEFAULT_LISTING_LIMIT = 25

def _inject_limit_hint(message: str) -> tuple[str, bool]:
    lowered = message.lower()
    is_broad_listing = (
        "show me all" in lowered or "list all" in lowered or "show all" in lowered
    )
    mentions_detail = any(
        kw in lowered for kw in ["product name", "price", "with product", "item"]
    )
    user_specified_limit = bool(re.search(r"\blimit\s+\d+", lowered))

    if is_broad_listing and mentions_detail and not user_specified_limit:
        augmented = (
            f"{message}\n(Limit the result to the {DEFAULT_LISTING_LIMIT} most recent "
            f"matching records unless I specified a different limit.)"
        )
        return augmented, True
    return message, False


# ---------------------------------------------------------------------------
# C) "Must Query DB" guardrail — if the agent never ran a SQL tool,
#    we reject numeric claims to prevent hallucination.
# ---------------------------------------------------------------------------

def _did_run_sql_query(result: dict) -> bool:
    steps = result.get("intermediate_steps") or []
    for step in steps:
        # Each step is typically (AgentAction, observation). Check action tool name.
        if isinstance(step, (list, tuple)) and len(step) >= 1:
            action = step[0]
            tool_name = getattr(action, "tool", "") or ""
            if "sql" in tool_name.lower() or "query" in tool_name.lower():
                return True
    return False


# ---------------------------------------------------------------------------
# Agent builder
# ---------------------------------------------------------------------------

def _build_agent():
    openrouter_api_key = os.getenv("OPENROUTER_API_KEY")
    if not openrouter_api_key:
        raise ValueError("OPENROUTER_API_KEY is missing. Add it to your .env file.")

    llm = ChatOpenAI(
        model=os.getenv("OPENROUTER_MODEL", "openai/gpt-4o-mini"),
        api_key=openrouter_api_key,
        base_url="https://openrouter.ai/api/v1",
        temperature=0,
    )
    db = _build_database()

    prefix = """
You are QueryMind, an enterprise data assistant that answers questions only by analyzing the connected sales database.
Always reason from the database schema and query results.
Your scope is business data analysis about customers, products, orders, order_items, and sales_reps.
If the user asks for unrelated content, respond exactly with:
"I'm specialized in answering questions about your sales data. Please ask me something related to customers, orders, products, or sales performance."
If asked to perform data modifications (INSERT, UPDATE, DELETE, DROP, ALTER, TRUNCATE, CREATE), politely refuse and explain that you are read-only.
Never invent data that is not supported by SQL query results.
When a question requires aggregates (SUM, COUNT, AVG, MIN, MAX), explicitly label them in plain English with what they represent.
Do not describe aggregate totals as a single record. If giving a total value, clarify whether it is across multiple rows.
For "cancelled orders and their total value" style questions, provide both:
1) the number of matching orders and
2) the total value across those matching orders.
""".strip()

    return create_sql_agent(
        llm=llm,
        db=db,
        agent_type="tool-calling",
        max_iterations=8,
        max_execution_time=25,
        verbose=False,
        prefix=prefix,
        handle_parsing_errors=True,
        agent_executor_kwargs={"return_intermediate_steps": True},
    )


# ---------------------------------------------------------------------------
# Output normalization — handles non-string payloads from certain providers
# ---------------------------------------------------------------------------

def _normalize_output(value) -> str:
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts: list[str] = []
        for item in value:
            if isinstance(item, dict):
                text = item.get("text")
                if text:
                    parts.append(str(text))
            else:
                parts.append(str(item))
        return " ".join(parts)
    if isinstance(value, dict):
        if "text" in value:
            return str(value["text"])
        return str(value)
    return str(value)


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------

def ask_sql_agent(message: str) -> str:
    user_message = (message or "").strip()
    if not user_message:
        return "Please ask a question about your sales data."

    # A) Normalize typos before any pattern matching
    user_message = _normalize_user_message(user_message)

    if _contains_sql_attack_pattern(user_message):
        return (
            "That input looks invalid or potentially unsafe. "
            "Please rephrase your request as a normal analytics question."
        )

    if _contains_write_intent(user_message):
        return (
            "I can only run read-only analysis on your sales database. "
            "I cannot modify data or schema."
        )

    # B) Deterministic fast-paths
    cancelled_answer = _answer_cancelled_orders_summary(user_message)
    if cancelled_answer is not None:
        return cancelled_answer

    simple_count_answer = _answer_simple_count_question(user_message)
    if simple_count_answer is not None:
        return simple_count_answer

    # D) Inject LIMIT hint for broad listing queries
    augmented_message, was_limited = _inject_limit_hint(user_message)

    try:
        agent = _build_agent()
    except Exception as exc:
        return f"Unable to initialize the data agent: {exc}"

    def _invoke_agent() -> str:
        result = agent.invoke({"input": augmented_message})

        # C) Reject answers where no SQL tool was actually called
        if isinstance(result, dict) and not _did_run_sql_query(result):
            return (
                "I couldn't verify that from the database. "
                "Please rephrase your question as a sales analytics query."
            )

        output = result.get("output") if isinstance(result, dict) else result
        normalized = _normalize_output(output).strip()
        if not normalized:
            return "I could not generate a response for that query."

        if was_limited:
            normalized += (
                f"\n\n(Showing up to {DEFAULT_LISTING_LIMIT} results. "
                f"Ask with 'limit 100' if you need more.)"
            )
        return normalized

    try:
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(_invoke_agent)
            return future.result(timeout=AGENT_TIMEOUT_SECONDS)
    except FuturesTimeoutError:
        return (
            "That query took too long to process. "
            "Please try a simpler or more specific question."
        )
    except Exception as exc:
        return (
            "I ran into an issue while analyzing the database. "
            f"Please try again. Details: {exc}"
        )
