# Screen sketches

**Draft, waiting for Krishna's approval.** These show what goes on each screen and which
endpoint fills it. Colours and spacing are not decided yet. All data is made up.

Endpoints are described in [api-contract.md](../api-contract.md).

## Student

![Student screens](student.svg)

| Part | Endpoint |
| --- | --- |
| My complaints | `GET /complaints` |
| Building list, and the student's own room | `GET /buildings`, `GET /auth/me` |
| Send complaint | `POST /complaints` |
| Complaint page | `GET /complaints/{complaint_id}` |
| What is happening | `GET /complaints/{complaint_id}/trace` |
| Send rating | `POST /complaints/{complaint_id}/feedback` |
| Not fixed: asks for a reason and a new time | `POST /complaints/{complaint_id}/reopen` |
| Not the same problem: only for a linked complaint | `POST /complaints/{complaint_id}/not-duplicate` |
| Notifications | `GET /notifications` |

## Technician

![Technician screens](technician.svg)

| Part | Endpoint |
| --- | --- |
| My jobs | `GET /complaints`, which returns only this technician's jobs |
| Start job, Mark as done | `PATCH /complaints/{complaint_id}/status` |
| After photo | `POST /complaints/{complaint_id}/photos` |
| Notifications | `GET /notifications` |

## Admin

![Admin screen](admin.svg)

| Part | Endpoint |
| --- | --- |
| Totals and recurring faults | `GET /dashboard` |
| Waiting for you | `GET /approvals` |
| Photo | `GET /complaints/{complaint_id}` |
| Approve, Change technician or time, Reject | `POST /approvals/{approval_id}/decision` |
| Technician and free slot lists | `GET /technicians`, `GET /technicians/{technician_id}/slots` |
| Complaints and Audit log tabs | `GET /complaints`, `GET /audit-log` |

Reject asks for a reason first. An item marked "Needs your help" shows a short form for the
missing values instead of a proposed booking.
