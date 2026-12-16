#!/usr/bin/python3
"""
Site24x7 plugin for ScyllaDB.

Reads the Prometheus endpoint http://<host>:9180/metrics and reports a FIXED, curated set of metrics
(see TABS below; `python3 scylladb.py --list-metrics` prints it as a markdown table for documentation).
Nothing outside that list is ever reported, so the output size is constant.

Metric kinds:
  rate  counter summed over shards, reported per second (0 on first run / after restart)
  sum   gauge summed over shards
  avg   gauge averaged over shards
  max   gauge, maximum over shards
  p95 / p99   summary quantile, maximum over shards (microseconds)

Detailed per-label data is reported as tables with fixed rows and columns (see TABLES).
"""
import argparse
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
import zlib

PLUGIN_VERSION = 2          # bump by 1 whenever the attribute set changes (Site24x7 requirement)
HEARTBEAT = "true"

HOST = "localhost"
PROMETHEUS_PORT = 9180
TIMEOUT = 45

# Headline metrics kept out of every tab's tablist: Site24x7 shows unlisted attributes on the Summary tab.
SUMMARY = (
    "CPU Utilization", "CQL Connections Current", "CQL Requests Served", "CQL Reads", "CQL Inserts",
    "Read Latency P99", "Write Latency P99", "Read Timeouts", "Write Timeouts",
    "DB Reads Failed", "DB Writes Failed", "Compactions Pending",
    "Gossip Live Nodes", "Gossip Unreachable Nodes", "Node Operation Mode",
)

SP = "scylla_storage_proxy_coordinator_"
CQL_REQ = "scylla_transport_cql_requests_count"

