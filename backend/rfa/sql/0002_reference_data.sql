-- Reference data: 50 synthetic units, the probe unit U99, and each source system's alias for every unit.
INSERT INTO unit (id, name)
SELECT format('U%s', lpad(n::text, 2, '0')), format('Unit %s', lpad(n::text, 2, '0'))
  FROM generate_series(1, 50) AS n;
INSERT INTO unit (id, name) VALUES ('U99', 'Probe unit (synthetic, availability checks only)');

INSERT INTO unit_alias (source, alias, unit_id)
SELECT 'readiness', id, id FROM unit
UNION ALL SELECT 'budget', format('CC-%s', 1000 + substr(id, 2)::int), id FROM unit
UNION ALL SELECT 'maintenance', format('DEP-%s', lpad(substr(id, 2), 3, '0')), id FROM unit
UNION ALL SELECT 'personnel', format('HR%s', substr(id, 2)), id FROM unit;

-- Default readiness threshold for every unit (FR-05); admins change it through I17, history is kept.
INSERT INTO threshold_config (unit_id, threshold_pct) VALUES (NULL, 65.0);
