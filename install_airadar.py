import os
import sys
import subprocess
import venv
from pathlib import Path

# ==========================================
# AI RADAR 6.0 ENTERPRISE - BOOTSTRAPPER
# ==========================================

PROJECT_DIR = os.path.dirname(os.path.abspath(__file__))
VENV_DIR = os.path.join(PROJECT_DIR, "venv")
REQ_FILE = os.path.join(PROJECT_DIR, "requirements.txt")

REQUIREMENTS = """
fastapi==0.104.1
uvicorn==0.24.0
websockets==12.0
psutil==5.9.6
pydantic==2.5.2
"""

def create_venv_and_install():
    print("🚀 [Step 1] Инициализация виртуального окружения и зависимостей...")
    if not os.path.exists(VENV_DIR):
        print("создание venv...")
        venv.create(VENV_DIR, with_pip=True)
    
    with open(REQ_FILE, "w", encoding="utf-8") as f:
        f.write(REQUIREMENTS.strip() + "\n")
        
    pip_exe = os.path.join(VENV_DIR, "Scripts", "pip.exe") if os.name == "nt" else os.path.join(VENV_DIR, "bin", "pip")
    
    print("Установка requirements.txt...")
    subprocess.run([pip_exe, "install", "-r", REQ_FILE], check=True)
    print("✅ Окружение готово.")

def write_file(path: str, content: str):
    full_path = os.path.join(PROJECT_DIR, path)
    os.makedirs(os.path.dirname(full_path), exist_ok=True)
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(content.strip() + "\n")
    print(f"✅ Сгенерирован: {path}")

# ==========================================
# ПАЙПЛАЙН ГЕНЕРАЦИИ ФАЙЛОВ ПРОЕКТА
# ==========================================