# tab title -> (flat metrics, tables). Flat metric: (attribute, prometheus name, kind, unit)
TABS = (
    ("Reactor, Commitlog and IO", (
        ("CPU Utilization", "scylla_reactor_utilization", "avg", "%"),
        ("CPU Busy Time", "scylla_reactor_cpu_busy_ms", "rate", "ms/s"),
        ("CPU Steal Time", "scylla_reactor_cpu_steal_time_ms", "rate", "ms/s"),
        ("Tasks Pending", "scylla_reactor_tasks_pending", "sum", ""),
        ("Tasks Processed", "scylla_reactor_tasks_processed", "rate", "s"),
        ("Stalls Reported", "scylla_stall_detector_reported", "rate", "s"),
        ("AIO Reads", "scylla_reactor_aio_reads", "rate", "s"),
        ("AIO Writes", "scylla_reactor_aio_writes", "rate", "s"),
        ("AIO Bytes Read", "scylla_reactor_aio_bytes_read", "rate", "bytes/s"),
        ("AIO Bytes Written", "scylla_reactor_aio_bytes_write", "rate", "bytes/s"),
        ("AIO Errors", "scylla_reactor_aio_errors", "rate", "s"),
        ("Fsyncs", "scylla_reactor_fsyncs", "rate", "s"),
        ("Cpp Exceptions", "scylla_reactor_cpp_exceptions", "rate", "s"),
        ("Abandoned Failed Futures", "scylla_reactor_abandoned_failed_futures", "rate", "s"),
        ("Commitlog Disk Total", "scylla_commitlog_disk_total_bytes", "sum", "bytes"),
        ("Commitlog Disk Active", "scylla_commitlog_disk_active_bytes", "sum", "bytes"),
        ("Commitlog Segments", "scylla_commitlog_segments", "sum", ""),
        ("Commitlog Unused Segments", "scylla_commitlog_unused_segments", "sum", ""),
        ("Commitlog Pending Flush", "scylla_commitlog_pending_flushes", "sum", ""),
        ("Commitlog Pending Alloc", "scylla_commitlog_pending_allocations", "sum", ""),
        ("Commitlog Blocked", "scylla_commitlog_blocked_on_new_segment", "sum", ""),
        ("Commitlog Bytes Written", "scylla_commitlog_bytes_written", "rate", "bytes/s"),
        ("Hints Written", "scylla_hints_manager_written", "rate", "s"),
        ("Hints Sent", "scylla_hints_manager_sent_total", "rate", "s"),
        ("Hints Errors", "scylla_hints_manager_errors", "rate", "s"),
        ("Hints Dropped", "scylla_hints_manager_dropped", "rate", "s"),
        ("Hints Pending Sends", "scylla_hints_manager_pending_sends", "sum", ""),
    ), ("Scheduling Groups", "IO Queues")),
    ("CQL and Transport", (
        ("CQL Connections Current", "scylla_transport_current_connections", "sum", ""),
        ("CQL Connections Opened", "scylla_transport_cql_connections", "rate", "s"),
        ("CQL Requests Served", "scylla_transport_requests_served", "rate", "s"),
        ("CQL Requests Serving", "scylla_transport_requests_serving", "sum", ""),
        ("CQL Requests Shed", "scylla_transport_requests_shed", "rate", "s"),
        ("CQL Requests Blocked", "scylla_transport_requests_blocked_memory", "rate", "s"),
        ("Query Requests", CQL_REQ + "{kind=QUERY}", "rate", "s"),
        ("Prepare Requests", CQL_REQ + "{kind=PREPARE}", "rate", "s"),
        ("Execute Requests", CQL_REQ + "{kind=EXECUTE}", "rate", "s"),
        ("Batch Requests", CQL_REQ + "{kind=BATCH}", "rate", "s"),
        ("CQL Reads", "scylla_cql_reads", "rate", "s"),
        ("CQL Inserts", "scylla_cql_inserts", "rate", "s"),
        ("CQL Updates", "scylla_cql_updates", "rate", "s"),
        ("CQL Deletes", "scylla_cql_deletes", "rate", "s"),
        ("CQL Batches", "scylla_cql_batches", "rate", "s"),
        ("CQL Rows Read", "scylla_cql_rows_read", "rate", "s"),
        ("Prepared Cache Size", "scylla_cql_prepared_cache_size", "sum", ""),
        ("Unpaged Selects", "scylla_cql_unpaged_select_queries", "rate", "s"),
    ), ()),
    ("Coordinator and Cluster", (
        ("Read Latency P95", SP + "read_latency_summary", "p95", "us"),
        ("Read Latency P99", SP + "read_latency_summary", "p99", "us"),
        ("Write Latency P95", SP + "write_latency_summary", "p95", "us"),
        ("Write Latency P99", SP + "write_latency_summary", "p99", "us"),
        ("Read Timeouts", SP + "read_timeouts", "rate", "s"),
        ("Write Timeouts", SP + "write_timeouts", "rate", "s"),
        ("Range Timeouts", SP + "range_timeouts", "rate", "s"),
        ("Read Unavailable", SP + "read_unavailable", "rate", "s"),
        ("Write Unavailable", SP + "write_unavailable", "rate", "s"),
        ("Range Unavailable", SP + "range_unavailable", "rate", "s"),
        ("Foreground Reads", SP + "foreground_reads", "sum", ""),
        ("Foreground Writes", SP + "foreground_writes", "sum", ""),
        ("Background Reads", SP + "background_reads", "sum", ""),
        ("Background Writes", SP + "background_writes", "sum", ""),
        ("Reads Local Node", SP + "reads_local_node", "rate", "s"),
        ("Write Attempts Local", SP + "total_write_attempts_local_node", "rate", "s"),
        ("Gossip Live Nodes", "scylla_gossip_live", "max", ""),
        ("Gossip Unreachable Nodes", "scylla_gossip_unreachable", "max", ""),
        ("Node Operation Mode", "scylla_node_operation_mode", "max", ""),
        ("Node Ops Finished", "scylla_node_ops_finished_percentage", "avg", "%"),
        ("Stream Bytes In", "scylla_streaming_total_incoming_bytes", "rate", "bytes/s"),
        ("Stream Bytes Out", "scylla_streaming_total_outgoing_bytes", "rate", "bytes/s"),
    ), ()),
    ("Cache and Memory", (
        ("Cache Bytes Used", "scylla_cache_bytes_used", "sum", "bytes"),
        ("Cache Bytes Total", "scylla_cache_bytes_total", "sum", "bytes"),
        ("Cache Partitions", "scylla_cache_partitions", "sum", ""),
        ("Cache Rows", "scylla_cache_rows", "sum", ""),
        ("Cache Reads", "scylla_cache_reads", "rate", "s"),
        ("Cache Reads With Misses", "scylla_cache_reads_with_misses", "rate", "s"),
        ("Cache Row Hits", "scylla_cache_row_hits", "rate", "s"),
        ("Cache Row Misses", "scylla_cache_row_misses", "rate", "s"),
        ("Cache Partition Hits", "scylla_cache_partition_hits", "rate", "s"),
        ("Cache Partition Misses", "scylla_cache_partition_misses", "rate", "s"),
        ("Cache Row Evictions", "scylla_cache_row_evictions", "rate", "s"),
        ("Cache Partition Evictions", "scylla_cache_partition_evictions", "rate", "s"),
        ("Memory Total", "scylla_memory_total_memory", "sum", "bytes"),
        ("Memory Free", "scylla_memory_free_memory", "sum", "bytes"),
        ("Memory Dirty", "scylla_memory_dirty_bytes", "sum", "bytes"),
        ("LSA Total Space", "scylla_lsa_total_space_bytes", "sum", "bytes"),
        ("LSA Used Space", "scylla_lsa_used_space_bytes", "sum", "bytes"),
        ("LSA Occupancy", "scylla_lsa_occupancy", "avg", "%"),
        ("Memtable Pending Flushes", "scylla_memtables_pending_flushes", "sum", ""),
        ("Memtable Failed Flushes", "scylla_memtables_failed_flushes", "sum", ""),
        ("Memtable Flush Bytes", "scylla_memtables_pending_flushes_bytes", "sum", "bytes"),
    ), ()),
    ("Database and Compaction", (
        ("DB Reads", "scylla_database_total_reads", "rate", "s"),
        ("DB Writes", "scylla_database_total_writes", "rate", "s"),
        ("DB Reads Failed", "scylla_database_total_reads_failed", "rate", "s"),
        ("DB Writes Failed", "scylla_database_total_writes_failed", "rate", "s"),
        ("DB Writes Timed Out", "scylla_database_total_writes_timedout", "rate", "s"),
        ("DB Reads Shed", "scylla_database_reads_shed_due_to_overload", "rate", "s"),
        ("DB Active Reads", "scylla_database_active_reads", "sum", ""),
        ("DB Queued Reads", "scylla_database_queued_reads", "sum", ""),
        ("DB Paused Reads", "scylla_database_paused_reads", "sum", ""),
        ("DB Sstables Read", "scylla_database_sstables_read", "sum", ""),
        ("SST Open For Reading", "scylla_sstables_currently_open_for_reading", "sum", ""),
        ("SST Open For Writing", "scylla_sstables_currently_open_for_writing", "sum", ""),
        ("SST Bloom Filter Memory", "scylla_sstables_bloom_filter_memory_size", "sum", "bytes"),
        ("SST Partition Reads", "scylla_sstables_partition_reads", "rate", "s"),
        ("SST Partition Writes", "scylla_sstables_partition_writes", "rate", "s"),
        ("Compactions Running", "scylla_compaction_manager_compactions", "sum", ""),
        ("Compactions Pending", "scylla_compaction_manager_pending_compactions", "sum", ""),
        ("Compactions Completed", "scylla_compaction_manager_completed_compactions", "rate", "s"),
        ("Compactions Failed", "scylla_compaction_manager_failed_compactions", "rate", "s"),
        ("Compaction Backlog", "scylla_compaction_manager_backlog", "sum", ""),
        ("Compaction Norm Backlog", "scylla_compaction_manager_normalized_backlog", "avg", ""),
    ), ()),
)

