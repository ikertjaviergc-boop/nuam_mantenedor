-- Registro de auditoría de solo inserción (PostgreSQL).
-- Se aplica una vez, después de `python manage.py migrate`.
CREATE OR REPLACE FUNCTION auditoria_solo_insercion() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'auditoria_logauditoria es de solo inserción (operación % no permitida)', TG_OP;
END;
$$ LANGUAGE plpgsql;

DROP TRIGGER IF EXISTS trg_auditoria_solo_insercion ON auditoria_logauditoria;
CREATE TRIGGER trg_auditoria_solo_insercion
    BEFORE UPDATE OR DELETE ON auditoria_logauditoria
    FOR EACH ROW EXECUTE FUNCTION auditoria_solo_insercion();
