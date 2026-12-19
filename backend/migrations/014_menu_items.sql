-- Configurable menu entries (Part B): title/description/content/order/enabled.

CREATE TABLE IF NOT EXISTS menu_items (
    key VARCHAR(40) PRIMARY KEY,
    title VARCHAR(80) NOT NULL,
    description VARCHAR(160) NOT NULL DEFAULT '',
    content TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

INSERT INTO menu_items (key, title, description, sort_order) VALUES
    ('fees', 'Fees', 'Tuition and other fees', 1),
    ('exam_schedule', 'Exam schedule', 'Exam timetable and dates', 2),
    ('registration', 'Registration', 'Semester course registration', 3),
    ('faculty', 'Faculty', 'Departments, programmes and staff', 4),
    ('support', 'Support', 'Talk to a staff member', 5),
    ('finance', 'Finance', 'Check your balance and payments', 6),
    ('hackathon', 'Hackathon', 'Hackathon dates, venue and registration', 7),
    ('field_trip', 'Field Trip', 'Field trip dates, venue and registration', 8),
    ('limnight', 'Limnight', 'Limnight event details', 9)
ON CONFLICT (key) DO NOTHING;
