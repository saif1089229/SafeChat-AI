BEGIN;

-- Admins can open the dashboard.
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS role TEXT NOT NULL DEFAULT 'student';
ALTER TABLE "Users" DROP CONSTRAINT IF EXISTS user_role_check;
ALTER TABLE "Users" ADD CONSTRAINT user_role_check CHECK (role IN ('student', 'admin'));
UPDATE "Users" SET role = 'admin' WHERE id = 1;

-- Image messages keep the stored file name. Their text can be empty.
ALTER TABLE "Messages" ADD COLUMN IF NOT EXISTS image_path TEXT UNIQUE;

CREATE TABLE IF NOT EXISTS "Reports" (
    id SERIAL PRIMARY KEY,
    reporter_id INTEGER NOT NULL REFERENCES "Users"(id),
    message_id INTEGER NOT NULL REFERENCES "Messages"(id),
    reason TEXT NOT NULL,
    status TEXT NOT NULL DEFAULT 'open',
    created_at TIMESTAMPTZ NOT NULL DEFAULT now(),
    UNIQUE (reporter_id, message_id),
    CHECK (status IN ('open', 'reviewed'))
);

-- Every admin change is recorded here.
CREATE TABLE IF NOT EXISTS "AuditLog" (
    id SERIAL PRIMARY KEY,
    admin_id INTEGER NOT NULL REFERENCES "Users"(id),
    action TEXT NOT NULL,
    details TEXT NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

COMMIT;
