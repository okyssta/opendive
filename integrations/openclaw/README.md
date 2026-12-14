// OpenClaw — MCP server registration
// Docs: https://docs.openclaw.ai/tools/mcp (servers live under `mcp.servers`).
//
// Add to your OpenClaw config (openclaw.json):
//
// {
//   "mcp": {
//     "servers": {
//       "opendive": {
//         "command": "opendive",
//         "args": ["serve-mcp"],
//         "env": {
//           "OPENDIVE_PROVIDER": "ollama",
//           "OPENDIVE_MODEL": "qwen2.5vl:3b",
//           "OPENDIVE_DESKTOP": "pyautogui"
//         }
//       }
//     }
//   }
// }
//
// Or register from the Control UI: Settings → MCP → Add server → Stdio,
// command `opendive`, args `serve-mcp`.
// Verify with: openclaw mcp doctor --probe
