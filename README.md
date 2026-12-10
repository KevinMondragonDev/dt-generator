# Generador de Diseños Técnicos (DT) con IA local

Recibe un documento de requerimientos de negocio (.md, .txt, .pdf, .docx) y genera un **borrador de
Diseño Técnico** con: requerimientos, clasificación, decisiones de arquitectura (ADR), componentes,
diagrama, matriz de trazabilidad, **seguridad, plataforma, deploy, observabilidad**, preguntas abiertas
y una **verificación anti-alucinación** con índice de confianza.

Pensado para **modelos pequeños en local** (Qwen3 4B en un equipo AMD con 16 GB de RAM, sin GPU dedicada).

---

## Cómo logra buena calidad con un modelo pequeño

| Técnica | Dónde |
|---|---|
| Microtareas: 10–15 llamadas cortas en vez de una enorme | `aplicacion/generar_dt.py` |
| JSON forzado por esquema + reintento con el error exacto | `aplicacion/salida_estructurada.py` |
| Enums cerrados: el modelo elige del catálogo, no inventa | `aplicacion/esquemas.py`, `conocimiento/catalogo_decisiones.yaml` |
| Seguridad, plataforma y deploy por **reglas en código** | `dominio/servicios.py` (`MotorReglas`), `conocimiento/reglas.yaml` |
| RAG de estándares de la organización (BM25 o Qdrant + bge-m3) | `adaptadores/salida/recuperacion/` |
| IDs, diagrama y trazabilidad generados por código | `dominio/servicios.py` |

## Anti-alucinación y seguimiento

| Defensa | Qué hace |
|---|---|
| **Grounding con cita** | Cada requerimiento trae una cita textual. Si no está en el documento → se **excluye** del diseño y va a "por confirmar". |
| **Alcance verificado** | Actores, entidades e integraciones que no aparecen en el texto se descartan. |
| **Corrección conservadora** | Si el texto menciona PII, dinero, internet, 24x7 o volumen y el modelo lo subestimó, se corrige hacia lo más seguro. |
| **Referencias válidas** | Las justificaciones de los ADR no pueden citar requerimientos inexistentes. |
| **Cifras** | Números del resumen que no están en la fuente generan alerta. |
| **Trazabilidad** | Todo requerimiento debe tener componente; si falta, se pide corrección al modelo. |
| **Índice de confianza** | 0–100 según las alertas; aparece en el DT (sección 13) y en el estado del trabajo. |
| **Auditoría completa** | `llamadas.jsonl`: prompt, respuesta cruda, error y tiempo de **cada intento**. |

El modo simulado alucina a propósito (requerimiento de blockchain, "SAP ERP", RF-15, 99.95%) para
demostrar que cada defensa funciona: `pytest` lo verifica.

---

## Arquitectura hexagonal

```
dtgen/
├── dominio/                 # Python puro: entidades, reglas, trazabilidad, verificación
│   ├── modelos.py
│   ├── servicios.py         # MotorReglas, consolidación, trazabilidad, diagrama Mermaid
│   ├── verificacion.py      # anti-alucinación
│   └── texto.py
├── aplicacion/              # casos de uso + puertos (interfaces)
│   ├── puertos.py           # ModeloChat, Embeddings, Recuperador, RepositorioConocimiento, ...
│   ├── generar_dt.py        # caso de uso principal (pipeline de microtareas)
│   ├── servicio_trabajos.py # solicitar / procesar / consultar
│   ├── salida_estructurada.py
│   └── esquemas.py
├── adaptadores/
│   ├── entrada/             # API REST (FastAPI) + web mínima, CLI
│   └── salida/              # Ollama, OpenAI-compatible (LM Studio/NVIDIA), simulado,
│                            # BM25, Qdrant, FS de trabajos, conocimiento YAML, Markdown, lectores PDF/DOCX
├── config.py                # variables de entorno
└── contenedor.py            # raíz de composición (único lugar que une puertos y adaptadores)
```

`tests/test_arquitectura.py` falla si el dominio o la aplicación importan adaptadores o frameworks.

---

## Puesta en marcha

### Opción A: Docker Compose (pila completa)

```powershell
copy .env.example .env
docker compose up -d --build
```

