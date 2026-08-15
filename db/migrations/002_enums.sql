-- Enums del dominio. Idempotentes: se crean solo si no existen.

DO $$ BEGIN
    CREATE TYPE tipo_evento AS ENUM (
        'corte_total',
        'corte_parcial',
        'restriccion_vehicular',
        'obra',
        'agua_sobre_calzada',
        'nieve_hielo',
        'viento_fuerte',
        'visibilidad_reducida',
        'accidente',
        'frontera_cerrada',
        'frontera_demora',
        'conflicto_anunciado',
        'manifestacion_en_curso',
        'otro'
    );
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE severidad AS ENUM ('baja', 'media', 'alta', 'critica');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE sentido AS ENUM ('ambos', 'ascendente', 'descendente', 'desconocido');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE estado_evento AS ENUM ('activo', 'vencido', 'desmentido', 'dudoso');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE estado_run AS ENUM ('ok', 'error', 'parcial');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE tipo_fuente AS ENUM ('api', 'scraper', 'rss', 'pdf');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE extraido_por AS ENUM ('regla', 'llm');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE veredicto_humano AS ENUM ('correcto', 'incorrecto', 'no_es_vial');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;

DO $$ BEGIN
    CREATE TYPE categoria_confianza AS ENUM ('oficial', 'tomtom', 'medio', 'gremial');
EXCEPTION WHEN duplicate_object THEN NULL; END $$;
