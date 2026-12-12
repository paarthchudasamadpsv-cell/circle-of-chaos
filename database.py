"""SQLite for local runs; PostgreSQL when DATABASE_URL is configured."""
import os, json, sqlite3, hashlib, secrets
from pathlib import Path
from datetime import datetime, timezone
from contextlib import contextmanager
from scoring import chocolate_for_score

DB_PATH=Path(__file__).with_name("codata.sqlite3")
ENTRY_FEE=30
PBKDF2_ROUNDS=240_000

def _secret(name,default=""):
    """Read Streamlit Cloud secrets when present, otherwise stay local-safe."""
    try:
        import streamlit as st
        return st.secrets.get(name,default)
    except Exception:
        return default

def _database_url():
    return (os.getenv("DATABASE_URL","").strip() or str(_secret("DATABASE_URL","")).strip())

def is_postgres():
    return bool(_database_url())

@contextmanager
def connect():
    if is_postgres():
        try:
            import psycopg
            from psycopg.rows import dict_row
        except ImportError as e:
            raise RuntimeError("PostgreSQL hosting requires psycopg[binary]. Install requirements.txt.") from e
        url=_database_url().replace("postgres://","postgresql://",1)
        con=psycopg.connect(url,row_factory=dict_row)
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()
    else:
        con=sqlite3.connect(DB_PATH,timeout=20)
        con.row_factory=sqlite3.Row
        con.execute("PRAGMA journal_mode=WAL")
        try:
            yield con
            con.commit()
        except Exception:
            con.rollback(); raise
        finally: con.close()

def _new_pin_hash(pin, salt=None):
    salt=salt or secrets.token_hex(16)
    digest=hashlib.pbkdf2_hmac("sha256",str(pin).encode(),bytes.fromhex(salt),PBKDF2_ROUNDS).hex()
    return salt,digest

def _default_settings():
    pin=os.getenv("CODATA_ADMIN_PIN","") or str(_secret("CODATA_ADMIN_PIN","1234"))
    salt,digest=_new_pin_hash(pin)
    return {
      "event_name":"Circle of Chaos",
      "entry_fee":30,
      "refund_tiers":[{"min_score":0,"refund":0},{"min_score":50,"refund":6},{"min_score":60,"refund":9},{"min_score":70,"refund":12},{"min_score":80,"refund":18},{"min_score":90,"refund":30}],
      "chocolate_threshold":90,
      "cas_weights":{"radial":41.2,"smoothness":29.4,"roundness":29.4},
      "tolerances":{"radial_cv":0.09,"smoothness_error":0.015,"ellipticity_error":0.10},
      "admin_pin_salt":salt,"admin_pin_hash":digest
    }

def _validate_settings(cfg):
    if not str(cfg.get("event_name","")).strip(): raise ValueError("Event name cannot be blank")
    fee=int(cfg.get("entry_fee",0))
    if not 1<=fee<=10000: raise ValueError("Entry fee must be between ₹1 and ₹10,000")
    weights=cfg.get("cas_weights",{})
    vals=[float(weights.get(k,0)) for k in ("radial","smoothness","roundness")]
    if any(v<0 or v>100 for v in vals) or abs(sum(vals)-100)>0.11: raise ValueError("CAS weights must be 0–100 and add up to 100%")
    tol=cfg.get("tolerances",{})
    if any(not 0<float(tol.get(k,0))<=1 for k in ("radial_cv","smoothness_error","ellipticity_error")):
        raise ValueError("Each scoring tolerance must be greater than 0 and at most 1")
    threshold=int(cfg.get("chocolate_threshold",90))
    if not 0<=threshold<=100: raise ValueError("Chocolate threshold must be between 0 and 100")
    tiers=cfg.get("refund_tiers",[])
    if not tiers or int(tiers[0]["min_score"])!=0: raise ValueError("The first refund tier must start at 0")
    starts=[]
    for tier in tiers:
        start=int(tier["min_score"]); refund=int(tier["refund"])
        if not 0<=start<=100 or not 0<=refund<=fee: raise ValueError("Refund tier scores must be 0–100 and refunds cannot exceed the entry fee")
        starts.append(start)
    if starts!=sorted(set(starts)): raise ValueError("Refund tiers must have unique ascending score starts")

