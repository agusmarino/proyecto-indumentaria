---
name: etapa-04-catalogo-importacion
description: Implementar Catálogo e Importación de archivos
---

# Etapa 04: Catálogo e Importación de Archivos

Objetivo: implementar Catálogo (gestionar productos) e Importación de archivos (importar colección).
Contexto: leé docs/casos-de-uso.md (secciones 6.6 y 6.7) y docs/modelado-uml.md.
Alcance: logica/catalogo e importacion.
Restricciones: el código identifica un producto y un talle. Importación solo lee y analiza el archivo y devuelve los registros; Catálogo aplica las reglas (actualizar por código, crear si no existe) y los guarda mediante Persistencia. Desactivar un producto pone su stock en cero: usá la interfaz GestionStock, con un doble de prueba si Stock aún no existe. El formato de los archivos de colección es una decisión abierta: pedime un archivo de ejemplo antes de definir el analizador.
Criterios de aceptación: pruebas de las variantes de alta, modificación y desactivación, y de la importación con archivos válidos e inválidos.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
