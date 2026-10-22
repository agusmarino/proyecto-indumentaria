---
name: etapa-05-stock
description: "Implementar Stock: ajustes y recepción de mercadería"
---

# Etapa 05: Stock (Ajustes y Recepción de Mercadería)

Objetivo: implementar la parte Stock de la lógica.
Contexto: leé docs/casos-de-uso.md (secciones 6.8 y 6.9) y docs/modelado-uml.md.
Alcance: solo logica/stock. Incluye ajustar stock (con la variante de carga inicial) y registrar la recepción de mercadería.
Restricciones: solo el Administrador ajusta stock. En la recepción, un código inexistente se da de alta en el momento mediante Catálogo, pidiendo los datos que la boleta no trae.
Criterios de aceptación: pruebas del escenario principal y de las extensiones de ambos casos.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
