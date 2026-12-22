# PackFlow con Docker

Un solo contenedor sirve la app web y la API en el puerto **10000**. La base de datos es
**SQLite** (incluye clientes, órdenes, envíos, usuarios e imágenes de productos) y vive en el
volumen Docker `packflow_packflow-data`, que sobrevive a reinicios, actualizaciones y
reinicios del equipo.

---

## 1. Instalar en otro computador (paquete)

### Requisitos del equipo destino
- Windows 10/11 con **Docker Desktop** instalado y en estado *Engine running*.
- **Virtualización activada en la BIOS** (Intel VT-x / AMD-V). Si Docker muestra
  *"Virtualization is disabled in firmware"*, hay que activarla antes.
- No necesita Python, Node ni el código fuente.

### Contenido del paquete (`dist\packflow-bundle`)
| Archivo | Qué es |
| --- | --- |
| `packflow-image.tar` | La imagen Docker ya construida (app + API). |
| `seed\packflow.db` | Copia completa de la base de datos. |
| `docker-compose.yml` | Definición del servicio, volumen y puerto. |
| `.env.example` / `.env` | Configuración y secretos (Clerk, SMTP, Slack…). |
| `install.ps1` | Instalador. |
| `restore.ps1` | Restaura un backup de la base. |

### Pasos
1. Copiar la carpeta del paquete al equipo destino, por ejemplo a `C:\PackFlow`.
2. Si el paquete no trae `.env`, copiar `.env.example` como `.env` y completar al menos
   `CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY`, `CLERK_AUTHORIZED_PARTIES` y `AUTH_APP_URL`
   (ver *Acceso desde otros equipos*).
3. En PowerShell, dentro de la carpeta:
   ```powershell
   powershell -ExecutionPolicy Bypass -File .\install.ps1
   ```
   Carga la imagen, crea el volumen, **restaura `seed\packflow.db` la primera vez**, arranca
   el contenedor, espera a que `/api/health` responda y abre http://localhost:10000.

El contenedor tiene `restart: unless-stopped`: vuelve a arrancar solo cuando Docker Desktop
inicia. Activar en Docker Desktop *Settings → General → Start Docker Desktop when you sign in*.

> La base del paquete solo se aplica si el volumen está vacío. Si ya existe una base en el
> equipo, nunca se sobrescribe (el log muestra `Using existing database`).

### Acceso desde otros equipos de la red
Los usuarios abren `http://<IP-del-equipo>:10000`. Esa dirección tiene que estar en `.env`:
```
CLERK_AUTHORIZED_PARTIES=http://localhost:10000,http://192.168.1.50:10000
AUTH_APP_URL=http://192.168.1.50:10000
```
Después: `docker compose up -d` (recrea el contenedor con la nueva configuración). Si no está
en la lista, el inicio de sesión funciona pero la API responde 401. También hay que permitir
el puerto 10000 en el Firewall de Windows del equipo servidor.

---

## 2. Crear el paquete (equipo de origen)

```powershell
powershell -ExecutionPolicy Bypass -File deploy\export.ps1                     # base de backend\data\packflow.db
powershell -ExecutionPolicy Bypass -File deploy\export.ps1 -From volume        # base del volumen Docker
powershell -ExecutionPolicy Bypass -File deploy\export.ps1 -IncludeEnv -Zip    # + .env con secretos, + .zip
```
El script construye la imagen, copia la base de forma consistente (API de backup de SQLite,
seguro aunque la app esté en uso), ejecuta `integrity_check`, muestra el conteo de filas por
tabla y guarda la imagen. Resultado: `dist\packflow-bundle` (y `dist\packflow-bundle.zip`).

> **El paquete contiene datos reales** (clientes, órdenes, usuarios) y, con `-IncludeEnv`,
> contraseñas y claves. Compartir solo por un canal privado. `dist/` y `seed/` están en
> `.gitignore` y `.dockerignore`: nunca llegan a git ni dentro de la imagen.

---

## 3. Operación diaria

```powershell
docker compose ps                 # estado (debe decir healthy)
docker compose logs -f app        # logs
docker compose restart app
docker compose down               # detener (los datos se conservan)
```
`docker compose down -v` **borra el volumen con la base de datos**. No usarlo salvo que se
quiera empezar de cero.

### Backup de la base
```powershell
docker compose cp app:/app/data/packflow.db .\packflow-backup-$(Get-Date -Format yyyyMMdd).db
```

### Restaurar un backup (reemplaza la base actual)
```powershell
powershell -ExecutionPolicy Bypass -File .\restore.ps1 .\packflow-backup-20261127.db
```
No usar `docker compose cp` para restaurar: deja el archivo con dueño root y la app queda
sin poder escribir en la base.

### Actualizar a una versión nueva
En el equipo de origen generar un paquete nuevo. En el destino copiar solo
`packflow-image.tar` (y `docker-compose.yml` si cambió) y ejecutar `install.ps1`. El volumen
existente se mantiene; las migraciones de esquema se aplican solas al arrancar. Hacer un
backup antes.

---

## 4. Desde el repositorio (desarrolladores)

| Archivo | Uso |
| --- | --- |
| `Dockerfile` | Multi-stage. `runtime` (por defecto, también lo usa Render), `backend-dev`, `frontend-dev`. |
| `docker-compose.yml` | Servicio de producción (solo imagen; es el que va en el paquete). |
| `docker-compose.override.yml` | Se carga solo en el repo: agrega el `build`. |
| `compose.dev.yml` | Desarrollo con hot reload: API :8001 + Vite :5173. |
| `docker/entrypoint.sh` | Restaura `seed/packflow.db` en un volumen vacío y arranca uvicorn. |
| `deploy/` | `export.ps1`, `install.ps1`, `restore.ps1`, `backup_db.py`. |

```powershell
docker compose up -d --build                    # producción local, http://localhost:10000
docker compose -f compose.dev.yml up --build    # desarrollo, http://localhost:5173
```
Para arrancar el stack local con la base actual, copiar `backend\data\packflow.db` a
`seed\packflow.db` antes del primer `up`.

## Variables de entorno

Todas se leen de `.env` (`env_file`); ver `.env.example`.

| Variable | Default | Descripción |
| --- | --- | --- |
| `PACKFLOW_PORT` | `10000` | Puerto del equipo donde se publica la app. |
| `CLERK_PUBLISHABLE_KEY`, `CLERK_SECRET_KEY` | — | Obligatorias: sin ellas la API responde 503. |
| `CLERK_AUTHORIZED_PARTIES`, `AUTH_APP_URL` | — | URLs desde las que se usa la app. |
| `AUTH_BOOTSTRAP_ADMINS` | — | Emails que se crean como administradores al arrancar. |
| `SMTP_*`, `EMAIL_*` | — | Correo de recogida a clientes. |
| `SLACK_*` | — | Notificaciones a Slack. |
| `PACKFLOW_SEED_REFERENCE_CATALOG` | `false` | `true` agrega el catálogo demo (solo para instalaciones vacías). |
| `DATABASE_URL` | vacío | Si apunta a PostgreSQL, se usa en lugar de SQLite. |

## Render

`render.yaml` usa el mismo `Dockerfile` (stage `runtime`); el despliegue no cambia. Ver
[DEPLOY.md](DEPLOY.md).
