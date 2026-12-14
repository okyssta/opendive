# OpenDive integrations — plug into your agent harness

OpenDive ships three ways into any harness. Pick whichever your harness
speaks; the core (providers, safety gate, desktops) is identical.

| Harness | File | How |
|---|---|---|
| **Hermes** (native plugin) | `integrations/hermes/` | Copy the folder into `$HERMES_HOME/plugins/opendive/` and enable; tools appear as native Hermes tools. |
| **Hermes** (MCP) | `integrations/hermes/mcp_servers.yaml` | Paste the `mcp_servers.opendive` block into `config.yaml`. |
| **OpenClaw** | `integrations/openclaw/mcp.json` | Merge into `openclaw.json` under `mcp.servers`, or Settings → MCP → Add server (Stdio). Verify: `openclaw mcp doctor --probe`. |
| **Claude Code / Cursor / any MCP client** | `integrations/generic-clients/mcp.json` | Drop as `.mcp.json` in your project root (rename `mcpServers` entry as needed). |
| **Any Python harness** (LangChain, custom loops) | `opendive.harness.OpenDiveHarness` | `pip install 'opendive[harness]'`, then `OpenDiveHarness(...).run_goal(...)`. |

All integrations expose the same four tools:
`opendive_screenshot`, `opendive_act`, `opendive_run`, `opendive_doctor`.

Local-model defaults in the examples above use Ollama + `qwen2.5vl:3b`
(`opendive local install fast`). Swap `OPENDIVE_PROVIDER`/`OPENDIVE_MODEL`
for any of the 50+ providers (`opendive providers`).
