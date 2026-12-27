-- FixFlow database schema (PostgreSQL 15 or later, or Supabase).
-- Design draft for team sign-off. Works with docs/graph-design.md and docs/api-contract.md.
--
-- Run it once on an empty database. Synthetic data only.
-- LangGraph creates its own checkpoint tables, in a separate schema, so they are not here.
--
-- To create the tables, load the seed data and add the embeddings, set DATABASE_URL and run
-- this from the repository root:
--   python -m mcp_servers.complaint.load_database
-- The seed data has synthetic students (S01...), technicians (T01...) and admins (A01...).

begin;

create extension if not exists vector;      -- embeddings for duplicate search
create extension if not exists btree_gist;  -- needed by the "no double booking" rule


-- Campus ------------------------------------------------------------------------------

create table departments (
    department_id text primary key,              -- D01
    name          text not null unique,
    category      text not null
);

create table buildings (
    building_id   text primary key,              -- H01
    name          text not null unique,
    kind          text not null default 'hostel' check (kind in ('hostel', 'academic', 'other')),
    hostel_type   text check (hostel_type in ('boys', 'girls')),
    rooms         integer check (rooms > 0),     -- these three decide which room numbers exist,
    floors        integer check (floors > 0),    -- see data/seed/room_rules.py
    room_style    text check (room_style in ('numeric', 'alphanumeric')),
    capacity      integer check (capacity >= 0),
    occupied      integer check (occupied between 0 and capacity),
    department_id text references departments     -- who manages the building
);


-- People ------------------------------------------------------------------------------

create table users (
    user_id       text primary key,              -- S01, T01 or A01. Also the notification recipient ID.
    role          text not null check (role in ('student', 'technician', 'admin')),
    name          text not null,
    email         text not null unique check (email = lower(email)),
    password_hash text,                          -- never a plain password. Empty means no login.
    building_id   text references buildings,     -- fills in the student's complaint form
    room_number   text,
    is_active     boolean not null default true,
    created_at    timestamptz not null default now()
);

-- A technician is a user with extra details, so both use the same ID.
create table technicians (
    technician_id  text primary key references users (user_id),
    department_id  text not null references departments,
    specialization text not null,
    availability   text not null default 'available' check (availability in ('available', 'busy'))
);
create index technicians_department_idx on technicians (department_id);


-- Complaints --------------------------------------------------------------------------

create sequence complaint_number start 1201;     -- seed data uses CF-1001 to CF-1200

create table complaints (
    complaint_id   text primary key default 'CF-' || nextval('complaint_number'),
    student_id     text references users,        -- empty for old seed rows
    building_id    text not null references buildings,
    room_number    text,                         -- always text, such as 214, 1214 or G102
    description    text not null check (length(description) between 1 and 2000),
    window_start   timestamptz,                  -- when a technician may come
    window_end     timestamptz,

    -- Filled in by the agents
    category       text check (category in ('Electrical', 'Plumbing', 'Civil', 'Housekeeping',
                                            'Network and IT', 'Other')),
    severity       text check (severity in ('low', 'medium', 'high')),
    summary        text,
    is_emergency   boolean not null default false,
    department_id  text references departments,
    priority       text check (priority in ('low', 'medium', 'high')),
    embedding      vector(768),                  -- must match the embedding model's output size
    duplicate_of   text references complaints,

    -- Progress of the repair
    status         text not null default 'registered'
                   check (status in ('registered', 'assigned', 'in_progress', 'resolved')),
    resolution     text check (resolution in ('repaired', 'rejected')),
    resolution_note text,                        -- the technician's note, or why it was rejected
    resolved_at    timestamptz,                  -- empty for old seed rows
    assigned_technician_id text references technicians,

    -- Progress of the graph. Empty for old seed rows, which never ran through it.
    cycle_id       text not null default '1',    -- goes up by one for each new graph run
    workflow_stage text check (workflow_stage in (
                       'analysing', 'investigating', 'routing', 'scheduling', 'awaiting_approval',
                       'needs_admin_review', 'confirming', 'done', 'failed')),

    -- Used by the follow-up worker. Names match backend/agents/follow_up.py.
    due_at         timestamptz,
    remind_at      timestamptz,
    reminder_recipient_id   text references users,
    escalation_recipient_id text references users,
    follow_up_events        jsonb not null default '{}',
    follow_up_claim_id      uuid,                -- set while the worker checks this complaint
    follow_up_claimed_until timestamptz,

    -- Student feedback
    rating         smallint check (rating between 1 and 5),
    feedback       text,

    created_at     timestamptz not null default now(),
    updated_at     timestamptz not null default now(),   -- the code sets this on every update

    check (window_end > window_start),
    check (remind_at < due_at),
    check (duplicate_of <> complaint_id),
    check ((status = 'resolved') = (resolution is not null)),
    check (status not in ('assigned', 'in_progress') or assigned_technician_id is not null)
);

