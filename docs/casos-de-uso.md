# Sistema de gestión para tienda de indumentaria: casos de uso

Análisis y modelado de casos de uso según el enfoque de Alistair Cockburn (*Writing Effective Use Cases*). Estado: borrador para revisión del analista. Los puntos marcados como *(supuesto)* no surgen de lo informado y están pendientes de confirmación.

## 1. Descripción y alcance

Sistema de gestión para una tienda minorista de indumentaria. Objetivos expresados:

- Controlar el stock, con base de datos preferentemente en la nube y opción de tenerla localmente.
- Importar los archivos con las colecciones que envían las marcas.
- Sumar stock a partir de los pedidos de mercadería y restarlo al vender.
- Emitir facturas legales de ARCA (Argentina) y boletas sin valor fiscal.
- Explorar el stock, consultar el valor de los productos y poder editarlo.

Contexto del comercio: responsable inscripto, vende a consumidor final, opera con una sola caja. Quedan fuera del MVP las ventas en cuotas con recargo (se habilitan con Gestionar promociones).

## 2. Actores

- **Vendedor** (actor principal). Abre y cierra la caja, realiza ventas y cambios, y consulta productos, stock y precios sin poder editar ningún dato.
- **Administrador** (rol que ocupa el dueño; actor principal). Generaliza al Vendedor: puede hacer todo lo que hace el Vendedor y además gestiona catálogo, stock, promociones, usuarios, anulaciones e informes.
- **ARCA** (actor de soporte). Autoriza las facturas y notas de crédito electrónicas. Interviene solo en comprobantes fiscales, no en tickets no fiscales.
- **Interesados fuera de escena:** cliente consumidor final; marcas y proveedores; contador (a confirmar).
- **Descartados como actor:** medios de pago (se registran manualmente, sin integración), base de datos y procesos automáticos.

## 3. Reglas de negocio confirmadas

**Catálogo y productos**

- La colección del proveedor carga solo productos: código, nombre, categoría, precio de compra, precio de venta y talle. No carga cantidades.
- El código es único por producto y talle; cada código es una unidad de stock. La reimportación identifica productos solo por código.
- Al reimportar, los productos existentes se actualizan, los nuevos se crean y los precios se aplican automáticamente.
- Se pueden dar de alta productos manualmente, modificar todos sus datos y darlos de baja. La baja desactiva el producto, conserva su historial y pone su stock en cero.

**Stock**

- El stock inicial se carga manualmente como variante del ajuste manual, hecho por el Administrador.
- La boleta de pedido a fábrica se carga cuando llega la mercadería y el stock suma en ese momento.
- Si la boleta trae un código inexistente, el producto se da de alta en el momento, cargando manualmente los datos que la boleta no trae.
- Habrá ajustes manuales de stock después de la puesta en marcha, solo por el Administrador.
- No se puede vender un producto con stock 0. Si quien intenta venderlo es Administrador, el sistema ofrece ajustar el stock; si es Vendedor, ve solo el bloqueo.

**Caja y pagos**

- Hay una sola caja, con apertura, cierre y arqueo por medio de pago.
- Medios de pago: efectivo, débito, crédito en 1 pago, crédito en 2, 3, 4 y 6 cuotas, QR y transferencia bancaria. Una venta puede pagarse con más de un medio.
- El Administrador define las promociones (medio de pago, cuotas, recargo, fecha límite opcional) y puede desactivarlas a mano. El Vendedor elige la que corresponde. El recargo forma parte del total facturado.

**Comprobantes**

- En cada venta se elige entre factura y ticket no fiscal. Como responsable inscripto que vende a consumidor final, las facturas son tipo B.
- Si ARCA falla al facturar una venta, se puede reintentar o emitir un ticket no fiscal.

**Cambios**

- Los cambios son por saldo a favor, que debe resolverse en el momento en una venta inmediata y no se puede usar más adelante.
- No se acepta cambiar por una prenda más barata (el cliente puede llevar otro producto para que no quede saldo) y no hay devoluciones de efectivo.
- El saldo a favor es el valor actual de la prenda devuelta. Si la venta original fue facturada, la nota de crédito se emite solo por esa prenda y por el valor de la venta original.
- Si hubo factura, el cliente la trae y se busca la venta en el historial; si hubo boleta no fiscal, se usa esa boleta. Las prendas anteriores al sistema no tienen venta registrada: el sistema solo suma el stock y los precios se buscan en el historial analógico.
- El Vendedor puede hacer cambios sin autorización y la prenda devuelta vuelve al stock.

