"""Servidor local del visor. Ejecutar con python server.py [--port 8765]."""

import argparse
import json
import mimetypes
import secrets
import threading
import time
from collections import OrderedDict
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import unquote, urlsplit

from engine import MAX_FILE_BYTES, StudyError, encode_views, load_study, process

ROOT = Path(__file__).resolve().parent
WEB = ROOT / "web"
DEMO = ROOT / "examples" / "demo.dcm"


class Studies:
    """Almacén temporal acotado. Nunca escribe los archivos de entrada en disco."""

    def __init__(self):
        self.items = OrderedDict()
        self.lock = threading.Lock()

    def _expire(self):
        cutoff = time.monotonic() - 30 * 60
        while self.items and next(iter(self.items.values()))[0] < cutoff:
            self.items.popitem(last=False)

    def expire(self):
        with self.lock:
            self._expire()

    def add(self, study):
        with self.lock:
            self._expire()
            while self.items and (len(self.items) >= 4 or
                                  sum(len(item.source) for _, item in self.items.values()) + len(study.source) > 96 * 1024 * 1024):
                self.items.popitem(last=False)
            identifier = secrets.token_urlsafe(24)
            self.items[identifier] = time.monotonic(), study
            return {"id": identifier, "meta": study.metadata}

    def get(self, identifier):
        with self.lock:
            self._expire()
            if not isinstance(identifier, str) or identifier not in self.items:
                raise ApiError(410, "El estudio ya no está en memoria. Vuelve a cargarlo.")
            _, study = self.items.pop(identifier)
            self.items[identifier] = time.monotonic(), study
            return study


class ApiError(Exception):
    def __init__(self, status, message):
        super().__init__(message)
        self.status = status


class LocalServer(ThreadingHTTPServer):
    def __init__(self, port):
        self.studies = Studies()
        self.processing_slots = threading.BoundedSemaphore(2)
        super().__init__(("127.0.0.1", port), Handler)

    def service_actions(self):
        self.studies.expire()


class Handler(BaseHTTPRequestHandler):
    timeout = 30

    def log_message(self, *args):
        # Evita registrar peticiones que puedan contener información del estudio.
        pass

    def send_bytes(self, status, content, mime):
        self.send_response(status)
        self.send_header("Content-Type", mime)
        self.send_header("Content-Length", str(len(content)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.end_headers()
        self.wfile.write(content)

    def send_json(self, status, payload):
        self.send_bytes(status, json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8"),
                        "application/json; charset=utf-8")

    def check_source(self):
        port = self.server.server_port
        hosts = {f"127.0.0.1:{port}", f"localhost:{port}"}
        if port == 80:
            hosts.update(("127.0.0.1", "localhost"))
        host = self.headers.get("Host", "").lower()
        origin = self.headers.get("Origin")
        if host not in hosts or (origin is not None and origin != f"http://{host}"):
            raise ApiError(403, "Abre el visor en la dirección local que indica el servidor.")
        if self.headers.get("Sec-Fetch-Site") == "cross-site" and self.path.startswith("/api/"):
            raise ApiError(403, "Esta operación solo está disponible desde el visor local.")

    def read_body(self, maximum):
        try:
            length = int(self.headers.get("Content-Length", ""))
        except ValueError:
            raise ApiError(411, "Falta la longitud del contenido.") from None
        if length <= 0:
            raise ApiError(400, "El contenido está vacío.")
        if length > maximum:
            raise ApiError(413, "El contenido supera el tamaño permitido.")
        body = self.rfile.read(length)
        if len(body) != length:
            raise ApiError(400, "La transferencia no se completó.")
        return body

    def static_file(self, route):
        requested = unquote(route).lstrip("/") or "index.html"
        path = (WEB / requested).resolve()
        if not path.is_relative_to(WEB) or not path.is_file():
            raise ApiError(404, "Recurso no encontrado.")
        mime = "text/javascript" if path.suffix in (".js", ".mjs") else mimetypes.guess_type(path.name)[0]
        self.send_bytes(HTTPStatus.OK, path.read_bytes(), mime or "application/octet-stream")

    def handle_api(self, route):
        if route == "/api/demo" and self.command == "GET":
            if not DEMO.is_file():
                raise ApiError(503, "Falta el archivo DICOM de demostración en examples/demo.dcm.")
            return self.server.studies.add(load_study(DEMO.read_bytes()))
        if route == "/api/study" and self.command == "POST":
            return self.server.studies.add(load_study(self.read_body(MAX_FILE_BYTES)))
        if route == "/api/process" and self.command == "POST":
            try:
                options = json.loads(self.read_body(8192))
            except (UnicodeDecodeError, ValueError):
                raise ApiError(400, "Los parámetros deben ser un objeto JSON válido.") from None
            if not isinstance(options, dict):
                raise ApiError(400, "Los parámetros deben ser un objeto JSON.")
            study = self.server.studies.get(options.get("id"))
            return encode_views(process(study, options))
        raise ApiError(404, "Operación no encontrada.")

    def dispatch(self):
        try:
            self.check_source()
            route = urlsplit(self.path).path
            if self.command == "GET" and not route.startswith("/api/"):
                self.static_file(route)
                return
            if not self.server.processing_slots.acquire(timeout=5):
                raise ApiError(503, "El procesador está ocupado. Vuelve a intentarlo.")
            try:
                response = self.handle_api(route)
                self.send_json(200, response)
            finally:
                self.server.processing_slots.release()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
            pass
        except StudyError as exc:
            self.send_json(422, {"error": str(exc)})
        except ApiError as exc:
            self.send_json(exc.status, {"error": str(exc)})
        except (TimeoutError, OSError, ValueError):
            self.send_json(400, {"error": "No se pudo completar la solicitud."})
        except Exception:
            self.send_json(500, {"error": "No se pudo procesar el estudio."})

    do_GET = dispatch
    do_POST = dispatch


def main():
    parser = argparse.ArgumentParser(description="Inicia el visor DICOM en este equipo.")
    parser.add_argument("--port", type=int, default=8765, help="puerto local (predeterminado: 8765)")
    args = parser.parse_args()
    with LocalServer(args.port) as server:
        print(f"Abre http://127.0.0.1:{server.server_port} en tu navegador. Ctrl+C para salir.", flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
