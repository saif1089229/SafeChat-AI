BEGIN;

-- The three members are students.
UPDATE "Users"
SET role = 'student', account_status = 'approved'
WHERE email IN (
    '1089229@students.adu.ac.ae',
    '1075919@students.adu.ac.ae',
    '1082602@students.adu.ac.ae'
);

-- Each member also has an admin account.
INSERT INTO "Users" (name, email, role, account_status) VALUES
    ('Saif Khaled Alshehhi (Admin)', 'saif.admin@students.adu.ac.ae', 'admin', 'approved'),
    ('Rashed Salem Alhantoobi (Admin)', 'rashed.admin@students.adu.ac.ae', 'admin', 'approved'),
    ('Sultan Yousif Alzaabi (Admin)', 'sultan.admin@students.adu.ac.ae', 'admin', 'approved')
ON CONFLICT (email) DO UPDATE SET
    role = 'admin',
    account_status = 'approved';

SELECT setval('safechat_user_id_seq', COALESCE(MAX(id), 0) + 1, false)
FROM "Users";

-- All of these accounts join CSC499.
INSERT INTO "CourseEnrollments" (user_id, course_id)
SELECT u.id, c.id
FROM "Users" AS u
CROSS JOIN "Courses" AS c
WHERE c.code = 'CSC499'
  AND u.email IN (
      '1089229@students.adu.ac.ae',
      '1075919@students.adu.ac.ae',
      '1082602@students.adu.ac.ae',
      'saif.admin@students.adu.ac.ae',
      'rashed.admin@students.adu.ac.ae',
      'sultan.admin@students.adu.ac.ae'
  )
ON CONFLICT DO NOTHING;

COMMIT;
