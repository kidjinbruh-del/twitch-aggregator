"""Run the backend with uvicorn.

Usage:  python run.py
"""
import uvicorn

from app.config import settings

if __name__ == "__main__":
    uvicorn.run(
        "app.main:app",
        host=settings.host,
        port=settings.backend_port,
        reload=True,
        log_level=settings.log_level.lower(),
    )