**Anulaciones**

- Solo el Administrador anula ventas, con caja abierta. Se pueden anular ventas de jornadas cerradas: se refleja como negativo en la jornada actual. No se devuelve efectivo.

**Informes y roles**

- El Administrador necesita informes de ventas por jornada de caja, semanales y mensuales, con total, medio de pago, fecha y hora, mostrando todos los movimientos.
- El Administrador gestiona los usuarios; los usuarios se desactivan, no se eliminan.

## 4. Requisitos especiales (no son casos de uso)

- Base de datos en la nube o local, como modos alternativos de uso.
- Conexión a internet para facturar con ARCA, en ambos modos.
- Comprobantes fiscales tipo B (factura y nota de crédito).
- En modo nube la aplicación lee de Supabase y escribe en las dos bases (Supabase y local); la local queda como respaldo.

## 5. Modelo de casos de uso

| Prioridad | Caso de uso | Actor principal |
| --- | --- | --- |
| Nivel 1 | Importar colección | Administrador |
| Nivel 1 | Ajustar stock (incluye carga inicial) | Administrador |
| Nivel 1 | Consultar productos, stock y precios | Vendedor |
| Nivel 1 | Abrir caja | Vendedor |
| Nivel 1 | Realizar una venta | Vendedor |
| Nivel 1 | Realizar un cambio | Vendedor |
| Nivel 1 | Cerrar caja | Vendedor |
| Nivel 2 | Registrar recepción de mercadería | Administrador |
| Nivel 2 | Gestionar productos | Administrador |
| Nivel 2 | Anular una venta | Administrador |
| Nivel 2 | Consultar informes de ventas | Administrador |
| Nivel 2 | Gestionar promociones (habilita cuotas) | Administrador |
| Nivel 2 | Gestionar usuarios | Administrador |

El Administrador también puede iniciar los casos del Vendedor, por la generalización de actores.

**Relaciones**

- Realizar una venta y Realizar un cambio incluyen la subfunción Registrar pago.
- Realizar una venta, Realizar un cambio y Anular una venta incluyen la subfunción Emitir comprobante fiscal ante ARCA.
- No se usa la relación extend de UML. Los desvíos (stock 0 en la venta, alta de producto en la recepción) son extensiones textuales de Cockburn que referencian a otros casos.

**Decisiones de estructuración**

- Gestionar productos reúne alta, modificación y desactivación en un único objetivo (mantener el catálogo); no se aplica el esquema CRUD automático. La importación queda aparte por su disparador (un archivo), su volumen y su resumen de resultados.
- Gestionar usuarios y Gestionar promociones siguen el mismo criterio: un caso por tema.
- Abrir caja y Cerrar caja son casos separados: entre ambos transcurre toda la jornada.
- El cambio y la anulación son casos independientes de la venta (disparador, actor y garantías propias). Lo compartido se resuelve con subfunciones.
- Recepción de mercadería y Ajuste de stock se separan: la primera parte de un documento externo, el segundo de una diferencia detectada.
- Los informes por jornada, semana y mes son variantes de un único caso.
- No son casos de uso: elegir nube o local, cargar el stock inicial como tarea aparte, iniciar sesión (se trata como precondición) ni actualizar el stock (paso compartido).

## 6. Especificaciones Fully Dressed

### 6.1 Realizar una venta

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Vendedor (también el Administrador). **Actor de soporte:** ARCA, solo si la venta se factura.

**Interesados e intereses**

- Vendedor: registrar la venta sin errores y entregar el comprobante correcto.
- Administrador: stock, caja e informes que reflejen lo realmente vendido.
- Cliente: recibir el comprobante elegido, con el pago registrado correctamente.
- ARCA: recibir solo comprobantes válidos.

**Precondiciones:** usuario autenticado; caja abierta *(supuesto)*; productos activos en el catálogo; para facturar, conexión con ARCA.

**Garantías mínimas:** si la venta no se completa, no se descuenta stock, no se registra pago y no queda una venta a medias. No existe una factura emitida sin su venta registrada *(a validar)*.

**Garantías de éxito:** la venta queda registrada con productos, total, medios de pago y comprobante; el stock de cada código se descuenta; la venta queda asociada a la jornada de caja actual; se emitió el comprobante elegido (factura B con CAE o ticket no fiscal).

**Disparador:** un cliente decide comprar.

**Escenario principal de éxito**

