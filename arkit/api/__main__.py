"""Run:  python -m arkit.api   (serves the dashboard backend on http://127.0.0.1:8000)"""
import uvicorn

if __name__ == "__main__":
    uvicorn.run("arkit.api.main:app", host="127.0.0.1", port=8000, reload=True)
