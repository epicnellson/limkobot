-- Faculty directory (Part B2): departments, contacts and programmes.

CREATE TABLE IF NOT EXISTS departments (
    code VARCHAR(16) PRIMARY KEY,
    name VARCHAR(120) NOT NULL,
    description TEXT NOT NULL DEFAULT '',
    hod_name VARCHAR(120) NOT NULL DEFAULT '',
    hod_contact VARCHAR(200) NOT NULL DEFAULT '',
    year_leaders TEXT NOT NULL DEFAULT '',
    contact TEXT NOT NULL DEFAULT '',
    sort_order INTEGER NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT TRUE,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS department_programmes (
    id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    department_code VARCHAR(16) NOT NULL REFERENCES departments(code)
        ON DELETE CASCADE ON UPDATE CASCADE,
    name VARCHAR(200) NOT NULL,
    sort_order INTEGER NOT NULL DEFAULT 0,
    enabled BOOLEAN NOT NULL DEFAULT TRUE
);

CREATE INDEX IF NOT EXISTS ix_department_programmes_department_code
    ON department_programmes (department_code);

INSERT INTO departments (code, name, description, sort_order) VALUES
    ('DADI', 'Architecture and Design Innovation', '', 1),
    ('DICT', 'Information Communication and Technology', '', 2),
    ('BMG', 'Business Management and Globalization', '', 3),
    ('COMM', 'Communication', '', 4)
ON CONFLICT (code) DO NOTHING;
