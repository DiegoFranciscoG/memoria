# Política de seguridad

## Reportar una vulnerabilidad
No abras un issue público. Escríbeme por GitHub (perfil DiegoFranciscoG) con los pasos para
reproducir el problema. Respondo en un máximo de 7 días.

## Modelo de amenazas
MEMORIA guarda datos personales de quien usa el agente. Protege contra:
- **Fugas por persistencia:** secretos o datos personales escritos en disco o en copias de la base.
- **Fugas por red:** recuerdos enviados a un servicio externo sin que el usuario lo sepa.
- **Cruce entre agentes:** un agente que lee o borra la memoria de otro.
- **Inyección:** texto del usuario o del modelo interpretado como SQL o como sintaxis FTS5.

No protege contra alguien con acceso a tu cuenta del sistema operativo: el archivo no está cifrado
(está en el roadmap).

## Prácticas aplicadas
- Filtro de privacidad antes de vectorizar, indexar o escribir (claves de API, JWT, claves privadas,
  contraseñas, URI con credenciales, correos, teléfonos, cédula/RUC con módulo 10, tarjetas con
  Luhn). Modo `reject` para rechazar en vez de tapar. La metadata con datos sensibles se rechaza.
- Base creada con permisos `600`; `secure_delete=ON`, `journal_mode=DELETE` y `VACUUM` al olvidar.
- SQL siempre parametrizado; los términos de búsqueda se citan antes de llegar a FTS5.
- Sin red por defecto. El embedder de Ollama solo acepta `http`/`https` y direcciones de esta
  máquina, salvo `MEMORIA_ALLOW_REMOTE_EMBEDDER=1`.
- Servidor MCP: namespace fijado por configuración, argumentos validados contra el esquema y
  rechazo de argumentos extra.
- Cero dependencias en ejecución. Escaneo de secretos con gitleaks en cada push y pull request;
  Dependabot para acciones de GitHub y dependencias de desarrollo.
- Docker multi-stage con imagen de versión fija, usuario sin privilegios y healthcheck; en Compose,
  sistema de archivos de solo lectura, sin capacidades y `no-new-privileges`.
- Configuración solo por variables de entorno; `.env` y las bases `*.db` no se versionan.
