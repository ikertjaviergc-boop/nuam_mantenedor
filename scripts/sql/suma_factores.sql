-- Regla tributaria: la suma de los factores 8 al 19 no puede superar 1 (PostgreSQL).
-- La aplica `python manage.py aplicar_restricciones_pg` después de `migrate`.
ALTER TABLE calificaciones_calificaciontributaria DROP CONSTRAINT IF EXISTS calif_suma_factores_8_19_max_1;
ALTER TABLE calificaciones_calificaciontributaria
    ADD CONSTRAINT calif_suma_factores_8_19_max_1 CHECK (factor_08 + factor_09 + factor_10 + factor_11 + factor_12 + factor_13 + factor_14 + factor_15 + factor_16 + factor_17 + factor_18 + factor_19 <= 1);
