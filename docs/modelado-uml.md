# Modelado UML del sistema de gestión para tienda de indumentaria

Diagramas de componentes y de despliegue según UML 2.5.1. Estado: borrador para revisión del analista. Complementa el documento de casos de uso (`casos-de-uso.md`). Los diagramas están en `diagramas/` y se pueden regenerar con el código PlantUML de los anexos 2.6 y 3.6.

## 1. Contexto del sistema

- Aplicación de escritorio en Python con ventanas (PySide6), distribuida como un ejecutable `.exe` que incluye Python, y usada desde la PC del local con Windows 10.
- Base de datos PostgreSQL. En modo local corre en la misma PC (el instalador la instala siempre). En modo nube se usa Supabase solo como base de datos. En modo nube la aplicación lee de Supabase y escribe en las dos bases; la local queda como respaldo.
- Facturación con ARCA mediante integración directa con sus servicios web (autenticación y facturación electrónica), sin intermediario de pago.
- Periféricos: impresora térmica (modelo a definir) y lector de códigos de barras, ambos conectados por USB.
- Usuarios: Administrador y Vendedor. Los permisos los hacen respetar tanto la interfaz como la lógica.

## 2. Arquitectura lógica (diagrama de componentes)

El diagrama responde: ¿qué partes de software existen y cómo se relacionan?

![Diagrama de componentes del sistema de gestión](diagramas/diagrama-componentes.png)

### 2.1 Componentes y responsabilidades

| Componente | Responsabilidad |
| --- | --- |
| Interfaz de usuario | Presentar pantallas y capturar las acciones del Administrador y los vendedores; ocultar opciones según el rol |
| Lógica de negocio (compuesta) | Aplicar las reglas del negocio y los permisos |
| Integración con ARCA | Comunicarse con ARCA para emitir facturas y notas de crédito |
| Importación de archivos | Leer y analizar los archivos de catálogos de las marcas y devolver los registros |
| Acceso a datos | Leer y escribir en las bases de datos; elegir el destino según el modo; replicar las escrituras en la base local cuando se usa la nube |

### 2.2 Partes de la Lógica de negocio (componentes anidados)

| Parte | Responsabilidad |
| --- | --- |
| Catálogo | Alta, modificación (incluido el precio) y desactivación de productos; orquestar la importación de colecciones y aplicar sus reglas |
| Stock | Ajustes de stock y recepción de mercadería |
| Ventas | Ventas, cambios, anulaciones, impresión de comprobantes y promociones |
| Caja | Apertura, cierre y arqueo |
| Informes | Informes de ventas (leen a través de Acceso a datos) |
| Usuarios | Gestión de usuarios y permisos por rol |

### 2.3 Interfaces

Los nombres de las interfaces son propuestos.

| Interfaz | Provista por | Requerida por |
| --- | --- | --- |
| GestiónCatálogo | Catálogo | Interfaz de usuario, Ventas |
| GestiónStock | Stock | Interfaz de usuario, Ventas, Catálogo |
| GestiónVentas | Ventas | Interfaz de usuario |
| GestiónCaja | Caja | Interfaz de usuario, Ventas |
| ConsultaInformes | Informes | Interfaz de usuario |
| GestiónUsuarios | Usuarios | Interfaz de usuario |
| EmisiónComprobantes | Integración con ARCA | Ventas |
| AnálisisArchivos | Importación de archivos | Catálogo |
| Persistencia | Acceso a datos | Las seis partes de la Lógica |
| ServiciosWebARCA | ARCA (sistema externo) | Integración con ARCA |
| Impresión | Sin proveedor dibujado (sistema de impresión y impresora) | Ventas |
| BaseDeDatosLocal | Sin proveedor dibujado (PostgreSQL local) | Acceso a datos |
| BaseDeDatosNube | Sin proveedor dibujado (Supabase, solo en modo nube) | Acceso a datos |

### 2.4 Relaciones