-- Duplicate search: always the same building and category. This index finds those few rows,
-- then PostgreSQL compares every one of them exactly. With so few rows, a vector index
-- (HNSW) would add nothing and could miss matches.
create index complaints_duplicate_idx on complaints (building_id, category, created_at desc);
create index complaints_student_idx    on complaints (student_id, created_at desc);
create index complaints_technician_idx on complaints (assigned_technician_id, status);
create index complaints_status_idx     on complaints (status, created_at desc);
create index complaints_original_idx   on complaints (duplicate_of) where duplicate_of is not null;
create index complaints_due_idx        on complaints (due_at)
    where status <> 'resolved' and duplicate_of is null;

-- The query behind find_similar_complaints. :id is the new complaint.
--
--   select old.complaint_id, old.status, old.description, old.room_number,
--          1 - (old.embedding <=> new.embedding) as similarity
--   from complaints new
--   join complaints old on old.building_id = new.building_id
--                      and old.category = new.category
--                      and old.complaint_id <> new.complaint_id
--   where new.complaint_id = :id
--     and old.status <> 'resolved'
--     and old.duplicate_of is null
--   order by coalesce(old.room_number = new.room_number, false) desc,   -- same room first
--            old.embedding <=> new.embedding
--   limit 5;

create table complaint_photos (
    photo_id     uuid primary key default gen_random_uuid(),
    complaint_id text not null references complaints,
    kind         text not null check (kind in ('before', 'after')),
    storage_path text not null unique,           -- the image itself is in private file storage
    uploaded_by  text not null references users,
    created_at   timestamptz not null default now()
);
create index complaint_photos_complaint_idx on complaint_photos (complaint_id);


-- Approvals ---------------------------------------------------------------------------

-- One row each time the graph pauses for an admin. The API adds it when the pause starts
-- and fills in the decision later. Agents never write here.
create table approvals (
    approval_id   uuid primary key default gen_random_uuid(),
    complaint_id  text not null references complaints,
    cycle_id      text not null,
    interrupt_id  text not null unique,          -- LangGraph's ID for this pause
    kind          text not null check (kind in ('approval', 'admin_review')),
    proposal      jsonb not null,                -- exactly what the graph asked
    created_at    timestamptz not null default now(),

    -- The decision
    action        text,
    technician_id text references technicians,
    starts_at     timestamptz,
    ends_at       timestamptz,
    review_values jsonb,                         -- the admin's answers for an admin_review
    reason        text,
    decided_by    text references users,
    decided_at    timestamptz,
    resumed_at    timestamptz,                   -- empty after a decision: the graph still has to resume

    check ((kind = 'approval'     and action in ('approve', 'edit', 'reject'))
        or (kind = 'admin_review' and action in ('continue', 'close'))
        or action is null),
    check ((action is null) = (decided_at is null)),
    check ((action is null) = (decided_by is null)),
    check (action is null or action not in ('approve', 'edit')
        or (technician_id is not null and starts_at is not null and ends_at > starts_at)),
    check (action is null or action not in ('reject', 'close') or reason is not null)
);
create index approvals_complaint_idx on approvals (complaint_id, decided_at desc);
create index approvals_pending_idx   on approvals (created_at) where decided_at is null;