1. El Vendedor inicia una venta.
2. El Vendedor agrega un producto por su código. El sistema muestra talle y precio actual, verifica que haya stock y lo suma (se repite por cada producto).
3. El sistema calcula el total.
4. El Vendedor elige el comprobante: factura o ticket no fiscal.
5. El Vendedor registra el pago con uno o más medios (incluye Registrar pago).
6. El sistema verifica que los pagos cubran el total.
7. El sistema solicita la autorización de la factura B a ARCA y recibe el CAE (incluye Emitir comprobante fiscal ante ARCA).
8. El sistema registra la venta, descuenta el stock y la asocia a la jornada de caja.
9. El sistema emite el comprobante y el Vendedor lo entrega al cliente.

**Extensiones**

- 2a. El código no existe o el producto está desactivado: el sistema informa y no lo agrega.
- 2b. El producto tiene stock 0: el sistema lo bloquea. Si quien opera es Administrador, ofrece ajustar el stock (caso Ajustar stock) y al terminar vuelve al paso 2. Si es Vendedor, solo ve el bloqueo.
- 2c. El Vendedor cancela antes de confirmar *(supuesto)*: se descarta la venta sin registrar nada.
- 4a. El cliente elige ticket no fiscal: se omite el paso 7 y en el paso 9 se emite el ticket.
- 5a. El cliente paga con más de un medio: se registra cada medio con su importe hasta cubrir el total.
- 6a. Los pagos no cubren el total: no se confirma la venta; el Vendedor ajusta los pagos o cancela.
- 7a. ARCA no responde o rechaza la factura: el sistema informa y ofrece reintentar (vuelve al paso 7) o emitir un ticket no fiscal (continúa como 4a). Si no se elige ninguna, la venta no se confirma y no se registra nada.

**Requisitos especiales:** facturas tipo B; conexión con ARCA en modo nube y local; el stock se descuenta por código (producto y talle).

**Variaciones de tecnología y datos:** medios de pago (efectivo, débito, crédito en 1 pago, QR, transferencia); crédito en cuotas 2, 3, 4 y 6 con promoción y recargo incluido en el total facturado (fuera del MVP); comprobante factura B o ticket no fiscal.

**Frecuencia:** alta, varias veces por jornada *(estimación)*.

**Cuestiones abiertas:** identificación del consumidor final sobre el monto exigido por ARCA; descuentos o cambios de precio en la venta; vuelto en efectivo; venta con stock insuficiente pero no cero; orden entre cobro y emisión de la factura; formato de entrega del comprobante (impreso o digital); si se deja registro de un intento de facturar fallido.

### 6.2 Realizar un cambio

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Vendedor (también el Administrador). **Actor de soporte:** ARCA, si la venta original fue facturada o la nueva venta se factura.

**Interesados e intereses**

- Cliente: llevarse otra prenda con su saldo y recibir comprobantes correctos.
- Dueño: stock y caja coherentes, sin errores fiscales.
- ARCA: notas de crédito vinculadas a la factura correcta.

**Precondiciones:** usuario autenticado; caja abierta *(supuesto)*; el cliente presenta el comprobante de la venta original (factura o boleta), salvo prendas anteriores al sistema.

**Garantías mínimas:** si el cambio no se completa, no se modifica el stock y no queda saldo pendiente, porque el saldo no se conserva. Ver cuestión abierta sobre la atomicidad fiscal.

**Garantías de éxito:** la prenda devuelta vuelve al stock; si la venta original fue facturada, se emitió una nota de crédito solo por esa prenda y por el valor de la venta original; se registró la nueva venta usando el saldo a favor (valor actual de la prenda devuelta) como medio de pago; el total de la nueva compra cubre el saldo y la diferencia se pagó con los medios habituales; el stock de las prendas nuevas se descontó y todo quedó en la jornada de caja actual.

**Disparador:** el cliente quiere cambiar una prenda.

**Escenario principal de éxito**

1. El Vendedor inicia el cambio.
2. El Vendedor busca la venta original con el comprobante que trae el cliente.
3. El sistema muestra la venta y sus prendas.
4. El Vendedor selecciona la prenda a devolver.
5. El sistema calcula el saldo a favor (precio actual de la prenda).
6. El Vendedor agrega las prendas nuevas (se verifica el stock, igual que en la venta).
7. El sistema calcula el total y verifica que cubra el saldo.
8. El Vendedor elige el comprobante de la nueva venta: factura o ticket no fiscal.
9. Si hay diferencia, el Vendedor registra su pago; el saldo se aplica como medio de pago (incluye Registrar pago).
10. Si la venta original fue facturada, el sistema emite la nota de crédito B por la prenda (incluye Emitir comprobante fiscal ante ARCA).
11. Si la nueva venta es facturada, el sistema emite la factura B (incluye Emitir comprobante fiscal ante ARCA).
12. El sistema suma la prenda devuelta, descuenta las nuevas y asocia todo a la jornada.
13. El Vendedor entrega los comprobantes al cliente.