- **Interfaz de usuario** usa las seis interfaces de la Lógica, una por parte.
- **Ventas** usa Stock (descuenta y repone), Caja (asocia la jornada), Catálogo (precio y estado del producto), Integración con ARCA (emisión de comprobantes) e Impresión.
- **Catálogo** usa Stock (desactivar un producto pone su stock en cero) e Importación de archivos (le pide analizar el archivo y recibe los registros; luego aplica las reglas y los guarda).
- **Todas las partes** usan Persistencia. Informes lee a través de Acceso a datos.
- **Integración con ARCA** usa los servicios web de ARCA.
- **Acceso a datos** usa BaseDeDatosLocal siempre y BaseDeDatosNube solo en modo nube.
- Las dependencias de las demás partes hacia Usuarios para verificar permisos existen, pero no se dibujan.

### 2.5 Decisiones de modelado

| Decisión | Elegido | Motivo |
| --- | --- | --- |
| Importación de archivos | Componente independiente | Los formatos de archivo pueden cambiar; aislar lo que varía (buena práctica) |
| Entrega de los registros importados | Importación devuelve los registros y Catálogo aplica las reglas y guarda | Evita una dependencia circular y la duplicación de reglas |
| PostgreSQL | Fuera del diagrama de componentes | Solo aparece en despliegue; queda una interfaz requerida sin proveedor |
| Interfaces de la Lógica | Una por parte | Mayor cohesión; la Lógica delega en sus partes mediante puertos |
| Persistencia | Dibujada una sola vez desde la Lógica | Evitar saturar el gráfico |
| Impresión | Interfaz requerida de Ventas, sin proveedor dibujado | El proveedor es el sistema de impresión y la impresora, que aparecen en el despliegue |
| ARCA | Componente externo | Explica de dónde sale la interfaz requerida de la Integración |
| Doble escritura | Dos interfaces requeridas en Acceso a datos | Refleja las dos bases físicas |

### 2.6 Anexo: código PlantUML del diagrama de componentes

PlantUML es gratuito (código abierto). Hasta donde sé, no dibuja los puertos con delegación de la Lógica, así que las interfaces aparecen asociadas directamente a cada parte.

```plantuml
@startuml
left to right direction
skinparam componentStyle uml2

component "Interfaz de usuario" as UI
component "Integración con ARCA" as IARCA
component "Importación de archivos" as IMP
component "Acceso a datos" as ADD
component "ARCA (sistema externo)" as ARCA

component "Lógica de negocio" as LN {
  component "Catálogo" as CAT
  component "Stock" as STK
  component "Ventas" as VEN
  component "Caja" as CAJ
  component "Informes" as INF
  component "Usuarios" as USR
}

interface "GestiónCatálogo" as I_CAT
interface "GestiónStock" as I_STK
interface "GestiónVentas" as I_VEN
interface "GestiónCaja" as I_CAJ
interface "ConsultaInformes" as I_INF
interface "GestiónUsuarios" as I_USR
interface "EmisiónComprobantes" as I_EMI
interface "AnálisisArchivos" as I_ANA
interface "Persistencia" as I_PER
interface "ServiciosWebARCA" as I_WS
interface "Impresión" as I_PRN
interface "BaseDeDatosLocal" as I_BDL
interface "BaseDeDatosNube" as I_BDN

' Interfaces provistas
CAT -- I_CAT
STK -- I_STK
VEN -- I_VEN
CAJ -- I_CAJ
INF -- I_INF
USR -- I_USR
IARCA -- I_EMI
IMP -- I_ANA
ADD -- I_PER
ARCA -- I_WS

' Interfaces requeridas
UI ..> I_CAT
UI ..> I_STK
UI ..> I_VEN
UI ..> I_CAJ
UI ..> I_INF
UI ..> I_USR
VEN ..> I_STK
VEN ..> I_CAJ
VEN ..> I_CAT
VEN ..> I_EMI
VEN ..> I_PRN
CAT ..> I_STK
CAT ..> I_ANA
LN ..> I_PER
IARCA ..> I_WS
ADD ..> I_BDL
ADD ..> I_BDN
@enduml
```

