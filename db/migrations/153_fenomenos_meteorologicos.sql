-- PostgreSQL requiere confirmar los valores antes de usarlos en otra sentencia.
ALTER TYPE tipo_evento ADD VALUE IF NOT EXISTS 'lluvia';
ALTER TYPE tipo_evento ADD VALUE IF NOT EXISTS 'tormenta';
ALTER TYPE tipo_evento ADD VALUE IF NOT EXISTS 'crecida';