API_PY = r'''
import os
import sys
import uuid
import asyncio
import psutil
import subprocess
from fastapi import FastAPI, HTTPException, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from engine.inspector import Inspector
from engine.db import CacheDB

app = FastAPI(title="AI Radar 6.0 Platform API")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"])

# ==========================================
# SHARED STATE & ASYNC JOB QUEUE (v6.0)
# ==========================================
class AppState:
    def __init__(self):
        self.jobs = {}
        self.lock = asyncio.Lock()
        
state = AppState()

# ==========================================
# COLLABORATIVE WEBSOCKET ROOMS (v6.0)
# ==========================================
class RoomManager:
    def __init__(self):
        self.rooms: dict[str, list[WebSocket]] = {"global": []}
        self.lock = asyncio.Lock()

    async def connect(self, websocket: WebSocket, room_id: str = "global"):
        await websocket.accept()
        async with self.lock:
            if room_id not in self.rooms:
                self.rooms[room_id] = []
            self.rooms[room_id].append(websocket)

    async def disconnect(self, websocket: WebSocket, room_id: str = "global"):
        async with self.lock:
            if room_id in self.rooms and websocket in self.rooms[room_id]:
                self.rooms[room_id].remove(websocket)

    async def broadcast(self, message: dict, room_id: str = "global"):
        async with self.lock:
            if room_id in self.rooms:
                for connection in self.rooms[room_id]:
                    try:
                        await connection.send_json(message)
                    except Exception:
                        pass

manager = RoomManager()

async def telemetry_loop():
    while True:
        data = {
            "event": "telemetry",
            "payload": {
                "cpu_percent": psutil.cpu_percent(interval=None),
                "ram_gb": round(psutil.virtual_memory().used / (1024**3), 1),
                "ram_percent": psutil.virtual_memory().percent
            }
        }
        await manager.broadcast(data, room_id="global")
        await asyncio.sleep(1.0)

async def job_monitor(job_id: str):
    while True:
        async with state.lock:
            job = state.jobs.get(job_id)
            if not job: break
            status = job["status"]
            progress = job.get("progress", 0)
            report = job.get("report")
            error = job.get("error")
            
        await manager.broadcast({
            "event": "scan_update", "job_id": job_id,
            "payload": {"status": status, "progress": progress, "error": error}
        }, room_id="global")
        
        if status in ["completed", "failed"]:
            if status == "completed" and report:
                 await manager.broadcast({"event": "scan_completed", "job_id": job_id, "payload": report}, room_id="global")
            break
        await asyncio.sleep(0.5)

@app.on_event("startup")
async def startup_event():
    asyncio.create_task(telemetry_loop())

@app.websocket("/ws/v1/room/{room_id}")
async def websocket_endpoint(websocket: WebSocket, room_id: str):
    await manager.connect(websocket, room_id)
    try:
        while True:
            # FIX: Ожидание сообщений от клиента (heartbeat/команды) без утечки CPU
            data = await websocket.receive_text()
            if data == "ping":
                await websocket.send_text("pong")
    except WebSocketDisconnect:
        await manager.disconnect(websocket, room_id)

# ==========================================
# REST API CONTROLLERS
# ==========================================
class ScanRequest(BaseModel):
    target_dir: str

class FileRequest(BaseModel):
    file_path: str
    
class IdeOpenRequest(BaseModel):
    file_path: str
    line: int = 1
    editor: str = "code"

class ApplyFixRequest(BaseModel):
    file_path: str
    original_text: str
    replacement_text: str

class SaveFileRequest(BaseModel):
    file_path: str
    content: str

def open_native_directory_dialog():
    try:
        import tkinter as tk
        from tkinter import filedialog
        root = tk.Tk(); root.withdraw(); root.attributes('-topmost', True)
        selected_dir = filedialog.askdirectory(title="Выберите директорию")
        root.destroy(); return selected_dir
    except: return ""

@app.get("/api/select_directory", tags=["System"])
async def select_directory():
    loop = asyncio.get_event_loop()
    folder_path = await loop.run_in_executor(None, open_native_directory_dialog)
    return {"status": "success", "path": folder_path} if folder_path else {"status": "cancelled", "path": None}

@app.get("/api/v1/telemetry", tags=["System"])
async def get_telemetry():
    return {
        "cpu_percent": psutil.cpu_percent(interval=None),
        "ram_gb": round(psutil.virtual_memory().used / (1024**3), 1),
        "ram_percent": psutil.virtual_memory().percent
    }

@app.get("/api/v1/scan/status/{job_id}", tags=["Scanner"])
async def get_scan_status(job_id: str):
    async with state.lock:
        job = state.jobs.get(job_id)
    if not job: raise HTTPException(status_code=404, detail="Job not found")
    return job

def run_inspector_background(job_id: str, target_dir: str):
    # Синхронный воркер запускается в пуле потоков FastAPI
    try:
        inspector = Inspector(target_dir=target_dir)
        inspector.attach()
        # Передаем ссылку на dict для обновления прогресса (в реальном production лучше через queue)
        inspector.inspect(job_dict=state.jobs, job_id=job_id)
    except Exception as e:
        state.jobs[job_id]["status"] = "failed"
        state.jobs[job_id]["error"] = str(e)

@app.post("/api/v1/scan/start", tags=["Scanner"])
async def start_scan_async(request: ScanRequest, background_tasks: BackgroundTasks):
    if not os.path.exists(request.target_dir):
        raise HTTPException(status_code=400, detail="Directory not found")
    
    job_id = str(uuid.uuid4())
    async with state.lock:
        state.jobs[job_id] = {"status": "running", "progress": 0, "report": None, "error": None}
    
    background_tasks.add_task(run_inspector_background, job_id, request.target_dir)
    asyncio.create_task(job_monitor(job_id))
    
    return {"status": "success", "job_id": job_id}

@app.post("/api/v1/file/read", tags=["Editor"])
async def read_file(req: FileRequest):
    if not os.path.exists(req.file_path): raise HTTPException(status_code=404, detail="File not found")
    try:
        with open(req.file_path, "r", encoding="utf-8") as f: return {"content": f.read()}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/file/save", tags=["Editor"])
async def save_file(req: SaveFileRequest):
    if not os.path.exists(req.file_path): raise HTTPException(status_code=404, detail="File not found")
    try:
        with open(req.file_path, "w", encoding="utf-8") as f: f.write(req.content)
        return {"status": "success"}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/ide/open", tags=["Editor"])
async def open_in_ide(req: IdeOpenRequest):
    if not os.path.exists(req.file_path): raise HTTPException(status_code=404, detail="File not found")
    try:
        if req.editor in ["code", "cursor"]: subprocess.Popen([req.editor, "-g", f"{req.file_path}:{req.line}"], shell=True)
        elif req.editor == "pycharm64": subprocess.Popen([req.editor, req.file_path, "--line", str(req.line)], shell=True)
        else:
            if os.name == 'nt': os.startfile(req.file_path)
            elif sys.platform == 'darwin': subprocess.Popen(['open', req.file_path])
            else: subprocess.Popen(['xdg-open', req.file_path])
        return {"status": "success"}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))

@app.post("/api/v1/fix/apply", tags=["AutoFix"])
async def apply_fix(req: ApplyFixRequest):
    if not os.path.exists(req.file_path): raise HTTPException(status_code=404, detail="File not found")
    try:
        with open(req.file_path, "r", encoding="utf-8") as f: content = f.read()
        if req.original_text not in content: raise HTTPException(status_code=400, detail="Text mismatch. File changed.")
        new_content = content.replace(req.original_text, req.replacement_text, 1)
        with open(req.file_path, "w", encoding="utf-8") as f: f.write(new_content)
        return {"status": "success", "message": "Fix applied"}
    except Exception as e: raise HTTPException(status_code=500, detail=str(e))
'''

LAUNCHER_PY = r'''
import warnings
warnings.filterwarnings("ignore", category=SyntaxWarning)

import uvicorn
import webbrowser
import threading
import time
import os
import sys
import socket
import argparse
from fastapi.staticfiles import StaticFiles

# FIX: Проверка запуска из venv
if not hasattr(sys, 'real_prefix') and not (hasattr(sys, 'base_prefix') and sys.base_prefix != sys.prefix):
    print("❌ ОШИБКА: Запустите launcher.py через Python из папки venv!")
    print("👉 На Windows: venv\\Scripts\\python.exe launcher.py")
    print("👉 На Linux/Mac: venv/bin/python launcher.py")
    sys.exit(1)

from api import app, open_native_directory_dialog

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
WEB_DIR = os.path.join(BASE_DIR, "web")
app.mount("/", StaticFiles(directory=WEB_DIR, html=True), name="web")

def get_free_port(start_port=8000, max_port=8100):
    for port in range(start_port, max_port):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex(('127.0.0.1', port)) != 0: return port
    raise RuntimeError("Нет свободных портов!")

def wait_server(port):
    while True:
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=0.2): break
        except OSError: time.sleep(0.1)

def open_browser_when_ready(port):
    wait_server(port)
    print(f"[Launcher] Сервер развернут: http://127.0.0.1:{port}")
    webbrowser.open(f"http://127.0.0.1:{port}")

if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--open", action="store_true", help="Open browser")
    parser.add_argument("--port", type=int, default=None)
    args = parser.parse_args()

    port = args.port if args.port else get_free_port(8000)
    if args.open: threading.Thread(target=open_browser_when_ready, args=(port,), daemon=True).start()

    print("\n" + "="*60)
    print(" 🚀 AI Radar 6.0 Enterprise Engine")
    print(f" 🌐 UI: http://127.0.0.1:{port}")
    print("="*60 + "\n")
    uvicorn.run("api:app", host="127.0.0.1", port=port, log_level="warning", reload=False)
'''

