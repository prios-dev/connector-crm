#!/usr/bin/env python3
"""Entry point for FastAPI server."""
import uvicorn
uvicorn.run("api:app", host="0.0.0.0", port=8003, reload=False)
