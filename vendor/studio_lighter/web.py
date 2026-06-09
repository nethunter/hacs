"""Flask web interface for Studio Lighter."""

from __future__ import annotations

import atexit
import os
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

from flask import Flask, current_app, jsonify, redirect, request, send_from_directory

from .control import ProtocolNotImplementedError
from .proxy_session import ProxySession
from .storage import StateStore
from .web_service import WebService

STATIC_DIR = Path(__file__).resolve().parent / "web_static"
PROJECT_ROOT = Path(__file__).resolve().parents[2]
FRONTEND_DIR = PROJECT_ROOT / "web_frontend"


def create_app(
    store: StateStore,
    *,
    proxy_address: str | None = None,
    autoconnect: bool = True,
    service: WebService | None = None,
    frontend_dev_url: str | None = None,
) -> Flask:
    app = Flask(__name__, static_folder=str(STATIC_DIR), static_url_path="/static")
    proxy_session = service.proxy if service is not None else ProxySession()
    resolved_service = service or WebService(
        store,
        proxy_session=proxy_session,
        default_proxy_address=proxy_address,
    )
    app.config["web_service"] = resolved_service
    app.config["proxy_session"] = proxy_session

    @app.get("/")
    def index() -> Any:
        if frontend_dev_url:
            return redirect(frontend_dev_url)
        return send_from_directory(STATIC_DIR, "index.html")

    @app.get("/api/lights")
    def list_lights() -> Any:
        return jsonify(_service().list_lights())

    @app.post("/api/scan")
    def scan_devices() -> Any:
        payload = request.get_json(silent=True) or {}
        timeout = float(payload.get("timeout", 10.0))
        return jsonify(_service().scan_devices(timeout=timeout))

    @app.post("/api/lights/provision")
    def provision_light() -> Any:
        payload = request.get_json(silent=True) or {}
        address = payload.get("address")
        if not address:
            return jsonify({"error": "address is required"}), 400
        result = _service().provision_light(
            address=str(address),
            name=payload.get("name"),
            model=payload.get("model"),
            skip_config=bool(payload.get("skip_config", False)),
            scan_timeout=float(payload.get("scan_timeout", 10.0)),
        )
        return jsonify(result), 201

    @app.get("/api/proxy")
    def proxy_status() -> Any:
        return jsonify(_service().proxy_status())

    @app.post("/api/proxy/connect")
    def proxy_connect() -> Any:
        payload = request.get_json(silent=True) or {}
        result = _service().connect_proxy(
            address=payload.get("address"),
            scan_timeout=float(payload.get("scan_timeout", 10.0)),
        )
        return jsonify(result)

    @app.delete("/api/lights/<address>")
    def delete_light(address: str) -> Any:
        force_local = request.args.get("force_local", "").lower() in {"1", "true", "yes"}
        result = _service().delete_light(address, force_local=force_local)
        return jsonify(result)

    @app.patch("/api/lights/<address>")
    def update_light(address: str) -> Any:
        payload = request.get_json(silent=True) or {}
        result = _service().update_light(
            address,
            name=payload.get("name"),
            model=payload.get("model"),
        )
        return jsonify(result)

    @app.patch("/api/lights/<address>/state")
    def apply_light_state(address: str) -> Any:
        payload = request.get_json(silent=True) or {}
        if not payload:
            return jsonify({"error": "state payload is required"}), 400
        result = _service().apply_light_state(address, payload)
        return jsonify(result)

    @app.get("/api/scenes")
    def list_scenes() -> Any:
        return jsonify(_service().list_scenes())

    @app.post("/api/scenes")
    def save_scene() -> Any:
        payload = request.get_json(silent=True) or {}
        name = payload.get("name")
        light_states = payload.get("light_states")
        if not name:
            return jsonify({"error": "name is required"}), 400
        if not light_states:
            return jsonify({"error": "light_states is required"}), 400
        result = _service().save_scene(str(name), light_states)
        return jsonify(result), 201

    @app.post("/api/scenes/<name>/apply")
    def apply_scene(name: str) -> Any:
        payload = request.get_json(silent=True) or {}
        result = _service().apply_scene(name, delay_seconds=float(payload.get("delay", 0.0)))
        return jsonify(result)

    @app.delete("/api/scenes/<name>")
    def delete_scene(name: str) -> Any:
        _service().delete_scene(name)
        return jsonify({"deleted": name})

    @app.errorhandler(KeyError)
    def handle_key_error(error: KeyError) -> Any:
        return jsonify({"error": str(error)}), 404

    @app.errorhandler(ValueError)
    def handle_value_error(error: ValueError) -> Any:
        return jsonify({"error": str(error)}), 400

    @app.errorhandler(ProtocolNotImplementedError)
    def handle_protocol_error(error: ProtocolNotImplementedError) -> Any:
        return jsonify({"error": str(error)}), 501

    @app.errorhandler(RuntimeError)
    def handle_runtime_error(error: RuntimeError) -> Any:
        return jsonify({"error": str(error)}), 500

    @app.errorhandler(TimeoutError)
    def handle_timeout_error(error: TimeoutError) -> Any:
        return jsonify({"error": str(error) or "proxy operation timed out"}), 504

    def shutdown_proxy() -> None:
        proxy_session.stop()

    atexit.register(shutdown_proxy)

    if autoconnect and _should_autoconnect(app):
        gateway = proxy_address or resolved_service.default_gateway()
        if gateway is not None:
            _start_proxy_autoconnect(app, resolved_service, gateway)

    return app