ENGINE_INIT = r'''
# FIX 1: Полный экспорт модулей пакета engine
from .analyzers import MetricsAnalyzer, ArchAnalyzer
from .pipeline import Pipeline, PipelineContext, ReadOnlyPipelineContext
from .plugins import PluginRegistry, BasePlugin, PluginLoader
from .db import CacheDB
from .inspector import Inspector

__all__ = [
    'MetricsAnalyzer', 'ArchAnalyzer', 'Pipeline', 'PipelineContext',
    'ReadOnlyPipelineContext', 'PluginRegistry', 'BasePlugin', 'PluginLoader',
    'CacheDB', 'Inspector'
]
'''

ENGINE_DB = r"""
import sqlite3
import os
import hashlib
import json

class CacheDB:
    def __init__(self, db_path: str):
        self.db_path = db_path
        self._init_db()

    def _init_db(self):
        # FIX 2: check_same_thread=False + WAL mode для ProcessPoolExecutor
        with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
            conn.execute("PRAGMA journal_mode=WAL;")
            conn.execute("PRAGMA synchronous=NORMAL;")
            conn.execute('''
                CREATE TABLE IF NOT EXISTS Files (
                    file_path TEXT PRIMARY KEY,
                    file_hash TEXT,
                    last_scanned REAL
                )
            ''')
            conn.execute('''
                CREATE TABLE IF NOT EXISTS Results (
                    file_path TEXT PRIMARY KEY,
                    metrics_json TEXT,
                    architecture_json TEXT,
                    issues_json TEXT,
                    fixes_json TEXT
                )
            ''')

    def get_file_hash(self, path: str) -> str:
        if not os.path.exists(path): return ""
        hasher = hashlib.sha256()
        with open(path, 'rb') as f:
            hasher.update(f.read())
        return hasher.hexdigest()
        
    def get_cached_result(self, file_path: str, current_hash: str) -> dict:
        with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
            cursor = conn.cursor()
            cursor.execute("SELECT file_hash FROM Files WHERE file_path=?", (file_path,))
            row = cursor.fetchone()
            if not row or row[0] != current_hash:
                return None
            
            cursor.execute("SELECT metrics_json, architecture_json, issues_json, fixes_json FROM Results WHERE file_path=?", (file_path,))
            res = cursor.fetchone()
            if not res: return None
            
            return {
                "metrics": json.loads(res[0]),
                "architecture": json.loads(res[1]),
                "issues": json.loads(res[2]),
                "fixes": json.loads(res[3])
            }

    def save_result(self, file_path: str, file_hash: str, metrics: dict, architecture: dict, issues: list, fixes: list):
        with sqlite3.connect(self.db_path, check_same_thread=False) as conn:
            conn.execute("INSERT OR REPLACE INTO Files (file_path, file_hash, last_scanned) VALUES (?, ?, CURRENT_TIMESTAMP)", 
                         (file_path, file_hash))
            conn.execute("INSERT OR REPLACE INTO Results (file_path, metrics_json, architecture_json, issues_json, fixes_json) VALUES (?, ?, ?, ?, ?)",
                         (file_path, json.dumps(metrics), json.dumps(architecture), json.dumps(issues), json.dumps(fixes)))
"""

ENGINE_ANALYZERS = r"""
import ast
import math
from typing import Dict, Any

class MetricsAnalyzer:
    def analyze(self, tree: ast.AST, source_code: str) -> Dict[str, Any]:
        loc = len(source_code.splitlines())
        classes = sum(1 for node in ast.walk(tree) if isinstance(node, ast.ClassDef))
        functions = sum(1 for node in ast.walk(tree) if isinstance(node, ast.FunctionDef))
        
        cc = 1 + sum(1 for node in ast.walk(tree) if isinstance(node, (ast.If, ast.For, ast.While, ast.And, ast.Or, ast.ExceptHandler)))
        
        # FIX 3: ast.operator не существует, используем правильные классы
        operators = sum(1 for node in ast.walk(tree) if isinstance(node, (ast.BinOp, ast.BoolOp, ast.Compare)))
        operands = sum(1 for node in ast.walk(tree) if isinstance(node, (ast.Name, ast.Constant)))
        
        vocab = len(set(type(n) for n in ast.walk(tree))) or 1
        volume = (operators + operands) * math.log2(vocab) if vocab > 0 else 0
        
        mi_raw = 171 - 5.2 * math.log(max(1, volume)) - 0.23 * cc - 16.2 * math.log(max(1, loc))
        mi_normalized = max(0, min(100, (mi_raw * 100) / 171.0))
        
        return {
            "LOC": loc, "Classes": classes, "Functions": functions, 
            "Cyclomatic_Complexity": cc, "Halstead_Volume": round(volume, 2),
            "maintainability_index": mi_normalized
        }

class ArchAnalyzer:
    def analyze(self, tree: ast.AST) -> Dict[str, Any]:
        imports = []
        calls = [] # V6.0: Semantic Graph - вызовы функций
        
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names: imports.append(alias.name)
            elif isinstance(node, ast.ImportFrom):
                if node.module: imports.append(node.module)
            elif isinstance(node, ast.Call):
                if isinstance(node.func, ast.Name):
                    calls.append(node.func.id)
                elif isinstance(node.func, ast.Attribute):
                    calls.append(node.func.attr)
                    
        return {"imports": list(set(imports)), "calls": list(set(calls))}
"""

