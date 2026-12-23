DROP TABLE IF EXISTS fact_sla_incidents CASCADE;
DROP TABLE IF EXISTS fact_network_telemetry CASCADE;
DROP TABLE IF EXISTS dim_nodes CASCADE;
DROP TABLE IF EXISTS dim_regions CASCADE;

CREATE TABLE dim_regions (
    region_id INT PRIMARY KEY,
    region_name VARCHAR(40) NOT NULL UNIQUE,
    enterprise_accounts INT NOT NULL CHECK (enterprise_accounts > 0),
    sla_latency_ms NUMERIC(6,2) NOT NULL CHECK (sla_latency_ms > 0),
    sla_packet_loss_pct NUMERIC(5,2) NOT NULL CHECK (sla_packet_loss_pct > 0),
    sla_uptime_target_pct NUMERIC(5,2) NOT NULL,
    hourly_sla_penalty_usd NUMERIC(10,2) NOT NULL
);

CREATE TABLE dim_nodes (
    node_id INT PRIMARY KEY,
    node_code VARCHAR(40) NOT NULL UNIQUE,
    region_id INT NOT NULL REFERENCES dim_regions(region_id),
    node_type VARCHAR(40) NOT NULL,
    hardware_gen VARCHAR(15) NOT NULL,
    capacity_gbps NUMERIC(8,2) NOT NULL CHECK (capacity_gbps > 0),
    baseline_latency_ms NUMERIC(6,2) NOT NULL,
    baseline_loss_pct NUMERIC(5,3) NOT NULL
);

CREATE TABLE fact_network_telemetry (
    recorded_at TIMESTAMP NOT NULL,
    node_id INT NOT NULL REFERENCES dim_nodes(node_id),
    latency_ms NUMERIC(8,2) NOT NULL CHECK (latency_ms > 0),
    packet_loss_pct NUMERIC(6,3) NOT NULL CHECK (packet_loss_pct BETWEEN 0 AND 100),
    jitter_ms NUMERIC(7,2) NOT NULL CHECK (jitter_ms >= 0),
    cpu_util_pct NUMERIC(5,2) NOT NULL CHECK (cpu_util_pct BETWEEN 0 AND 100),
    throughput_gbps NUMERIC(8,2) NOT NULL CHECK (throughput_gbps >= 0),
    sla_breach_flag SMALLINT NOT NULL CHECK (sla_breach_flag IN (0, 1)),
    outage_minutes NUMERIC(5,1) NOT NULL CHECK (outage_minutes BETWEEN 0 AND 60),
    downtime_cost_usd NUMERIC(10,2) NOT NULL CHECK (downtime_cost_usd >= 0),
    injected_anomaly_flag SMALLINT NOT NULL CHECK (injected_anomaly_flag IN (0, 1)),
    true_root_cause VARCHAR(40) NOT NULL,
    PRIMARY KEY (recorded_at, node_id)
);

CREATE TABLE fact_sla_incidents (
    incident_id INT PRIMARY KEY,
    node_id INT NOT NULL REFERENCES dim_nodes(node_id),
    region_id INT NOT NULL REFERENCES dim_regions(region_id),
    start_time TIMESTAMP NOT NULL,
    duration_hours INT NOT NULL CHECK (duration_hours >= 1),
    peak_latency_ms NUMERIC(8,2) NOT NULL,
    peak_packet_loss_pct NUMERIC(6,3) NOT NULL,
    total_outage_minutes NUMERIC(7,1) NOT NULL,
    total_downtime_cost_usd NUMERIC(12,2) NOT NULL,
    root_cause VARCHAR(40) NOT NULL
);

CREATE INDEX idx_tel_node_time ON fact_network_telemetry(node_id, recorded_at);
CREATE INDEX idx_tel_breach ON fact_network_telemetry(sla_breach_flag);
CREATE INDEX idx_inc_region ON fact_sla_incidents(region_id);
