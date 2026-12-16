#!/usr/bin/python3
"""
Site24x7 plugin for Apache Druid.

Talks to the Druid router (or any service that proxies the Druid APIs) and reports a FIXED, curated set of
metrics (see TABS below) plus detailed tables (see TABLES). Nothing outside those lists is reported, so the
output size is bounded.

Sources (no metrics emitter / extension is required):
  GET  /status, /status/health                        router health, version, JVM heap
  GET  /proxy/coordinator/status                      coordinator JVM heap (router management proxy)
  GET  /druid/coordinator/v1/loadstatus[?simple]      % of segments loaded / segments left to load
  GET  /druid/coordinator/v1/loadqueue?simple         per historical load/drop queue
  GET  /druid/coordinator/v1/datasources?simple       per datasource min/max segment interval
  GET  /druid/coordinator/v1/compaction/status        auto-compaction progress
  GET  /druid/indexer/v1/workers                      middle manager capacity
  GET  /druid/indexer/v1/supervisor?full              streaming supervisors
  POST /druid/v2/sql                                  sys.servers, sys.segments, sys.server_segments, sys.tasks

Every API call is isolated: when one fails only its metrics are skipped and Collection Errors is raised.
If the router itself is unreachable the plugin reports status 0.
"""
import argparse
import base64
import json
import re
import ssl
import time
import urllib.request
from datetime import datetime, timedelta, timezone

PLUGIN_VERSION = 2          # bump by 1 whenever the attribute set changes
HEARTBEAT = "true"

HOST = "localhost"
PORT = 8888
SCHEME = "http"
USERNAME = ""
PASSWORD = ""
VERIFY_SSL = True
TIMEOUT = 30
TASK_WINDOW_HOURS = 24      # window of the *_24h task counters; keep in sync with the attribute names

# Headline attributes kept out of every tab's tablist: Site24x7 shows unlisted attributes on the Summary tab.
SUMMARY = (
    "Druid Version", "Router Response Time", "SQL Probe Time", "Collection Errors",
    "Datasources Total", "Segments Total", "Segments Unavailable", "Min Load Percent",
    "Servers Total", "Historical Used Pct", "Tasks Running", "Tasks Failed 24h",
    "Worker Capacity Used Pct", "Supervisors Unhealthy",
)

# tab title -> (attributes, tables)
TABS = (
    ("Datasources and Segments", (
        "Datasources Total", "Segments Total", "Segments Unavailable", "Segments Realtime",
        "Segments Overshadowed", "Total Data Size", "Total Rows", "Avg Segment Size",
        "Segments To Load", "Min Load Percent", "Datasources Not Loaded",
    ), ("Datasources",)),
    ("Servers and Storage", (
        "Servers Total", "Coordinators", "Overlords", "Brokers", "Routers", "Historicals",
        "Middle Managers", "Coordinator Leaders", "Overlord Leaders",
        "Historical Used Size", "Historical Max Size", "Historical Used Pct",
        "Load Queue Segments", "Drop Queue Segments", "Load Queue Size",
        "Router Heap Used Pct", "Coordinator Heap Used Pct",
    ), ("Servers",)),
    ("Tasks and Workers", (
        "Tasks Running", "Tasks Pending", "Tasks Waiting", "Tasks Success 24h", "Tasks Failed 24h",
        "Longest Running Task", "Workers Total", "Workers Disabled", "Worker Capacity Total",
        "Worker Capacity Used", "Worker Capacity Used Pct",
    ), ("Workers",)),
    ("Supervisors and Compaction", (
        "Supervisors Total", "Supervisors Running", "Supervisors Suspended", "Supervisors Unhealthy",
        "Compaction Datasources", "Compaction Bytes Pending", "Compaction Segs Pending",
        "Compaction Bytes Done",
    ), ("Supervisors",)),
)

# Attributes that appear only on the Summary tab (never in a tablist).
SUMMARY_ONLY = ("Druid Version", "Router Response Time", "SQL Probe Time", "Collection Errors")