- Levanta **Ollama**, descarga `qwen3:4b` y `bge-m3` (~3.5 GB, solo la primera vez), **Qdrant**, **Redis**, la **API** y un **worker**.
- Web: http://localhost:8000 · Swagger: http://localhost:8000/docs
- Puertos ligados solo a `127.0.0.1`. Contenedor de la API sin root, solo lectura y sin capabilities.
- Edita `conocimiento/` (reglas, catálogo, estándares) sin reconstruir: está montado como volumen.

Solo la API con el modelo simulado (sin descargar modelos), para probar el flujo:

```powershell
docker compose --profile demo up -d --build api-demo
```

Disponible en http://localhost:8001

### Opción B: local sin Docker

```powershell
python -m venv C:\venvs\dtgen
C:\venvs\dtgen\Scripts\pip install -r requirements-dev.txt
```

```powershell
C:\venvs\dtgen\Scripts\python -m dtgen.adaptadores.entrada.cli ejemplos\portal_creditos.md --simulado
```

Con Ollama instalado (`ollama pull qwen3:4b`), quita `--simulado`. Para la API:

```powershell
C:\venvs\dtgen\Scripts\uvicorn dtgen.adaptadores.entrada.api.app:crear_app --factory --port 8000
```

> En Windows usa un venv en una ruta corta: pip falla con rutas de más de 260 caracteres.

### Equipo AMD (16 GB RAM)

- **Ollama en Docker corre en CPU.** Medido: ~13 min por DT solo en CPU con `qwen3:4b` (ver resultados abajo).
- **Para usar la iGPU AMD en Windows:** instala **LM Studio** (usa Vulkan), carga Qwen3 4B, activa el
  servidor (puerto 1234) y configura en `.env`:
  `DTGEN_LLM_BACKEND=openai`, `DTGEN_LLM_URL=http://host.docker.internal:1234/v1` y los nombres de modelo.
- **Linux con ROCm:** usa `ollama/ollama:rocm` y descomenta `devices` en `docker-compose.yml`.
- `qwen3:8b` da mejor calidad pero es ~2x más lento; `qwen3:1.7b` sirve para extracción rápida
  (`DTGEN_MODELO_EXTRACCION`).

---

## Resultados con el modelo real (qwen3:4b, documento de ejemplo)

Medido en el equipo de desarrollo (i7-10750H, 20 GB de RAM, RTX 3050 de 4 GB) con Ollama 0.40:

| Modo | Tiempo por DT | Llamadas al LLM | Resultado |
|---|---|---|---|
| GPU parcial (40 % CPU / 60 % GPU) | 6–10 min | 10–11 | 13 requerimientos correctos; tras la calibración: confianza 100/100, trazabilidad 100 %, 0 alertas |
| **Solo CPU** (`DTGEN_NUM_GPU=0`) | **~12.8 min** | 11 | Misma calidad: 13 requerimientos y 0 descartes erróneos |

**Para el equipo AMD de 16 GB:** espera ~10–15 min por DT solo con CPU. Como la generación va en cola y en
segundo plano, el usuario no espera frente a la pantalla. Con LM Studio y Vulkan en la iGPU baja a unos 5–8 min.

**RAG semántico (Qdrant + bge-m3):** probado de punta a punta con el modelo real: 6.4 min, confianza 100/100,
trazabilidad 100 %, 0 alertas. El índice es idempotente: si el conocimiento no cambia, no se recalculan los
embeddings (0.07 s). Con el `estandares.md` de ejemplo (3 fragmentos), BM25 y Qdrant recuperan lo mismo. La
ventaja semántica aparece cuando cargas decenas de documentos de estándares con vocabulario distinto al de los
requerimientos. **En el equipo AMD de 16 GB, usa `DTGEN_RECUPERADOR=bm25` mientras tu base de estándares sea
pequeña:** ahorras ~1.2 GB de RAM (bge-m3) y un contenedor.

### Calibración hecha a partir de las corridas reales (con pruebas de regresión)

- **Paráfrasis anclada en cifras:** el modelo citó literal ("2000 personas usando el portal al mismo tiempo")
  pero parafraseó la descripción. Ahora se acepta si la cita es literal y las cifras de la descripción están en
  ella. Una cifra o un tema inventado sigue descartándose.
