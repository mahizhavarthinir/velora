"""Production WSGI entrypoint for VELORA (Waitress / Gunicorn compatible)."""
import os
from app import create_app

env_name = os.getenv("FLASK_ENV", "development").strip().lower()
application = create_app(env_name)
app = application

if __name__ == "__main__":
    from waitress import serve

    host = os.getenv("HOST", "0.0.0.0")
    port = int(os.getenv("PORT", "5000"))
    threads = int(os.getenv("WAITRESS_THREADS", "8"))
    print(f"Serving VELORA via Waitress WSGI on http://{host}:{port} (env={env_name}, threads={threads})")
    serve(application, host=host, port=port, threads=threads)
