# Connect an MCP client to the Blesta server

How to register `blesta-mcp` with an MCP client. For the server's
requirements, credentials, tools, resources and prompts, see the
[MCP server reference](../reference/mcp.md).

## Claude Code

Add to your project's `.claude/settings.json` or user-level MCP config:

```json
{
  "mcpServers": {
    "blesta": {
      "command": "blesta-mcp",
      "env": {
        "BLESTA_API_URL": "https://billing.example.com/api",
        "BLESTA_API_USER": "api_user",
        "BLESTA_API_KEY": "api_key"
      }
    }
  }
}
```

## Claude Desktop

Add to `~/Library/Application Support/Claude/claude_desktop_config.json` (macOS) or
`%APPDATA%\Claude\claude_desktop_config.json` (Windows):

```json
{
  "mcpServers": {
    "blesta": {
      "command": "blesta-mcp",
      "env": {
        "BLESTA_API_URL": "https://billing.example.com/api",
        "BLESTA_API_USER": "api_user",
        "BLESTA_API_KEY": "api_key"
      }
    }
  }
}
```