## 3. Arquitectura física (diagrama de despliegue)

El diagrama responde: ¿dónde se ejecuta el sistema y cómo se distribuyen sus artefactos?

![Diagrama de despliegue del sistema de gestión](diagramas/diagrama-despliegue.png)

### 3.1 Elementos

| Tipo | Elementos |
| --- | --- |
| Device | PC del local; Impresora térmica; Lector de códigos de barras |
| Execution Environment | Windows 10 (dentro de la PC); PostgreSQL local (dentro de Windows 10); PostgreSQL gestionado (dentro de Supabase) |
| Nodos externos | Supabase; ARCA |
| Artifact | Aplicación (`.exe`, con Python incluido); Base de datos (esquema y datos), una dentro de PostgreSQL local y otra dentro de PostgreSQL gestionado |

No hay Docker, contenedores ni máquinas virtuales: todo corre directamente sobre Windows.

### 3.2 Jerarquía de nodos y entornos

```text
<<device>>
PC del local

    <<executionEnvironment>>
    Windows 10

        <<artifact>>
        Aplicación (.exe, con Python incluido)

        <<executionEnvironment>>
        PostgreSQL local

            <<artifact>>
            Base de datos (esquema y datos)

<<device>>
Impresora térmica

<<device>>
Lector de códigos de barras

<<node>>
Supabase (nube, externo)

    <<executionEnvironment>>
    PostgreSQL gestionado

        <<artifact>>
        Base de datos (esquema y datos)

<<node>>
ARCA (externo)
```

### 3.3 Caminos de comunicación

El protocolo describe el Communication Path, pero no reemplaza la relación UML.

| Entre | Etiqueta | Propósito |
| --- | --- | --- |
| PC y Impresora térmica | USB | Imprimir comprobantes |
| PC y Lector de códigos | USB | Ingresar códigos de producto |
| PC y Supabase | internet | Acceso a la base en la nube |
| PC y ARCA | servicios web | Autenticar y emitir comprobantes |

### 3.4 Dependencias entre artefactos según el modo

| Origen | Destino | Modo local | Modo nube |
| --- | --- | --- | --- |
| Aplicación | Base de datos local | Lee y escribe | Solo escribe (respaldo) |
| Aplicación | Base de datos de Supabase | No se usa | Lee y escribe |

La relación entre la aplicación y las bases se modela como dependencia entre artefactos, y no como camino de comunicación, porque los caminos unen nodos y la aplicación es un artefacto.

### 3.5 Decisiones de modelado

| Decisión | Elegido | Motivo |
| --- | --- | --- |
| Python | Dentro del `.exe`, sin entorno aparte | El ejecutable incluye el intérprete y las librerías |
| Modos de base de datos | Un único diagrama con ambos modos | Más compacto; se aclara con notas que solo uno es el principal |
| Base de datos | Artefacto dentro de PostgreSQL, en ambos nodos | Esquema y datos como artefacto desplegado |
| Nodos externos | Marcados por su nombre | No hay estereotipo estándar de UML 2.5.1 para lo externo |
| Instalador | Fuera del diagrama | El diagrama muestra la configuración en ejecución |
| Supabase | Solo aloja PostgreSQL | No se usan sus otros servicios (autenticación, almacenamiento, funciones, tiempo real) |

### 3.6 Anexo: código PlantUML del diagrama de despliegue

