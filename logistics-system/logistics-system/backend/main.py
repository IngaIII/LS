import sys
#sys.path.insert(0, "/home/claude/logistics/backend")
#sys.path.insert(0, "/home/claude/logistics/backend/gl")

sys.path.insert(0, r"C:\Users\ingak\Downloads\logistics-system\logistics-system\backend")
sys.path.insert(0, r"C:\Users\ingak\Downloads\logistics-system\logistics-system\backend\gl")
from fastapi import FastAPI, Depends
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session
from database import engine, get_db, SessionLocal
import models
from routers.api import router
from seed import seed_database
from exports.excel import generate_full_report
import os

models.Base.metadata.create_all(bind=engine)

app = FastAPI(title="Logistics Internal System", version="1.0")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router, prefix="/api/v1")

@app.get("/api/v1/export/full-report.xlsx")
def export_full_report(db: Session = Depends(get_db)):
    output = generate_full_report(db)
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=logistics-report.xlsx"}
    )

@app.on_event("startup")
def startup():
    db = SessionLocal()
    try:
        seed_database(db)
    finally:
        db.close()

# Serve React frontend
FRONTEND_DIST = r"C:\Users\ingak\Downloads\logistics-system\logistics-system\frontend_dist"
if os.path.exists(FRONTEND_DIST):
    app.mount("/assets", StaticFiles(directory=f"{FRONTEND_DIST}/assets"), name="assets")

    @app.get("/{full_path:path}")
    def serve_frontend(full_path: str):
        if full_path.startswith("api/"):
            return None
        index = f"{FRONTEND_DIST}/index.html"
        return FileResponse(index)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="0.0.0.0", port=8000, reload=False)
