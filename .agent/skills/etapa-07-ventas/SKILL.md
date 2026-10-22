---
name: etapa-07-ventas
description: "Implementar Ventas sin ARCA: ticket no fiscal y pagos múltiples"
---

# Etapa 07: Ventas sin ARCA (Ticket No Fiscal y Pagos Múltiples)

Objetivo: implementar el caso Realizar una venta dentro de Ventas, sin ARCA todavía.
Contexto: leé docs/casos-de-uso.md (secciones 6.1 y 6.14, subfunción Registrar pago) y docs/modelado-uml.md.
Alcance: solo logica/ventas. Usá las interfaces de Stock, Caja y Catálogo. Usá dobles de prueba para EmisionComprobantes e Impresion.
Restricciones: no se puede vender con stock 0; el pago puede usar uno o más medios que cubran el total; la venta se asocia a la jornada de caja abierta; solo ticket no fiscal por ahora.
Criterios de aceptación: pruebas del escenario principal y de las extensiones 2a, 2b, 4a, 5a y 6a.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