**Extensiones**

- 2a. La venta no se encuentra: el sistema informa; el Vendedor corrige la búsqueda o cancela.
- 2b. La venta original fue con boleta no fiscal: no corresponde nota de crédito (se omite el paso 10).
- 2c. Prenda anterior al sistema, sin comprobante: no hay venta ni nota de crédito; el sistema solo suma el stock de la prenda devuelta y los precios se consultan en el historial analógico. Continúa en el paso 6.
- 6a. Una prenda nueva no tiene stock: se bloquea, como en la venta.
- 7a. El total no cubre el saldo: no se admite el cambio; el Vendedor agrega otro producto o cancela. No hay reintegro en efectivo.
- 10a. ARCA falla al emitir la nota de crédito: solo se puede reintentar, porque un ticket no fiscal no reemplaza una nota de crédito *(supuesto)*; si no se logra, el cambio no se concreta.
- 11a. ARCA falla al facturar la nueva venta: reintentar o emitir ticket no fiscal.
- \*a. El Vendedor cancela antes de confirmar: no se registra nada.

**Requisitos especiales:** comprobantes B; sin devolución de efectivo; el saldo se usa solo en el acto.

**Frecuencia:** media-alta *(estimación)*.

**Cuestiones abiertas:** atomicidad fiscal (la nota de crédito ya emitida no se puede deshacer si después falla o se cancela la nueva venta); plazo máximo para cambiar; evitar un segundo cambio de la misma prenda; saldo de prendas anteriores al sistema (precio actual o valor histórico, y quién lo ingresa); prenda de un producto desactivado; orden de emisión entre la nota de crédito y la nueva factura; si la nota de crédito incluye el recargo por cuotas (al habilitarlas).

### 6.3 Abrir caja

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Vendedor (también el Administrador).

**Interesados e intereses:** dueño, para controlar la jornada; vendedor, para poder empezar a vender.

**Precondiciones:** usuario autenticado; no hay una caja abierta (hay una sola caja).

**Garantías mínimas:** si falla, no queda una caja abierta a medias.

**Garantías de éxito:** hay una jornada abierta con fecha, hora, usuario y monto inicial *(supuesto)*, y las ventas quedan habilitadas.

**Disparador:** el comercio comienza a operar.

**Escenario principal**

1. El usuario inicia la apertura.
2. El sistema verifica que no haya una caja abierta.
3. El usuario ingresa el monto inicial en efectivo *(supuesto)*.
4. El sistema registra la apertura y habilita las ventas.

**Extensiones:** 2a. Ya hay una caja abierta: el sistema informa y no abre otra. 3a. No se ingresa monto inicial (a definir).

**Frecuencia:** una vez por jornada. **Cuestiones abiertas:** si hay monto inicial; qué pasa si la jornada anterior quedó sin cerrar.

### 6.4 Cerrar caja

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Vendedor (también el Administrador).

**Interesados e intereses:** dueño, para un arqueo confiable; vendedor, para cerrar sin diferencias inexplicadas.

**Precondiciones:** usuario autenticado; caja abierta.

**Garantías mínimas:** si no se completa, la caja sigue abierta y no se pierde ningún movimiento.

**Garantías de éxito:** la jornada queda cerrada con el arqueo por medio de pago registrado (esperado, contado y diferencia); no se admiten ventas hasta una nueva apertura; el informe de la jornada queda disponible.

**Disparador:** termina la jornada.

**Escenario principal**

1. El usuario inicia el cierre.
2. El sistema calcula, por medio de pago, el total esperado de la jornada (ventas y cambios; el tratamiento de las anulaciones en efectivo está pendiente de definición).
3. El usuario ingresa lo contado por cada medio de pago.
4. El sistema muestra las diferencias.
5. El usuario confirma el cierre.
6. El sistema cierra la jornada y registra el arqueo.

**Extensiones:** 1a. Hay una venta o cambio en curso: no se puede cerrar hasta terminarla o cancelarla *(supuesto)*. 4a. Hay diferencias (a definir si se permite cerrar y si se exige un motivo).