- **IDs no son cifras:** "RNF-03" daba un falso positivo de cifra inventada ("03").
- **Cifras en preguntas:** se detectó "25x7" (el documento dice 24x7) y ahora genera una alerta.
- **Normativas no son sistemas:** el modelo listó "ley de protección de datos personales" como sistema externo
  con el que integrarse. Ahora las leyes y normas (ley, reglamento, PCI DSS, ISO 27001, GDPR…) se quitan de las
  integraciones con una alerta, porque se cumplen con controles de seguridad.
- **RNF transversales:** en CPU el modelo solo cubrió los RF. Ahora el prompt lo pide explícitamente y, como
  respaldo, los RNF faltantes se asignan a "Plataforma y controles transversales" con una alerta media que una
  persona debe confirmar. Los RF sin cubrir siguen bloqueando la aprobación.
## Flujo de revisión: "ningún DT se aprueba con fallas"

Ningún LLM, ni pequeño ni grande, garantiza cero errores. Lo que este sistema garantiza es que **un DT con
fallas no puede aprobarse**. La IA genera un borrador en estado `en_revision`, y la aprobación queda bloqueada
(en la API, no solo en la web) hasta que pasan las 7 **puertas de calidad**:

| Puerta | Qué exige |
|---|---|
| Requerimientos | Al menos uno verificado contra el documento |
| Dudosos | Cada requerimiento sin respaldo se incluye o se descarta explícitamente |
| Trazabilidad | 100 % de los requerimientos cubiertos por algún componente |
| Alertas | Toda alerta media o alta resuelta con una nota |
| Decisiones | Cada ADR confirmada o cambiada por un arquitecto |
| Preguntas | Cada pregunta respondida o diferida explícitamente |
| Controles | Seguridad, plataforma base, estrategia de deploy, ambientes, RTO y RPO definidos |

- Si un arquitecto cambia una decisión o la clasificación (PII, criticidad, exposición…), **las reglas de
  seguridad, plataforma y deploy se recalculan solas**, junto con el diagrama y la trazabilidad.
- **Bloqueo optimista:** cada cambio envía `version`. Si otra persona modificó el DT, el servidor responde 409
  y la web recarga la versión nueva. Se guardan todas las versiones anteriores (`dt.vN.json`) y un historial con autor (`X-Usuario`).
- Un DT `aprobado` queda bloqueado. Para editarlo hay que **reabrirlo**, y la reapertura queda registrada.
- Exporta a **Word (DOCX)**, Markdown, JSON y la auditoría completa de llamadas al LLM.

## Entrega final: revisión de todo y paquete para presentar

Cuando el DT está listo, la pestaña **Entrega final** (o el botón 📦) reúne todo:

1. **Revisión final:** una lista verificable de todo el DT. Incluye requerimientos y trazabilidad, decisiones
   (cuáles cambió arquitectura), controles de seguridad, plataforma, deploy, RTO/RPO, alertas resueltas,
   preguntas respondidas o diferidas, y quién aprobó y cuándo. Cada punto lleva a su sección. Si falta algo, el
   paquete se puede descargar igual para revisarlo, pero todo sale marcado como **BORRADOR**.
2. **Diagramas** con vista previa y descarga en SVG, PNG y Mermaid:
   - **Contexto (C4 nivel 1):** personas → solución → sistemas externos.
   - **Componentes:** frontends, servicios, datos e integraciones.
   - **Despliegue:** repositorio → CI/CD → ambientes, con la estrategia de salida a producción.
   - **Red de producción:** subredes con CIDR, servicios administrados, salida NAT y enlaces privados.

   Los genera el código a partir del DT, nunca la IA, así que siempre coinciden con lo aprobado. Si un
   arquitecto cambia algo, se redibujan.
3. **Entregables:**

| Archivo | Contenido |
|---|---|
| **Paquete `.zip`** | Todo lo de abajo en carpetas + `LEEME.md` (informe de revisión final) + `MANIFIESTO.sha256` |
| Presentación `.pptx` | 14 diapositivas: portada con la aprobación, resumen, alcance, contexto, requerimientos, decisiones, arquitectura, seguridad, despliegue, infraestructura y red, cuentas/workspaces y subredes, calidad, pendientes y próximos pasos |
| DT `.docx` | Documento completo con los 4 diagramas incrustados |
| DT `.md` / `.json` | Para el repositorio o la wiki (diagramas en Mermaid) y para integraciones |
| `04_Trazabilidad/*.csv` | Requerimientos, componentes y controles, listos para Excel |
| `05_Auditoria/` | Cada llamada a la IA (prompts y respuestas) y el historial de cambios con autor |
| `06_Infraestructura/` | Plan de infraestructura (JSON y CSV) y esqueleto de Terraform por ambiente |

