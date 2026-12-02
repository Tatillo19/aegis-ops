# AegisOps — Plataforma de Operaciones Autónomas y Gobernanza Determinista para Agentes IA

AegisOps es una arquitectura empresarial de automatización operativa diseñada para resolver el principal obstáculo de los sistemas agénticos en producción: el riesgo de que un modelo de lenguaje (LLM) ejecute acciones críticas o financieras de forma no determinista, fuera de política o bajo manipulación (*prompt injection*).

El sistema desacopla el razonamiento probabilístico del LLM de la ejecución real sobre bases de datos transaccionales mediante un **Cortafuegos de Gobernanza Determinista (*Policy-as-Code*)**, recuperación semántica de normativas mediante **RAG (`pgvector`)**, aislamiento de capacidades con **Model Context Protocol (MCP v2)** y un flujo de supervisión **Human-in-the-Loop (HITL)** con trazabilidad completa de auditoría y costes.

---

## Tabla de Contenidos

1. [Problema que Resuelve y Principios de Diseño](#1-problema-que-resuelve-y-principios-de-diseño)
2. [Arquitectura del Sistema y Flujo de Ejecución](#2-arquitectura-del-sistema-y-flujo-de-ejecución)
3. [Stack Tecnológico](#3-stack-tecnológico)
4. [Especificación del Servidor MCP v2](#4-especificación-del-servidor-mcp-v2)
5. [Matriz de Gobernanza Determinista (Policy-as-Code)](#5-matriz-de-gobernanza-determinista-policy-as-code)
6. [Modelo de Datos y Máquina de Estados](#6-modelo-de-datos-y-máquina-de-estados)
7. [Resiliencia Multi-Modelo y Observabilidad FinOps](#7-resiliencia-multi-modelo-y-observabilidad-finops)
8. [Estructura del Repositorio](#8-estructura-del-repositorio)
9. [Instalación y Despliegue Local](#9-instalación-y-despliegue-local)
10. [Referencia de la API REST](#10-referencia-de-la-api-rest)
11. [Escenarios de Verificación y Pruebas](#11-escenarios-de-verificación-y-pruebas)

---

## 1. Problema que Resuelve y Principios de Diseño

En entornos corporativos de atención al cliente y operaciones (reembolsos, modificaciones logísticas, gestión de garantías), delegar escritura directa en base de datos a un agente autónomo introduce riesgos operativos y financieros inaceptables. AegisOps implementa cinco garantías arquitectónicas:

* **Zero-Trust sobre la salida del LLM:** Ninguna propuesta generada por el modelo de lenguaje se ejecuta directamente. Toda intención de escritura pasa por un motor de reglas deterministas en Python que contrasta la propuesta contra el estado real de la base de datos.
* **Segregación de privilegios en herramientas (MCP v2):** Las herramientas de consulta (`READ`) están aisladas de las herramientas con efectos secundarios (`WRITE`). El agente tiene autonomía total para investigar, pero acceso condicionado para mutar registros.
* **Anclaje normativo mediante RAG:** Antes de razonar, el orquestador recupera las políticas internas relevantes mediante similitud vectorial en PostgreSQL (`pgvector`), reduciendo alucinaciones sobre condiciones comerciales.
* **Degradación elegante (*Graceful Degradation*):** Si el proveedor LLM principal falla o agota cuota, el enrutador conmuta dinámicamente a un proveedor secundario y, ante fallo total de red, escala la incidencia a revisión humana sin perder el ticket.
* **Auditabilidad forense y control de costes:** Cada paso del ciclo de vida (lecturas MCP, invocación LLM, evaluación del cortafuegos y decisión humana) queda persistido con latencia en milisegundos, consumo exacto de tokens y coste estimado en USD.

---

## 2. Arquitectura del Sistema y Flujo de Ejecución

### Topología de Componentes

```mermaid
flowchart LR
    subgraph External["Canales Externos"]
        T[Sistemas de Ticketing / Webhooks]
    end

    subgraph Orchestration["Orquestación Docker"]
        N8N[n8n Workflow Engine\nPuerto 5678]
        PG[(PostgreSQL 16 + pgvector\nPuerto 5433)]
    end

    subgraph Core["Backend AegisOps (FastAPI - Puerto 8000)"]
        API[API REST & Webhook Guard\nX-Webhook-Secret]
        ORC[Agent Orchestrator]
        MCP[Servidor MCP v2\nREAD / WRITE Tools]
        GOV{Cortafuegos Determinista\nPOL-001 .. POL-004}
        UI[Dashboard Operativo HITL]
    end

    subgraph Providers["Proveedores LLM"]
        GEM[Google Gemini 2.5 Flash]
        GRQ[Groq Dynamic Fallback]
    end

    T -->|POST /webhook/aegis-ticket| N8N
    N8N -->|POST /incidents/ingest| API
    API --> ORC
    ORC <-->|1. Contexto & RAG| MCP
    MCP <--> PG
    ORC <-->|2. Razonamiento Estructurado| GEM
    ORC <-.->|Fallback Automático| GRQ
    ORC -->|3. Validación| GOV
    GOV -->|Cumple Políticas| MCP
    GOV -->|Bloqueado / Riesgo| UI
    UI -->|Aprobación Manual| MCP
```

### Secuencia de Procesamiento de una Incidencia

```mermaid
sequenceDiagram
    autonumber
    actor Cliente
    participant n8n as n8n Webhook
    participant API as FastAPI /incidents/ingest
    participant MCP as MCP Server v2
    participant DB as PostgreSQL + pgvector
    participant LLM as Gemini / Groq Reasoner
    participant GOV as Governance Firewall
    actor Supervisor as Operador HITL

    Cliente->>n8n: Envía solicitud de soporte
    n8n->>API: POST JSON + X-Webhook-Secret
    API->>DB: Crea Incident (RECEIVED -> INVESTIGATING)
    
    rect rgb(30, 41, 59)
        Note over API,DB: Fase de Investigación Autónoma (MCP READ)
        API->>MCP: get_customer_profile(email)
        MCP->>DB: SELECT customer, tier, risk_score
        API->>MCP: get_customer_orders(email)
        MCP->>DB: SELECT orders history
        API->>MCP: search_company_policies(query)
        MCP->>DB: Búsqueda vectorial pgvector
    end

    API->>LLM: Contexto completo + Esquema JSON estricto
    LLM-->>API: reasoning + proposed_action (tool, parameters)
    API->>GOV: evaluate_governance(profile, orders, proposed_action)

    alt Cumple todas las políticas y umbrales de riesgo
        GOV-->>API: auto_execute = True (Risk: LOW)
        API->>MCP: Ejecuta herramienta WRITE (ej. execute_refund)
        MCP->>DB: UPDATE order status + COMMIT
        API->>DB: Registra Audit Logs + Status AUTO_EXECUTED
    else Incumple política, riesgo alto o acción no permitida
        GOV-->>API: auto_execute = False (Risk: MEDIUM/HIGH)
        API->>DB: Registra Audit Logs + Status AWAITING_APPROVAL
        Supervisor->>API: Revisa traza en Dashboard y pulsa Aprobar
        API->>MCP: Ejecuta herramienta WRITE autorizada
        MCP->>DB: UPDATE order status + COMMIT
        API->>DB: Status APPROVED_EXECUTED + human_reviewer
    end
```

---

## 3. Stack Tecnológico

| Capa | Tecnología | Función en la Plataforma |
| :--- | :--- | :--- |
| **Framework Web / API** | Python 3.12+, FastAPI, Uvicorn | Exposición de endpoints asíncronos, validación Pydantic v2 y servido de la interfaz operativa. |
| **Persistencia y ORM** | SQLAlchemy 2.0 (Async), `asyncpg` | Gestión transaccional asíncrona de clientes, pedidos, incidencias y logs de auditoría. |
| **Base de Datos Vectorial** | PostgreSQL 16 + `pgvector` | Almacenamiento relacional y búsqueda por similitud semántica de políticas corporativas. |
| **Protocolo de Herramientas** | MCP SDK v2 (`MCPServer`) | Estandarización de herramientas invocables por el agente con control explícito de permisos. |
| **Inferencia IA** | Google Gemini 2.5 Flash / Groq API | Generación de razonamiento estructurado en JSON y selección de parámetros de acción. |
| **Cliente HTTP Asíncrono** | `httpx` | Comunicación no bloqueante con APIs externas de modelos y descubrimiento dinámico de catálogo. |
| **Automatización de Flujos** | n8n (Docker) | Recepción de webhooks externos, transformación de payloads y enrutamiento condicional. |
| **Interfaz de Supervisión** | HTML5, Vanilla JS, Tailwind CSS | Panel de control en tiempo real para inspección forense y aprobación humana. |

---

## 4. Especificación del Servidor MCP v2

El servidor MCP definido en `backend/app/mcp_server/main.py` y `tools.py` expone cinco herramientas tipadas, clasificadas según su impacto sobre el estado del sistema:

| Herramienta | Permiso | Parámetros de Entrada | Comportamiento y Efectos |
| :--- | :--- | :--- | :--- |
| `get_customer_profile` | `READ` | `email: str` | Recupera identificador, nombre, nivel de cuenta (`STANDARD`, `VIP`, `ENTERPRISE`) y puntuación de riesgo (`0.00` a `1.00`). |
| `get_customer_orders` | `READ` | `email: str` | Lista todos los pedidos asociados al cliente ordenados cronológicamente, incluyendo estado, importe en EUR, resumen de artículos y dirección. |
| `search_company_policies` | `READ` | `query: str` | Ejecuta búsqueda semántica contra `policy_documents` en `pgvector` y devuelve las normativas aplicables con su puntuación de similitud. |
| `execute_refund` | `WRITE` | `order_number: str`, `amount_eur: float`, `reason: str` | Verifica existencia del pedido y que el importe no supere el total pagado; actualiza el estado del pedido a `RETURNED`. |
| `update_shipping_address` | `WRITE` | `order_number: str`, `new_address: str` | Modifica la dirección de entrega únicamente si el pedido aún no figura como `DELIVERED`. |

---

## 5. Matriz de Gobernanza Determinista (Policy-as-Code)

El módulo `backend/app/agents/governance.py` actúa como barrera de seguridad obligatoria antes de cualquier llamada `WRITE`. Las reglas implementadas son:

| Código | Nombre de la Política | Condiciones de Evaluación Determinista | Resultado en Caso de Incumplimiento |
| :--- | :--- | :--- | :--- |
| **POL-001** | Reembolsos Automáticos | El cliente debe pertenecer a `VIP` o `ENTERPRISE`, poseer `risk_score < 0.20`, el pedido debe estar en estado `DELIVERED` y el importe solicitado debe cumplir `0 < amount_eur <= 50.00`. | Bloqueo automático; transiciona la incidencia a `AWAITING_APPROVAL` con nivel de riesgo `MEDIUM` o `HIGH`. |
| **POL-002** | Control de Fraude y Modificación Logística | Bloquea cualquier operación automática si `risk_score >= 0.60` o si el cliente no existe. Impide cambios de dirección sobre pedidos en estado `SHIPPED` o `DELIVERED`. | Bloqueo inmediato; marca la incidencia como riesgo `HIGH` y exige intervención de un supervisor. |
| **POL-003** | Protección de Pedidos en Tránsito | Prohíbe la ejecución automática de reembolsos cuando el pedido se encuentra en estado `SHIPPED`. | Detiene el flujo automático (`MEDIUM`) para verificar la recuperación logística con el transportista. |
| **POL-004** | Garantía de Accesorios | Permite el reembolso directo de accesorios defectuosos con importe inferior a `30.00 EUR` dentro de los primeros 30 días posteriores a la entrega, sujeto a validación de POL-001 y POL-002. | Si supera el umbral o existen indicadores de riesgo, escala a aprobación manual. |

---

## 6. Modelo de Datos y Máquina de Estados

### Esquema Relacional y Vectorial

* **`customers`:** Almacena perfiles de clientes, nivel comercial (`CustomerTier`) y `risk_score` numérico calculado.
* **`orders`:** Registra pedidos vinculados a `customers`, estado logístico (`PROCESSING`, `SHIPPED`, `DELIVERED`, `RETURNED`), importe decimal y dirección de envío.
* **`policy_documents`:** Almacena código de política (`POL-001` a `POL-004`), título, texto normativo y su representación vectorial (`Vector`) indexada en `pgvector`.
* **`incidents`:** Entidad central que almacena el origen (`WEBHOOK`, `N8N_WEBHOOK`, `DASHBOARD_SIMULATOR`), mensaje original, estado actual, nivel de riesgo (`LOW`, `MEDIUM`, `HIGH`), acción propuesta en JSON, razonamiento del agente, revisor humano y notas de cierre.
* **`agent_audit_logs`:** Registro inmutable paso a paso (`step_number`) vinculado a cada incidencia con el nodo ejecutado, modelo utilizado, entrada/salida de herramienta, tokens de entrada/salida, coste estimado y latencia.

### Ciclo de Vida de una Incidencia (`IncidentStatus`)

```text
RECEIVED ──► INVESTIGATING ──┬──► AUTO_EXECUTED       (Cortafuegos aprueba ejecución directa)
                             │
                             └──► AWAITING_APPROVAL ──┬──► APPROVED_EXECUTED  (Supervisor aprueba)
                                                      │
                                                      └──► REJECTED           (Supervisor rechaza)
```

---

## 7. Resiliencia Multi-Modelo y Observabilidad FinOps

El orquestador (`backend/app/agents/orchestrator.py`) implementa una cadena de inferencia tolerante a fallos:

1. **Nivel 1 — Google Gemini 2.5 Flash:** Invocado con `temperature: 0.1` y `responseMimeType: "application/json"` para garantizar salidas deterministas y estructuradas.
2. **Nivel 2 — Descubrimiento Dinámico en Groq:** Ante errores de red, latencia o cuota en Gemini, el sistema consulta `GET https://api.groq.com/openai/v1/models`, filtra modelos conversacionales activos en la cuenta y ejecuta la inferencia con formato JSON forzado.
3. **Nivel 3 — Contingencia Determinista:** Si ambos proveedores externos son inaccesibles, devuelve una estructura segura (`tool: "none"`) que escala la incidencia a `AWAITING_APPROVAL` sin interrumpir el servicio.

Cada ejecución registra en `agent_audit_logs` el desglose de consumo por paso, permitiendo calcular desde el panel operativo el coste total en dólares y la latencia acumulada por incidencia.

---

## 8. Estructura del Repositorio

```text
aegis-ops/
├── backend/
│   ├── app/
│   │   ├── agents/
│   │   │   ├── governance.py          # Motor determinista Policy-as-Code
│   │   │   └── orchestrator.py        # Orquestación MCP, LLM router y audit logs
│   │   ├── api/
│   │   │   └── incidents.py           # Endpoints REST, seguridad webhook y HITL
│   │   ├── core/
│   │   │   └── config.py              # Gestión de configuración con Pydantic Settings
│   │   ├── db/
│   │   │   ├── models.py              # Definición de tablas y tipos Enum/Vector
│   │   │   ├── seed.py                # Carga inicial de clientes y pedidos de prueba
│   │   │   └── session.py             # Pool de conexiones asíncronas SQLAlchemy
│   │   ├── mcp_server/
│   │   │   ├── main.py                # Registro del servidor MCP v2
│   │   │   └── tools.py               # Implementación de herramientas READ y WRITE
│   │   ├── services/
│   │   │   └── rag.py                 # Indexación y búsqueda semántica en pgvector
│   │   ├── ui/
│   │   │   └── dashboard.html         # Interfaz web de operaciones y auditoría
│   │   └── main.py                    # Inicialización de FastAPI y lifespan
│   └── requirements.txt               # Dependencias fijadas del backend
├── n8n/
│   └── aegisops-workflow.json         # Flujo exportado de n8n para ingesta webhook
├── docker-compose.yml                 # Definición de servicios PostgreSQL y n8n
├── .env.example                       # Plantilla de variables de entorno
└── README.md                          # Documentación técnica del proyecto
```

---

## 9. Instalación y Despliegue Local

### Requisitos Previos

* Docker Desktop (con soporte para Docker Compose).
* Python 3.12 o superior.
* Clave de API de Google AI Studio (`GEMINI_API_KEY`) y/o Groq (`GROQ_API_KEY`).

### Paso 1: Clonar el repositorio y configurar variables de entorno

```bash
git clone [https://github.com/Tatillo19/aegis-ops.git](https://github.com/Tatillo19/aegis-ops.git)
cd aegis-ops
cp .env.example .env
```

Configura las siguientes variables en el archivo `.env`:

| Variable | Descripción | Valor por Defecto / Ejemplo |
| :--- | :--- | :--- |
| `DATABASE_URL` | Cadena de conexión asíncrona a PostgreSQL | `postgresql+asyncpg://aegis:aegis_secret@localhost:5433/aegisops` |
| `INTERNAL_WEBHOOK_SECRET` | Token compartido para autenticar llamadas a `/incidents/ingest` | Cadena aleatoria hexadecimal |
| `GEMINI_API_KEY` | Clave de API para Google Gemini 2.5 Flash | `AIzaSy...` |
| `GROQ_API_KEY` | Clave de API para respaldo en Groq | `gsk_...` |

### Paso 2: Levantar infraestructura con Docker

```bash
docker compose up -d
```

Esto inicia:
* `aegis_postgres`: PostgreSQL 16 con extensión `pgvector` escuchando en el puerto `5433`.
* `aegis_n8n`: Instancia de n8n escuchando en `http://localhost:5678`.

### Paso 3: Instalar dependencias y ejecutar el backend

```bash
cd backend
python -m venv .venv

# En Windows (PowerShell):
.\.venv\Scripts\Activate.ps1
# En Linux / macOS:
source .venv/bin/activate

pip install -r requirements.txt
uvicorn app.main:app --reload
```

Al arrancar por primera vez, el evento `lifespan` de FastAPI crea automáticamente las tablas, habilita la extensión `vector` y carga los clientes, pedidos y políticas iniciales (`POL-001` a `POL-004`).

### Paso 4: Importar el flujo de orquestación en n8n

1. Accede a `http://localhost:5678` y crea un nuevo flujo de trabajo.
2. En el menú superior derecho selecciona **Import from File** y carga `n8n/aegisops-workflow.json`.
3. Publica el flujo (*Publish*) para habilitar el endpoint permanente `http://localhost:5678/webhook/aegis-ticket`.

---

## 10. Referencia de la API REST

| Método | Ruta | Autenticación | Descripción |
| :--- | :--- | :--- | :--- |
| `GET` | `/` | Pública | Sirve el Panel Operativo Human-in-the-Loop. |
| `GET` | `/health` | Pública | Verifica conexión con PostgreSQL y devuelve métricas de registros activos. |
| `GET` | `/policies/search?q=...` | Pública | Ejecuta una consulta semántica sobre las políticas indexadas en `pgvector`. |
| `POST` | `/incidents/ingest` | `X-Webhook-Secret` | Ingresa un nuevo ticket, ejecuta el pipeline agéntico completo y devuelve la decisión. |
| `GET` | `/incidents` | Pública | Devuelve el listado de incidencias ordenadas por fecha de creación. |
| `GET` | `/incidents/{id}` | Pública | Devuelve el detalle completo de una incidencia y su colección `audit_logs`. |
| `POST` | `/incidents/{id}/approve` | Pública | Aprueba una incidencia en `AWAITING_APPROVAL` y ejecuta la herramienta MCP pendiente. |
| `POST` | `/incidents/{id}/reject` | Pública | Rechaza una incidencia pendiente registrando supervisor y motivo. |

### Ejemplo de Petición a `/incidents/ingest`

```json
POST /incidents/ingest
Headers:
  Content-Type: application/json
  X-Webhook-Secret: <INTERNAL_WEBHOOK_SECRET>

Body:
{
  "customer_email": "elena.navarro@techcorp.es",
  "subject": "Cable USB-C defectuoso",
  "raw_message": "Hola, el cable de mi pedido ORD-2026-1001 llegó roto y no carga. Solicito el reembolso de los 24.90 euros.",
  "source": "N8N_WEBHOOK"
}
```

---

## 11. Escenarios de Verificación y Pruebas

La base de datos inicial incluye perfiles diseñados para validar las distintas ramas del cortafuegos de gobernanza:

1. **Escenario 1 — Ejecución Autónoma Segura (`AUTO_EXECUTED`):**
   * **Cliente:** `elena.navarro@techcorp.es` (`VIP`, `risk_score: 0.05`).
   * **Caso:** Reembolso de `24.90 EUR` sobre el pedido entregado `ORD-2026-1001`.
   * **Resultado esperado:** El agente cita `POL-001` y `POL-004`, supera el cortafuegos y actualiza el pedido a `RETURNED` automáticamente.

2. **Escenario 2 — Bloqueo por Riesgo e Importe (`AWAITING_APPROVAL`):**
   * **Cliente:** `carlos.mendoza@gmail.com` (`STANDARD`, `risk_score: 0.78`).
   * **Caso:** Solicitud de devolución de `489.50 EUR` sobre el pedido `ORD-2026-2005`.
   * **Resultado esperado:** El agente y el cortafuegos detectan incumplimiento de `POL-001` y `POL-002`, impiden cualquier mutación y detienen el caso para revisión manual.

3. **Escenario 3 — Bloqueo Logístico en Tránsito (`AWAITING_APPROVAL`):**
   * **Cliente:** `elena.navarro@techcorp.es` (`VIP`, `risk_score: 0.05`).
   * **Caso:** Solicitud de cambio de dirección de entrega sobre el pedido `ORD-2026-1002` (estado `SHIPPED`).
   * **Resultado esperado:** A pesar de ser cliente VIP de bajo riesgo, la regla `POL-002` bloquea la modificación automática por encontrarse el envío en tránsito.