"""The only place that decides what a hostel room number looks like.

Each hostel in hostels.json has three settings: rooms, floors and room_style.
Rooms are divided equally between the floors, and lower floors get any left over.
A room number is always text: the floor's label, then the room's number on that floor.

  numeric        floors 1, 2, 3...                 "219" is floor 2, room 19
  alphanumeric   G, F, S (ground, first, second)   "G102" is ground floor, room 102

These formats are a project assumption, not official MNNIT data. See README.md.
"""

LETTER_FLOORS = ["G", "F", "S"]


def floor_labels(hostel):
    floors, style = hostel["floors"], hostel["room_style"]
    if style == "numeric":
        return [str(floor) for floor in range(1, floors + 1)]
    if style == "alphanumeric" and floors <= len(LETTER_FLOORS):
        return LETTER_FLOORS[:floors]
    raise ValueError(f"Unsupported room settings for {hostel['building_id']}")


def all_rooms(hostel):
    """Return every room number in a hostel. There are exactly hostel["rooms"] of them."""
    per_floor, left_over = divmod(hostel["rooms"], hostel["floors"])
    rooms = []
    for position, label in enumerate(floor_labels(hostel)):
        count = per_floor + (1 if position < left_over else 0)
        rooms += [f"{label}{number:02d}" for number in range(1, count + 1)]
    return rooms


def is_valid_room(hostel, room_number):
    return isinstance(room_number, str) and room_number in all_rooms(hostel)
