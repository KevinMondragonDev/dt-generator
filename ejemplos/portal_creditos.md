# Requerimiento de negocio: Portal de Solicitud de Créditos en Línea

## Contexto
La financiera quiere que sus clientes puedan solicitar créditos personales desde la web y el celular sin ir a una sucursal. Hoy el proceso es en papel y tarda 5 días. El objetivo es dar una respuesta preliminar en menos de 10 minutos.

## Alcance
El cliente se registra con su correo, número de documento de identidad y teléfono. Después llena una solicitud con sus ingresos mensuales, empleador y el monto que desea. El sistema debe consultar el buró de crédito externo para obtener el score del cliente. El buró a veces tarda hasta 30 segundos en responder.

Con el score y los ingresos, el motor de reglas de crédito calcula una oferta preliminar: monto aprobado, tasa y plazo. El cliente puede aceptar o rechazar la oferta. Si la acepta, debe subir una foto de su identificación y un comprobante de ingresos.

Los analistas de crédito (empleados de la financiera) revisan en un backoffice las solicitudes aceptadas, validan los documentos y aprueban o rechazan. El cliente recibe una notificación por correo y SMS en cada cambio de estado.

Al aprobarse, la solicitud se envía al core bancario para el desembolso.

## Requisitos adicionales
- Se esperan unas 2000 personas usando el portal al mismo tiempo en campañas de marketing.
- El portal debe estar disponible 24x7; una caída en campaña significa pérdida directa de ventas.
- Las respuestas de las pantallas deben tardar menos de 2 segundos.
- Se debe cumplir con la ley de protección de datos personales.
- Debe quedar registro de quién aprobó o rechazó cada solicitud.