def init_db():
    with connect() as c:
        if is_postgres():
            c.execute("""CREATE TABLE IF NOT EXISTS attempts (
              id BIGSERIAL PRIMARY KEY, participant_id TEXT NOT NULL, timestamp TEXT NOT NULL,
              score DOUBLE PRECISION NOT NULL, radial_accuracy DOUBLE PRECISION NOT NULL DEFAULT 0,
              smoothness DOUBLE PRECISION NOT NULL, roundness DOUBLE PRECISION NOT NULL,
              entry_fee INTEGER NOT NULL DEFAULT 30, cashback_owed INTEGER NOT NULL DEFAULT 0,
              cashback_paid INTEGER NOT NULL DEFAULT 0, paid_at TEXT,
              chocolate_owed INTEGER NOT NULL DEFAULT 0, chocolate_given INTEGER NOT NULL DEFAULT 0,
              chocolate_given_at TEXT, method TEXT NOT NULL DEFAULT 'touchscreen'
            )""")
            cols={r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='attempts'").fetchall()}
            additions={"radial_accuracy":"DOUBLE PRECISION NOT NULL DEFAULT 0","chocolate_owed":"INTEGER NOT NULL DEFAULT 0","chocolate_given":"INTEGER NOT NULL DEFAULT 0","chocolate_given_at":"TEXT"}
            for name,definition in additions.items():
                if name not in cols: c.execute(f"ALTER TABLE attempts ADD COLUMN {name} {definition}")
        else:
            c.execute("""CREATE TABLE IF NOT EXISTS attempts (
              id INTEGER PRIMARY KEY, participant_id TEXT NOT NULL, timestamp TEXT NOT NULL,
              score REAL NOT NULL, roundness REAL NOT NULL, smoothness REAL NOT NULL,
              radial_accuracy REAL NOT NULL DEFAULT 0,
              entry_fee INTEGER NOT NULL DEFAULT 30, cashback_owed INTEGER NOT NULL DEFAULT 0,
              cashback_paid INTEGER NOT NULL DEFAULT 0, paid_at TEXT,
              chocolate_owed INTEGER NOT NULL DEFAULT 0, chocolate_given INTEGER NOT NULL DEFAULT 0,
              chocolate_given_at TEXT, method TEXT NOT NULL DEFAULT 'touchscreen'
            )""")
            cols={r[1] for r in c.execute("PRAGMA table_info(attempts)")}
            additions={"radial_accuracy":"REAL NOT NULL DEFAULT 0","chocolate_owed":"INTEGER NOT NULL DEFAULT 0","chocolate_given":"INTEGER NOT NULL DEFAULT 0","chocolate_given_at":"TEXT"}
            for name,definition in additions.items():
                if name not in cols: c.execute(f"ALTER TABLE attempts ADD COLUMN {name} {definition}")
            cols={r[1] for r in c.execute("PRAGMA table_info(attempts)")}
            if {"closure","completeness","stroke_consistency"}&cols:
                c.execute("DROP TABLE IF EXISTS attempts_rebuilt")
                c.execute("""CREATE TABLE attempts_rebuilt (
                  id INTEGER PRIMARY KEY, participant_id TEXT NOT NULL, timestamp TEXT NOT NULL,
                  score REAL NOT NULL, radial_accuracy REAL NOT NULL DEFAULT 0,
                  smoothness REAL NOT NULL, roundness REAL NOT NULL,
                  entry_fee INTEGER NOT NULL DEFAULT 30,
                  cashback_owed INTEGER NOT NULL DEFAULT 0, cashback_paid INTEGER NOT NULL DEFAULT 0,
                  paid_at TEXT, chocolate_owed INTEGER NOT NULL DEFAULT 0,
                  chocolate_given INTEGER NOT NULL DEFAULT 0, chocolate_given_at TEXT,
                  method TEXT NOT NULL DEFAULT 'touchscreen'
                )""")
                fields="id,participant_id,timestamp,score,radial_accuracy,smoothness,roundness,entry_fee,cashback_owed,cashback_paid,paid_at,chocolate_owed,chocolate_given,chocolate_given_at,method"
                c.execute(f"INSERT INTO attempts_rebuilt({fields}) SELECT {fields} FROM attempts")
                c.execute("DROP TABLE attempts")
                c.execute("ALTER TABLE attempts_rebuilt RENAME TO attempts")
        c.execute("CREATE INDEX IF NOT EXISTS idx_attempts_participant ON attempts(participant_id)")
        c.execute("""CREATE TABLE IF NOT EXISTS app_settings (
          id INTEGER PRIMARY KEY CHECK(id=1), value TEXT NOT NULL, updated_at TEXT NOT NULL
        )""")
        row=c.execute("SELECT value FROM app_settings WHERE id=1").fetchone()
        if row is None:
            cfg=_default_settings()
            if is_postgres(): c.execute("INSERT INTO app_settings(id,value,updated_at) VALUES(1,%s,%s)",(json.dumps(cfg),datetime.now(timezone.utc).isoformat()))
            else: c.execute("INSERT INTO app_settings(id,value,updated_at) VALUES(1,?,?)",(json.dumps(cfg),datetime.now(timezone.utc).isoformat()))
def get_settings():
    with connect() as c:
        row=c.execute("SELECT value FROM app_settings WHERE id=1").fetchone()
    return json.loads(row["value"] if is_postgres() else row[0])

def verify_admin_pin(pin,cfg=None):
    cfg=cfg or get_settings()
    salt=cfg["admin_pin_salt"]
    digest=hashlib.pbkdf2_hmac("sha256",str(pin).encode(),bytes.fromhex(salt),PBKDF2_ROUNDS).hex()
    return secrets.compare_digest(digest,cfg["admin_pin_hash"])

def update_settings(cfg,new_pin=None):
    cfg=json.loads(json.dumps(cfg))
    _validate_settings(cfg)
    if new_pin:
        if len(new_pin)<4: raise ValueError("Staff PIN must contain at least four characters")
        cfg["admin_pin_salt"],cfg["admin_pin_hash"]=_new_pin_hash(new_pin)
    with connect() as c:
        if is_postgres(): c.execute("UPDATE app_settings SET value=%s,updated_at=%s WHERE id=1",(json.dumps(cfg),datetime.now(timezone.utc).isoformat()))
        else: c.execute("UPDATE app_settings SET value=?,updated_at=? WHERE id=1",(json.dumps(cfg),datetime.now(timezone.utc).isoformat()))
    return cfg

def save_attempt(participant_id,result,method="touchscreen",settings=None):
    pid=str(participant_id).strip()[:40]
    if not pid: raise ValueError("Enter an anonymous participant ID")
    cfg=settings or get_settings()
    values={"participant_id":pid,"timestamp":datetime.now(timezone.utc).isoformat(timespec="seconds"),"score":result.score,"roundness":result.roundness,"smoothness":result.smoothness,"radial_accuracy":result.radial_accuracy,"entry_fee":int(cfg["entry_fee"]),"cashback_owed":round(result.refund),"chocolate_owed":int(chocolate_for_score(result.score,cfg["chocolate_threshold"])),"method":method}
    with connect() as c:
        if is_postgres():
            cols={r["column_name"] for r in c.execute("SELECT column_name FROM information_schema.columns WHERE table_schema=current_schema() AND table_name='attempts'").fetchall()}
        else: cols={r[1] for r in c.execute("PRAGMA table_info(attempts)")}
        for legacy in ("closure","completeness","stroke_consistency"):
            if legacy in cols: values[legacy]=0
        names=list(values)
        if is_postgres():
            cur=c.execute(f"INSERT INTO attempts({','.join(names)}) VALUES({','.join('%s' for _ in names)}) RETURNING id",tuple(values[n] for n in names))
            return cur.fetchone()["id"]
        cur=c.execute(f"INSERT INTO attempts({','.join(names)}) VALUES({','.join('?' for _ in names)})",tuple(values[n] for n in names))
        return cur.lastrowid

def record_manual(participant_id,score,refund,note="manual",settings=None):
    class R: pass
    r=R(); r.score=float(score); r.roundness=0.; r.smoothness=0.; r.radial_accuracy=0.; r.refund=int(refund)
    return save_attempt(participant_id,r,note,settings)

def list_attempts():
    fields="id,participant_id,timestamp,score,radial_accuracy,smoothness,roundness,entry_fee,cashback_owed,cashback_paid,paid_at,chocolate_owed,chocolate_given,chocolate_given_at,method"
    with connect() as c: return c.execute(f"SELECT {fields} FROM attempts ORDER BY timestamp DESC,id DESC").fetchall()

def mark_paid(ids):
    ids=[int(x) for x in ids]
    if not ids:return
    with connect() as c:
        if is_postgres(): c.executemany("UPDATE attempts SET cashback_paid=1,paid_at=%s WHERE id=%s AND cashback_owed>0",[(datetime.now(timezone.utc).isoformat(timespec="seconds"),i) for i in ids])
        else: c.executemany("UPDATE attempts SET cashback_paid=1,paid_at=? WHERE id=? AND cashback_owed>0",[(datetime.now(timezone.utc).isoformat(timespec="seconds"),i) for i in ids])

def mark_chocolates_given(ids):
    ids=[int(x) for x in ids]
    if not ids:return
    with connect() as c:
        if is_postgres(): c.executemany("UPDATE attempts SET chocolate_given=1,chocolate_given_at=%s WHERE id=%s AND chocolate_owed>0",[(datetime.now(timezone.utc).isoformat(timespec="seconds"),i) for i in ids])
        else: c.executemany("UPDATE attempts SET chocolate_given=1,chocolate_given_at=? WHERE id=? AND chocolate_owed>0",[(datetime.now(timezone.utc).isoformat(timespec="seconds"),i) for i in ids])
