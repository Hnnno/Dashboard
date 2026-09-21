INSERT INTO sources (name, url, expected_status, interval_seconds) VALUES
    ('Sitio de ejemplo', 'https://example.com',            200, 60),
    ('API de GitHub',    'https://api.github.com',         200, 60),
    ('Python.org',       'https://www.python.org',         200, 60),
    ('Caída de prueba',  'https://httpbin.org/status/503', 200, 60)  -- falla a propósito
ON CONFLICT (url) DO NOTHING;
