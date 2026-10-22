---
name: etapa-09-cambios-anulaciones
description: Implementar cambios de mercadería y anulaciones de ventas
---

# Etapa 09: Cambios de Mercadería y Anulaciones de Ventas

Objetivo: implementar Realizar un cambio y Anular una venta.
Contexto: leé docs/casos-de-uso.md (secciones 6.2 y 6.10) y docs/modelado-uml.md.
Alcance: logica/ventas.
Restricciones: el saldo a favor es el precio actual de la prenda devuelta y se usa en el acto; no se cambia por una prenda más barata; no hay devolución de efectivo; la nota de crédito va solo por la prenda y por el valor de la venta original. Anular es solo del Administrador, con caja abierta, y se refleja como negativo en la jornada actual. La atomicidad fiscal del cambio (qué pasa con una nota de crédito ya emitida si falla la nueva factura) es una decisión abierta: preguntame antes de implementarla.
Criterios de aceptación: pruebas del escenario principal y de las extensiones, incluidas las prendas anteriores al sistema.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
