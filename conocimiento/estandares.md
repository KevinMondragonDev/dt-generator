# Estándares de arquitectura (EJEMPLO: reemplazar por los de tu organización)

## Patrones de arquitectura
Por defecto se prefiere un monolito modular. Solo se aprueban microservicios cuando hay al menos dos dominios de negocio con ciclos de cambio distintos o requisitos de escalado independientes. Serverless se reserva para procesos disparados por eventos o con uso esporádico.

## Integración
Las integraciones con sistemas externos de terceros (burós de crédito, pasarelas, proveedores de identidad) deben aislarse detrás de un adaptador. Si el tercero puede tardar más de 2 segundos o tiene disponibilidad menor a 99.9%, la integración debe ser asíncrona con reintentos y cola de mensajes fallidos. Las notificaciones (correo, SMS, push) siempre son asíncronas.

## Datos
PostgreSQL es la base de datos relacional estándar. MongoDB solo con aprobación del comité de arquitectura. Cada servicio es dueño de su esquema; está prohibido compartir tablas entre servicios.

## Identidad
Los empleados se autentican con el SSO corporativo (OIDC). Los clientes externos usan la plataforma CIAM corporativa; no se permite construir login propio. Los backoffice internos que operan sobre datos de clientes usan SSO corporativo con roles.

## Deploy y ambientes
Todo se despliega con pipelines CI/CD. Las aplicaciones de criticidad alta usan blue-green con rollback automático por métricas. Ningún despliegue a producción sin pruebas de humo automatizadas.

## Plataforma
La nube corporativa es la plataforma estándar. Kubernetes administrado solo para soluciones de microservicios. Para aplicaciones simples se usa PaaS de contenedores.