UNITS = {
    "Router Response Time": "ms", "SQL Probe Time": "ms",
    "Total Data Size": "bytes", "Avg Segment Size": "bytes", "Min Load Percent": "%",
    "Historical Used Size": "bytes", "Historical Max Size": "bytes", "Historical Used Pct": "%",
    "Load Queue Size": "bytes", "Router Heap Used Pct": "%", "Coordinator Heap Used Pct": "%",
    "Longest Running Task": "min", "Worker Capacity Used Pct": "%",
    "Compaction Bytes Pending": "bytes", "Compaction Bytes Done": "bytes",
}

# Table column -> unit
TABLE_UNITS = {
    "Datasources": {"Size": "bytes", "Avg Segment Size": "bytes", "Load Percent": "%"},
    "Servers": {"Used Size": "bytes", "Max Size": "bytes", "Used Pct": "%", "Uptime": "hours"},
    "Workers": {},
    "Supervisors": {},
}

TABLE_NAMES = [t for _title, _attrs, tables in TABS for t in tables]



class Druid:
    """Minimal Druid HTTP client; counts failed calls instead of raising."""

    def __init__(self):
        self.base = "%s://%s:%s" % (SCHEME, HOST, PORT)
        self.errors = 0
        self.headers = {"Accept": "application/json"}
        if USERNAME:
            token = base64.b64encode(("%s:%s" % (USERNAME, PASSWORD)).encode()).decode()
            self.headers["Authorization"] = "Basic " + token
        self.context = None
        if SCHEME == "https" and not VERIFY_SSL:
            self.context = ssl.create_default_context()
            self.context.check_hostname = False
            self.context.verify_mode = ssl.CERT_NONE

    def _open(self, req):
        with urllib.request.urlopen(req, timeout=TIMEOUT, context=self.context) as r:
            return r.read().decode("utf-8", errors="replace")

    def get_raw(self, path):
        """Return (body, elapsed_ms); raises on failure."""
        req = urllib.request.Request(self.base + path, headers=self.headers)
        start = time.time()
        body = self._open(req)
        return body, round((time.time() - start) * 1000, 2)

    def get(self, path, default=None):
        try:
            return json.loads(self.get_raw(path)[0])
        except Exception:
            self.errors += 1
            return default

    def sql(self, query):
        """Return (rows, elapsed_ms); rows is None on failure."""
        headers = dict(self.headers, **{"Content-Type": "application/json"})
        payload = json.dumps({"query": query, "resultFormat": "object"}).encode()
        start = time.time()
        try:
            rows = json.loads(self._open(urllib.request.Request(self.base + "/druid/v2/sql", payload, headers)))
        except Exception:
            self.errors += 1
            return None, None
        return rows, round((time.time() - start) * 1000, 2)


def iso_ago(hours):
    return (datetime.now(timezone.utc) - timedelta(hours=hours)).strftime("%Y-%m-%dT%H:%M:%S")


def parse_ts(value):
    """Druid ISO timestamp -> aware datetime, or None."""
    if not value:
        return None
    try:
        return datetime.strptime(value.replace("Z", "")[:19], "%Y-%m-%dT%H:%M:%S").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def minutes_since(value):
    ts = parse_ts(value)
    return round(max(0.0, (datetime.now(timezone.utc) - ts).total_seconds() / 60), 2) if ts else 0


def pct(part, total):
    return round(part * 100.0 / total, 2) if total else 0


def row_name(*parts):
    """Row names may only contain letters, digits and underscores."""
    return re.sub(r"[^A-Za-z0-9]+", "_", "_".join(str(p) for p in parts)).strip("_")


def date_only(value):
    return (value or "")[:10]


def num(value):
    return value if isinstance(value, (int, float)) and not isinstance(value, bool) else 0


