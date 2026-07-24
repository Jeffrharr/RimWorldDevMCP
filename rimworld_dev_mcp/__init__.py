"""RimWorldDevMCP — a thin client that drives RimWorld dev-actions against a live game.

Two surfaces over one transport (transport.py):
  * cli.py     — `rwdev ...` for a human at a terminal / quick verification
  * server.py  — a FastMCP server exposing the same actions as tools to Claude
"""

__version__ = "0.1.0"
