# Expense Tracker MCP

A clean, modern tool to track your expenses and budgets securely. It functions as both a standalone API and a smart Model Context Protocol (MCP) server for AI assistants like Claude Desktop.

![Expense Tracker in Claude](expense.png)

## What is this?
It is a **Smart Expense Tracker**. It connects to AI tools (like **Claude Desktop**) so you can manage your money simply by chatting. You ask Claude to "Add an expense" or "Show me my budget," and it uses this backend to do it instantly.

## Main Features
* **Chat Interface:** Manage everything through natural conversation with Claude.
* **Add & Edit Expenses:** Save how much you spend, the category (Food, Travel, etc.), and tags.
* **Smart Budgets:** Set spending limits (Daily, Weekly, Monthly, or Yearly). The system tells you how much money is left.
* **Multi-User Ready:** Every user gets a private API Key. Your data is secure and never mixes with others.
* **Easy API:** Built on FastAPI, so you can easily connect it to a custom website or mobile app later.

---

## How to use in Claude Desktop (Local)

1. Start your local API Server so you can register:
   ```bash
   uv run python main.py api
   ```
2. Open `http://127.0.0.1:8000/docs` in your browser.
3. Call the `/register/` endpoint with your name, email, and a password to get your unique `api_key`. **Save this key!**
4. Open your Claude Desktop configuration file (usually located at `%APPDATA%\Claude\claude_desktop_config.json` on Windows).
5. Add the server configuration, replacing the path with your actual project path and adding your API key to the `env`:

```json
{
  "mcpServers": {
    "expense-tracker": {
      "command": "uv",
      "args": [
        "run",
        "python",
        "F:\\MCP Servers\\expense-tracker\\main.py"
      ],
      "env": {
        "EXPENSE_API_KEY": "your-registered-api-key-here"
      }
    }
  }
}
```
6. Restart Claude Desktop. You will see a hammer icon indicating the tools are loaded. You can now tell Claude to "Track a 20$ expense for coffee."

---

## How to use with FastMCP Cloud (Remote)

If you have deployed this project to FastMCP Cloud, you can connect Claude Desktop to it remotely:

1. Go to your FastMCP Cloud Dashboard and copy your **Access Token** (`mcp_sk_...`).
2. Update your Claude Desktop configuration to connect remotely:

```json
{
  "mcpServers": {
    "expense-tracker": {
      "url": "https://AI-ExpenseTracker-MCP.fastmcp.app/sse",
      "headers": {
        "Authorization": "Bearer YOUR_FASTMCP_CLOUD_TOKEN",
        "X-API-Key": "YOUR_EXPENSE_TRACKER_USER_API_KEY"
      }
    }
  }
}
```
3. Restart Claude Desktop.
