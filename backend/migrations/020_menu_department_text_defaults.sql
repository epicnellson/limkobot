-- Keep menu and department text columns NOT NULL with empty-string defaults.

UPDATE menu_items SET content = '' WHERE content IS NULL;
ALTER TABLE menu_items ALTER COLUMN content SET DEFAULT '';
ALTER TABLE menu_items ALTER COLUMN content SET NOT NULL;

UPDATE departments SET description = '' WHERE description IS NULL;
ALTER TABLE departments ALTER COLUMN description SET DEFAULT '';
ALTER TABLE departments ALTER COLUMN description SET NOT NULL;

UPDATE departments SET hod_name = '' WHERE hod_name IS NULL;
ALTER TABLE departments ALTER COLUMN hod_name SET DEFAULT '';
ALTER TABLE departments ALTER COLUMN hod_name SET NOT NULL;

UPDATE departments SET hod_contact = '' WHERE hod_contact IS NULL;
ALTER TABLE departments ALTER COLUMN hod_contact SET DEFAULT '';
ALTER TABLE departments ALTER COLUMN hod_contact SET NOT NULL;

UPDATE departments SET year_leaders = '' WHERE year_leaders IS NULL;
ALTER TABLE departments ALTER COLUMN year_leaders SET DEFAULT '';
ALTER TABLE departments ALTER COLUMN year_leaders SET NOT NULL;

UPDATE departments SET contact = '' WHERE contact IS NULL;
ALTER TABLE departments ALTER COLUMN contact SET DEFAULT '';
ALTER TABLE departments ALTER COLUMN contact SET NOT NULL;