**Frecuencia:** una vez por jornada. **Cuestiones abiertas:** impacto de las anulaciones en efectivo en el arqueo (la lectura vigente es que el arqueo espera el efectivo de la venta anulada); cierre con diferencias; contra qué se cuenta lo que no es efectivo.

### 6.5 Consultar productos, stock y precios

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Vendedor (también el Administrador).

**Interesados e intereses:** cliente, para conocer precio y disponibilidad; vendedor, para responder rápido; dueño, para explorar el valor del stock.

**Precondiciones:** usuario autenticado. **Garantías mínimas:** no se modifica ningún dato (solo lectura). **Garantías de éxito:** el usuario obtiene precio, talle y stock de los productos buscados.

**Disparador:** un cliente o el usuario necesita saber un precio o la disponibilidad.

**Escenario principal**

1. El usuario ingresa un criterio de búsqueda (código, nombre o categoría).
2. El sistema muestra las coincidencias con código, nombre, categoría, talle, precio de venta y stock.
3. El usuario refina la búsqueda o explora otros productos.

**Extensiones:** 2a. Sin resultados: el sistema lo informa. 2b. Productos desactivados (a definir si se muestran).

**Requisitos especiales:** el Vendedor no puede editar nada desde aquí; la edición se hace en Gestionar productos. **Frecuencia:** alta. **Cuestiones abiertas:** si el Vendedor ve el precio de compra; si se muestran productos desactivados; otros criterios de búsqueda.

### 6.6 Importar colección

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para tener catálogo y precios al día sin carga manual; vendedor, para vender con precios correctos.

**Precondiciones:** usuario autenticado como Administrador; tiene el archivo de la colección del proveedor.

**Garantías mínimas:** si el archivo es inválido, el catálogo no se modifica.

**Garantías de éxito:** los productos nuevos se crearon; los existentes se actualizaron por código, con precios de compra y de venta aplicados automáticamente; no se tocaron las cantidades de stock; el Administrador recibe un resumen.

**Disparador:** el proveedor entrega una colección nueva o una lista de precios actualizada.

**Escenario principal**

1. El Administrador selecciona el archivo.
2. El sistema lee el archivo y valida que tenga los datos esperados (código, nombre, categoría, precio de compra, precio de venta y talle).
3. Por cada fila, el sistema actualiza el producto si el código existe, o lo crea si no existe, con stock cero *(supuesto)*.
4. El sistema muestra el resumen: productos creados, actualizados y con error.

**Extensiones:** 2a. Formato inválido o datos faltantes: se rechaza el archivo sin modificar nada. 3a. Una fila inválida (a definir si se importa lo válido o se cancela todo). 3b. El código es de un producto desactivado (a definir si se reactiva).

**Requisitos especiales:** el código identifica de forma única producto y talle; los productos que no aparecen en el archivo no se tocan. **Frecuencia:** baja (una vez por colección). **Cuestiones abiertas:** formato del archivo (Excel, CSV u otro) y si es igual para todas las marcas; filas inválidas; reactivación; si la importación pisa precios editados a mano.

### 6.7 Gestionar productos

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para un catálogo correcto; vendedor, para productos y precios confiables.

**Precondiciones:** usuario autenticado como Administrador.

**Garantías mínimas:** una operación cancelada o inválida no altera ningún dato.

**Garantías de éxito:** el catálogo refleja la operación. En una desactivación, el producto deja de estar disponible para la venta, su stock pasa a cero y se conserva su historial.

**Disparador:** el Administrador necesita crear un producto, corregir sus datos o retirarlo.

**Escenario principal (parte común)**

1. El Administrador elige gestionar productos.
2. El sistema muestra el catálogo y las operaciones disponibles: alta, modificación o desactivación.
3. El Administrador elige una operación y sigue su variante.

**Variante A, alta:** (A1) ingresa código, nombre, categoría, talle, precio de compra y precio de venta; (A2) el sistema valida que el código sea único y registra el producto con stock cero *(supuesto)*.

**Variante B, modificación (incluye el precio):** (B1) selecciona el producto y edita sus datos; (B2) el sistema valida y guarda; el nuevo precio rige para las ventas futuras *(supuesto)*.

**Variante C, desactivación:** (C1) selecciona el producto y confirma; (C2) el sistema lo desactiva, pone su stock en cero y conserva el historial.

