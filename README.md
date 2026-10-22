# Sistema de gestión para tienda de indumentaria

Aplicación de escritorio (Python, PySide6 y PostgreSQL) para el control de stock, las ventas, la caja y la facturación con ARCA de una tienda minorista de indumentaria.

## Estructura de este repositorio

```text
.agent/
  rules/proyecto.md          Reglas que Antigravity lee en cada sesión
  workflows/etapa-XX-*.md    Un prompt guardado por etapa (comandos con barra)
docs/
  casos-de-uso.md            Casos de uso en formato Fully Dressed (Cockburn)
  modelado-uml.md            Componentes, interfaces y despliegue (UML 2.5.1)
  diagramas/                 Diagramas en PNG y SVG
.gitignore                   Excluye secretos, certificados y archivos locales
```

## Cómo usarlo con Antigravity

1. Abrí esta carpeta como proyecto en Antigravity. Las reglas de `.agent/rules/` se aplican solas.
2. Resolvé las decisiones abiertas que figuran al final de `.agent/rules/proyecto.md` o dejá que el agente te pregunte.
3. Ejecutá las etapas en orden, una por vez, escribiendo el comando del workflow en el chat. Por ejemplo: `/etapa-01-esqueleto`.
4. Usá Planning Mode. Revisá y comentá el plan de implementación antes de aprobarlo.
5. Al terminar cada etapa, revisá el código, corré las pruebas y, si el diseño cambió, actualizá `docs/modelado-uml.md`.

## Orden de las etapas

| Etapa | Contenido |
| --- | --- |
| 01 | Esqueleto del proyecto |
| 02 | Acceso a datos con PostgreSQL y doble escritura |
| 03 | Usuarios, roles y permisos |
| 04 | Catálogo e Importación de archivos |
| 05 | Stock: ajustes y recepción de mercadería |
| 06 | Caja: apertura, cierre y arqueo |
| 07 | Ventas sin ARCA (ticket no fiscal y pagos múltiples) |
| 08 | Integración con ARCA en homologación |
| 09 | Cambios de mercadería y anulaciones |
| 10 | Informes de ventas |
| 11 | Pantallas de la interfaz con PySide6 |
| 12 | Impresión térmica y lector de códigos |
| 13 | Empaquetado en `.exe` con instalador que incluye PostgreSQL |
| 14 | Promociones y ventas en cuotas (fuera del MVP) |

## Antes de empezar

- La parte fiscal (facturas y notas de crédito) se valida en el entorno de homologación de ARCA y con tu contador. No emitas comprobantes reales durante el desarrollo.
- Nunca subas al repositorio claves, certificados ni credenciales de ARCA o Supabase.
- Los límites de uso de Antigravity miden el trabajo del agente y pueden cambiar: conviene una etapa por vez y empezar las pesadas (como ARCA) con la cuota recién renovada.
