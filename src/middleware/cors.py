from fastapi.middleware.cors import CORSMiddleware
import os

def add_cors(app):
    ENV = os.getenv("ENV", "development")

    if ENV == "production":
        frontend_url = os.getenv("FRONTEND_URL", "")
        if not frontend_url:
            raise RuntimeError("FRONTEND_URL must be set when ENV=production")
        origins = [frontend_url]
    else:
        origins = ["*"]

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_methods=["*"],
        allow_headers=["*"],
        allow_credentials=False
    )