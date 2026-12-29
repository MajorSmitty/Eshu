"""Privacy-conscious, bounded performance telemetry for Eshu administrators."""
from __future__ import annotations
from datetime import datetime, timezone
from fastapi import APIRouter, Depends
from app.auth import require_admin
from app.db import get_conn

router = APIRouter(prefix="/api/analytics", tags=["performance-analytics"])


def init_analytics() -> None:
    with get_conn() as c:
        c.execute("""CREATE TABLE IF NOT EXISTS model_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, model TEXT NOT NULL,
            mode TEXT NOT NULL DEFAULT '', duration_ms INTEGER NOT NULL, tokens INTEGER,
            tokens_per_sec REAL, succeeded INTEGER NOT NULL DEFAULT 1, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_model_metrics_created ON model_metrics(created_at DESC)")
        c.execute("""CREATE TABLE IF NOT EXISTS api_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, method TEXT NOT NULL, route TEXT NOT NULL,
            status_code INTEGER NOT NULL, duration_ms INTEGER NOT NULL, created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_api_metrics_created ON api_metrics(created_at DESC)")
        c.execute("""CREATE TABLE IF NOT EXISTS discord_delivery_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, category TEXT NOT NULL,
            succeeded INTEGER NOT NULL, error_type TEXT NOT NULL DEFAULT '', created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_discord_metrics_created ON discord_delivery_metrics(created_at DESC)")
        c.execute("""CREATE TABLE IF NOT EXISTS system_metric_samples (
            id INTEGER PRIMARY KEY AUTOINCREMENT, cpu_load REAL, memory_percent REAL, disk_percent REAL,
            sampled_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
        )""")
        c.execute("CREATE INDEX IF NOT EXISTS idx_system_samples_created ON system_metric_samples(sampled_at DESC)")


def record_model_turn(user_id: int, model: str, mode: str, duration_ms: int, stats: dict, succeeded: bool) -> None:
    try:
        with get_conn() as c:
            c.execute("INSERT INTO model_metrics(user_id,model,mode,duration_ms,tokens,tokens_per_sec,succeeded) VALUES(?,?,?,?,?,?,?)",
                      (user_id, str(model)[:120], str(mode)[:40], max(0, int(duration_ms)), stats.get("tokens"), stats.get("tokens_per_sec"), int(succeeded)))
            c.execute("DELETE FROM model_metrics WHERE id NOT IN (SELECT id FROM model_metrics ORDER BY id DESC LIMIT 10000)")
    except Exception:
        pass


def record_api_request(method: str, route: str, status: int, duration_ms: int) -> None:
    try:
        with get_conn() as c:
            c.execute("INSERT INTO api_metrics(method,route,status_code,duration_ms) VALUES(?,?,?,?)",
                      (method[:12], route[:180], int(status), max(0, int(duration_ms))))
            c.execute("DELETE FROM api_metrics WHERE id NOT IN (SELECT id FROM api_metrics ORDER BY id DESC LIMIT 20000)")
    except Exception:
        pass


def record_system_sample(host: dict) -> None:
    """Persist at most one resource snapshot every five minutes."""
    try:
        memory = host.get("memory") or {}
        disk = host.get("disk") or {}
        loads = host.get("load_average") or []
        with get_conn() as c:
            recent = c.execute("SELECT sampled_at FROM system_metric_samples ORDER BY id DESC LIMIT 1").fetchone()
            if recent and c.execute("SELECT datetime(?) >= datetime('now','-5 minutes')", (recent[0],)).fetchone()[0]:
                return
            c.execute("INSERT INTO system_metric_samples(cpu_load,memory_percent,disk_percent) VALUES(?,?,?)",
                      (loads[0] if loads else None, memory.get("used_percent"), disk.get("used_percent")))
            c.execute("DELETE FROM system_metric_samples WHERE id NOT IN (SELECT id FROM system_metric_samples ORDER BY id DESC LIMIT 576)")
    except Exception:
        pass


def record_discord_delivery(user_id: int, category: str, succeeded: bool, error_type: str = "") -> None:
    try:
        with get_conn() as c:
            c.execute("INSERT INTO discord_delivery_metrics(user_id,category,succeeded,error_type) VALUES(?,?,?,?)",
                      (user_id, category[:60], int(succeeded), error_type[:80]))
            c.execute("DELETE FROM discord_delivery_metrics WHERE id NOT IN (SELECT id FROM discord_delivery_metrics ORDER BY id DESC LIMIT 5000)")
    except Exception:
        pass


@router.get("/overview")
def analytics_overview(_admin_id: int = Depends(require_admin)):
    with get_conn() as c:
        model = c.execute("""SELECT COUNT(*) total, SUM(succeeded) succeeded,
            ROUND(AVG(duration_ms),1) avg_ms, ROUND(MAX(duration_ms),1) max_ms,
            SUM(COALESCE(tokens,0)) tokens, ROUND(AVG(tokens_per_sec),1) avg_tps
            FROM model_metrics WHERE created_at >= datetime('now','-7 days')""").fetchone()
        models = [dict(r) for r in c.execute("""SELECT model,COUNT(*) requests,ROUND(AVG(duration_ms),1) avg_ms,
            ROUND(AVG(tokens_per_sec),1) avg_tps,SUM(COALESCE(tokens,0)) tokens
            FROM model_metrics WHERE created_at >= datetime('now','-7 days') GROUP BY model ORDER BY requests DESC LIMIT 12""")]
        api = c.execute("""SELECT COUNT(*) total,ROUND(AVG(duration_ms),1) avg_ms,
            SUM(CASE WHEN status_code>=500 THEN 1 ELSE 0 END) errors,
            SUM(CASE WHEN status_code>=400 THEN 1 ELSE 0 END) client_errors
            FROM api_metrics WHERE created_at >= datetime('now','-24 hours')""").fetchone()
        slow_routes = [dict(r) for r in c.execute("""SELECT route,COUNT(*) requests,ROUND(AVG(duration_ms),1) avg_ms,
            SUM(CASE WHEN status_code>=500 THEN 1 ELSE 0 END) errors FROM api_metrics
            WHERE created_at >= datetime('now','-24 hours') GROUP BY route ORDER BY avg_ms DESC LIMIT 8""")]
        automation = c.execute("""SELECT COUNT(*) total,
            SUM(CASE WHEN status='success' THEN 1 ELSE 0 END) successes,
            SUM(CASE WHEN status='failed' THEN 1 ELSE 0 END) failures,
            ROUND(AVG(CASE WHEN started_at IS NOT NULL AND finished_at IS NOT NULL
              THEN (julianday(finished_at)-julianday(started_at))*86400000 END),1) avg_ms
            FROM automation_runs WHERE created_at >= datetime('now','-7 days')""").fetchone()
        discord = c.execute("""SELECT COUNT(*) total,SUM(succeeded) successes,
            SUM(CASE WHEN succeeded=0 THEN 1 ELSE 0 END) failures
            FROM discord_delivery_metrics WHERE created_at >= datetime('now','-7 days')""").fetchone()
        recent = [dict(r) for r in c.execute("SELECT model,mode,duration_ms,tokens,tokens_per_sec,succeeded,created_at FROM model_metrics ORDER BY id DESC LIMIT 12")]
        resources = [dict(r) for r in c.execute("SELECT cpu_load,memory_percent,disk_percent,sampled_at FROM system_metric_samples WHERE sampled_at >= datetime('now','-24 hours') ORDER BY id ASC")]
    def clean(row):
        return {k: (v or 0) for k, v in dict(row).items()}
    return {"generated_at": datetime.now(timezone.utc).isoformat(), "window": "7 days (model/automation/Discord), 24 hours (API)",
            "model": clean(model), "models": models, "recent_model_turns": recent,
            "api": clean(api), "slow_routes": slow_routes, "automation": clean(automation), "discord": clean(discord),
            "resource_history": resources}