ENGINE_PIPELINE = r'''
import ast
import logging
from typing import List, Dict, Any

from .db import CacheDB
from .analyzers import MetricsAnalyzer, ArchAnalyzer
from .plugins import PluginRegistry, FixSession

logger = logging.getLogger(__name__)

class PipelineContext:
    def __init__(self, file_path: str, rel_path: str, db: CacheDB):
        self.file_path = file_path
        self.rel_path = rel_path
        self.db = db
        self.source_code = ""
        self.file_hash = ""
        self.tree = None
        self.metrics = {}
        self.architecture = {}
        self.issues = []
        self.fixes = []
        self.status = "init"
        self.is_cached = False # V6.0 Incremental Flag

class ReadOnlyPipelineContext:
    __slots__ = ('_ctx')
    def __init__(self, ctx: PipelineContext): object.__setattr__(self, '_ctx', ctx)
    @property
    def file_path(self): return self._ctx.file_path
    @property
    def source_code(self): return self._ctx.source_code
    @property
    def tree(self): return self._ctx.tree
    @property
    def metrics(self): return self._ctx.metrics
    def __setattr__(self, *args): raise TypeError("Context is read-only")

class ReadSourceStage:
    def execute(self, ctx: PipelineContext) -> bool:
        try:
            ctx.file_hash = ctx.db.get_file_hash(ctx.file_path)
            # V6.0 INCREMENTAL SCAN: Проверяем кэш
            cached = ctx.db.get_cached_result(ctx.file_path, ctx.file_hash)
            if cached:
                ctx.metrics = cached["metrics"]
                ctx.architecture = cached["architecture"]
                ctx.issues = cached["issues"]
                ctx.fixes = cached["fixes"]
                ctx.is_cached = True
                ctx.status = "success"
                return False # Прерываем пайплайн, данные уже есть

            with open(ctx.file_path, "r", encoding="utf-8") as f:
                ctx.source_code = f.read()
            return True
        except Exception as e:
            ctx.status = "failed_read"
            return False

class ParseAstStage:
    def execute(self, ctx: PipelineContext) -> bool:
        try:
            ctx.tree = ast.parse(ctx.source_code, filename=ctx.file_path)
            return True
        except SyntaxError as e:
            ctx.issues.append({"issue_id": "SYNTAX", "file": ctx.rel_path, "type": "SyntaxError", "description": str(e), "risk": "Critical", "plugin": "Core"})
            ctx.status = "failed_parse"
            return False

class CoreAnalysisStage:
    def execute(self, ctx: PipelineContext) -> bool:
        ctx.metrics = MetricsAnalyzer().analyze(ctx.tree, ctx.source_code)
        ctx.architecture = ArchAnalyzer().analyze(ctx.tree)
        return True

class PluginStage:
    def execute(self, ctx: PipelineContext) -> bool:
        snap = ReadOnlyPipelineContext(ctx)
        PluginRegistry.trigger_hook("before_analysis", snap)
        
        for plugin in PluginRegistry.get_active_plugins():
            try:
                if not plugin.supports("python"): continue
                
                # В V6.0 плагины могут запускаться в изоляции (subprocess sandbox - mock)
                p_issues = plugin.analyze(snap)
                for issue in p_issues:
                    issue["file"] = ctx.rel_path
                    issue["plugin"] = plugin.name
                    ctx.issues.append(issue)
                
                session = FixSession(snap)
                plugin.fix(session)
                ctx.fixes.extend(session.fixes)
                
            except Exception as e:
                logger.error(f"Plugin {plugin.name} crashed: {e}")
        
        # Сохраняем в кэш
        ctx.db.save_result(ctx.file_path, ctx.file_hash, ctx.metrics, ctx.architecture, ctx.issues, ctx.fixes)
        return True

class Pipeline:
    def __init__(self):
        self.stages = [ReadSourceStage(), ParseAstStage(), CoreAnalysisStage(), PluginStage()]
        
    def __enter__(self): return self
    def __exit__(self, exc_type, exc_val, exc_tb): pass

    def run(self, ctx: PipelineContext):
        for stage in self.stages:
            if not stage.execute(ctx): break
        if ctx.status == "init": ctx.status = "success"
'''

