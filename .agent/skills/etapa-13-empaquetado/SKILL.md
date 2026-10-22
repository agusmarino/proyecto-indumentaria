---
name: etapa-13-empaquetado
description: Empaquetar en .exe con instalador que incluya PostgreSQL
---

# Etapa 13: Empaquetado e Instalador

Objetivo: empaquetar el sistema como un .exe con Python incluido y un instalador que instale PostgreSQL.
Contexto: leé docs/modelado-uml.md (sección 3, despliegue).
Alcance: scripts de empaquetado e instalador.
Restricciones: el instalador siempre instala PostgreSQL local y crea la base con las migraciones. El modo local o nube se elige por configuración. Antes de elegir las herramientas de empaquetado, proponelas en el plan con su costo y licencia.
Criterios de aceptación: instalación y ejecución verificadas en una PC con Windows 10 limpia.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
