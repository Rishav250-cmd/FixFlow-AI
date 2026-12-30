# Hostels

The 10 hostels in FixFlow, with their IDs, room counts and room number formats.

**`data/seed/hostels.json` is the source of truth.** This page is a readable copy. If they differ,
trust the JSON and fix this page.

| building_id | Hostel name | Room count | Room number format | Example |
| --- | --- | --- | --- | --- |
| `H01` | Swami Vivekananda | 277 | Numeric, floors 1 to 7 | `219` |
| `H02` | Chandrashekhar Azad | 1054 | Numeric, floors 1 to 14 | `1214` |
| `H03` | S.V. Patel | 333 | Alphanumeric, floors G, F, S | `G102` |
| `H04` | B.G. Tilak | 340 | Alphanumeric, floors G, F, S | `F113` |
| `H05` | M.M. Malaviya | 283 | Alphanumeric, floors G, F, S | `F23` |
| `H06` | P.D. Tandon | 285 | Alphanumeric, floors G, F, S | `S95` |
| `H07` | R.N. Tagore | 122 | Alphanumeric, floors G, F, S | `G41` |
| `H08` | C.V. Raman | 131 | Alphanumeric, floors G, F, S | `F07` |
| `H09` | Kamla Nehru | 249 | Alphanumeric, floors G, F, S | `S83` |
| `H10` | Sarojini Naidu | 35 | Alphanumeric, floors G, F, S | `G12` |

## Room number formats

A room number is the floor's label, then the room's number on that floor, with at least two digits.

- **Numeric:** the label is the floor number. `219` is floor 2, room 19. `1214` is floor 12, room 14.
- **Alphanumeric:** the label is `G` (ground), `F` (first) or `S` (second). `G102` is ground floor,
  room 102.

Matching the format is not enough: the room must exist. Rooms are divided equally between the
floors, so `H10` has `G12` but not `G13`. In Python, check a room with `is_valid_room` from
`data/seed/room_rules.py` instead of writing a new pattern.

## Rules for code

- Room numbers are stored as text, never as integers.
- The field names are `building_id` and `room_number`. Do not use `hostel_id` or `room_no`.
- In `hostels.json`, the room count is `rooms` and the format is `room_style`.

## Where the data comes from

- Hostel names and room counts are from the
  [MNNIT website](https://mnnit.ac.in/index.php/facilities/hostels/structure).
- Room number formats are a project convention, not official MNNIT data.

See [data/seed/README.md](../data/seed/README.md) for the other sources and how to change the data.
