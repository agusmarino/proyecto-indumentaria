---
name: etapa-08-arca
description: Implementar la integración con ARCA en homologación
---

# Etapa 08: Integración con ARCA en Homologación

Objetivo: implementar la integración con ARCA para emitir factura B y nota de crédito B.
Contexto: leé docs/casos-de-uso.md (sección 6.14, Emitir comprobante fiscal ante ARCA) y docs/modelado-uml.md.
Alcance: solo integracion_arca y el cableado en ventas.
Restricciones: integración directa con los servicios web de ARCA (autenticación y facturación electrónica), sin intermediarios de pago. Antes de elegir una librería, proponela en el plan y verificá que esté mantenida; no la instales sin mi aprobación. Los certificados y claves van fuera del repositorio. Usá solo el entorno de homologación. Nunca registres un comprobante como emitido sin su CAE. Ante una falla de ARCA en una venta se ofrece reintentar o ticket no fiscal; en una nota de crédito, solo reintentar.
Criterios de aceptación: pruebas con ARCA simulada y una prueba manual documentada en homologación.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