```plantuml
@startuml
node "PC del local" <<device>> as PC {
  node "Windows 10" <<executionEnvironment>> as WIN {
    artifact "Aplicación (.exe, con Python incluido)" as APP
    node "PostgreSQL local" <<executionEnvironment>> as PGL {
      artifact "Base de datos (esquema y datos)" as DBL
    }
  }
}

node "Impresora térmica" <<device>> as IMP
node "Lector de códigos de barras" <<device>> as LEC

node "Supabase (nube, externo)" as SUP {
  node "PostgreSQL gestionado" <<executionEnvironment>> as PGS {
    artifact "Base de datos (esquema y datos)" as DBS
  }
}

node "ARCA (externo)" as ARCA

PC -- IMP : USB
PC -- LEC : USB
PC -- SUP : internet
PC -- ARCA : servicios web

APP ..> DBL : según el modo
APP ..> DBS : lee y escribe (modo nube)

note bottom of PC
  Modo local: la aplicación lee y escribe en la base local.
  Modo nube: lee y escribe en Supabase y solo escribe en la base local (respaldo).
end note
@enduml
```

## 4. Contraste entre arquitectura lógica y física

| Componente lógico | Artefacto | Entorno de ejecución | Nodo |
| --- | --- | --- | --- |
| Interfaz de usuario | Aplicación (`.exe`) | Windows 10 | PC del local |
| Lógica de negocio (Catálogo, Stock, Ventas, Caja, Informes, Usuarios) | Aplicación (`.exe`) | Windows 10 | PC del local |
| Integración con ARCA | Aplicación (`.exe`) | Windows 10 | PC del local |
| Importación de archivos | Aplicación (`.exe`) | Windows 10 | PC del local |
| Acceso a datos | Aplicación (`.exe`) | Windows 10 | PC del local |
| Interfaz requerida BaseDeDatosLocal | Base de datos (esquema y datos) | PostgreSQL local | PC del local |
| Interfaz requerida BaseDeDatosNube | Base de datos (esquema y datos) | PostgreSQL gestionado | Supabase (nodo externo) |
| Interfaz requerida Impresión | Sin artefacto propio | Sistema de impresión de Windows | Impresora térmica (USB) |
| ARCA (sistema externo) | Sin artefacto propio | Sin entorno propio | ARCA (nodo externo) |

En UML 2.5.1, la relación entre un componente y el artefacto que lo implementa es una *manifestación*: el `.exe` manifiesta los cinco componentes. Esa relación se expresa en esta tabla y no está dibujada.

**Discrepancias y su estado**

1. **Lógica modular, física monolítica.** Hay cinco componentes y seis partes dentro de la Lógica, pero un solo artefacto. Es coherente con una aplicación de escritorio: la separación se conserva en el código, no en la distribución.
2. **PostgreSQL solo en el despliegue.** Quedó resuelta con las interfaces requeridas sin proveedor dibujado.
3. **Doble escritura.** Resuelta: Acceso a datos requiere BaseDeDatosLocal y BaseDeDatosNube, que corresponden a las dos bases del despliegue.
4. **Impresora.** Resuelta: Ventas requiere la interfaz Impresión, que corresponde a la impresora térmica del despliegue.
5. **Lector de códigos de barras.** Resuelta: aparece en el despliegue pero no en los componentes porque se comporta como un teclado USB estándar (emulación HID) y alcanza con la interfaz de usuario.
6. **Archivos complementarios al `.exe`.** Resuelta en Etapa 13: las migraciones de la base (Alembic) viajan empaquetadas dentro de la distribución `--onedir` del ejecutable (`acceso_datos/migraciones`), mientras que la configuración editable (`.env` para elegir `MODO_BD=local` o `MODO_BD=nube`), los registros (`logs/`) y los certificados de ARCA (`certificados/`) se alojan en `%ProgramData%\SistemaIndumentaria`.

## 5. Contraste con UML 2.5.1

Categorías: Conforme con UML 2.5.1, Simplificación aceptable, Decisión metodológica, Requiere revisión, Incorrecto.

### 5.1 Diagrama de componentes

