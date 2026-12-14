## Estado del proyecto
El objetivo es cargar los reportes de gas de ENARGAS en PostgreSQL y usar esos datos para armar un dashboard.
### Ingesta
- Hecho. Prepare PostgreSQL local con Docker y probe el cargador con los siete Excel. La prueba verificó 21 registros en una base temporal.
- Pendiente. Crear las tablas definitivas, cargar todos los datos y comparar los conteos y totales con los archivos originales.
### Infraestructura
- Hecho. Prepare el contenedor de Terraform, el Makefile y la configuración de acceso a AWS.
- Pendiente. Crear la red y los permisos. Después levantar EC2, probar el acceso desde internet y conectarla a un RDS privado de una sola zona.

El modelo analítico y el dashboard vienen después de validar la carga completa.
