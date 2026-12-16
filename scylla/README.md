# ScyllaDB Plugin

The ScyllaDB plugin monitors node performance, CQL and cluster activity, memory and cache usage, database operations, compaction, and I/O by collecting metrics from the ScyllaDB Prometheus endpoint.

## Prerequisites

- Download and install the latest [Site24x7 Linux agent](https://www.site24x7.com/app/client#/admin/inventory/add-monitor) or [Site24x7 Windows agent](https://www.site24x7.com/app/client#/admin/inventory/add-monitor) on the server that runs the plugin.
- Install Python 3.
- Ensure the ScyllaDB Prometheus metrics endpoint is enabled and accessible. The default endpoint is `http://<host>:9180/metrics`.
- Use a network connection that permits HTTP access to port `9180`. The plugin uses an HTTP connection and does not require a third-party Python module.

## Plugin installation

1. Create a directory named `scylla`.

   ```bash
   mkdir scylla
   cd scylla
   ```

2. Download the files [scylla.py](https://github.com/site24x7/plugins/blob/master/scylla/scylla.py) and [scylla.cfg](https://github.com/site24x7/plugins/blob/master/scylla/scylla.cfg) and place them under the `scylla` directory. On Linux you can also use:

   ```bash
   wget https://raw.githubusercontent.com/site24x7/plugins/master/scylla/scylla.py && sed -i "1s|^.*|#! $(which python3)|" scylla.py
   wget https://raw.githubusercontent.com/site24x7/plugins/master/scylla/scylla.cfg
   ```

3. Run the plugin manually and verify that it returns valid JSON:

   ```bash
   python3 scylla.py --host "localhost" --prometheus_port "9180" --timeout "45"
   ```

4. Configure the ScyllaDB instance in `scylla.cfg`:

   ```ini
   [scylladb]
   host="localhost"
   prometheus_port="9180"
   timeout="45"
   ```

### Linux

Place the `scylla` folder in the Site24x7 Linux agent plugin directory:

```bash
mv scylla /opt/site24x7/monagent/plugins/
```

### Windows

Since this is a Python plugin, follow the Site24x7 instructions for [running Python plugin scripts on Windows](https://support.site24x7.com/portal/en/kb/articles/run-python-plugin-scripts-in-windows-servers). Place the `scylla` folder under:

```text
C:\Program Files (x86)\Site24x7\WinAgent\monitoring\Plugins
```

The agent will execute the plugin automatically and add the ScyllaDB monitor under **Plugins > Plugin Integrations**.

## Configuration

| Parameter | Description | Default |
|---|---|---|
| `host` | ScyllaDB host name or IP address. | `localhost` |
| `prometheus_port` | Port for the ScyllaDB Prometheus metrics endpoint. | `9180` |
| `timeout` | HTTP request timeout in seconds. | `45` |

Metric names use spaces instead of underscores. Counter-based metrics are reported per second after an initial sample. They are reported as `0` until a valid previous sample is available, for example after a plugin or ScyllaDB restart.

## Supported metrics

### Reactor, commit log, and I/O

| Metric | Description | Unit |
|---|---|---|
| CPU Utilization | Average reactor CPU utilization. | % |
| CPU Busy Time | Reactor CPU busy time. | ms/s |
| CPU Steal Time | Reactor CPU steal time. | ms/s |
| Tasks Pending | Tasks waiting to run. | count |
| Tasks Processed | Tasks processed. | per second |
| Stalls Reported | Stall detector reports. | per second |
| AIO Reads | Asynchronous I/O read operations. | per second |
| AIO Writes | Asynchronous I/O write operations. | per second |
| AIO Bytes Read | Bytes read through asynchronous I/O. | bytes/s |
| AIO Bytes Written | Bytes written through asynchronous I/O. | bytes/s |
| AIO Errors | Asynchronous I/O errors. | per second |
| Fsyncs | File synchronization operations. | per second |
| Cpp Exceptions | C++ exceptions reported by ScyllaDB. | per second |
| Abandoned Failed Futures | Abandoned futures that failed. | per second |
| Commitlog Disk Total | Total commit log disk capacity. | bytes |
| Commitlog Disk Active | Active commit log disk usage. | bytes |
| Commitlog Segments | Active commit log segments. | count |
| Commitlog Unused Segments | Unused commit log segments. | count |
| Commitlog Pending Flush | Commit log flush operations pending. | count |
| Commitlog Pending Alloc | Commit log allocations pending. | count |
| Commitlog Blocked | Commit log blocked on segment creation. | count |
| Commitlog Bytes Written | Commit log bytes written. | bytes/s |
| Hints Written | Hints written. | per second |
| Hints Sent | Hints sent. | per second |
| Hints Errors | Hint delivery errors. | per second |
| Hints Dropped | Hints dropped. | per second |
| Hints Pending Sends | Hints waiting to be sent. | count |

#### Scheduling Groups table

One row per scheduling group (`main`, `sl:default`, `sl:driver`, `compaction`, `streaming`, `memtable`, `memtable_to_cache`, `commitlog`, `gossip`, `maintenance`) that is present on the node. The `Scheduling Groups Count` attribute reports the number of rows.

| Column | Description | Unit |
|---|---|---|
| Queue Length | Tasks queued in the scheduling group. | count |
| Shares | CPU shares assigned to the scheduling group. | count |
| Runtime | CPU time used by the scheduling group. | ms/s |
| Starve Time | Time the scheduling group was starved of CPU. | ms/s |
| Wait Time | Time tasks waited in the scheduling group queue. | ms/s |
| Tasks Processed | Tasks processed by the scheduling group. | per second |

#### IO Queues table

One row per I/O class (`main`, `commitlog`, `compaction`, `memtable`, `streaming`) that is present on the node. The `IO Queues Count` attribute reports the number of rows.

| Column | Description | Unit |
|---|---|---|
| Queue Length | Requests queued in the I/O class. | count |
| Operations | I/O operations performed by the I/O class. | per second |
| Bytes | Bytes transferred by the I/O class. | bytes/s |
| Delay Time | Time requests spent queued before being dispatched. | s/s |

### CQL and transport

| Metric | Description | Unit |
|---|---|---|
| CQL Connections Current | Current CQL client connections. | count |
| CQL Connections Opened | CQL connections opened. | per second |
| CQL Requests Served | CQL requests served. | per second |
| CQL Requests Serving | CQL requests currently being served. | count |
| CQL Requests Shed | CQL requests shed. | per second |
| CQL Requests Blocked | CQL requests blocked because of memory pressure. | per second |
| Query Requests | Query requests. | per second |
| Prepare Requests | Prepare requests. | per second |
| Execute Requests | Execute requests. | per second |
| Batch Requests | Batch requests. | per second |
| CQL Reads | CQL read operations. | per second |
| CQL Inserts | CQL insert operations. | per second |
| CQL Updates | CQL update operations. | per second |
| CQL Deletes | CQL delete operations. | per second |
| CQL Batches | CQL batch operations. | per second |
| CQL Rows Read | CQL rows read. | per second |
| Prepared Cache Size | Prepared statement cache size. | count |
| Unpaged Selects | Unpaged select queries. | per second |

### Coordinator and cluster

| Metric | Description | Unit |
|---|---|---|
| Read Latency P95 | 95th percentile read latency. | us |
| Read Latency P99 | 99th percentile read latency. | us |
| Write Latency P95 | 95th percentile write latency. | us |
| Write Latency P99 | 99th percentile write latency. | us |
| Read Timeouts | Coordinator read timeouts. | per second |
| Write Timeouts | Coordinator write timeouts. | per second |
| Range Timeouts | Coordinator range timeouts. | per second |
| Read Unavailable | Reads returning unavailable responses. | per second |
| Write Unavailable | Writes returning unavailable responses. | per second |
| Range Unavailable | Range reads returning unavailable responses. | per second |
| Foreground Reads | Foreground read operations. | count |
| Foreground Writes | Foreground write operations. | count |
| Background Reads | Background read operations. | count |
| Background Writes | Background write operations. | count |
| Reads Local Node | Reads served by the local node. | per second |
| Write Attempts Local | Local-node write attempts. | per second |
| Gossip Live Nodes | Live nodes reported by gossip. | count |
| Gossip Unreachable Nodes | Unreachable nodes reported by gossip. | count |
| Node Operation Mode | Node operation mode value. | count |
| Node Ops Finished | Node operation completion percentage. | % |
| Stream Bytes In | Incoming streaming bytes. | bytes/s |
| Stream Bytes Out | Outgoing streaming bytes. | bytes/s |

### Cache and memory

| Metric | Description | Unit |
|---|---|---|
| Cache Bytes Used | Bytes currently used by the cache. | bytes |
| Cache Bytes Total | Total cache capacity in bytes. | bytes |
| Cache Partitions | Partitions held in cache. | count |
| Cache Rows | Rows held in cache. | count |
| Cache Reads | Cache read operations. | per second |
| Cache Reads With Misses | Cache reads that encountered misses. | per second |
| Cache Row Hits | Row cache hits. | per second |
| Cache Row Misses | Row cache misses. | per second |
| Cache Partition Hits | Partition cache hits. | per second |
| Cache Partition Misses | Partition cache misses. | per second |
| Cache Row Evictions | Rows evicted from cache. | per second |
| Cache Partition Evictions | Partitions evicted from cache. | per second |
| Memory Total | Total node memory. | bytes |
| Memory Free | Free node memory. | bytes |
| Memory Dirty | Dirty memory awaiting processing. | bytes |
| LSA Total Space | Total logarithmic structured allocator space. | bytes |
| LSA Used Space | Used logarithmic structured allocator space. | bytes |
| LSA Occupancy | Logarithmic structured allocator occupancy. | % |
| Memtable Pending Flushes | Memtables waiting to be flushed. | count |
| Memtable Failed Flushes | Memtable flush failures. | count |
| Memtable Flush Bytes | Bytes in memtables pending flush. | bytes |

### Database and compaction

| Metric | Description | Unit |
|---|---|---|
| DB Reads | Database read operations. | per second |
| DB Writes | Database write operations. | per second |
| DB Reads Failed | Failed database reads. | per second |
| DB Writes Failed | Failed database writes. | per second |
| DB Writes Timed Out | Timed-out database writes. | per second |
| DB Reads Shed | Reads shed because of overload. | per second |
| DB Active Reads | Active database reads. | count |
| DB Queued Reads | Queued database reads. | count |
| DB Paused Reads | Paused database reads. | count |
| DB Sstables Read | SSTables read by database operations. | count |
| SST Open For Reading | SSTables currently open for reading. | count |
| SST Open For Writing | SSTables currently open for writing. | count |
| SST Bloom Filter Memory | Memory used by SSTable bloom filters. | bytes |
| SST Partition Reads | SSTable partition reads. | per second |
| SST Partition Writes | SSTable partition writes. | per second |
| Compactions Running | Running compaction tasks. | count |
| Compactions Pending | Pending compaction tasks. | count |
| Compactions Completed | Completed compactions. | per second |
| Compactions Failed | Failed compactions. | per second |
| Compaction Backlog | Compaction backlog. | count |
| Compaction Norm Backlog | Normalized compaction backlog. | count |