| Elemento UML | Uso en el modelo | Evaluación |
| --- | --- | --- |
| Component | Interfaz de usuario, Lógica de negocio, Acceso a datos, Integración con ARCA e Importación de archivos | Conforme |
| Componente compuesto con partes anidadas | La Lógica contiene sus seis partes | Conforme |
| Interface provista | Las diez interfaces provistas de la tabla 2.3 | Conforme (los nombres son propuestos) |
| Interface requerida | Quién necesita cada interfaz, en la tabla y en el código | Simplificación aceptable: el gráfico dibuja flechas y no los conectores de interfaces |
| Dependency | Flechas continuas en el gráfico | Requiere revisión: en UML una dependencia se dibuja con flecha punteada |
| Port y conector de delegación | Mencionados para que la Lógica delegue en sus partes, no dibujados | Simplificación aceptable |
| Interfaz requerida sin proveedor | Impresión, BaseDeDatosLocal y BaseDeDatosNube | Simplificación aceptable |
| Sistema externo | ARCA como componente externo | Decisión metodológica: no hay estereotipo estándar para lo externo, hasta donde sé |
| Interfaz requerida solo en modo nube | Etiqueta en el gráfico | Decisión metodológica: UML no tiene notación para interfaces condicionales |

### 5.2 Diagrama de despliegue

| Elemento UML | Uso en el modelo | Evaluación |
| --- | --- | --- |
| Device | PC, impresora y lector | Conforme |
| Execution Environment | Windows 10, PostgreSQL local y PostgreSQL gestionado | Conforme |
| Nodos anidados | Windows dentro de la PC y PostgreSQL local dentro de Windows | Conforme |
| Artifact | La aplicación y la base de datos (esquema y datos) | Conforme |
| Python dentro del `.exe` | No se dibuja aparte | Simplificación aceptable |
| Communication Path | USB, internet y servicios web | Conforme |
| Dependency entre artefactos | La aplicación depende de la base local y de la de Supabase | Conforme; elegirla en lugar de un camino de comunicación fue una decisión metodológica |
| Nodos externos | Supabase y ARCA marcados por su nombre | Decisión metodológica |
| Ambos modos en un diagrama | Notas aclaratorias | Decisión metodológica: UML no tiene notación para configuraciones alternativas |
| Manifestación | Está en la tabla de la sección 4, no dibujada | Simplificación aceptable |
| Instalador y archivos pendientes | Fuera del diagrama | Decisión metodológica |

### 5.3 Balance

Nada está clasificado como Incorrecto. Hay un solo punto que requiere revisión: las flechas continuas del gráfico de componentes, que en UML deberían ser punteadas. Para una entrega como UML formal conviene redibujarlo con interfaces provistas y requeridas y con puertos.

**UML 2.5.1 establece que:**

- Un componente se define por sus interfaces provistas y requeridas y puede contener otros componentes.
- Device y Execution Environment son tipos de nodo, y los nodos pueden anidarse.
- Un artefacto se despliega en nodos y no es un nodo; un Communication Path une nodos.

**Como buena práctica de modelado** (no es regla de UML) se recomienda:

- Evitar dependencias circulares, como se hizo con Importación.
- Aislar lo que varía, como el analizador de archivos.
- No mezclar infraestructura con componentes.

## 6. Pendientes y cuestiones abiertas

- Qué pasa si una de las dos escrituras falla en modo nube, por ejemplo si no hay internet.
- Gestión del respaldo de la base local: hoy se escribe en ambas, pero la gestión del respaldo queda fuera del modelo.
- Archivos necesarios además del `.exe`: definidos en `%ProgramData%\SistemaIndumentaria` (`.env` que elige el modo local o nube, `certificados/` de ARCA y `logs/`) y migraciones de Alembic empaquetadas junto al ejecutable e invocadas por el instalador (`--inicializar-bd`).
- Modelo de la impresora térmica y su forma de comunicación con el sistema.
- Documento de casos de uso: aún no refleja la doble escritura como requisito especial en todos los casos.
- Redibujar el diagrama de componentes con la notación formal de UML, si se entrega como diagrama UML estricto.
