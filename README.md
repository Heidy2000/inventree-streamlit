# InvenTree · Streamlit

Réplica funcional y reducida de [InvenTree](https://github.com/inventree/InvenTree) (sistema de
inventarios de código abierto) construida en Python con **Streamlit** y **SQLAlchemy**, para evaluar
sus flujos antes de decidir una implementación en la empresa.

> **Estado: prototipo de evaluación.** Tiene persistencia real, validaciones y trazabilidad, pero no es
> un ERP listo para producción. Ver [Limitaciones](#limitaciones-y-riesgos).

## Atribución y licencia

Este proyecto se basa en el diseño funcional de **InvenTree** (© 2017 InvenTree Developers, licencia MIT).
No copia su código: la lógica se reimplementó en Python plano porque el original depende de Django,
Django REST Framework y React, que no se ejecutan dentro de Streamlit. Se conservaron, a propósito,
los nombres de entidades y los **valores numéricos de los códigos de estado** (estado de stock,
historial, órdenes) para facilitar una futura migración de datos. Ver [LICENSE](LICENSE) y
[docs/ANALISIS.md](docs/ANALISIS.md) (análisis del repositorio original y matriz de adaptación).

## Módulos implementados

| Módulo | Qué permite | Equivalente en InvenTree |
|---|---|---|
| **Inicio** | Partes bajo mínimo con «faltante neto» (descuenta lo pedido), requisiciones por aprobar, OC por recibir, últimos movimientos | Dashboard |
| **Partes** | Catálogo con IPN (referencia interna), revisión, unidad, mínimo, atributos (comprable, vendible, ensamble, componente, rastreable, virtual), búsqueda, BOM e historial | `part.Part`, `BomItem` |
| **Categorías** | Árbol de categorías, categorías estructurales, ubicación por defecto | `part.PartCategory` |
| **Ubicaciones** | Bodegas jerárquicas, estructurales y externas | `stock.StockLocation` |
| **Existencias** | Alta manual, lotes, seriales, vencimiento, costo, estados de calidad; mover (total o parcial), entrada, salida, conteo físico, dividir, cambiar estado, serializar; exportar CSV | `stock.StockItem` |
| **Trazabilidad** | Búsqueda por serial o lote; ítems padre/hijo; origen (OC, construcción, requisición) y destino (cliente, consumo); historial completo | `StockItemTracking` |
| **Requisiciones** ⭐ | Un área solicita partes; borrador → envío → aprobación → conversión en OC | *No existe en InvenTree* |
| **Aprobaciones** ⭐ | Bandeja del aprobador; aprobar o rechazar (motivo obligatorio) | *No existe en InvenTree* |
| **Órdenes de compra** | Pendiente → Emitida → Completa / En espera / Cancelada; líneas por empaque de proveedor; recepción parcial que crea stock con lote/serial y costo unitario | `order.PurchaseOrder` |
| **Empresas** | Proveedores, clientes y fabricantes; partes de proveedor (SKU, MPN, empaque, costo, proveedor principal) | `company.Company`, `SupplierPart` |
| **Órdenes de venta** | Líneas, despacho desde stock FEFO/FIFO con división automática, cierre | `order.SalesOrder` (simplificado) |
| **Fabricación** | Órdenes de construcción: requerimiento vs. disponible, consumo de componentes y alta de producto terminado (con seriales) | `build.Build` (simplificado) |
| **Administración** | Usuarios, roles, carga de datos de ejemplo, estado de la base de datos | `users` (simplificado) |

⭐ = funcionalidad propia de esta versión.

### Requisiciones (funcionalidad propia)

InvenTree **no** tiene requisiciones: solo órdenes de compra directas. Aquí se agregó el flujo:

1. Un usuario (rol *Solicitante* o superior) crea la requisición en **borrador**, indicando área,
   justificación, fecha requerida y líneas (parte y cantidad en la unidad de la parte).
2. La **envía a aprobación**. Desde ese momento no se puede editar.
3. Un **Aprobador** o **Administrador** la aprueba o la rechaza en **Aprobaciones**. Se registra quién y cuándo;
   el rechazo exige motivo. **Nadie puede aprobar su propia requisición** (segregación de funciones), ni siquiera
   un administrador.
4. Un *Operador* convierte la requisición aprobada en **órdenes de compra Pendientes, una por proveedor**.
   La cantidad se convierte a empaques del proveedor redondeando hacia arriba (250 und con caja x100 → 3 cajas).
5. Cada línea de OC queda enlazada a su línea de requisición: desde la OC y desde el ítem de stock recibido se
   ve la requisición de origen.

### Roles

| Rol | Consultar | Crear requisiciones | Operar inventario, compras, ventas y fabricación | Aprobar | Administrar usuarios |
|---|---|---|---|---|---|
| Administrador | ✔ | ✔ | ✔ | ✔ | ✔ |
| Aprobador | ✔ | ✔ | ✔ | ✔ | |
| Operador | ✔ | ✔ | ✔ | | |
| Solicitante | ✔ (solo sus requisiciones) | ✔ | | | |
| Lector | ✔ | | | | |

Los permisos se validan en la **capa de servicios**, no solo ocultando botones.

## Pendiente (no implementado)

- Variantes y plantillas de partes, parámetros, partes relacionadas, imágenes y adjuntos.
- Conversión de unidades (InvenTree usa `pint`) y unidades personalizadas; aquí la unidad es una lista fija.
- Escalas de precio por cantidad, múltiples monedas y conversión de divisas; cálculo automático de costos.
- Fusión de existencias, instalación de ítems en ensambles, conversión a variante, pruebas de calidad por ítem.
- Ventas: asignación previa de stock, envíos múltiples, devoluciones (*Return Orders*) y órdenes de traslado.
- Fabricación: sustitutos en la BOM, asignación previa, rechazo de producto, BOM multinivel en una sola orden.
- Reportes PDF y etiquetas, códigos de barras/escáner, importación masiva CSV/XLSX.
- API REST, webhooks, plugins, notificaciones por correo, SSO y doble factor.
- Migraciones de esquema (Alembic). Hoy las tablas se crean al arrancar; **cambiar un modelo con datos reales
  requerirá migraciones**.

## Arquitectura

```
app.py                      Navegación, sesión de BD por ejecución, login
inventree_st/
  models.py                 Tablas (SQLAlchemy 2.0)
  status.py                 Códigos de estado (mismos valores que InvenTree) y roles
  db.py                     URL de BD (st.secrets → DATABASE_URL → SQLite), motor y transacciones
  services/                 Reglas de negocio SIN Streamlit (reutilizables desde una API futura)
    parts.py stock.py companies.py purchasing.py requisitions.py sales.py build.py users.py
  ui/                       Pantallas Streamlit (solo presentación)
  seed.py                   Datos de ejemplo
tests/                      Pruebas de la capa de servicios (pytest)
docs/ANALISIS.md            Análisis del InvenTree original y matriz de adaptación
```

Decisiones clave:

- **Streamlit re-ejecuta todo el script en cada clic.** Por eso cada acción es una función de servicio que se
  ejecuta en una transacción: si una regla falla, se revierte todo y se muestra el error. El motor de base de
  datos se crea una sola vez por proceso (`st.cache_resource`).
- **Los ítems que llegan a cero no se borran**: se conservan para no romper la trazabilidad.
- **Recepción por encima de lo pedido se bloquea por defecto** (InvenTree la permite). Se puede autorizar
  marcando la casilla correspondiente.

## Ejecutar en local

Requisitos: Python 3.10 o superior.

```bash
git clone https://github.com/Heidy2000/inventree-streamlit.git
cd inventree-streamlit
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

La primera vez pedirá crear el usuario administrador. Luego, en **Administración → Datos**, puedes cargar los
datos de ejemplo (y, opcionalmente, usuarios de demostración `aprobador`, `operador`, `solicitante`, `lector`
con contraseña `demo12345`).

Sin configuración adicional se usa SQLite en `data/inventree.db`.

## Persistencia: por qué se necesita Postgres

Streamlit Community Cloud **no tiene disco persistente**: cada reinicio, redespliegue o periodo de inactividad
borra los archivos locales. Si la app usa SQLite allí, **todos los datos se pierden**. Por eso la aplicación lee
la URL de una base Postgres desde `st.secrets` y solo usa SQLite como respaldo local (la barra lateral avisa
cuando está en SQLite).

Opciones gratuitas probadas para este uso: **Neon** o **Supabase** (ambas Postgres administrado).

## Despliegue en Streamlit Community Cloud (paso a paso)

**1. Crear la base de datos (Neon, ejemplo)**

1. Entra a <https://neon.tech> e inicia sesión (puedes usar tu cuenta de GitHub).
2. *Create project* → nombre `inventree` → región más cercana (p. ej. `AWS us-east-1`).
3. En *Connection details* copia la cadena de conexión, del tipo
   `postgresql://usuario:clave@ep-xxxx.us-east-1.aws.neon.tech/neondb?sslmode=require`.

Con Supabase: *New project* → *Project Settings → Database → Connection string → URI*. Usa la del
**Session pooler** (puerto 5432) y reemplaza `[YOUR-PASSWORD]` por la clave del proyecto.

**2. Desplegar la app**

1. Entra a <https://share.streamlit.io> con tu cuenta de GitHub y autoriza el acceso al repositorio.
2. *Create app* → *Deploy a public app from GitHub* → repositorio `Heidy2000/inventree-streamlit`,
   rama `main`, archivo `app.py`.
3. En *Advanced settings* elige Python 3.12 y pega en **Secrets**:

   ```toml
   [database]
   url = "postgresql://usuario:clave@ep-xxxx.us-east-1.aws.neon.tech/neondb?sslmode=require"

   [auth]
   admin_username = "admin"
   admin_password = "una-clave-larga-y-privada"
   ```

4. *Deploy*. Al primer arranque se crean las tablas y el administrador definido en `[auth]`.
5. Ingresa, ve a **Administración → Datos** y carga los datos de ejemplo si quieres explorar con información.

> Define siempre `[auth]` en una app pública: si no, el primer visitante podría crear el administrador.
> Si el repositorio es privado, Streamlit Cloud pedirá permiso adicional para leerlo.

## Pruebas

```bash
pip install -r requirements-dev.txt
pytest                                   # SQLite en memoria
TEST_DATABASE_URL="postgresql://usuario@host/base_de_pruebas" pytest   # contra Postgres (¡borra las tablas!)
```

Qué se ha verificado (30-nov-2026):

- **39 pruebas de servicios** pasan con SQLite y con PostgreSQL 16: árboles sin ciclos, unicidad de IPN y seriales,
  ubicaciones estructurales, todas las operaciones de stock con su historial, división y linaje, estados que
  afectan la disponibilidad, permisos por rol, ciclo y recepción de OC con conversión de empaques, flujo completo
  de requisiciones (incluida segregación de funciones), despacho FEFO/FIFO, BOM circular y construcción con
  consumo atómico.
- **Prueba en navegador** (Playwright) con SQLite y con PostgreSQL: los 14 módulos cargan sin errores y el flujo
  *solicitante crea requisición → aprobador aprueba → operador genera OC, la emite y recibe → trazabilidad del
  lote* funciona de punta a punta.
- **No probado**: el despliegue real en Streamlit Community Cloud con Neon/Supabase (requiere tus cuentas),
  concurrencia de varios usuarios simultáneos y volúmenes grandes de datos.

## Limitaciones y riesgos

- **Concurrencia**: dos usuarios que operan el mismo ítem al mismo tiempo no tienen bloqueo optimista; el último
  en guardar gana. Aceptable para evaluación, no para operación intensiva.
- **Rendimiento**: las tablas cargan todos los registros filtrados en cada interacción. Con decenas de miles de
  ítems habrá que paginar.
- **Seguridad**: autenticación propia básica (contraseñas con PBKDF2), sin bloqueo por intentos fallidos,
  sin doble factor ni auditoría de accesos.
- **Sin API**: otros sistemas no pueden integrarse. La capa de servicios está separada para poder exponerla
  luego con FastAPI.
- Para una operación productiva conviene comparar también con desplegar el InvenTree original (Docker),
  que ya resuelve API, permisos finos, reportes y tareas en segundo plano.
