# Apache Druid Plugin

Monitors an Apache Druid cluster through the Router (or any service that proxies the Druid APIs) and reports a fixed set of cluster, datasource, server, task, supervisor and compaction metrics. No metrics emitter or Druid extension is required.

## Prerequisites

- Download and install the latest [Site24x7 Linux agent](https://www.site24x7.com/app/client#/admin/inventory/add-monitor) or [Site24x7 Windows agent](https://www.site24x7.com/app/client#/admin/inventory/add-monitor) on the server that runs the plugin.
- Python version 3 or higher (standard library only, no extra modules).
- Network access from the agent server to the Druid Router (default port `8888`).
- Druid SQL must be enabled on the Router/Broker (`druid.sql.enable=true`, the default) because the plugin queries the `sys.servers`, `sys.segments`, `sys.server_segments` and `sys.tasks` tables.
- If Druid security is enabled, use a read-only user (basic authentication) with:
  - `READ` permission on the `DATASOURCE` resources (`.*`)
  - `READ` permission on the `STATE` resource


## Plugin Installation

1. Create a directory named `druid`.

   ```bash
   mkdir druid
   cd druid
   ```

2. Download the files [druid.py](https://github.com/site24x7/plugins/blob/master/druid/druid.py) and [druid.cfg](https://github.com/site24x7/plugins/blob/master/druid/druid.cfg) and place them under the `druid` directory. On Linux you can also use:

   ```bash
   wget https://raw.githubusercontent.com/site24x7/plugins/master/druid/druid.py && sed -i "1s|^.*|#! $(which python3)|" druid.py
   wget https://raw.githubusercontent.com/site24x7/plugins/master/druid/druid.cfg
   ```

3. Run the plugin manually and verify that it returns valid JSON:

   ```bash
   python3 druid.py --host "localhost" --port "8888" --scheme "http" --username "druid username" --password "druid password"
   ```

4. Configure the Druid instance in `druid.cfg`:

   ```ini
   [druid]
   host="localhost"
   port="8888"
   scheme="http"
   username=""
   password=""
   verify_ssl="true"
   timeout="30"
   ```

### Linux

Place the `druid` folder in the Site24x7 Linux agent plugin directory:

```bash
mv druid /opt/site24x7/monagent/plugins/
```

### Windows

Since this is a Python plugin, follow the Site24x7 instructions for [running Python plugin scripts on Windows](https://support.site24x7.com/portal/en/kb/articles/run-python-plugin-scripts-in-windows-servers). Place the `druid` folder under:

```text
C:\Program Files (x86)\Site24x7\WinAgent\monitoring\Plugins
```

The agent will execute the plugin automatically and add the Apache Druid monitor under **Plugins > Plugin Integrations**.

## Configuration

Parameter | Description | Default
---       | ---         | ---
host        | Hostname or IP of the Druid Router | `localhost`
port        | Router port | `8888`
scheme      | `http` or `https` | `http`
username    | Basic authentication user (leave empty if security is disabled) | empty
password    | Basic authentication password (encrypted by the agent on first run) | empty
verify_ssl  | Set to `false` to skip certificate verification for `https` (not recommended) | `true`
timeout     | Timeout in seconds for every Druid API call | `30`

## Behaviour

- If the Router health check (`/status/health`) fails, the plugin reports `status` 0 with the error in `msg`.
- Every other API call is isolated. When one fails, only its metrics are skipped and `Collection Errors` is incremented.

## Supported Metrics

#### Summary

Name | Description | Unit
---  | ---         | ---
Druid Version | Druid version reported by the Router | -
Router Response Time | Response time of the Router health endpoint | ms
SQL Probe Time | Time taken to run `SELECT 1` through Druid SQL | ms
Collection Errors | Number of Druid API calls that failed during the collection | count

#### Datasources and Segments

Name | Description | Unit
---  | ---         | ---
Datasources Total | Number of datasources with published segments | count
Segments Total | Published, non-overshadowed segments | count
Segments Unavailable | Published segments that are not served by any server | count
Segments Realtime | Segments served by realtime tasks | count
Segments Overshadowed | Published segments overshadowed by newer segments | count
Total Data Size | Total size of the segments | bytes
Total Rows | Total number of rows in the segments | count
Avg Segment Size | Average segment size | bytes
Segments To Load | Segments remaining to be loaded by historicals | count
Min Load Percent | Lowest segment load percentage across datasources | %
Datasources Not Loaded | Datasources that are not fully loaded | count

Table **Datasources** (one row per datasource; the row is marked down when it has unavailable segments or is not fully loaded):

Name | Description | Unit
---  | ---         | ---
Segments | Published, non-overshadowed segments of the datasource | count
Size | Total size of the datasource segments | bytes
Rows | Total number of rows in the datasource | count
Avg Segment Size | Average segment size of the datasource | bytes
Unavailable | Published segments not served by any server | count
Load Percent | Percentage of the datasource segments loaded by historicals | %
Oldest Segment | Start date of the oldest segment | date
Newest Segment | End date of the newest segment | date

#### Servers and Storage

Name | Description | Unit
---  | ---         | ---
Servers Total | Total number of Druid servers | count
Coordinators / Overlords / Brokers / Routers / Historicals / Middle Managers | Number of servers of each type | count
Coordinator Leaders / Overlord Leaders | Number of elected leaders (should be 1) | count
Historical Used Size | Disk space used by historicals | bytes
Historical Max Size | Total segment cache capacity of historicals | bytes
Historical Used Pct | Historical storage utilisation | %
Load Queue Segments | Segments queued to be loaded | count
Drop Queue Segments | Segments queued to be dropped | count
Load Queue Size | Size of the segments queued to be loaded | bytes
Router Heap Used Pct | Router JVM heap usage | %
Coordinator Heap Used Pct | Coordinator JVM heap usage | %

Table **Servers** (one row per Druid server):

Name | Description | Unit
---  | ---         | ---
Type | Server type (coordinator, overlord, broker, router, historical, middle_manager, indexer) | -
Tier | Historical tier of the server | -
Used Size | Segment storage used on the server | bytes
Max Size | Segment storage capacity of the server | bytes
Used Pct | Storage utilisation of the server | %
Segments | Number of segments served (historicals only) | count
Segments To Load | Segments queued to be loaded on the historical | count
Segments To Drop | Segments queued to be dropped from the historical | count
Is Leader | `1` if the server is the elected leader, else `0` | -
Uptime | Time since the server started | hours
Version | Druid version running on the server | -

#### Tasks and Workers

Name | Description | Unit
---  | ---         | ---
Tasks Running | Tasks currently running | count
Tasks Pending | Tasks waiting for a worker slot | count
Tasks Waiting | Tasks waiting for a lock | count
Tasks Success 24h | Tasks that succeeded in the last 24 hours | count
Tasks Failed 24h | Tasks that failed in the last 24 hours | count
Longest Running Task | Age of the oldest running task | min
Workers Total | Number of middle manager workers | count
Workers Disabled | Number of disabled workers | count
Worker Capacity Total | Total task slots | count
Worker Capacity Used | Task slots in use | count
Worker Capacity Used Pct | Task slot utilisation | %

Table **Workers** (one row per middle manager worker; the row is marked down when the worker is disabled):

Name | Description | Unit
---  | ---         | ---
Capacity | Total task slots of the worker | count
Capacity Used | Task slots in use on the worker | count
Running Tasks | Number of tasks running on the worker | count
Category | Worker category | -
Version | Worker version | -
Disabled | `1` if the worker is disabled, else `0` | -

#### Supervisors and Compaction

Name | Description | Unit
---  | ---         | ---
Supervisors Total | Number of streaming supervisors | count
Supervisors Running | Supervisors in `RUNNING` state | count
Supervisors Suspended | Suspended supervisors | count
Supervisors Unhealthy | Unhealthy supervisors that are not suspended | count
Compaction Datasources | Datasources with auto-compaction status | count
Compaction Bytes Pending | Bytes awaiting compaction | bytes
Compaction Segs Pending | Segments awaiting compaction | count
Compaction Bytes Done | Bytes already compacted | bytes

Table **Supervisors** (one row per supervisor; the row is marked down when the supervisor is unhealthy and not suspended):

Name | Description | Unit
---  | ---         | ---
Type | Supervisor type (for example `kafka`, `kinesis`) | -
State | Supervisor state (for example `RUNNING`, `SUSPENDED`) | -
Detailed State | Detailed supervisor state reported by Druid | -
Healthy | `1` if the supervisor is healthy, else `0` | -
Suspended | `1` if the supervisor is suspended, else `0` | -