El manifiesto permite demostrar que nada cambió después de la aprobación:
`sha256sum -c MANIFIESTO.sha256`.

Endpoints: `GET /dts/{id}/paquete.zip`, `GET /dts/{id}/resultado.{docx,pptx,md,json,jsonl}`,
`GET /dts/{id}/diagramas/{contexto|componentes|despliegue|infraestructura}.{svg|png|mmd}`.
## Infraestructura: nube o centro de datos, red y workspaces

Además del pipeline, el DT trae un **plan de infraestructura detallado**. Lo calcula el código, no la IA, a partir de
las decisiones, la clasificación y `conocimiento/infraestructura.yaml`. El mismo DT siempre produce el mismo plan.

**Proveedor.** `proveedor_nube` es una decisión de **política**:
- si el documento dice explícitamente AWS, Azure, Google Cloud u on-premise (OpenShift o VMware), se usa eso;
- si no dice nada, se usa el estándar corporativo (`por_defecto` en el catálogo);
- si menciona varias opciones, se genera una alerta.

Queda pendiente de revisión (ADR) como cualquier otra decisión. Al cambiarla, todo el plan se recalcula.

| | AWS | Azure | Google Cloud | Enterprise (on-premise) |
|---|---|---|---|---|
| Landing zone | Control Tower + Organizations | Azure Landing Zones (CAF) | Resource Manager | Clústeres OpenShift |
| Unidad por ambiente | Cuenta | Suscripción | Proyecto | Proyecto (namespace) |
| Agrupación | OU Workloads/Prod·NonProd | Grupo de administración | Carpeta | Clúster prod / no-prod |
| Red | VPC | VNet | VPC | Segmento / VLAN |
| Estado de Terraform | S3 + DynamoDB | Storage Account | GCS | Terraform Enterprise |

**Qué incluye el plan:**
- **Por ambiente:** cuenta, suscripción o proyecto, con su agrupación, su workspace de Terraform y su clave de estado
  remoto.
- **Red:** un bloque por solución dentro de la supernet corporativa, un `/19` por ambiente y subredes por nivel
  (pública, aplicación, datos, endpoints privados) **y por zona**. Usa `ipaddress`, sin solapes, y las pruebas lo
  verifican para los 4 proveedores. Zonas en producción según la criticidad: alta 3, media 2, baja 1; los ambientes
  previos a producción (uat/preprod) replican la topología.
- **Servicios administrados** del proveedor según las decisiones: cómputo, base de datos con alta disponibilidad,
  mensajería, caché, WAF, API gateway, identidad, secretos, objetos, observabilidad y respaldo.
- **Dimensionamiento inicial** por ambiente, **reglas de red** de lista blanca (lo demás se deniega) y **conectividad**:
  los sistemas internos o legados (core, mainframe, SAP…) van por enlace privado (Direct Connect, ExpressRoute,
  Interconnect o MPLS); los SaaS van por NAT con lista blanca.
- **Recuperación ante desastres:** región DR y estrategia (warm standby o pilot light) según RTO/RPO.
- **Etiquetas** obligatorias.

**Revisión.** El bloque de red propuesto se deriva del nombre y genera una alerta: "confírmalo en el IPAM". En la
pestaña **Infraestructura** el arquitecto fija el bloque real y las regiones (`PATCH /dts/{id}/infraestructura`). Se
valida que el bloque sea privado y alcance para todos los ambientes, y lo fijado se conserva en cada recálculo. La
puerta "controles" exige que exista el plan.

**Exportación.**
- Diagrama **Red de producción**: subredes con CIDR, puertos, endpoints privados, NAT y enlace privado.
- Sección 10.1 del DT en Word y Markdown, y 2 diapositivas.
- En el paquete, `06_Infraestructura/`: plan en JSON, CSV de cuentas, subredes, servicios, flujos y conectividad, y
  `terraform/envs/<ambiente>/{backend.tf, terraform.tfvars}` por ambiente, sin secretos.

Para adaptarlo a tu organización edita `conocimiento/infraestructura.yaml`: prefijo, supernet de tu IPAM, regiones,
servicios homologados y palabras que implican enlace privado.

## Interfaz web

Está en `http://localhost:8000`. Es una SPA sin dependencias que cumple una CSP estricta. Funciones:

