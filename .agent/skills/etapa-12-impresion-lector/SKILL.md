---
name: etapa-12-impresion-lector
description: Implementar impresión térmica y lector de códigos
---

# Etapa 12: Impresión Térmica y Lector de Códigos

Objetivo: implementar la interfaz Impresion con la impresora térmica y el lector de códigos de barras.
Contexto: leé docs/modelado-uml.md (secciones 2.3 y 3.3).
Alcance: la implementación de Impresion y su cableado en ventas.
Restricciones: la impresora se conecta por USB y su modelo está por definirse: preguntame antes de elegir una librería. La lógica no debe depender de la librería de impresión. Mantené un doble de prueba para desarrollar sin impresora.
Criterios de aceptación: comprobantes impresos para ticket no fiscal, factura B y nota de crédito.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
