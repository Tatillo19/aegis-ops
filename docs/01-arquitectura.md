# 01. Arquitectura del Sistema — AegisOps

## 1. Propósito y Problema Resuelto
**AegisOps** (*Autonomous Enterprise Governance & Operations System*) es una plataforma de automatización empresarial impulsada por agentes de IA con control humano (*Human-in-the-Loop*).

Separa la **investigación autónoma** de la **ejecución transaccional** mediante un cortafuegos de riesgo y un servidor MCP propio, evitando que un modelo modifique bases de datos o envíe comunicaciones críticas sin supervisión.

## 2. Diagrama de Arquitectura

```mermaid
flowchart LR
    Email[Correo / Telegram] --> N8N[n8n Self-Hosted]
    N8N -- "Webhook Firmado" --> API[FastAPI REST]
    API --> Agent[Agente LangGraph]
    Agent <--> Router[Router Gemini + Groq]
    Agent <--> MCP[Servidor MCP Propio]
    MCP <--> PG[(PostgreSQL 16 + pgvector)]
    Agent --> Guard[Cortafuegos de Riesgo]
    Guard -- "Riesgo Bajo" --> PG
    Guard -- "Riesgo Alto" --> WEB[Dashboard Next.js]
    WEB -- "Aprobar / Rechazar" --> API
    API -- "Callback" --> N8N
    N8N --> Email

```

## 3. Decisiones Técnicas (ADR)
* **ADR-001 (n8n vs Backend propio):** `n8n` actúa solo como capa periférica de eventos y notificaciones; toda la lógica de negocio, seguridad y agentes vive en Python/FastAPI para mantener control de versiones y tests reales.
* **ADR-002 (PostgreSQL + pgvector):** Unifica datos relacionales y vectores RAG en una sola instancia, permitiendo búsqueda híbrida SQL + semántica.
* **ADR-003 (Servidor MCP):** Desacopla las herramientas internas del modelo de lenguaje siguiendo el estándar *Model Context Protocol*.