from itertools import count

try:
    from mcp.server.fastmcp import FastMCP
except ModuleNotFoundError:
    # The official MCP SDK 2.x renamed FastMCP to MCPServer; its tool API is the same.
    from mcp.server.mcpserver import MCPServer as FastMCP

# FastMCP wraps the MCP protocol so plain Python functions can be exposed as tools.
mcp = FastMCP("FixFlow campus maintenance demo")

_complaint_ids = count(1001)


@mcp.tool()
def get_room_info(room_number: str) -> dict[str, str | int]:
    """Get basic campus room details for a room number.

    Use this when someone asks which building or floor a room is on, or how many
    people occupy it. The demo returns fictional information for Chandrashekhar Azad.
    """
    room_floors = {"101": 1, "204": 2, "305": 3}
    floor = room_floors.get(room_number, 1)
    occupant_count = 2 if room_number.endswith(("01", "05")) else 1

    return {
        "building": "Chandrashekhar Azad",
        "floor": floor,
        "occupant_count": occupant_count,
    }


@mcp.tool()
def report_issue(room_number: str, description: str) -> dict[str, str]:
    """Register a maintenance complaint for a campus room.

    Use this when someone wants to report a repair or maintenance problem.
    Provide the room number and a short description of the issue. This demo
    returns a fictional complaint ID and does not save or send the report.
    """
    complaint_id = f"CF-{next(_complaint_ids)}"
    return {
        "complaint_id": complaint_id,
        "status": "registered",
        "room_number": room_number,
        "description": description,
    }


if __name__ == "__main__":
    # stdio lets an MCP host launch this process and exchange protocol messages over its pipes.
    mcp.run(transport="stdio")
