---
name: etapa-02-acceso-datos
description: Implementar Acceso a datos con PostgreSQL y doble escritura
---

# Etapa 02: Acceso a Datos

Objetivo: implementar el componente Acceso a datos con PostgreSQL.
Contexto: leé docs/modelado-uml.md (secciones 2.1, 2.3 y 3.4). Debe proveer la interfaz Persistencia y requerir BaseDeDatosLocal y BaseDeDatosNube.
Alcance: solo el paquete acceso_datos y las migraciones. Proponé en el plan el esquema de tablas que se deriva de los casos de uso (productos, stock, usuarios, jornadas de caja, ventas, pagos, comprobantes, recepciones, ajustes y promociones) para que lo revise.
Restricciones: en modo local se lee y escribe en la base local; en modo nube se lee de Supabase y se escribe en Supabase y en la local. Las credenciales vienen de la configuración, nunca del código. Qué pasa si una de las dos escrituras falla es una decisión abierta: preguntame.
Criterios de aceptación: pruebas contra un PostgreSQL local en ambos modos.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
