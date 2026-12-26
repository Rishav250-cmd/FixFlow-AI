# Seed data

Sample data for building and testing FixFlow: 10 hostels, 6 departments, 15 technicians,
10 students, 2 admins and 200 past complaints.

## What is real and what is not

| Data | Source |
| --- | --- |
| Hostel names, boys or girls, `rooms` and `capacity` | [MNNIT Allahabad website](https://mnnit.ac.in/index.php/facilities/hostels/structure), session 2025-26, page last updated 2 June 2026 |
| `floors` for Swami Vivekananda (7) and Chandrashekhar Azad (14) | Given by the project team, not on that page |
| `floors` for the other hostels (3) | Project assumption |
| **Room number formats** | **Project assumption, not official data** |
| `occupied` | Synthetic: 90% of `capacity` |
| Departments, technicians, students, admins and complaints | Synthetic. No real names, phone numbers or emails. |

FixFlow is a student project. The complaints do not describe real faults in these hostels.

## Room numbers

All the rules are in [room_rules.py](room_rules.py). Rooms are divided equally between the
floors, so each hostel has exactly as many room numbers as rooms.

| Style | Format | Examples |
| --- | --- | --- |
| `numeric`: H01, H02 | Floor, then a two-digit room | `219`, `304`, and `1214` on floor 12 |
| `alphanumeric`: H03 to H10 | `G`, `F` or `S`, then 2 or 3 digits | `F23`, `G102` |

Room numbers are always text, never integers.

## Changing the data

To change a room format, edit `room_rules.py`. To change a hostel, edit `hostels.json`. Then
run these from the repository root:

```bash
python data/seed/generate_complaints.py
python data/seed/build_seed_sql.py > seed.sql
python -m unittest tests.test_seed_data -v
```

The second command stops if a complaint has a room that does not exist.

To load the data into the database, see the
[Complaint server](../../mcp_servers/complaint/README.md). It loads the seed data only into an
empty database, so later changes to these files do not reach a database that is already loaded.