def collect_datasources(c, data, tables):
    rows, _ = c.sql(
        'SELECT "datasource", COUNT(*) AS segments, SUM("size") AS total_size, SUM("num_rows") AS total_rows, '
        'COUNT(*) FILTER (WHERE "is_available"=0 AND "is_realtime"=0) AS unavailable, '
        'SUM("is_realtime") AS realtime FROM sys.segments '
        'WHERE "is_published"=1 AND "is_overshadowed"=0 GROUP BY 1')
    loadpct = c.get("/druid/coordinator/v1/loadstatus")
    remaining = c.get("/druid/coordinator/v1/loadstatus?simple")
    intervals = {d.get("name"): (d.get("properties") or {}).get("segments") or {}
                 for d in c.get("/druid/coordinator/v1/datasources?simple") or []}

    if rows is not None:
        segs = sum(num(r.get("segments")) for r in rows)
        size = sum(num(r.get("total_size")) for r in rows)
        data.update({
            "Datasources Total": len(rows), "Segments Total": segs, "Total Data Size": size,
            "Total Rows": sum(num(r.get("total_rows")) for r in rows),
            "Segments Unavailable": sum(num(r.get("unavailable")) for r in rows),
            "Segments Realtime": sum(num(r.get("realtime")) for r in rows),
            "Avg Segment Size": round(size / segs) if segs else 0})
        over, _ = c.sql('SELECT COUNT(*) AS cnt FROM sys.segments WHERE "is_published"=1 AND "is_overshadowed"=1')
        if over is not None:
            data["Segments Overshadowed"] = num(over[0].get("cnt")) if over else 0

    if loadpct is not None:
        data["Min Load Percent"] = round(min([num(v) for v in loadpct.values()] or [100]), 2)
        data["Datasources Not Loaded"] = sum(1 for v in loadpct.values() if num(v) < 100)
    if remaining is not None:
        data["Segments To Load"] = sum(num(v) for v in remaining.values())
    loadpct = loadpct or {}

    if rows:
        table = []
        for r in sorted(rows, key=lambda r: -num(r.get("total_size"))):
            name = r.get("datasource")
            segs, unavailable = num(r.get("segments")), num(r.get("unavailable"))
            load = round(num(loadpct.get(name, 100)), 2)
            span = intervals.get(name, {})
            table.append({
                "name": row_name(name), "Segments": segs, "Size": num(r.get("total_size")), "Rows": num(r.get("total_rows")),
                "Avg Segment Size": round(num(r.get("total_size")) / segs) if segs else 0,
                "Unavailable": unavailable, "Load Percent": load,
                "Oldest Segment": date_only(span.get("minTime")), "Newest Segment": date_only(span.get("maxTime")),
                "status": 1 if unavailable == 0 and load >= 100 else 0})
        tables["Datasources"] = table


def collect_servers(c, data, tables):
    servers, _ = c.sql(
        'SELECT "server", "server_type", "tier", "curr_size", "max_size", "is_leader", "start_time", "version" '
        'FROM sys.servers')
    seg_rows, _ = c.sql('SELECT "server", COUNT(*) AS segs FROM sys.server_segments GROUP BY 1')
    queue = c.get("/druid/coordinator/v1/loadqueue?simple")
    seg_count = {r.get("server"): num(r.get("segs")) for r in seg_rows or []}

    if servers is not None:
        by_type = {}
        for s in servers:
            by_type.setdefault(s.get("server_type"), []).append(s)
        count = lambda t: len(by_type.get(t, []))
        leaders = lambda t: sum(1 for s in by_type.get(t, []) if s.get("is_leader") == 1)
        hist = by_type.get("historical", [])
        used, cap = sum(num(s.get("curr_size")) for s in hist), sum(num(s.get("max_size")) for s in hist)
        data.update({
            "Servers Total": len(servers), "Coordinators": count("coordinator"), "Overlords": count("overlord"),
            "Brokers": count("broker"), "Routers": count("router"), "Historicals": count("historical"),
            "Middle Managers": count("middle_manager") + count("indexer"),
            "Coordinator Leaders": leaders("coordinator"), "Overlord Leaders": leaders("overlord"),
            "Historical Used Size": used, "Historical Max Size": cap, "Historical Used Pct": pct(used, cap)})
        table = []
        for s in sorted(servers, key=lambda s: (s.get("server_type") or "", s.get("server") or "")):
            addr, kind = s.get("server"), s.get("server_type")
            q = (queue or {}).get(addr, {}) if kind == "historical" else {}
            size, cap = num(s.get("curr_size")), num(s.get("max_size"))
            started = parse_ts(s.get("start_time"))
            table.append({
                "name": row_name(kind, addr), "Type": kind, "Tier": s.get("tier") or "",
                "Used Size": size, "Max Size": cap, "Used Pct": pct(size, cap),
                "Segments": seg_count.get(addr, 0) if kind == "historical" else 0,
                "Segments To Load": num(q.get("segmentsToLoad")), "Segments To Drop": num(q.get("segmentsToDrop")),
                "Is Leader": 1 if s.get("is_leader") == 1 else 0,
                "Uptime": round((datetime.now(timezone.utc) - started).total_seconds() / 3600, 2) if started else 0,
                "Version": s.get("version") or "", "status": 1})
        tables["Servers"] = table

    if queue is not None:
        data.update({
            "Load Queue Segments": sum(num(q.get("segmentsToLoad")) for q in queue.values()),
            "Drop Queue Segments": sum(num(q.get("segmentsToDrop")) for q in queue.values()),
            "Load Queue Size": sum(num(q.get("segmentsToLoadSize")) for q in queue.values())})


