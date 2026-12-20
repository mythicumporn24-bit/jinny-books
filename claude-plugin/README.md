# NoonBooks plugin for Claude Code

1. `pip install mcp` in the NoonBooks virtualenv.
2. Set environment variables before starting Claude Code:
   - `NOONBOOKS_DIR` — absolute path of the NoonBooks checkout (the MCP server runs from there)
   - `DATABASE_URL`, `FILES_DIR` — same values as the app
   - `MCP_ACT_AS_USER_ID` — optional; an owner/staff user id to allow draft-only writes
3. `claude plugin install ./claude-plugin` (or add it through a marketplace), or copy `.mcp.json` into your project.
4. Use `/month-close 2027-01` or `/weekly-review`.
