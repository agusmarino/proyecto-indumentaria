---
name: etapa-03-usuarios
description: Implementar Usuarios, roles y permisos
---

# Etapa 03: Usuarios, Roles y Permisos

Objetivo: implementar la parte Usuarios de la lógica, con roles y permisos.
Contexto: leé docs/casos-de-uso.md (sección 6.13) y docs/modelado-uml.md.
Alcance: solo logica/usuarios. Incluye alta, modificación de rol o datos y desactivación de usuarios, la autenticación como precondición de los demás casos y la verificación de permisos por rol (Vendedor y Administrador).
Restricciones: los usuarios se desactivan, no se eliminan. Las contraseñas se guardan con hash y sal. No se puede desactivar al último Administrador activo (supuesto del documento: confirmalo conmigo).
Criterios de aceptación: pruebas del escenario principal y de las extensiones 3a y 3b.

Entregable: primero el plan de implementación para que lo revise; recién después el código y las pruebas.
Si algo no está definido en los documentos o en las reglas, preguntame en lugar de decidirlo.