def heap_pct(status):
    mem = (status or {}).get("memory") or {}
    return pct(num(mem.get("usedMemory")), num(mem.get("maxMemory")))


def collect_heap(c, data, status):
    if status:
        data["Router Heap Used Pct"] = heap_pct(status)
    coordinator = c.get("/proxy/coordinator/status")
    if coordinator:
        data["Coordinator Heap Used Pct"] = heap_pct(coordinator)


def collect_tasks(c, data):
    since = iso_ago(TASK_WINDOW_HOURS)
    counts, _ = c.sql(
        'SELECT "status", "runner_status", COUNT(*) AS cnt FROM sys.tasks '
        "WHERE \"status\"='RUNNING' OR \"created_time\" >= '%s' GROUP BY 1, 2" % since)
    if counts is not None:
        def total(status, runner=None):
            return sum(num(r.get("cnt")) for r in counts
                       if r.get("status") == status and (runner is None or r.get("runner_status") == runner))
        data.update({
            "Tasks Running": total("RUNNING", "RUNNING"), "Tasks Pending": total("RUNNING", "PENDING"),
            "Tasks Waiting": total("RUNNING", "WAITING"), "Tasks Success 24h": total("SUCCESS"),
            "Tasks Failed 24h": total("FAILED")})

    oldest, _ = c.sql(
        'SELECT "created_time" FROM sys.tasks WHERE "status"=\'RUNNING\' AND "runner_status"=\'RUNNING\' '
        'ORDER BY "created_time" ASC LIMIT 1')
    if oldest is not None:
        data["Longest Running Task"] = minutes_since(oldest[0].get("created_time")) if oldest else 0


def collect_workers(c, data, tables):
    workers = c.get("/druid/indexer/v1/workers")
    if workers is None:
        return
    cap = sum(num((w.get("worker") or {}).get("capacity")) for w in workers)
    used = sum(num(w.get("currCapacityUsed")) for w in workers)
    disabled = sum(1 for w in workers if (w.get("worker") or {}).get("disabled"))
    data.update({"Workers Total": len(workers), "Workers Disabled": disabled, "Worker Capacity Total": cap,
                "Worker Capacity Used": used, "Worker Capacity Used Pct": pct(used, cap)})
    if workers:
        tables["Workers"] = [{
            "name": row_name((w.get("worker") or {}).get("host")), "Capacity": num((w.get("worker") or {}).get("capacity")),
            "Capacity Used": num(w.get("currCapacityUsed")), "Running Tasks": len(w.get("runningTasks") or []),
            "Category": (w.get("worker") or {}).get("category") or "",
            "Version": str((w.get("worker") or {}).get("version") or ""),
            "Disabled": 1 if (w.get("worker") or {}).get("disabled") else 0,
            "status": 0 if (w.get("worker") or {}).get("disabled") else 1} for w in workers]


