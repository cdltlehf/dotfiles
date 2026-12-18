# SPDX-License-Identifier: Beerware
"""Runs the package as a script."""

from mcp_server import app

if __name__ == "__main__":
    raise SystemExit(app.main())
