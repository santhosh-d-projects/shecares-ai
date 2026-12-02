"""Vercel serverless entrypoint for the SheCare AI Flask backend.

Deployment wrapper only — no routes or Supabase logic are changed here.
The Flask app lives in backend/app.py; this file imports it and exposes
it as a WSGI app for Vercel's Python runtime.

Vercel rewrites /api/* to this function, so the Flask app would see
paths like /api/predict. The middleware below strips the leading /api
prefix so the Flask routes (defined as /predict, /doctors, ...) match
unchanged. Local development is unaffected: run backend/app.py directly.

Notes:
- The retrained 11-feature Logistic Regression model IS deployed: its
  parameters live in backend/model_params.json and inference runs in
  backend/model_runtime.py (pure numpy/JSON, no scikit-learn needed at
  runtime — see backend/model_runtime.py). backend/model.pkl (2.4 KB) is
  also included in the deployment for reproducibility; the sklearn
  pipeline itself is never loaded in production.
- Environment variables (SUPABASE_URL, SUPABASE_KEY, FLASK_SECRET_KEY)
  come from the Vercel project settings, not from a .env file.
  Optional LLM vars (NOT set — companion runs rule-based until the user
  adds her own key): OPENROUTER_API_KEY, OPENROUTER_MODEL, GEMINI_API_KEY.
"""

import os
import sys

sys.path.insert(
    0, os.path.join(os.path.dirname(__file__), "..", "backend")
)

from app import app as flask_app  # noqa: E402


class StripApiPrefix:
    """Strip a leading /api from PATH_INFO before dispatching to Flask."""

    def __init__(self, app):
        self.app = app

    def __call__(self, environ, start_response):
        path = environ.get("PATH_INFO", "")
        if path == "/api" or path.startswith("/api/"):
            environ["PATH_INFO"] = path[4:] or "/"
            environ["SCRIPT_NAME"] = environ.get("SCRIPT_NAME", "") + "/api"
        return self.app(environ, start_response)


app = StripApiPrefix(flask_app)