def collect_supervisors(c, data, tables):
    sups = c.get("/druid/indexer/v1/supervisor?full")
    if sups is None:
        return
    sups = [s for s in sups if isinstance(s, dict)]
    suspended = lambda s: bool(s.get("suspended") or (s.get("spec") or {}).get("suspended"))
    unhealthy = lambda s: s.get("healthy") is False and not suspended(s)
    data.update({
        "Supervisors Total": len(sups), "Supervisors Running": sum(1 for s in sups if s.get("state") == "RUNNING"),
        "Supervisors Suspended": sum(1 for s in sups if suspended(s)),
        "Supervisors Unhealthy": sum(1 for s in sups if unhealthy(s))})
    if sups:
        tables["Supervisors"] = [{
            "name": row_name(s.get("id")), "Type": s.get("type") or (s.get("spec") or {}).get("type") or "",
            "State": s.get("state") or "", "Detailed State": s.get("detailedState") or "",
            "Healthy": 1 if s.get("healthy") else 0, "Suspended": 1 if suspended(s) else 0,
            "status": 0 if unhealthy(s) else 1} for s in sups]


def collect_compaction(c, data):
    status = c.get("/druid/coordinator/v1/compaction/status")
    if status is None:
        return
    latest = status.get("latestStatus") or []
    data.update({
        "Compaction Datasources": len(latest),
        "Compaction Bytes Pending": sum(num(s.get("bytesAwaitingCompaction")) for s in latest),
        "Compaction Segs Pending": sum(num(s.get("segmentCountAwaitingCompaction")) for s in latest),
        "Compaction Bytes Done": sum(num(s.get("bytesCompacted")) for s in latest)})


def collect():
    data = {"plugin_version": PLUGIN_VERSION, "heartbeat_required": HEARTBEAT}
    c = Druid()
    try:
        health, elapsed = c.get_raw("/status/health")
        if health.strip().lower() != "true":
            raise ValueError("unexpected health response %r" % health[:50])
    except Exception as e:
        data.update(status=0, msg="Unable to reach Apache Druid at %s - %s" % (c.base, e))
        return data
    data["Router Response Time"] = elapsed

    status = c.get("/status") or {}
    if status.get("version"):
        data["Druid Version"] = status["version"]

    _, probe = c.sql("SELECT 1")
    if probe is not None:
        data["SQL Probe Time"] = probe

    tables = {}
    for step in (collect_datasources, collect_servers, collect_workers, collect_supervisors):
        step(c, data, tables)
    collect_tasks(c, data)
    collect_heap(c, data, status)
    collect_compaction(c, data)
    data["Collection Errors"] = c.errors

    for name, rows in tables.items():
        data[name] = rows
        data[name + " Count"] = len(rows)

    tabs = {}
    for title, attrs, tbls in TABS:
        tablist = [a for a in attrs if a in data and a not in SUMMARY] + [t for t in tbls if t in data]
        if tablist:
            tabs[title] = {"order": len(tabs) + 1, "tablist": tablist}
    data["units"] = dict({a: u for a, u in UNITS.items() if a in data},
                         **{t: u for t, u in TABLE_UNITS.items() if t in data and u})
    data["tabs"] = tabs
    return data


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--port", default=PORT)
    ap.add_argument("--scheme", default=SCHEME, choices=("http", "https"))
    ap.add_argument("--username", default=USERNAME)
    ap.add_argument("--password", default=PASSWORD)
    ap.add_argument("--verify_ssl", default="true")
    ap.add_argument("--timeout", default=TIMEOUT)
    a = ap.parse_args()
    HOST, PORT, SCHEME, USERNAME, PASSWORD = a.host, a.port, a.scheme, a.username, a.password
    VERIFY_SSL, TIMEOUT = str(a.verify_ssl).lower() != "false", int(a.timeout)

    print(json.dumps(collect(), indent=4, sort_keys=True))