# Detailed per-label data, as tables. Rows (allowlist) and columns are fixed; other label values are ignored.
# columns: prometheus name -> (column, kind, unit)
TABLES = {
    "Scheduling Groups": {
        "key": "group",
        "rows": ("main", "sl:default", "sl:driver", "compaction", "streaming", "memtable",
                 "memtable_to_cache", "commitlog", "gossip", "maintenance"),
        "columns": {
            "scylla_scheduler_queue_length": ("Queue Length", "sum", ""),
            "scylla_scheduler_shares": ("Shares", "avg", ""),
            "scylla_scheduler_runtime_ms": ("Runtime", "rate", "ms/s"),
            "scylla_scheduler_starvetime_ms": ("Starve Time", "rate", "ms/s"),
            "scylla_scheduler_waittime_ms": ("Wait Time", "rate", "ms/s"),
            "scylla_scheduler_tasks_processed": ("Tasks Processed", "rate", "s"),
        }},
    "IO Queues": {
        "key": "class",
        "rows": ("main", "commitlog", "compaction", "memtable", "streaming"),
        "columns": {
            "scylla_io_queue_queue_length": ("Queue Length", "sum", ""),
            "scylla_io_queue_total_operations": ("Operations", "rate", "s"),
            "scylla_io_queue_total_bytes": ("Bytes", "rate", "bytes/s"),
            "scylla_io_queue_total_delay_sec": ("Delay Time", "rate", "s/s"),
        }},
}

