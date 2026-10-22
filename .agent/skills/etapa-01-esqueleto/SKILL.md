---
name: etapa-01-esqueleto
description: Crear el esqueleto del proyecto sin lógica de negocio
---

# Etapa 01: Esqueleto del Proyecto

Objetivo: crear el esqueleto del proyecto, sin lógica de negocio.
Contexto: leé docs/modelado-uml.md (secciones 2.1 a 2.4) y las reglas del proyecto.
Alcance: raíz del repositorio. Crear pyproject.toml, un paquete por componente (ui, logica con catalogo, stock, ventas, caja, informes y usuarios, integracion_arca, importacion, acceso_datos), las interfaces como Protocol o clase abstracta con los nombres de la tabla 2.3, la configuración del modo local o nube, logging y pytest.
Restricciones: sin lógica de negocio. No decidas por tu cuenta las decisiones abiertas de las reglas: preguntame (versión de Python, driver de PostgreSQL, migraciones e idioma de los nombres).
Criterios de aceptación: la estructura se importa sin errores, pytest corre y una prueba simple verifica que no existan dependencias prohibidas entre componentes.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