**Extensiones:** A2a. El código ya existe: se rechaza. A2b / B2a. Faltan datos obligatorios o son inválidos: el sistema lo informa. C1a. El Administrador no confirma: no se cambia nada.

**Frecuencia:** baja a media *(estimación)*.

**Cuestiones abiertas:** reactivación de productos desactivados; si el código se puede modificar; si se guarda historial de precios; si la desactivación registra un movimiento de stock para trazabilidad.

### 6.8 Registrar recepción de mercadería

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para tener el stock real y un respaldo de lo recibido; vendedor, para poder vender lo que llegó.

**Precondiciones:** usuario autenticado como Administrador; tiene la boleta del pedido a fábrica con la mercadería ya recibida.

**Garantías mínimas:** si no se completa, no se suma stock parcial *(supuesto)*.

**Garantías de éxito:** el stock de cada código aumentó según las cantidades de la boleta y la recepción quedó registrada con fecha y usuario.

**Disparador:** llega la mercadería del proveedor.

**Escenario principal**

1. El Administrador inicia la recepción.
2. Ingresa los datos de la boleta (marca o proveedor, número y fecha) *(supuesto)*.
3. Por cada ítem, ingresa código y cantidad.
4. El sistema identifica el producto y lo muestra.
5. El Administrador confirma la recepción.
6. El sistema suma el stock y registra la recepción.

**Extensiones**

- 4a. El código no existe en el catálogo: el sistema permite darlo de alta en el momento, pidiendo manualmente los datos que la boleta no trae (nombre, categoría, talle, precio de venta), como en el alta de Gestionar productos. Luego continúa en el paso 4.
- 4b. El producto está desactivado (a definir).
- 5a. El Administrador cancela: no se suma nada.

**Frecuencia:** periódica, por entrega *(estimación)*.

**Cuestiones abiertas:** datos que se registran de la boleta; producto desactivado en la boleta; control para no cargar dos veces la misma boleta; si actualiza el precio de compra del producto; corrección de una recepción mal cargada (hoy sería con Ajustar stock). Si al implementar el alta se repite casi entera respecto de Gestionar productos, conviene extraerla como subfunción.

### 6.9 Ajustar stock

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para un stock fiel a la realidad; vendedor, para una disponibilidad correcta al vender.

**Precondiciones:** usuario autenticado como Administrador.

**Garantías mínimas:** sin confirmación no se modifica el stock.

**Garantías de éxito:** el stock del código queda en la cantidad indicada y el ajuste queda registrado con fecha, usuario y motivo *(supuesto)*.

**Disparador:** el Administrador detecta una diferencia de stock, o está cargando el stock inicial (variante de puesta en marcha).

**Escenario principal**

1. El Administrador inicia el ajuste.
2. Busca el producto por código.
3. El sistema muestra el stock actual.
4. El Administrador ingresa la nueva cantidad y el motivo.
5. El sistema actualiza el stock y registra el ajuste.

**Extensiones:** 2a. El código no existe: el sistema lo informa. 3a. Carga inicial: el stock actual es cero y el Administrador repite el ajuste por cada producto. 4a. La cantidad es inválida (negativa): se rechaza. \*a. Si se invocó desde una venta bloqueada por stock 0, al terminar se retoma la venta.

**Frecuencia:** baja, y alta durante la puesta en marcha.

**Cuestiones abiertas:** si se ingresa la cantidad final o la diferencia; si el motivo es obligatorio; si la carga inicial se hace solo producto por producto o también desde un archivo; ajuste de productos desactivados.

### 6.10 Anular una venta

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador. **Actor de soporte:** ARCA.

**Interesados e intereses:** dueño, para corregir errores sin desordenar la contabilidad; cliente; ARCA.

**Precondiciones:** usuario autenticado como Administrador; caja abierta; la venta existe y no está anulada.

**Garantías mínimas:** si no se completa, la venta sigue vigente y no se emite ninguna nota de crédito.

**Garantías de éxito:** la venta queda anulada y se conserva en el historial; si estaba facturada, se emitió la nota de crédito; el importe se refleja como negativo en la jornada actual, aunque la venta sea de una jornada cerrada; no se devuelve efectivo; el stock se repone *(supuesto)*.

**Disparador:** se detecta que una venta fue cargada por error.

**Escenario principal**

