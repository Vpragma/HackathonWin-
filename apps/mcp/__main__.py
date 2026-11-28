"""`python -m apps.mcp` — MCP-сервер помощника через stdio."""

import sys

from apps.mcp.server import main

sys.exit(main())