QUANTILES = {"p95": 0.95, "p99": 0.99}
KINDS = ("rate", "sum", "avg", "max", "p95", "p99")
LABEL_RE = re.compile(r'(\w+)="((?:[^"\\]|\\.)*)"')
LINE_RE = re.compile(r'^([a-zA-Z_:][a-zA-Z0-9_:]*)(\{.*\})?\s+([-+0-9.eE]+|NaN|[+-]Inf)\s*$')


METRICS = [m for _t, rows, _tb in TABS for m in rows]


def split_prom(spec):
    """'name{label=value}' -> (name, {label: value}); plain names have no filter."""
    if "{" not in spec:
        return spec, {}
    name, flt = spec[:-1].split("{")
    return name, dict(p.split("=") for p in flt.split(","))


def http_get(url):
    with urllib.request.urlopen(urllib.request.Request(url), timeout=TIMEOUT) as r:
        return r.read().decode("utf-8", errors="replace")


def parse(text, wanted):
    """Return ({name: [(labels, value)]} for wanted names, set of all metric names seen)."""
    out, seen = {}, set()
    for line in text.splitlines():
        if not line or line[0] == "#":
            continue
        m = LINE_RE.match(line)
        if not m:
            continue
        name = m.group(1)
        seen.add(name)
        if name not in wanted:
            continue
        try:
            v = float(m.group(3))
        except ValueError:
            continue
        if v != v or v in (float("inf"), float("-inf")):
            continue
        out.setdefault(name, []).append((m.group(2) or "", v))
    return out, seen


def table_proms():
    return {p for t in TABLES_ENABLED for p in TABLES[t]["columns"]}


def state_file():
    key = re.sub(r"[^A-Za-z0-9_.-]", "_", "%s_%s" % (HOST, PROMETHEUS_PORT))
    return os.path.join(tempfile.gettempdir(), "site24x7_scylladb_%s.json" % key)


def value_of(kind, samples, key, prev_c, cur_c, dt):
    """Aggregate shard/label samples of one metric into a single number."""
    vals = [v for _, v in samples]
    if kind == "rate":
        tot = sum(vals)
        cur_c[key] = tot
        return round((tot - prev_c[key]) / dt, 4) if dt > 0 and key in prev_c and tot >= prev_c[key] else 0
    if kind == "avg":
        return round(sum(vals) / len(vals), 4)
    if kind == "max":
        return max(vals)
    return round(sum(vals), 4)