def _start_proxy_autoconnect(app: Flask, service: WebService, gateway: str) -> None:
    def _connect() -> None:
        with app.app_context():
            try:
                service.connect_proxy(gateway)
                app.logger.info("proxy connected to %s", gateway)
            except Exception as error:
                app.logger.warning("proxy autoconnect failed: %s", error)

    threading.Thread(target=_connect, daemon=True, name="proxy-autoconnect").start()


def _service() -> WebService:
    return current_app.config["web_service"]


def _should_autoconnect(app: Flask) -> bool:
    if not app.debug:
        return True
    return os.environ.get("WERKZEUG_RUN_MAIN") == "true"


def run_server(
    store: StateStore,
    *,
    host: str = "127.0.0.1",
    port: int = 8765,
    debug: bool = False,
    proxy_address: str | None = None,
    frontend_dev: bool = False,
    frontend_port: int = 5173,
) -> None:
    frontend_dev_url = None
    if frontend_dev:
        frontend_host = _frontend_host(host)
        frontend_dev_url = f"http://{frontend_host}:{frontend_port}"
        _start_frontend_dev_server(
            host=frontend_host,
            port=frontend_port,
            api_url=f"http://{_api_host(host)}:{port}",
        )
        print(f"Vue dev server: {frontend_dev_url}", flush=True)

    app = create_app(
        store,
        proxy_address=proxy_address,
        autoconnect=True,
        frontend_dev_url=frontend_dev_url,
    )
    app.run(host=host, port=port, debug=debug, use_reloader=debug, threaded=True)


def _start_frontend_dev_server(*, host: str, port: int, api_url: str) -> None:
    pnpm = shutil.which("pnpm")
    if pnpm is None:
        raise RuntimeError("pnpm is required for --frontend-dev; install pnpm or run the built UI")
    if not FRONTEND_DIR.exists():
        raise RuntimeError(f"frontend directory does not exist: {FRONTEND_DIR}")

    env = os.environ.copy()
    env["STUDIO_LIGHTER_API_URL"] = api_url
    process = subprocess.Popen(
        [pnpm, "run", "dev", "--", "--host", host, "--port", str(port)],
        cwd=FRONTEND_DIR,
        env=env,
    )

    def stop_frontend() -> None:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                process.kill()

    atexit.register(stop_frontend)


def _api_host(host: str) -> str:
    return "127.0.0.1" if host in {"0.0.0.0", "::"} else host


def _frontend_host(host: str) -> str:
    return "127.0.0.1" if host in {"0.0.0.0", "::"} else host
