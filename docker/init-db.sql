-- Script de inicializacion de bases de datos para Docker
-- Crea las bases adicionales utilizadas por los entornos de prueba y simulacion de nube

SELECT 'CREATE DATABASE indumentaria_test_local'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'indumentaria_test_local')\gexec

SELECT 'CREATE DATABASE indumentaria_test_nube'
WHERE NOT EXISTS (SELECT FROM pg_database WHERE datname = 'indumentaria_test_nube')\gexec
