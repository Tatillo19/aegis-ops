from mcp.server.mcpserver import MCPServer

from app.mcp_server import tools

mcp = MCPServer("AegisOps-MCP-Server")


@mcp.tool()
async def get_customer_profile(email: str) -> dict:
    """Consulta el perfil, nivel (VIP/STANDARD) y risk_score de un cliente."""
    return await tools.get_customer_profile(email)


@mcp.tool()
async def get_customer_orders(email: str) -> dict:
    """Lista los pedidos realizados por un cliente dado su email."""
    return await tools.get_customer_orders(email)


@mcp.tool()
async def search_company_policies(query: str) -> dict:
    """Busca reglas y políticas internas relevantes usando RAG (pgvector)."""
    return await tools.search_company_policies(query)


@mcp.tool()
async def execute_refund(order_number: str, amount_eur: float, reason: str) -> dict:
    """Ejecuta un reembolso económico sobre un pedido y lo marca como RETURNED."""
    return await tools.execute_refund(order_number, amount_eur, reason)


@mcp.tool()
async def update_shipping_address(order_number: str, new_address: str) -> dict:
    """Actualiza la dirección de entrega de un pedido activo."""
    return await tools.update_shipping_address(order_number, new_address)


if __name__ == "__main__":
    mcp.run()