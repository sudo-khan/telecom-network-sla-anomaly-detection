-- ============================================================================
-- MODEL 1: Weekly Network SLA Compliance, Breach Hours & Cumulative Cost
-- Uses CTEs, LAG(), LEAD(), and running SUM() OVER.
-- ============================================================================
WITH weekly_sla AS (
    SELECT
        DATE_TRUNC('week', recorded_at)::DATE AS week_start,
        COUNT(*) AS node_hours,
        SUM(sla_breach_flag) AS breach_hours,
        ROUND(AVG(latency_ms), 2) AS avg_latency_ms,
        ROUND(AVG(packet_loss_pct), 3) AS avg_packet_loss_pct,
        ROUND(SUM(downtime_cost_usd), 2) AS downtime_cost_usd
    FROM fact_network_telemetry
    GROUP BY 1
)
SELECT
    week_start,
    breach_hours,
    ROUND((1.0 - breach_hours::NUMERIC / NULLIF(node_hours, 0)) * 100, 2) AS sla_compliance_pct,
    avg_latency_ms,
    downtime_cost_usd,
    ROUND(downtime_cost_usd - LAG(downtime_cost_usd) OVER (ORDER BY week_start), 2) AS wow_cost_delta_usd,
    LEAD(breach_hours) OVER (ORDER BY week_start) AS next_week_breaches,
    ROUND(SUM(downtime_cost_usd) OVER (ORDER BY week_start), 2) AS cumulative_downtime_cost_usd
FROM weekly_sla
ORDER BY week_start;

-- ============================================================================
-- MODEL 2: Regional SLA Uptime, Breach Exposure & Penalty Share Ranking
-- ============================================================================
WITH reg_sla AS (
    SELECT
        r.region_name,
        r.sla_uptime_target_pct,
        COUNT(*) AS total_node_hours,
        SUM(t.sla_breach_flag) AS breach_hours,
        ROUND(SUM(t.outage_minutes) / 60.0, 2) AS total_outage_hours,
        ROUND(SUM(t.downtime_cost_usd), 2) AS total_downtime_cost_usd
    FROM fact_network_telemetry t
    JOIN dim_nodes n ON t.node_id = n.node_id
    JOIN dim_regions r ON n.region_id = r.region_id
    GROUP BY r.region_name, r.sla_uptime_target_pct
)
SELECT
    ROW_NUMBER() OVER (ORDER BY total_downtime_cost_usd DESC) AS cost_rank,
    region_name,
    sla_uptime_target_pct,
    ROUND((1.0 - total_outage_hours / NULLIF(total_node_hours, 0)) * 100, 3) AS realized_uptime_pct,
    breach_hours,
    total_downtime_cost_usd,
    ROUND(total_downtime_cost_usd / NULLIF(SUM(total_downtime_cost_usd) OVER (), 0) * 100, 2) AS downtime_cost_share_pct
FROM reg_sla
ORDER BY cost_rank;

-- ============================================================================
-- MODEL 3: Node-Level Sudden Latency Spike Detection via LAG() Window
-- ============================================================================
WITH node_deltas AS (
    SELECT
        n.node_code,
        n.hardware_gen,
        t.recorded_at,
        t.latency_ms,
        t.latency_ms - LAG(t.latency_ms) OVER (PARTITION BY t.node_id ORDER BY t.recorded_at) AS latency_jump_ms,
        t.sla_breach_flag,
        t.downtime_cost_usd
    FROM fact_network_telemetry t
    JOIN dim_nodes n ON t.node_id = n.node_id
)
SELECT
    ROW_NUMBER() OVER (ORDER BY SUM(downtime_cost_usd) DESC) AS risk_rank,
    node_code,
    hardware_gen,
    SUM(sla_breach_flag) AS breach_hours,
    COUNT(*) FILTER (WHERE latency_jump_ms > 35.0) AS sharp_latency_jumps,
    ROUND(MAX(latency_jump_ms), 2) AS max_1h_jump_ms,
    ROUND(SUM(downtime_cost_usd), 2) AS total_downtime_cost_usd
FROM node_deltas
GROUP BY node_code, hardware_gen
ORDER BY risk_rank
LIMIT 8;

-- ============================================================================
-- MODEL 4: Hardware Generation Reliability & Cost Breakdown
-- ============================================================================
SELECT
    n.hardware_gen,
    COUNT(DISTINCT n.node_id) AS node_count,
    SUM(t.sla_breach_flag) AS total_breach_hours,
    ROUND(AVG(t.sla_breach_flag) * 100, 2) AS breach_rate_pct,
    ROUND(SUM(t.downtime_cost_usd), 2) AS total_downtime_cost_usd,
    ROUND(SUM(t.downtime_cost_usd) / NULLIF(COUNT(DISTINCT n.node_id), 0), 2) AS avg_cost_per_node_usd
FROM fact_network_telemetry t
JOIN dim_nodes n ON t.node_id = n.node_id
GROUP BY n.hardware_gen
ORDER BY breach_rate_pct DESC;