def build_tables(parsed, prev_c, cur_c, dt, data, units):
    for tname in TABLES:
        if tname not in TABLES_ENABLED:
            continue
        spec = TABLES[tname]
        rows = {}
        for prom, (col, _kind, _unit) in spec["columns"].items():
            for lab, v in parsed.get(prom, []):
                name = dict(LABEL_RE.findall(lab)).get(spec["key"])
                if name in spec["rows"]:
                    rows.setdefault(name, {}).setdefault(col, []).append(("", v))
        table, tunits = [], {}
        for name in spec["rows"]:
            if name not in rows:
                continue
            row = {"name": name}
            for prom, (col, kind, unit) in spec["columns"].items():
                if col in rows[name]:
                    row[col] = value_of(kind, rows[name][col], "%s|%s|%s" % (tname, name, col), prev_c, cur_c, dt)
                    if unit:
                        tunits[col] = unit
            row["status"] = 1
            table.append(row)
        if table:
            data[tname] = table
            data[tname + " Count"] = len(table)
            units[tname] = tunits


def quantile_of(labels):
    q = dict(LABEL_RE.findall(labels)).get("quantile")
    try:
        return float(q)
    except (TypeError, ValueError):
        return None


def collect():
    data = {"plugin_version": PLUGIN_VERSION, "heartbeat_required": HEARTBEAT}
    try:
        text = http_get("http://%s:%s/metrics" % (HOST, PROMETHEUS_PORT))
    except Exception as e:
        data.update(status=0, msg="Unable to reach ScyllaDB Prometheus endpoint %s:%s - %s" % (HOST, PROMETHEUS_PORT, e))
        return data

    parsed, seen = parse(text, {split_prom(m[1])[0] for m in METRICS} | table_proms())
    if not any(n.startswith("scylla_") for n in seen):
        data.update(status=0, msg="No scylla_* metrics found at %s:%s/metrics" % (HOST, PROMETHEUS_PORT))
        return data

    path = state_file()
    try:
        with open(path) as f:
            prev = json.load(f)
    except Exception:
        prev = {}
    prev_c, prev_ts, now = prev.get("c", {}), prev.get("ts"), time.time()
    dt = now - prev_ts if prev_ts else 0
    cur_c, units = {}, {}

    for name, prom, kind, unit in METRICS:
        prom, flt = split_prom(prom)
        samples = parsed.get(prom, [])
        if flt:
            samples = [(lab, v) for lab, v in samples if flt.items() <= dict(LABEL_RE.findall(lab)).items()]
        if not samples:
            continue
        if kind in QUANTILES:
            vals = [v for lab, v in samples if quantile_of(lab) == QUANTILES[kind]]
            if not vals:
                continue
            data[name] = round(max(vals), 3)
        else:
            data[name] = value_of(kind, samples, name, prev_c, cur_c, dt)
        if unit:
            units[name] = unit

    build_tables(parsed, prev_c, cur_c, dt, data, units)
    try:
        with open(path, "w") as f:
            json.dump({"ts": now, "c": cur_c}, f)
    except Exception:
        pass

    tabs = {}
    for i, (title, rows, tables) in enumerate(TABS, 1):
        tablist = [r[0] for r in rows if r[0] in data and r[0] not in SUMMARY] + [t for t in tables if t in data]
        if tablist:
            tabs[title] = {"order": len(tabs) + 1, "tablist": tablist}
    data["units"] = units
    data["tabs"] = tabs
    return data




TABLES_ENABLED = set(TABLES)

if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=HOST)
    ap.add_argument("--prometheus_port", default=PROMETHEUS_PORT)
    ap.add_argument("--timeout", default=TIMEOUT)
    a = ap.parse_args()
    HOST, PROMETHEUS_PORT, TIMEOUT = a.host, a.prometheus_port, int(a.timeout)
    
    print(json.dumps(collect(), indent=4, sort_keys=True))
