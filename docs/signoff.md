# Day 2 sign-off

**Status: not signed yet.** Each member reads the files, then fills in their own row with
their name and date in their own commit. Do not fill in a row for someone else.

## Files

| Topic | File |
| --- | --- |
| Graph design | [graph-design.md](graph-design.md) |
| API contract | [api-contract.md](api-contract.md) |
| Database tables | [database.sql](database.sql) |
| Tool lists | [Complaint](../mcp_servers/complaint/README.md), [Campus Directory](../mcp_servers/directory/README.md), [Maintenance](../mcp_servers/maintenance/README.md), [Scheduling](../mcp_servers/scheduling/README.md), [Notification](../mcp_servers/notification/README.md) |
| Screen sketches | [sketches](sketches/README.md) |
| Seed data converter | [build_seed_sql.py](../data/seed/build_seed_sql.py) |

## Decisions to confirm

| Question | Used in the files now | Who decides | Agreed? |
| --- | --- | --- | --- |
| Is `closed` a complaint status? | No. It becomes `resolved`. Rishav decided this on 27 December 2026. | Rishav | |
| Does the LLM only fill in forms, while code calls the tools? | Yes | Rishav | |
| Are the time limits 24 hours, 72 hours and 7 days? | Yes | Everyone | |
| Who builds the Complaint server? | Rishav. All its tools are built. | Rishav | |
| Who builds the Knowledge Base server? | Not decided | Rishav | |
| Are `create_assignment` and `complete_appointment` right? | Proposed | Krishna | |
| When do Scheduling and Notification move from SQLite to PostgreSQL? | Not decided | Krishna | |
| Is `building_id` the name everywhere, instead of `hostel_id`? | Yes. The seed files, Directory and Maintenance were changed to match the database. | Soumya, Krishna | |
| Are the three sketches right? | Draft | Krishna | |
| What happens to the 126 seed complaints that are still open? | They stay open | Soumya | |
| Are the synthetic students and admins right? | 10 students and 2 admins in [users.json](../data/seed/users.json) | Soumya | |
| Which embedding model? | `gemini-embedding-2` with 768 numbers. Rishav chose it. | Everyone | |

## Signatures

| Member | Graph design | API contract | Tool lists | Date |
| --- | --- | --- | --- | --- |
| Rishav Dev | | | | |
| Krishna Gupta | | | | |
| Soumya Singh | | | | |
