# QueryMind

QueryMind is an enterprise-style data intelligence chatbot that lets business users ask natural-language questions about sales operations and receive SQL-grounded answers. The backend uses a LangChain SQL agent through OpenRouter (currently `openai/gpt-4o-mini`) to autonomously query a realistic SQLite sales dataset, while a modern React chat UI provides a clean analyst-friendly experience.

## Tech Stack

- **Backend:** Python 3.11, FastAPI, LangChain, SQLite
- **LLM Provider:** OpenRouter via OpenAI-compatible API (`openai/gpt-4o-mini`, configurable)
- **Frontend:** React (Vite), modern dark-theme UI
- **Data Generation:** Faker

## Project Structure

```text
querymind/
├── backend/
│   ├── main.py
│   ├── agent/
│   │   └── sql_agent.py
│   ├── database/
│   │   ├── schema.sql
│   │   └── seed.py
│   └── requirements.txt
├── frontend/
│   ├── public/
│   └── src/
│       ├── App.jsx
│       ├── components/
│       │   ├── ChatWindow.jsx
│       │   ├── MessageBubble.jsx
│       │   └── InputBar.jsx
│       └── index.css
├── .env.example
└── README.md
```

## Local Setup

1. **Clone and enter the project directory**
   ```bash
   cd querymind
   ```
2. **Create your environment file**
   ```bash
   cp .env.example .env
   ```
3. **Add your OpenRouter API key** to `.env`
   ```env
   OPENROUTER_API_KEY=your_actual_key_here
   # Optional override (default is openai/gpt-4o-mini)
   OPENROUTER_MODEL=openai/gpt-4o-mini
   ```
4. **Set up backend dependencies**
   ```bash
   cd backend
   python3.11 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
5. **Seed the SQLite database**
   ```bash
   python database/seed.py
   ```
6. **Run the backend server (port 8000)**
   ```bash
   uvicorn main:app --reload --port 8000
   ```
7. **In a new terminal, set up frontend dependencies**
   ```bash
   cd frontend
   npm install
   ```
8. **Run the frontend (Vite default port)**
   ```bash
   npm run dev
   ```

## Database Seeding Notes

- QueryMind uses SQLite, which is a file-based embedded database (no external database server installation is required).
- The local database is stored as `backend/database/querymind.db`.
- The seed script recreates `backend/database/querymind.db` from `schema.sql` each run.
- It inserts realistic relational data across:
  - `customers`
  - `products`
  - `orders`
  - `order_items`
  - `sales_reps`
- Total inserted rows are well above 200 and designed for meaningful analytics queries.

## API Endpoints

- `GET /api/health` -> health check
- `POST /api/chat`
  - Request:
    ```json
    {
      "message": "Who are the top 5 customers by total order value?",
      "conversation_id": "optional-id"
    }
    ```
  - Response:
    ```json
    {
      "response": "agent answer",
      "status": "success"
    }
    ```
  - Note: `conversation_id` is currently accepted but not used for multi-turn memory. Each request is processed independently, and the field is reserved for future conversational memory support.

## Guardrails and Robustness

- **Read-only SQL enforcement:** the SQL layer opens SQLite in read-only mode (`mode=ro`), preventing data or schema mutation at the database connection level.
- **Regex-based input hardening:** requests are screened before agent execution for common injection indicators such as `UNION SELECT`, comment-style payloads (`--`, `/* ... */`), and multi-statement or DDL/DML-style attack patterns.
- **Automatic typo normalization:** user input is fuzzy-matched against domain keywords (table names, statuses, analytics terms) using `rapidfuzz`. Common misspellings like `chancelled`, `custmers`, or `prodcts` are silently corrected before processing, so typos don't produce wrong results or bypass guardrails.
- **Deterministic fast-paths:** high-frequency queries (simple counts, cancelled orders summary) are answered by direct SQL against the local database, bypassing the LLM entirely for guaranteed accuracy and sub-second response times.
- **SQL verification guardrail:** if the LLM agent returns an answer without having executed any SQL tool call, the response is rejected with a "couldn't verify" message to prevent hallucinated numbers.
- **Automatic LIMIT for broad listings:** queries like "show me all orders with product names and prices" are automatically capped at 25 results to prevent timeouts, with a note to the user on how to request more.
- **Scope behavior in system prompt:** agent is instructed to only handle sales/business data questions.
- **Execution timeout:** long-running agent queries are capped at 30 seconds with a friendly fallback.

## UI Preview

![QueryMind UI](./docs/ui.jpeg)

The interface uses a modern dark-themed chat layout designed for analyst workflows.

## Sample Questions

- Who are the top 5 customers by total order value?
- What is the total revenue for each product category?
- How many orders were placed last month?
- Which sales rep has the highest number of orders in their region?
- What are the top 3 selling products?
- Show me all cancelled orders and their total value.
- Which city has the most customers?

## Swappable LLM Provider

The LLM integration is isolated in `backend/agent/sql_agent.py`, so provider and model changes stay localized to the agent initialization layer. The FastAPI API contract and React frontend remain unchanged, and switching OpenRouter models is typically just an `OPENROUTER_MODEL` update.
