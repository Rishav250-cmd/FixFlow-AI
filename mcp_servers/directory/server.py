
import json
from pathlib import Path

from mcp.server.fastmcp import FastMCP

# Locate the project's data/seed directory.
PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data" / "seed"

# Create the MCP server.
mcp = FastMCP("FixFlow Campus Directory")


def load_data(filename: str):
    """Load records from a JSON seed-data file."""
    file_path = DATA_DIR / filename

    if not file_path.exists():
        raise FileNotFoundError(f"Data file not found: {filename}")

    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


@mcp.tool()
def list_hostels() -> list[dict]:
    """Return information about all campus hostels."""
    return load_data("hostels.json")


@mcp.tool()
def get_hostel_info(building_id: str) -> dict:
    """Find a hostel using its building ID, such as H02."""
    hostels = load_data("hostels.json")

    for hostel in hostels:
        if hostel["building_id"].lower() == building_id.lower():
            return hostel

    return {"error": f"No hostel found with ID {building_id}"}


@mcp.tool()
def list_departments() -> list[dict]:
    """Return all campus departments."""
    return load_data("departments.json")


@mcp.tool()
def get_department_info(department_id: str) -> dict:
    """Find a department using its department ID."""
    departments = load_data("departments.json")

    for department in departments:
        if department["department_id"].lower() == department_id.lower():
            return department

    return {"error": f"No department found with ID {department_id}"}


@mcp.tool()
def list_technicians(department_id: str = "") -> list[dict]:
    """List technicians, optionally filtered by department ID."""
    technicians = load_data("technicians.json")

    if department_id:
        technicians = [
            technician
            for technician in technicians
            if technician["department_id"].lower() == department_id.lower()
        ]

    return technicians


@mcp.tool()
def get_technician_info(technician_id: str) -> dict:
    """Find a technician using their technician ID."""
    technicians = load_data("technicians.json")

    for technician in technicians:
        if technician["technician_id"].lower() == technician_id.lower():
            return technician

    return {"error": f"No technician found with ID {technician_id}"}


if __name__ == "__main__":
    mcp.run(transport="stdio")
