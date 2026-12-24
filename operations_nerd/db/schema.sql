-- Operations Nerd core schema
-- These tables are fixed and vertical-agnostic. No Config Pack ever adds a table
-- or a new foreign key relationship here. Vertical-specific fields live in the
-- entity_attributes EAV table below, keyed by (entity_type, entity_id, attribute_name).
-- Callers work with plain dicts and never touch EAV rows directly -- the
-- set_entity_attributes / get_entity_attributes helpers in db.py merge attrs
-- in and out of the contact / follow_up dicts.
--
-- Falsifiability note: if building a vertical ever requires a new table or a new
-- relationship (not just a new field), that is a true break in the core thesis,
-- assuming it survives a correctly rewritten Config Pack.

PRAGMA foreign_keys = ON;

-- One row per business using the system. Created during setup questionnaire.
CREATE TABLE IF NOT EXISTS businesses (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    name            TEXT NOT NULL,
    industry_pack   TEXT NOT NULL,         -- e.g. 'realestate' -- which Config Pack is loaded
    pack_version    TEXT NOT NULL,
    settings_json   TEXT NOT NULL DEFAULT '{}',  -- questionnaire answers, shape defined by the pack
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Universal contact record. Every vertical has "people/organizations you deal with"
-- even if what they're called differs (lead, client, patient, member, guest).
CREATE TABLE IF NOT EXISTS contacts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    name            TEXT NOT NULL,
    email           TEXT,
    phone           TEXT,
    status          TEXT NOT NULL DEFAULT 'active',  -- active | inactive, universal enough to stay core
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Universal follow-up / task record tied to a contact.
CREATE TABLE IF NOT EXISTS follow_ups (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    contact_id      INTEGER NOT NULL REFERENCES contacts(id),
    type            TEXT NOT NULL,          -- e.g. call, email, meeting -- values come from the pack's event schema
    status          TEXT NOT NULL DEFAULT 'pending',  -- pending | done | dismissed
    due_date        TEXT,
    notes           TEXT,
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Generalized EAV table for vertical-specific attributes on any core entity.
-- Suggested by Prof. Shasha, based on the ecommerce pattern for heterogeneous
-- item attributes (e.g. watches care about wrist diameter, pants about inseam,
-- all items care about price). One table serves every entity_type, so adding
-- a new core entity type in the future still doesn't require a new table.
-- Values are stored untyped (TEXT) for v1; numeric comparisons can use
-- CAST(value AS REAL) if a capability comparison later requires it.
CREATE TABLE IF NOT EXISTS entity_attributes (
    entity_type     TEXT NOT NULL,      -- 'contact' | 'follow_up'
    entity_id       INTEGER NOT NULL,
    attribute_name  TEXT NOT NULL,
    value           TEXT NOT NULL,
    PRIMARY KEY (entity_type, entity_id, attribute_name)
);

CREATE INDEX IF NOT EXISTS idx_entity_attributes_lookup ON entity_attributes(entity_type, attribute_name, value);

-- Raw inbound events (email, call note, form submission) before the pipeline
-- turns them into a structured record + drafted action.
CREATE TABLE IF NOT EXISTS events (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    contact_id      INTEGER REFERENCES contacts(id),   -- nullable: may not be resolved yet
    source          TEXT NOT NULL,           -- email | call_note | form
    raw_content     TEXT NOT NULL,
    parsed_data     TEXT NOT NULL DEFAULT '{}',  -- structured output of the pipeline's LLM call
    processed       INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
    received_at     TEXT NOT NULL DEFAULT (datetime('now'))
);

-- Drafted action produced by the event pipeline, sitting in front of Human Approval.
CREATE TABLE IF NOT EXISTS drafted_actions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    event_id        INTEGER NOT NULL REFERENCES events(id),
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    contact_id      INTEGER REFERENCES contacts(id),
    action_type     TEXT NOT NULL,           -- e.g. send_follow_up_email -- pack-defined vocabulary
    payload         TEXT NOT NULL DEFAULT '{}',  -- drafted content (subject, body, etc.)
    status          TEXT NOT NULL DEFAULT 'pending_approval',
                    -- pending_approval | approved | rejected | auto_approved | sent
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at      TEXT
);

-- Per-business, per-action-type approval policy. Default is to ask;
-- an owner can flip specific low-stakes action types to automatic.
CREATE TABLE IF NOT EXISTS approval_policies (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    action_type     TEXT NOT NULL,
    auto_approve    INTEGER NOT NULL DEFAULT 0,  -- 0/1 boolean
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(business_id, action_type)
);

CREATE INDEX IF NOT EXISTS idx_contacts_business ON contacts(business_id);
CREATE INDEX IF NOT EXISTS idx_follow_ups_business ON follow_ups(business_id);
CREATE INDEX IF NOT EXISTS idx_follow_ups_contact ON follow_ups(contact_id);
CREATE INDEX IF NOT EXISTS idx_events_business ON events(business_id);
CREATE INDEX IF NOT EXISTS idx_drafted_actions_business ON drafted_actions(business_id);

-- Chat-onboarding CRM records (Account / Contact / Lead). entity_type values
-- are pack-declared and namespaced crm_* so they never collide with the
-- 'contact' / 'follow_up' values already used in entity_attributes. All
-- fields live in entity_attributes; this table only anchors identity and
-- ownership.
CREATE TABLE IF NOT EXISTS entities (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id  INTEGER NOT NULL REFERENCES businesses(id),
    entity_type  TEXT NOT NULL,       -- crm_account | crm_contact | crm_lead
    created_at   TEXT NOT NULL DEFAULT (datetime('now')),
    updated_at   TEXT NOT NULL DEFAULT (datetime('now'))
);
CREATE INDEX IF NOT EXISTS idx_entities_business_type
    ON entities(business_id, entity_type);

-- businesses.owner_key (TEXT, nullable; NULL for questionnaire-created
-- businesses) is added by init_db() rather than here: SQLite has no
-- ADD COLUMN IF NOT EXISTS, and this file is re-run on every init_db().

-- Agentic CRM (see documentation/agentic_crm_architecture.md). All additive.
-- businesses.current_version (INTEGER, nullable) is added by init_db() for
-- the same reason as owner_key above; businesses.owner_key holds the
-- account id as text.
CREATE TABLE IF NOT EXISTS accounts (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    email           TEXT NOT NULL UNIQUE,
    password_hash   TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS sessions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    account_id      INTEGER NOT NULL REFERENCES accounts(id),
    token_hash      TEXT NOT NULL UNIQUE,   -- the raw token only ever lives in the cookie
    expires_at      TEXT NOT NULL,
    created_at      TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS spec_versions (
    id              INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id     INTEGER NOT NULL REFERENCES businesses(id),
    version         INTEGER NOT NULL,
    spec_json       TEXT NOT NULL,
    ops_json        TEXT NOT NULL DEFAULT '[]',
    source          TEXT NOT NULL,          -- agent | revert | template
    proposal_id     INTEGER REFERENCES proposals(id),
    approved_by     INTEGER REFERENCES accounts(id),
    created_at      TEXT NOT NULL DEFAULT (datetime('now')),
    UNIQUE(business_id, version)
);

CREATE TABLE IF NOT EXISTS proposals (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id         INTEGER NOT NULL REFERENCES businesses(id),
    base_version        INTEGER NOT NULL,
    messages_json       TEXT NOT NULL DEFAULT '[]',
    reply               TEXT,
    ops_json            TEXT NOT NULL DEFAULT '[]',
    rejected_ops_json   TEXT NOT NULL DEFAULT '[]',
    impact_json         TEXT NOT NULL DEFAULT '{}',
    status              TEXT NOT NULL DEFAULT 'pending',
    model               TEXT,
    input_tokens        INTEGER,
    output_tokens       INTEGER,
    latency_ms          INTEGER,
    created_at          TEXT NOT NULL DEFAULT (datetime('now')),
    decided_at          TEXT
);

-- Assistant turns used per account per UTC day (cost control).
CREATE TABLE IF NOT EXISTS chat_usage (
    account_id      INTEGER NOT NULL REFERENCES accounts(id),
    day             TEXT NOT NULL,
    turns           INTEGER NOT NULL DEFAULT 0,
    PRIMARY KEY (account_id, day)
);

CREATE INDEX IF NOT EXISTS idx_sessions_account ON sessions(account_id);
CREATE INDEX IF NOT EXISTS idx_sessions_expires ON sessions(expires_at);
CREATE INDEX IF NOT EXISTS idx_drafted_actions_event ON drafted_actions(event_id);
CREATE INDEX IF NOT EXISTS idx_events_contact ON events(contact_id);
CREATE INDEX IF NOT EXISTS idx_spec_versions_business ON spec_versions(business_id, version);
CREATE INDEX IF NOT EXISTS idx_proposals_business ON proposals(business_id);

-- Append-only history of what happened to a record: who created it, who changed
-- which fields, who deleted it. Kept when the record itself is deleted, so the
-- trail survives it, and not foreign-keyed to entities for that reason.
CREATE TABLE IF NOT EXISTS record_events (
    id               INTEGER PRIMARY KEY AUTOINCREMENT,
    business_id      INTEGER NOT NULL REFERENCES businesses(id),
    entity_type      TEXT NOT NULL,
    record_id        INTEGER NOT NULL,
    action           TEXT NOT NULL,                   -- created | updated | deleted
    actor_account_id INTEGER,
    changed_json     TEXT NOT NULL DEFAULT '[]',      -- field and link keys this write touched
    at               TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE INDEX IF NOT EXISTS idx_record_events_record ON record_events (entity_type, record_id, id);
