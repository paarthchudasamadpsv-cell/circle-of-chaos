"""Vercel-compatible FastAPI entrypoint for Circle of Chaos."""
import base64, csv, hashlib, hmac, io, json, os, time
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel
from PIL import Image

import database
from scoring import analyse_image, ImageAnalysisError, refund_for_score, chocolate_for_score

app = FastAPI(title="Circle of Chaos CODATA")
_initialized = False
_SECRET = os.getenv("CODATA_SESSION_SECRET", "")

def ready():
    global _initialized
    if not os.getenv("DATABASE_URL"):
        raise HTTPException(503, "Hosted database is not configured. Add DATABASE_URL in Vercel project settings.")
    if not _initialized:
        database.init_db()
        _initialized = True

def public_settings(cfg):
    return {k:v for k,v in cfg.items() if k not in ("admin_pin_salt", "admin_pin_hash")}

def issue_token():
    expiry=str(int(time.time())+8*60*60)
    mac=hmac.new(_SECRET.encode(),expiry.encode(),hashlib.sha256).hexdigest()
    return expiry+"."+mac

def require_staff(authorization):
    if not _SECRET:
        raise HTTPException(503,"Staff authentication is not configured. Set CODATA_SESSION_SECRET in Vercel.")
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(401,"Staff sign-in required")
    token=authorization[7:]
    try: expiry,mac=token.split(".",1)
    except ValueError: raise HTTPException(401,"Staff session expired; sign in again")
    expected=hmac.new(_SECRET.encode(),expiry.encode(),hashlib.sha256).hexdigest()
    if not hmac.compare_digest(mac,expected) or int(expiry)<time.time():
        raise HTTPException(401,"Staff session expired; sign in again")

class AnalyzeRequest(BaseModel):
    participant_id: str
    image_data: str
    method: str="touchscreen"

class LoginRequest(BaseModel):
    pin: str

class ManualRequest(BaseModel):
    participant_id: str
    score: int

class SettingsRequest(BaseModel):
    settings: dict[str,Any]
    new_pin: str=""

class IdsRequest(BaseModel):
    ids: list[int]

@app.get("/")
def home():
    return FileResponse(Path(__file__).with_name("index.html"))

@app.get("/api/health")
def health():
    return {"ok":True}

@app.get("/api/settings")
def settings_public():
    ready()
    return public_settings(database.get_settings())

@app.post("/api/analyze")
def analyze(body: AnalyzeRequest):
    ready()
    pid=body.participant_id.strip()[:40]
    if not pid: raise HTTPException(400,"Enter your anonymous participant ID first.")
    try:
        raw=body.image_data.split(",",1)[-1]
        content=base64.b64decode(raw,validate=True)
        if len(content)>3*1024*1024: raise HTTPException(413,"Image is too large. Please use a smaller photo (under 3 MB).")
        pil=Image.open(io.BytesIO(content)).convert("RGB")
        image=np.asarray(pil)
        cfg=database.get_settings()
        result=analyse_image(image,cfg)
    except HTTPException: raise
    except ImageAnalysisError as e: raise HTTPException(422,str(e))
    except Exception: raise HTTPException(400,"That image could not be read. Use a clear photo or redraw the circle.")
    refund=refund_for_score(result.score,cfg["refund_tiers"])
    result.refund=refund
    try: attempt_id=database.save_attempt(pid,result,body.method,cfg)
    except Exception: raise HTTPException(503,"The drawing was scored but could not be saved. Please ask staff for help.")
    return {"id":attempt_id,"score":result.score,"radial_accuracy":result.radial_accuracy,
      "smoothness":result.smoothness,"roundness":result.roundness,"refund":refund,
      "retained":int(cfg["entry_fee"])-refund,"chocolate":chocolate_for_score(result.score,cfg["chocolate_threshold"]),
      "preview":"data:image/jpeg;base64,"+base64.b64encode(cv2.imencode(".jpg",cv2.cvtColor(result.preview,cv2.COLOR_RGB2BGR))[1]).decode()}

@app.post("/api/admin/login")
def admin_login(body:LoginRequest):
    ready()
    if not database.verify_admin_pin(body.pin): raise HTTPException(401,"Incorrect staff PIN")
    return {"token":issue_token()}

@app.get("/api/admin/entries")
def entries(authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization)
    return [dict(r) for r in database.list_attempts()]

@app.get("/api/admin/settings")
def admin_settings(authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization)
    return public_settings(database.get_settings())

@app.put("/api/admin/settings")
def save_settings(body:SettingsRequest,authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization)
    current=database.get_settings()
    updated={**current,**body.settings}
    for key in ("cas_weights","tolerances"):
        if key in body.settings: updated[key]={**current.get(key,{}),**body.settings[key]}
    try: database.update_settings(updated,body.new_pin or None)
    except ValueError as e: raise HTTPException(400,str(e))
    return public_settings(database.get_settings())

@app.post("/api/admin/manual")
def manual(body:ManualRequest,authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization)
    if not 0<=body.score<=100: raise HTTPException(400,"Score must be between 0 and 100")
    cfg=database.get_settings(); refund=refund_for_score(body.score,cfg["refund_tiers"])
    try: database.record_manual(body.participant_id,body.score,refund,settings=cfg)
    except ValueError as e: raise HTTPException(400,str(e))
    return {"ok":True}

@app.post("/api/admin/reconcile/cashback")
def reconcile_cashback(body:IdsRequest,authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization); database.mark_paid(body.ids); return {"ok":True}

@app.post("/api/admin/reconcile/chocolate")
def reconcile_chocolate(body:IdsRequest,authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization); database.mark_chocolates_given(body.ids); return {"ok":True}

@app.get("/api/admin/export.csv")
def export_csv(authorization:str|None=Header(default=None)):
    ready(); require_staff(authorization)
    rows=[dict(r) for r in database.list_attempts()]
    buf=io.StringIO(newline="")
    if rows:
        writer=csv.DictWriter(buf,fieldnames=list(rows[0])); writer.writeheader(); writer.writerows(rows)
    return StreamingResponse(iter([buf.getvalue()]),media_type="text/csv",headers={"Content-Disposition":"attachment; filename=codata_attempts.csv"})