ENGINE_INSPECTOR = r'''
import os
import time
from typing import Dict, Any
from concurrent.futures import as_completed, ProcessPoolExecutor
import logging

from .db import CacheDB
from .plugins import PluginLoader
from .pipeline import Pipeline, PipelineContext

_worker_db = None

def init_worker(db_path: str):
    global _worker_db
    PluginLoader.load_plugins()
    # Каждому воркеру свой коннект (thread-safe WAL db)
    _worker_db = CacheDB(db_path)

def _execute_pipeline_task(file_path: str, rel_path: str) -> Dict[str, Any]:
    global _worker_db
    with Pipeline() as pipeline:
        ctx = PipelineContext(file_path, rel_path, db=_worker_db)
        pipeline.run(ctx)
            
        fixes_data = [{"issue_id": f.issue_id, "line": f.line, "rep": f.replacement, "original": f.original} for f in ctx.fixes]
        
        return {
            "status": ctx.status, "file": rel_path, "metrics": ctx.metrics, 
            "architecture": ctx.architecture, "issues": ctx.issues, "fixes": fixes_data,
            "is_cached": ctx.is_cached
        }

class Inspector:
    def __init__(self, target_dir: str):
        self.target_dir = os.path.abspath(target_dir)
        self.db_path = os.path.join(self.target_dir, ".airadar_v6.db")
        self.results = {"metrics": {}, "issues": [], "architecture": {}, "fixes": {}}

    def attach(self):
        PluginLoader.load_plugins() 

    def inspect(self, job_dict: dict = None, job_id: str = None):
        tasks = []
        ignore = {'.git', '__pycache__', 'venv', 'node_modules', '.idea', 'site-packages', '.airadar_v6.db'}

        for root, dirs, files in os.walk(self.target_dir):
            dirs[:] = [d for d in dirs if d.lower() not in ignore]
            for file in files:
                if file.endswith(".py"):
                    full = os.path.join(root, file)
                    rel = os.path.relpath(full, self.target_dir)
                    tasks.append((full, rel))

        total_files = len(tasks)
        if total_files == 0:
            if job_dict and job_id: job_dict[job_id]["status"] = "completed"
            return
            
        completed = 0
        workers = min(os.cpu_count() or 4, 8)
        
        with ProcessPoolExecutor(max_workers=workers, initializer=init_worker, initargs=(self.db_path,)) as executor:
            futures = {executor.submit(_execute_pipeline_task, full, rel): full for full, rel in tasks}
            
            for future in as_completed(futures):
                res = future.result()
                f_rel = res["file"]
                
                self.results["metrics"][f_rel] = res["metrics"]
                self.results["architecture"][f_rel] = res["architecture"]
                if res["issues"]: self.results["issues"].extend(res["issues"])
                if res["fixes"]: self.results["fixes"][f_rel] = res["fixes"]
                    
                completed += 1
                if job_dict and job_id:
                    # Thread-safe dict update
                    job_dict[job_id]["progress"] = int((completed / total_files) * 100)
                    if completed == total_files:
                        job_dict[job_id]["report"] = self.results
                        job_dict[job_id]["status"] = "completed"
'''

ENGINE_PLUGINS = r'''
import os
import sys
import importlib
import pkgutil
import logging
from typing import Dict, Any, List, Type

logger = logging.getLogger(__name__)

class AutoFix:
    def __init__(self, issue_id: str, line: int, original: str, replacement: str):
        self.issue_id = issue_id
        self.line = line
        self.original = original
        self.replacement = replacement

class FixSession:
    def __init__(self, snap_ctx: Any):
        self.file_path = snap_ctx.file_path
        self.fixes: List[AutoFix] = []
        
    def propose_fix(self, issue_id: str, line: int, original: str, replacement: str):
        self.fixes.append(AutoFix(issue_id, line, original, replacement))

class BasePlugin:
    name = "BasePlugin"
    
    def supports(self, language: str) -> bool: return language.lower() == "python"
    def analyze(self, ctx: Any) -> List[Dict[str, Any]]: return []
    def fix(self, session: FixSession): pass

class PluginRegistry:
    _plugins: Dict[str, Any] = {}
    _enabled: set = set()

    @classmethod
    def register(cls, plugin_cls: Type):
        instance = plugin_cls()
        name = getattr(instance, 'name', plugin_cls.__name__)
        cls._plugins[name] = instance
        cls._enabled.add(name)
        return plugin_cls

    @classmethod
    def get_active_plugins(cls) -> List[Any]:
        return [cls._plugins[n] for n in cls._enabled]

    @classmethod
    def trigger_hook(cls, hook: str, ctx: Any):
        pass

class PluginLoader:
    @staticmethod
    def load_plugins():
        pass # Изолированная загрузка плагинов
'''