1. El Administrador inicia la anulación.
2. Busca la venta *(por comprobante o fecha, supuesto)*.
3. El sistema muestra su detalle.
4. El Administrador confirma la anulación.
5. Si la venta fue facturada, el sistema emite la nota de crédito B (incluye Emitir comprobante fiscal ante ARCA).
6. El sistema repone el stock, marca la venta como anulada y registra el negativo en la jornada actual, por medio de pago.

**Extensiones:** 2a. La venta no se encuentra: se informa. 3a. La venta ya está anulada: no se permite. 5a. ARCA falla: solo se puede reintentar; si no se logra, la venta no se anula *(supuesto)*. \*a. El Administrador no confirma: no se cambia nada.

**Frecuencia:** baja *(estimación)*.

**Cuestiones abiertas:** impacto en el arqueo de una anulación en efectivo; si el stock vuelve siempre al inventario; si se pide un motivo; si se puede anular una venta que ya tuvo un cambio.

### 6.11 Gestionar promociones (fuera del MVP)

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para aplicar el recargo correcto según la promoción bancaria vigente; vendedor, para elegir la promoción al cobrar.

**Precondiciones:** usuario autenticado como Administrador.

**Garantías mínimas:** una operación cancelada o inválida no altera las promociones.

**Garantías de éxito:** la promoción queda definida (medio de pago, cantidad de cuotas, recargo y, opcionalmente, fecha límite). Las promociones vencidas o desactivadas no se ofrecen en la venta, y las ventas ya registradas no cambian.

**Disparador:** cambia una promoción bancaria.

**Escenario principal**

1. El Administrador elige gestionar promociones.
2. El sistema lista las promociones.
3. El Administrador crea una promoción: medio de pago, cuotas (2, 3, 4 o 6), recargo y fecha límite opcional.
4. El sistema valida y la registra como activa.

**Variantes:** modificar una promoción existente, o desactivarla a mano antes de su fecha límite.

**Extensiones:** 3a. La fecha límite ya pasó o los datos son inválidos: se rechaza. 3b. Ya existe una promoción activa igual (a definir).

**Frecuencia:** baja.

**Cuestiones abiertas:** si las promociones son solo recargos por cuotas o también hay descuentos; si puede haber más de una vigente para las mismas cuotas; si se pueden eliminar o solo desactivar.

### 6.12 Consultar informes de ventas

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para controlar el negocio.

**Precondiciones:** usuario autenticado como Administrador. **Garantías mínimas:** solo lectura.

**Garantías de éxito:** el Administrador ve el informe del período elegido (jornada de caja, semana o mes) con cada movimiento (ventas, cambios, notas de crédito y anulaciones), mostrando total, medio de pago, fecha y hora.

**Disparador:** el Administrador quiere saber cómo se vendió.

**Escenario principal**

1. El Administrador elige el tipo de período: jornada, semanal o mensual.
2. Indica cuál (jornada, semana o mes).
3. El sistema genera el informe con los movimientos y los totales por medio de pago.
4. El Administrador lo consulta.

**Extensiones:** 3a. Sin movimientos en el período: se informa. 3b. Jornada aún abierta: el informe es parcial *(supuesto)*.

**Frecuencia:** media *(estimación)*.

**Cuestiones abiertas:** cómo se muestran las ventas con varios medios de pago; si hay que exportar o imprimir; si hay otros filtros además del período.

### 6.13 Gestionar usuarios

**Alcance:** sistema de gestión de la tienda. **Nivel:** objetivo de usuario. **Actor principal:** Administrador.

**Interesados e intereses:** dueño, para controlar quién accede y con qué permisos.

**Precondiciones:** usuario autenticado como Administrador.

**Garantías mínimas:** una operación cancelada o inválida no altera los usuarios.

**Garantías de éxito:** el usuario queda creado con su rol (Vendedor o Administrador), modificado o desactivado. Un usuario desactivado no puede ingresar y su historial se conserva.

**Disparador:** hay que sumar, cambiar o dar de baja a una persona.

**Escenario principal**

1. El Administrador elige gestionar usuarios.
2. El sistema lista los usuarios.
3. El Administrador elige una operación (alta, modificación de rol o datos, o desactivación) y completa sus datos.
4. El sistema valida y aplica el cambio.

**Extensiones:** 3a. El identificador de acceso ya existe: se rechaza. 3b. Se intenta desactivar al último Administrador activo: no se permite *(supuesto, por seguridad)*.

**Frecuencia:** muy baja.

**Cuestiones abiertas:** reactivación de usuarios; alta del primer Administrador al instalar; recupero o cambio de credenciales; desactivar a un usuario con la caja abierta.

