"""Arranque del servidor MCP por stdio: `python -m src.mcp_server`. Lo lanza el cliente (Claude Code, Claude Desktop…).

Por stdout va el protocolo: nada de este proceso puede imprimir en él (los registros de FastMCP van a stderr).
Como la API, mantiene Gold abierto en solo lectura: hay que cerrarlo antes de reconstruirlo con el pipeline.
"""
from src.mcp_server.server import create_server

if __name__ == "__main__":
    create_server().run(show_banner=False)