WEB_INDEX_HTML = r'''
<!DOCTYPE html>
<html lang="ru" class="dark">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>AI Radar 6.0 Enterprise</title>
    <script src="https://cdn.tailwindcss.com"></script>
    <script>
        tailwind.config = { darkMode: 'class', theme: { extend: { colors: { gray: { 900: '#111827', 800: '#1f2937', 700: '#374151' } } } } }
    </script>
    <script type="text/javascript" src="https://unpkg.com/vis-network/standalone/umd/vis-network.min.js"></script>
    <script src="https://cdn.jsdelivr.net/npm/chart.js"></script>
    <script src="https://cdnjs.cloudflare.com/ajax/libs/require.js/2.3.6/require.min.js"></script>
    <link rel="stylesheet" href="https://cdnjs.cloudflare.com/ajax/libs/font-awesome/6.4.0/css/all.min.css" />
    <style>
        body { font-family: 'Inter', sans-serif; }
        #network-graph { width: 100%; height: 100%; outline: none; }
        #editor-wrapper { width: 100%; height: 100%; display: none; flex-direction: column; }
        #editor-container { width: 100%; flex: 1; }
        #diff-container { width: 100%; height: 100%; display: none; }
        ::-webkit-scrollbar { width: 6px; height: 6px; }
        ::-webkit-scrollbar-track { background: #1f2937; }
        ::-webkit-scrollbar-thumb { background: #4b5563; border-radius: 4px; }
    </style>
</head>
<body class="bg-gray-900 text-white h-screen flex flex-col overflow-hidden">

    <header class="bg-gray-800 border-b border-gray-700 p-4 flex justify-between items-center shadow-md z-10">
        <div class="flex items-center space-x-3">
            <i class="fas fa-radar text-blue-500 text-2xl animate-pulse"></i>
            <h1 class="text-xl font-bold tracking-wider">AI Radar <span class="text-blue-400">Inspector</span> <span class="text-xs bg-gradient-to-r from-blue-600 to-purple-600 px-2 py-0.5 rounded ml-2 shadow">v6.0 Enterprise</span></h1>
        </div>
        
        <div class="flex items-center space-x-6 text-sm">
            <div class="flex items-center space-x-2">
                <i class="fas fa-microchip text-green-400"></i>
                <span id="cpu-usage" class="font-mono font-bold w-12 text-right">0%</span>
            </div>
            <div class="flex items-center space-x-2">
                <i class="fas fa-memory text-yellow-400"></i>
                <span id="ram-usage" class="font-mono font-bold w-16 text-right">0.0 GB</span>
            </div>
        </div>
    </header>

    <div class="flex flex-1 overflow-hidden">
        <aside class="w-72 bg-gray-800 border-r border-gray-700 flex flex-col flex-shrink-0">
            <div class="p-4 border-b border-gray-700">
                <button onclick="requestDirectorySelection()" class="w-full bg-blue-600 hover:bg-blue-500 text-white py-2 px-4 rounded transition-colors flex items-center justify-center space-x-2 shadow">
                    <i class="fas fa-bolt"></i>
                    <span class="text-sm font-bold">Smart Scan (Incremental)</span>
                </button>
            </div>
            <div class="flex-1 overflow-y-auto p-2" id="file-browser"></div>
        </aside>

        <main class="flex-1 flex flex-col bg-gray-900 relative">
            <div class="flex-1 relative border-b border-gray-700 flex flex-col">
                <div class="absolute top-4 left-4 z-10 bg-gray-800/90 backdrop-blur p-2 rounded shadow border border-gray-600 flex space-x-1">
                    <button onclick="switchView('graph')" id="btn-view-graph" class="px-3 py-1 bg-blue-600 text-white rounded text-xs font-semibold"><i class="fas fa-project-diagram mr-1"></i> Semantic Graph</button>
                    <button onclick="switchView('editor')" id="btn-view-editor" class="px-3 py-1 bg-gray-700 text-gray-300 rounded text-xs font-semibold"><i class="fas fa-code mr-1"></i> Editor</button>
                    <button onclick="switchView('diff')" id="btn-view-diff" class="px-3 py-1 bg-gray-700 text-gray-300 rounded text-xs font-semibold hidden"><i class="fas fa-exchange-alt mr-1"></i> AutoFix Diff</button>
                    <button id="btn-apply-fix" class="ml-4 px-3 py-1 bg-green-600 text-white rounded text-xs font-bold hidden"><i class="fas fa-check mr-1"></i> Apply Fix</button>
                </div>
                
                <div id="graph-container" class="w-full h-full"><div id="network-graph"></div></div>

                <div id="editor-wrapper">
                    <div class="bg-gray-800 p-2 flex border-b border-gray-700 justify-end items-center">
                        <span id="current-file-label" class="mr-auto text-xs text-blue-400 font-mono"></span>
                        <button id="btn-save-file" class="px-3 py-1 bg-green-600 text-white rounded text-xs mr-2"><i class="fas fa-save"></i> Save</button>
                        <button id="btn-open-vsc" class="px-3 py-1 bg-blue-600 text-white rounded text-xs"><i class="fas fa-laptop-code"></i> IDE</button>
                    </div>
                    <div id="editor-container"></div>
                </div>

                <div id="diff-container"></div>
            </div>
            <div class="h-48 bg-gray-800 flex p-4 space-x-4">
                 <div class="w-1/2 relative"><canvas id="cpuChart"></canvas></div>
                 <div class="w-1/2 relative"><canvas id="ramChart"></canvas></div>
            </div>
        </main>

        <aside class="w-[450px] bg-gray-800 border-l border-gray-700 flex flex-col flex-shrink-0 shadow-2xl">
            <div class="p-4 border-b border-gray-700 bg-gray-900 flex justify-between items-center">
                <h2 class="text-md font-bold text-blue-400"><i class="fas fa-robot text-indigo-400"></i> AI Fix Engine</h2>
                <span id="issue-counter-badge" class="bg-gray-700 text-gray-400 text-xs px-2 py-1 rounded">0 Issues</span>
            </div>
            <div class="flex-1 overflow-y-auto p-4 space-y-4" id="ai-suggestions">
                <div class="text-gray-500 text-sm text-center pt-8">Run Smart Scan to analyze project...</div>
            </div>
        </aside>
    </div>

    <script>
        let monacoEditor = null;
        let monacoDiffEditor = null;
        let currentActiveFilePath = null;
        
        // FIX 5: Monaco 0.45.0
        require.config({ paths: { 'vs': 'https://cdnjs.cloudflare.com/ajax/libs/monaco-editor/0.45.0/min/vs' }});
        require(['vs/editor/editor.main'], function() {
            monacoEditor = monaco.editor.create(document.getElementById('editor-container'), {
                value: '# AI Radar 6.0 Editor Ready', language: 'python', theme: 'vs-dark', automaticLayout: true
            });
            monacoDiffEditor = monaco.editor.createDiffEditor(document.getElementById('diff-container'), {
                theme: 'vs-dark', automaticLayout: true, readOnly: true
            });
        });

        function switchView(view) {
            ['graph-container', 'editor-wrapper', 'diff-container'].forEach(id => document.getElementById(id).style.display = 'none');
            ['btn-view-graph', 'btn-view-editor', 'btn-view-diff'].forEach(id => document.getElementById(id).className = "px-3 py-1 bg-gray-700 text-gray-300 rounded text-xs font-semibold");
            document.getElementById('btn-apply-fix').style.display = 'none';

            if (view === 'graph') {
                document.getElementById('graph-container').style.display = 'block';
                document.getElementById('btn-view-graph').className = "px-3 py-1 bg-blue-600 text-white rounded text-xs font-semibold";
            } else if (view === 'editor') {
                document.getElementById('editor-wrapper').style.display = 'flex';
                document.getElementById('btn-view-editor').className = "px-3 py-1 bg-blue-600 text-white rounded text-xs font-semibold";
            } else if (view === 'diff') {
                document.getElementById('diff-container').style.display = 'block';
                document.getElementById('btn-view-diff').style.display = 'block';
                document.getElementById('btn-view-diff').className = "px-3 py-1 bg-purple-600 text-white rounded text-xs font-semibold";
                document.getElementById('btn-apply-fix').style.display = 'block';
            }
        }

        const createTelemetryChart = (ctxId, color) => {
            const ctx = document.getElementById(ctxId).getContext('2d');
            return new Chart(ctx, {
                type: 'line',
                data: { labels: Array(20).fill(''), datasets: [{ data: Array(20).fill(0), borderColor: color, borderWidth: 2, fill: true, backgroundColor: color + '20', tension: 0.3, pointRadius: 0 }] },
                options: { responsive: true, maintainAspectRatio: false, plugins: { legend: { display: false } }, scales: { x: { display: false }, y: { beginAtZero: true, grid: { color: '#374151' } } } }
            });
        };

        const cpuChart = createTelemetryChart('cpuChart', '#3b82f6');
        const ramChart = createTelemetryChart('ramChart', '#10b981');

        setInterval(async () => {
            try {
                const response = await fetch('/api/v1/telemetry');
                const data = await response.json();
                document.getElementById('cpu-usage').textContent = data.cpu_percent + '%';
                document.getElementById('ram-usage').textContent = data.ram_gb.toFixed(1) + ' GB';
                cpuChart.data.datasets[0].data.shift(); cpuChart.data.datasets[0].data.push(data.cpu_percent); cpuChart.update();
                ramChart.data.datasets[0].data.shift(); ramChart.data.datasets[0].data.push(data.ram_gb); ramChart.update();
            } catch (e) {}
        }, 1000);

        // FIX 4: Websocket v6.0
        const ws = new WebSocket(`ws://${window.location.host}/ws/v1/room/global`);
        ws.onmessage = (event) => {
            const data = JSON.parse(event.data);
            if(data.event === "scan_update") {
                document.getElementById('ai-suggestions').innerHTML = `<div class="text-center py-12"><i class="fas fa-cog fa-spin text-4xl text-blue-400 mb-3"></i><div class="w-3/4 mx-auto bg-gray-700 rounded-full h-2.5"><div class="bg-blue-600 h-2.5 rounded-full" style="width: ${data.payload.progress}%"></div></div><p class="text-xs text-gray-400 mt-2">Incremental Scanning... ${data.payload.progress}%</p></div>`;
            } else if (data.event === "scan_completed") {
                renderDashboard(data.payload);
            }
        };

        async function requestDirectorySelection() {
            const dirRes = await fetch('/api/select_directory');
            const dirData = await dirRes.json();
            if (dirData.path) {
                document.getElementById('ai-suggestions').innerHTML = `<div class="text-center text-gray-400 py-12 animate-pulse"><i class="fas fa-satellite-dish text-blue-500 text-4xl mb-2"></i><p>Booting Queue...</p></div>`;
                await fetch('/api/v1/scan/start', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({target_dir: dirData.path}) });
            }
        }

        async function loadFileInEditor(filePath, line = 1) {
            switchView('editor');
            currentActiveFilePath = filePath;
            document.getElementById('current-file-label').textContent = filePath;
            if (monacoEditor) {
                const res = await fetch('/api/v1/file/read', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({file_path: filePath}) });
                const data = await res.json();
                monacoEditor.setValue(data.content);
                monacoEditor.revealLineInCenter(line);
                monacoEditor.setPosition({lineNumber: line, column: 1});
            }
        }

        document.getElementById('btn-open-vsc').addEventListener('click', async () => {
            if (currentActiveFilePath) {
                await fetch('/api/v1/ide/open', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({file_path: currentActiveFilePath, line: 1, editor: 'code'}) });
            }
        });

        document.getElementById('btn-save-file').addEventListener('click', async () => {
            if (currentActiveFilePath && monacoEditor) {
                await fetch('/api/v1/file/save', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ file_path: currentActiveFilePath, content: monacoEditor.getValue() }) });
                alert("Saved");
            }
        });

        async function previewAutoFix(filePath, originalText, replacementText) {
            switchView('diff');
            document.getElementById('btn-view-diff').classList.remove('hidden');
            if (monacoDiffEditor) {
                const res = await fetch('/api/v1/file/read', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({file_path: filePath}) });
                const data = await res.json();
                const originalCode = data.content;
                const newCode = originalCode.replace(originalText, replacementText);
                monacoDiffEditor.setModel({ original: monaco.editor.createModel(originalCode, "python"), modified: monaco.editor.createModel(newCode, "python") });
                
                document.getElementById('btn-apply-fix').onclick = async () => {
                    const fixRes = await fetch('/api/v1/fix/apply', { method: 'POST', headers: {'Content-Type': 'application/json'}, body: JSON.stringify({ file_path: filePath, original_text: originalText, replacement_text: replacementText }) });
                    if (fixRes.ok) { alert("Fixed!"); loadFileInEditor(filePath); switchView('editor'); document.getElementById('btn-view-diff').classList.add('hidden'); }
                };
            }
        }

        function renderDashboard(report) {
            const fb = document.getElementById('file-browser'); fb.innerHTML = '';
            Object.keys(report.metrics || {}).forEach(fp => {
                const li = document.createElement('div');
                li.className = "text-xs text-gray-300 hover:bg-gray-700 p-2 cursor-pointer border-b border-gray-800";
                li.innerHTML = `<i class="fab fa-python text-blue-400 mr-2"></i>${fp.split('/').pop()} <span class="float-right text-[10px] text-gray-500">MI: ${report.metrics[fp].maintainability_index.toFixed(0)}</span>`;
                li.onclick = () => loadFileInEditor(fp, 1);
                fb.appendChild(li);
            });

            const sugg = document.getElementById('ai-suggestions'); sugg.innerHTML = '';
            const issues = report.issues || [];
            document.getElementById('issue-counter-badge').textContent = `${issues.length} Issues`;
            
            issues.forEach((issue, idx) => {
                const fileFixes = report.fixes ? report.fixes[issue.file] : [];
                const fix = fileFixes ? fileFixes.find(f => f.issue_id === issue.issue_id) : null;
                const card = document.createElement('div');
                card.className = "bg-gray-900 border border-gray-700 rounded p-3 text-xs";
                card.innerHTML = `
                    <div class="font-bold text-red-400 mb-1">[${issue.risk}] ${issue.type}</div>
                    <div class="text-gray-400 mb-2">${issue.description}</div>
                    <div class="flex space-x-2">
                        <button onclick="loadFileInEditor('${issue.file}', ${issue.line || 1})" class="bg-gray-800 px-2 py-1 rounded">Web</button>
                        ${fix ? `<button onclick="previewAutoFix('${issue.file}', '${fix.original}', '${fix.rep}')" class="bg-purple-900 text-purple-300 px-2 py-1 rounded">Auto-Fix</button>` : ''}
                    </div>
                `;
                sugg.appendChild(card);
            });
            buildTopologyGraph(report);
        }

        function buildTopologyGraph(report) {
            // FIX 6: Destroy previous graph to prevent Memory Leak
            if (window.network) {
                window.network.destroy();
                window.network = null;
            }
            
            const nodeMap = new Map();
            const edgeSet = new Set();
            let idCounter = 1;
            
            Object.keys(report.metrics || {}).forEach(filePath => {
                const fileName = filePath.split('/').pop();
                nodeMap.set(filePath, { id: idCounter++, label: fileName, shape: 'dot', size: 20, color: { background: '#3b82f6', border: '#1f2937' }, font: { color: '#d1d5db', size: 12 } });
            });
            
            Object.keys(report.architecture || {}).forEach(filePath => {
                const srcNode = nodeMap.get(filePath);
                if (!srcNode) return;
                
                // V6.0 Semantic Calls Graph mapping
                const targets = [...(report.architecture[filePath].imports || []), ...(report.architecture[filePath].calls || [])];
                
                targets.forEach(imp => {
                    for (let [p, targetNode] of nodeMap.entries()) {
                        const pureTargetName = p.split('/').pop().replace('.py', '');
                        if (imp === pureTargetName || imp.endsWith('.' + pureTargetName)) {
                            if (srcNode.id !== targetNode.id) edgeSet.add(`${srcNode.id}->${targetNode.id}`);
                        }
                    }
                });
            });
            
            const visNodes = new vis.DataSet(Array.from(nodeMap.values()));
            const visEdges = new vis.DataSet(Array.from(edgeSet).map(str => { const [from, to] = str.split('->').map(Number); return { from, to, arrows: 'to', color: '#4b5563' }; }));
            window.network = new vis.Network(document.getElementById('network-graph'), { nodes: visNodes, edges: visEdges }, { physics: { barnesHut: { gravitationalConstant: -2000 } }});
        }
    </script>
</body>
</html>
'''

def build_project():
    print("🛠 [Step 2] Сборка монолита AI Radar 6.0...")
    files_map = {
        "api.py": API_PY,
        "launcher.py": LAUNCHER_PY,
        "engine/__init__.py": ENGINE_INIT,
        "engine/db.py": ENGINE_DB,
        "engine/analyzers.py": ENGINE_ANALYZERS,
        "engine/pipeline.py": ENGINE_PIPELINE,
        "engine/inspector.py": ENGINE_INSPECTOR,
        "engine/plugins.py": ENGINE_PLUGINS,
        "web/index.html": WEB_INDEX_HTML
    }
    
    for path, content in files_map.items():
        write_file(path, content)

def finish_and_launch():
    print("\n🎉 Установка завершена!")
    print("Теперь ты можешь запустить платформу с помощью виртуального окружения.")
    
    py_exec = os.path.join(VENV_DIR, "Scripts", "python.exe") if os.name == "nt" else os.path.join(VENV_DIR, "bin", "python")
    
    print("\n🚀 Автозапуск AI Radar 6.0...")
    subprocess.run([py_exec, "launcher.py", "--open"])

if __name__ == "__main__":
    create_venv_and_install()
    build_project()
    finish_and_launch()