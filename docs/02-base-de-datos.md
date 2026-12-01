# 02. Modelo de Datos y Persistencia Híbrida — AegisOps

## 1. Estrategia de Persistencia
AegisOps utiliza **PostgreSQL 16** junto con la extensión **`pgvector`** como motor único de datos, gestionado de forma asíncrona mediante **SQLAlchemy 2.0 (`asyncpg`)**.

## 2. Tablas Principales
* **`customers` y `orders`:** Datos transaccionales con precisión decimal (`Numeric`) y puntuación de riesgo (`risk_score`).
* **`policy_documents`:** Manuales operativos internos vectorizados en 768 dimensiones (`Vector(768)`) para búsqueda semántica RAG.
* **`incidents`:** Máquina de estados (`RECEIVED`, `INVESTIGATING`, `AWAITING_APPROVAL`, `AUTO_EXECUTED`, `APPROVED_EXECUTED`, `REJECTED`) y propuestas en `JSONB`.
* **`agent_audit_logs`:** Registro de auditoría con herramientas MCP invocadas, tokens, latencia y coste estimado.