### 6.14 Subfunciones

**Registrar pago** (incluida por Realizar una venta y Realizar un cambio). Entrada: total a cubrir (en un cambio, el total menos el saldo a favor).

1. El Vendedor registra un medio de pago y su importe.
2. El sistema suma lo cobrado.
3. Se repite hasta cubrir el total.
4. El sistema verifica que la suma sea correcta.

Extensiones: pagos que superan el total (a definir si hay vuelto en efectivo); el saldo a favor solo está disponible como medio en un cambio; el crédito en cuotas requiere una promoción (fuera del MVP). Medios: efectivo, débito, crédito en 1 pago, QR y transferencia. Es la subfunción más borderline: si resulta casi idéntica a un paso de la venta, conviene reabsorberla.

**Emitir comprobante fiscal ante ARCA** (incluida por Realizar una venta, Realizar un cambio y Anular una venta). Entrada: datos de la venta o de la nota de crédito.

1. El sistema arma el comprobante (factura B o nota de crédito B, a consumidor final).
2. Lo envía a ARCA.
3. ARCA autoriza y devuelve el CAE.
4. El sistema asocia el CAE y el número al comprobante.

Garantía: nunca se registra un comprobante como emitido sin su CAE. Extensiones: ARCA no responde o rechaza: se informa al caso que la incluye, que decide cómo continuar (venta y nueva factura del cambio: reintentar o ticket no fiscal; notas de crédito: reintentar); datos inválidos.

## 7. Cuestiones abiertas consolidadas (por impacto)

1. **Atomicidad del cambio frente a fallas de ARCA.** Si la nota de crédito ya se emitió y después falla la nueva factura o se cancela el cambio, la nota de crédito no se puede deshacer. Hay que fijar una regla (por ejemplo, emitir la nota de crédito recién al final, o no permitir cancelar una vez emitida). A validar con el contador.
2. **Arqueo con anulaciones en efectivo.** Como no se devuelve efectivo y la anulación se refleja como negativo en la jornada actual, falta definir cómo la trata el arqueo. La lectura vigente es que el arqueo espera el efectivo de la venta anulada y el negativo solo se refleja en el informe.
3. **Falla de la nota de crédito** en cambio y anulación: se asumió que solo se puede reintentar.
4. **Productos desactivados:** reactivación (también de usuarios), recepción, importación y cambio con una prenda de un producto desactivado.
5. **Importación:** formato del archivo, filas inválidas y si se pisan precios editados a mano.
6. **Venta:** descuentos, vuelto en efectivo, stock parcial, orden entre cobro y emisión de factura, y entrega del comprobante.
7. **Cambio:** plazo máximo, segundo cambio de la misma prenda y saldo de prendas anteriores al sistema.
8. **Identificación del consumidor final** sobre el monto exigido por ARCA, a validar con el contador.
9. **Migración de la base entre nube y local** y rol del contador como interesado.

## 8. Trazabilidad con la descripción original

| Requerimiento | Cobertura |
| --- | --- |
| Control de stock | Ajustar stock, Registrar recepción, descuento en Realizar una venta y reingreso en Realizar un cambio |
| Base en la nube con opción local | Requisito especial (no es caso de uso) |
| Importar colecciones de las marcas | Importar colección |
| Sumar stock por pedidos | Registrar recepción de mercadería |
| Restar stock por ventas | Realizar una venta |
| Facturas legales de ARCA | Subfunción Emitir comprobante fiscal ante ARCA |
| Boletas sin valor fiscal | Variante de Realizar una venta (extensión 4a) |
| Explorar stock y consultar valores | Consultar productos, stock y precios |
| Editar el valor de los productos | Gestionar productos (modificación) e Importar colección |

Los casos de caja, cambios, anulación, promociones, usuarios e informes no estaban en la descripción inicial; surgen de las respuestas del analista.

## 9. Supuestos sin confirmar

- Caja abierta como precondición para vender y cambiar (para anular sí está confirmado).
- Anular una venta repone el stock.
- Monto inicial al abrir caja.
- Stock inicial cero en productos nuevos (alta e importación).
- Motivo obligatorio en ajustes y anulaciones.
- Frecuencias de uso (son estimaciones).

## 10. Posibles huecos no incorporados al modelo

- Respaldo de datos (copia de seguridad) en modo local.
- Inicio de sesión y recupero de credenciales (tratados como precondición).
- Historial de movimientos de stock (quién y cuándo cambió una cantidad), más allá de los informes de ventas.
