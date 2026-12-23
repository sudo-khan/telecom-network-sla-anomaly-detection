# Telecom Network SLA Monitoring, Anomaly Detection & Root-Cause Clustering

[![CI](https://github.com/sudo-khan/telecom-network-sla-anomaly-detection/actions/workflows/ci.yml/badge.svg)](https://github.com/sudo-khan/telecom-network-sla-anomaly-detection/actions/workflows/ci.yml)

## Problem Statement
Enterprise telecom Network Operations Centers (NOCs) monitor thousands of hourly telemetry streams (latency, packet loss, jitter, CPU utilization, throughput) where static threshold alerts suffer from high false-positive rates and fail to distinguish fiber cuts from router thermal throttling, BGP flapping, or peak traffic congestion — delaying remediation while Service Level Agreement (SLA) credit penalties accumulate.

This end-to-end telecom analytics pipeline simulates **32,400 hourly telemetry records** and **141 major SLA incidents** across **5 global regions** and **15 network nodes** over 90 days, enforces pre-load SLA data contracts, runs PostgreSQL CTE/window-function reliability models, benchmarks **Isolation Forest** vs. **Rolling 24h Z-Score** anomaly detection, clusters detected anomalies into actionable root-cause failure modes via **Silhouette-selected K-Means & PCA**, and quantifies downtime cost exposure.

## Executive Dashboard
![Telecom Network SLA Monitoring, Anomaly Detection & Root-Cause Dashboard](telecom_sla_dashboard.png)

## Architecture & Pipeline Layers
1. **Multi-Region Telecom Telemetry Simulator (`src/generate_telecom_data.py`):** Simulates 90 days (2,160 hours) of diurnal traffic, latency, packet loss, jitter, and CPU telemetry across 15 Core Router, 5G Edge Tower, and Fiber Aggregation nodes (`Gen2`–`Gen4` hardware) with multi-hour failure signatures and regional SLA penalty contracts.
2. **Pre-Load Telecom Data Contracts (`tests/test_telecom_contracts.py`):** Validates PK/composite-key uniqueness, FK integrity across all 4 tables, physical telemetry bounds (`latency_ms > 0`, `packet_loss_pct` & `cpu_util_pct` in `[0, 100]`, `outage_minutes` in `[0, 60]`), and exact agreement between `sla_breach_flag` and regional latency/packet-loss SLA ceilings.
3. **PostgreSQL NOC Warehouse (`sql/schema.sql`, `sql/metrics.sql`):** Executes 4 CTE + window-function SQL models (`LAG`, `LEAD`, `ROW_NUMBER`, `SUM() OVER`) tracking weekly SLA compliance and cumulative downtime cost, regional uptime vs. SLA targets, node-level 1-hour sudden latency jumps (`LAG(latency_ms)`), and hardware generation reliability.
4. **Anomaly Detection & Root-Cause Clustering Engine (`src/anomaly_clustering_engine.py`):** Benchmarks multivariate **Isolation Forest** against a **Rolling 24h Z-Score (>3.5σ)** detector, runs standardized **K-Means** clustering (`k=2..6` selected by Silhouette Score) with **PCA 2D** projection to automatically isolate physical root causes and filter benign alert drift, and renders the 300 DPI dashboard.

## Key Findings (Verified Run Outputs)
* **Anomaly Detection Benchmark (32,400 Node-Hours, 489 Injected Anomaly Hours):**
  * **Isolation Forest (Multivariate):** **Precision 0.9514 | Recall 1.0000 | F1 0.9751 | ROC-AUC 1.0000** (514 flagged hours)
  * **Rolling 24h Z-Score (>3.5σ):** **Precision 0.6900 | Recall 0.7873 | F1 0.7354 | ROC-AUC 0.9943** (558 flagged hours)
* **Unsupervised Root-Cause Clustering (`k=5`, Silhouette = `0.5942`):** Cleanly separated all 4 failure signatures and automatically isolated the 25 false-positive borderline alerts (`Borderline / Benign Drift`, avg latency 23.13 ms, \$236.25 cost):
  * **Router CPU / Thermal Saturation (142h):** **\$226,800.80** downtime cost (avg CPU **96.57%**, avg latency **128.81 ms**)
  * **Fiber Packet-Loss Degradation (77h):** **\$212,618.17** downtime cost (avg packet loss **17.87%**)
  * **Peak Traffic Congestion (164h):** **\$138,195.17** downtime cost (avg latency **91.97 ms**, avg CPU **82.48%**)
  * **BGP Routing Jitter Flap (106h):** **\$106,657.04** downtime cost (avg jitter **76.57 ms**)
* **Regional SLA Exposure (\$684,785.35 Total 90-Day Downtime Cost):** **APAC-South** (**\$191,377.46**, **27.95%** share, 125 breach hours, 99.305% uptime) and **US-East** (**\$181,510.00**, **26.51%** share, 122 breach hours) accounted for **54.46%** of total network SLA penalties.
* **Legacy Hardware Bottleneck:** Just **3 legacy `Gen2` 5G Edge nodes** (`APAC-South-5G-02`, `US-East-5G-02`, `UK-North-5G-02`) suffered a **2.50%** breach rate and **\$73,595.75** average downtime cost per node — **1.75x** higher per node than `Gen4` (**\$41,976.51**) and **3.33x** higher than `Gen3` (**\$22,116.48**).

## Repository Structure
```text
.
├── .github/workflows/ci.yml              # Automated pipeline & pytest CI
├── data/
│   ├── dim_regions.csv                   # 5 regions, SLA ceilings & penalty rates
│   ├── dim_nodes.csv                     # 15 core/edge/fiber nodes (Gen2–Gen4)
│   ├── fact_network_telemetry.csv        # 32,400 hourly telemetry & SLA records
│   ├── fact_sla_incidents.csv            # 141 multi-hour aggregated SLA incidents
│   ├── anomaly_detector_benchmark.csv    # Isolation Forest vs. Z-Score metrics
│   ├── root_cause_cluster_profiles.csv   # Silhouette-selected KMeans cluster centroids
│   └── regional_sla_downtime_summary.csv # Regional uptime, breaches & cost summary
├── sql/
│   ├── schema.sql                        # PostgreSQL telecom telemetry DDL
│   └── metrics.sql                       # Weekly SLA, regional, LAG jump & HW SQL
├── src/
│   ├── generate_telecom_data.py          # Multi-region telemetry & fault simulator
│   └── anomaly_clustering_engine.py      # Isolation Forest, KMeans/PCA & dashboard
├── tests/
│   └── test_telecom_contracts.py         # Pre-load PK, FK & SLA threshold contracts
├── telecom_sla_dashboard.png             # 300 DPI executive NOC dashboard
├── requirements.txt
├── LICENSE
└── README.md
```

## How to Run Locally
```bash
git clone https://github.com/sudo-khan/telecom-network-sla-anomaly-detection.git
cd telecom-network-sla-anomaly-detection
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt

# 1. Generate telemetry dataset & run pre-load contracts
python src/generate_telecom_data.py
pytest -v

# 2. Load into PostgreSQL and execute NOC SLA SQL models
psql --pset=pager=off -d <your_db> -f sql/schema.sql
psql --pset=pager=off -d <your_db> -c "\copy dim_regions FROM 'data/dim_regions.csv' CSV HEADER;" \
  -c "\copy dim_nodes FROM 'data/dim_nodes.csv' CSV HEADER;" \
  -c "\copy fact_network_telemetry FROM 'data/fact_network_telemetry.csv' CSV HEADER;" \
  -c "\copy fact_sla_incidents FROM 'data/fact_sla_incidents.csv' CSV HEADER;"
psql --pset=pager=off -d <your_db> -f sql/metrics.sql

# 3. Run anomaly detection, root-cause clustering & generate dashboard
python src/anomaly_clustering_engine.py
```
