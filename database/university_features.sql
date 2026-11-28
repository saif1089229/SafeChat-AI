BEGIN;

-- Student ID verification and admin approval for new accounts.
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS student_id TEXT UNIQUE;
ALTER TABLE "Users" ADD COLUMN IF NOT EXISTS account_status TEXT NOT NULL DEFAULT 'approved';
ALTER TABLE "Users" DROP CONSTRAINT IF EXISTS user_account_status_check;
ALTER TABLE "Users" ADD CONSTRAINT user_account_status_check
    CHECK (account_status IN ('pending', 'approved', 'rejected'));

UPDATE "Users" SET student_id = '1089229', account_status = 'approved' WHERE id = 1 AND student_id IS NULL;
UPDATE "Users" SET student_id = '1075919', account_status = 'approved' WHERE id = 2 AND student_id IS NULL;
UPDATE "Users" SET student_id = '1082602', account_status = 'approved' WHERE id = 3 AND student_id IS NULL;

-- University courses, each automatically linked to its own group chat channel.
CREATE TABLE IF NOT EXISTS "Courses" (
    id SERIAL PRIMARY KEY,
    code TEXT UNIQUE NOT NULL,
    title TEXT NOT NULL,
    channel_id INTEGER UNIQUE NOT NULL REFERENCES "Channels"(id)
);

CREATE TABLE IF NOT EXISTS "CourseEnrollments" (
    user_id INTEGER NOT NULL REFERENCES "Users"(id) ON DELETE CASCADE,
    course_id INTEGER NOT NULL REFERENCES "Courses"(id) ON DELETE CASCADE,
    PRIMARY KEY (user_id, course_id)
);

-- Seed sample ADU courses and create their group chat channels idempotently.
DO $$
DECLARE
    rec RECORD;
    ch_id INTEGER;
    c_id INTEGER;
BEGIN
    FOR rec IN
        SELECT * FROM (VALUES
            ('CSC499', 'Capstone Project B'),
            ('ITE410', 'Information Security'),
            ('CSC305', 'Database Systems'),
            ('CSC401', 'Artificial Intelligence')
        ) AS t(code, title)
    LOOP
        SELECT id INTO c_id FROM "Courses" WHERE code = rec.code;
        IF c_id IS NULL THEN
            INSERT INTO "Channels" (name) VALUES (rec.code || ' - ' || rec.title) RETURNING id INTO ch_id;
            INSERT INTO "Courses" (code, title, channel_id) VALUES (rec.code, rec.title, ch_id) RETURNING id INTO c_id;
        END IF;
    END LOOP;

    -- Enroll the seeded Capstone B team members in CSC499 automatically.
    SELECT id INTO c_id FROM "Courses" WHERE code = 'CSC499';
    IF c_id IS NOT NULL THEN
        INSERT INTO "CourseEnrollments" (user_id, course_id)
        SELECT id, c_id FROM "Users" WHERE id IN (1, 2, 3)
        ON CONFLICT DO NOTHING;
    END IF;
END $$;

COMMIT;

SELECT id, name, student_id, role, account_status FROM "Users" ORDER BY id;
SELECT c.id, c.code, c.title, c.channel_id FROM "Courses" AS c ORDER BY c.id;
