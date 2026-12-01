# Device API

A small modular FastAPI service for registering and managing network devices. Routes handle HTTP requests, the service layer applies device rules, the SQLAlchemy repository stores data, and the events module creates alerts when a device goes offline.

Device and alert data is stored in the `netpulse.db` SQLite database in the server's working directory and persists across server restarts.

## Setup

From the project root, create and activate a virtual environment, then install the dependencies:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Run

Start the development server from the project root:

```bash
python -m uvicorn app.main:app --reload
```

Open [http://127.0.0.1:8000/docs](http://127.0.0.1:8000/docs) for the interactive Swagger UI. The generated OpenAPI document is at [http://127.0.0.1:8000/openapi.json](http://127.0.0.1:8000/openapi.json).

Uvicorn is the ASGI server, and FastAPI is the ASGI application. ASGI supports async endpoints such as the simulated probe, while the older WSGI interface is synchronous. In this small lab, the async probe currently performs a synchronous SQLAlchemy lookup, which can block the event loop; production code should offload that lookup to a worker thread or use an async database driver.

Run the standalone asynchronous probe timing demo from the project root (no database or API server required):

```bash
python -m examples.async_probe_demo
```

Run the standalone CRUD demo with a temporary SQLite database:

```bash
python examples/sqlite_crud_demo.py
```

## Logging

Application events are JSON lines; Uvicorn startup and access logs remain plain text. A request completion event includes fields such as `event`, `level`, `timestamp`, `request_id`, `method`, `path`, `status_code`, and `duration_ms`. Device events also include `device_id`.

`request_id` correlates events from one HTTP request; `device_id` identifies a device across requests. Clients can supply an `X-Request-ID` containing 1-64 letters, digits, underscores, or hyphens; otherwise the application generates one. The response includes the accepted ID.

INFO records normal workflows and request completions, WARNING records handled domain errors, and ERROR records unexpected exceptions with a sanitized stack trace. Logs exclude request bodies and query strings.

Structured logs mask known sensitive top-level field names as a last-resort safety net. Developers must still avoid logging whole request bodies, personal data, and nested sensitive structures; nested values and sensitive content in otherwise safe fields are not redacted.

## Endpoints

- `POST /devices` registers a device and returns `201`.
- `GET /devices` lists registered devices.
- `GET /devices/summary` returns device totals, status counts, and sorted unique device types.
- `GET /devices/{device_id}` retrieves a device.
- `PATCH /devices/{device_id}/status` updates a device to `online` or `offline`.
- `GET /alerts` lists offline alerts. An alert is created when an existing device changes from `online` to `offline`.
- `GET /health` returns `{"status":"ok"}`.

Device types are `router`, `switch`, or `server`; IP addresses must be IPv4. Status defaults to `online` when omitted during registration.

## Tests

Run the service tests from the project root:

```bash
python -m pytest -q
```