-- Slots and assignments -----------------------------------------------------------------

create table reservations (
    reservation_id uuid primary key default gen_random_uuid(),
    complaint_id   text not null references complaints,
    technician_id  text not null references technicians,
    starts_at      timestamptz not null,
    ends_at        timestamptz not null check (ends_at > starts_at),
    status         text not null default 'held'
                   check (status in ('held', 'confirmed', 'cancelled', 'expired', 'completed')),
    expires_at     timestamptz not null,         -- only matters while the slot is held
    approval_id    uuid references approvals,
    created_at     timestamptz not null default now(),

    check (status not in ('confirmed', 'completed') or approval_id is not null),

    -- One technician can never have two overlapping active slots, even if two requests
    -- arrive together. Before adding a hold, the Scheduling server must first set old holds
    -- to 'expired' in the same transaction, because this rule cannot look at the clock.
    constraint no_double_booking exclude using gist (
        technician_id with =, tstzrange(starts_at, ends_at) with &&
    ) where (status in ('held', 'confirmed'))
);
create unique index one_active_reservation_idx on reservations (complaint_id)
    where status in ('held', 'confirmed');

-- The job created after a booking is confirmed. The reservation gives the complaint,
-- technician and time, so they are not repeated here.
create table assignments (
    assignment_id  uuid primary key default gen_random_uuid(),
    reservation_id uuid not null unique references reservations,  -- a retry cannot add a second job
    created_at     timestamptz not null default now(),
    started_at     timestamptz,
    completed_at   timestamptz
);


-- Notifications -------------------------------------------------------------------------

-- Same columns as mcp_servers/notification/store.py, plus read_at.
create table notifications (
    id           bigint generated always as identity primary key,
    event_id     text not null,
    recipient_id text not null references users,
    channel      text not null check (channel in ('in_app', 'email')),
    kind         text not null check (kind in ('status_update', 'reminder', 'escalation',
                                               'assignment_confirmed')),
    complaint_id text not null references complaints,
    address      text not null default '',
    subject      text not null,
    message      text not null,
    status       text not null check (status in ('stored', 'simulated', 'failed')),
    created_at   timestamptz not null default now(),
    read_at      timestamptz,
    unique (event_id, recipient_id, channel)     -- a retry cannot send twice
);
create index notifications_inbox_idx on notifications (recipient_id, id desc)
    where channel = 'in_app';


-- Audit log -----------------------------------------------------------------------------

-- Add rows only. Never change or delete them. The live agent trace also reads this table.
create table audit_log (
    id             bigint generated always as identity primary key,
    created_at     timestamptz not null default now(),
    complaint_id   text references complaints,   -- empty for events such as a login
    cycle_id       text,
    actor_type     text not null check (actor_type in ('user', 'agent', 'system')),
    actor_id       text not null,                -- a user ID, or a node name such as 'route'
    event          text not null check (event in (
                       'node_started', 'node_finished', 'tool_called', 'paused', 'resumed', 'failed',
                       'logged_in', 'complaint_created', 'decision_made', 'status_changed',
                       'photo_added', 'feedback_given', 'duplicate_undone')),
    public_message text,                         -- safe for the student. Empty means admin only.
    details        jsonb not null default '{}'   -- never put passwords, tokens or photos here
);
create index audit_log_complaint_idx on audit_log (complaint_id, id);


-- Security --------------------------------------------------------------------------------

-- Supabase can expose tables in "public" through its web API. Row-level security with no
-- policies blocks that. Our backend connects as the table owner, which is not affected.
-- This does not limit students to their own complaints. The API does that check.
alter table departments      enable row level security;
alter table buildings        enable row level security;
alter table users            enable row level security;
alter table technicians      enable row level security;
alter table complaints       enable row level security;
alter table complaint_photos enable row level security;
alter table approvals        enable row level security;
alter table reservations     enable row level security;
alter table assignments      enable row level security;
alter table notifications    enable row level security;
alter table audit_log        enable row level security;

commit;