- Subida con arrastrar y soltar.
- Progreso en vivo de los 6 pasos.
- Lista de DTs con estado, confianza y alertas.
- Pestañas: Resumen, Requerimientos (editar la cobertura), Arquitectura (clasificación, ADR con el catálogo
  de tu empresa, diagrama, componentes), Seguridad y operación, Verificación (resolver alertas, incluir o
  descartar dudosos), Preguntas e Historial.
- Panel de puertas con el botón **Aprobar**, que se habilita solo cuando las 7 pasan.

## API

| Método | Ruta | Descripción |
|---|---|---|
| GET | `/salud` · `/metricas` | Estado y métricas Prometheus (públicas) |
| POST | `/dts` | Sube `archivo` (+ `nombre`) → 202, queda en cola |
| GET | `/dts` · `/dts/{id}` | Trabajos y su estado/paso |
| POST | `/dts/{id}/reintentar` | Reencola un trabajo con error |
| GET | `/dts/{id}/resultado.{md,docx,json,jsonl}` | Descargas |
| GET | `/dts/{id}/dt` | DT + puertas + `aprobable` |
| PUT/POST | `/dts/{id}/decisiones/{clave}` · `/confirmar` · `/decisiones/confirmar-todas` | ADR |
| PATCH | `/dts/{id}/contexto` | Reclasificar (recalcula reglas) |
| PATCH | `/dts/{id}/infraestructura` | Fijar bloque CIDR del IPAM y regiones (recalcula la red) |
| POST | `/dts/{id}/alertas/{i}/resolver` · `/por-confirmar/{i}` · `/preguntas/{i}` | Verificación |
| PUT | `/dts/{id}/requerimientos/{req}/cobertura` | Trazabilidad manual |
| POST | `/dts/{id}/aprobar` · `/reabrir` | Ciclo de vida (422 si las puertas no pasan) |

Los cambios llevan `version` en el cuerpo y el autor en `X-Usuario`. Si defines `DTGEN_API_KEY`, todas las
rutas salvo `/salud` y `/metricas` exigen `X-API-Key`. Detalles completos en `/docs`.

## Escala

- **Cola Redis y workers** (`DTGEN_COLA=redis`): la API solo recibe, revisa y sirve; los workers generan.
  `docker compose up -d --scale worker=4`. La entrega es confiable: si un worker muere a mitad de un trabajo,
  ese trabajo vuelve a la cola al reiniciar. El procesamiento es idempotente. Redis usa AOF, así que la cola
  sobrevive reinicios.
- Sin Redis (`DTGEN_COLA=local`) se usa un pool de hilos en el mismo proceso, y al arrancar se reencolan los trabajos pendientes.
- **Observabilidad:** `/metricas` (Prometheus), logs JSON (`DTGEN_LOG_JSON=true`) con `X-Request-ID`
  correlacionado, y auditoría de cada llamada al LLM.
- **Hoja de ruta para escala global:** el almacenamiento es un puerto (`RepositorioTrabajos`), así que basta un
  adaptador Postgres/S3 para usar varios nodos de API. También faltan SSO/OIDC (para que el autor salga del token
  y no de una cabecera), rate limiting en el API gateway, y Kubernetes con HPA sobre la longitud de la cola. En
  el modelo, varios Ollama o vLLM detrás de un balanceador.
## Personalizar a tu organización

1. `conocimiento/estandares.md`: reemplaza con tus estándares reales (puedes agregar más `.md`).
2. `conocimiento/catalogo_decisiones.yaml`: las decisiones y opciones que tu empresa permite.
3. `conocimiento/reglas.yaml`: controles obligatorios de seguridad, plataforma, deploy y observabilidad.
4. `conocimiento/infraestructura.yaml`: nubes y centro de datos, supernet del IPAM, regiones, servicios homologados.
5. `dtgen/adaptadores/salida/render/plantillas/dt.md.j2`: el formato de tu DT.

## Pruebas

```powershell
C:\venvs\dtgen\Scripts\python -m pytest -q
```

## Próximos pasos sugeridos

- Evaluaciones con 5–10 DTs reales aprobados (cobertura de requerimientos y decisiones correctas).
- Fine-tuning LoRA del modelo pequeño con tus DTs aprobados.
- Observabilidad de prompts con Langfuse/Phoenix (self-hosted).
