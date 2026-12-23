from datetime import datetime, timedelta
from pathlib import Path
import numpy as np
import pandas as pd


def main() -> None:
    rng = np.random.default_rng(505)
    data_dir = Path("data")
    data_dir.mkdir(parents=True, exist_ok=True)

    # 1. Dimension: Telecom Backbone Regions & Enterprise SLA Terms
    regions = [
        {"region_id": 1, "region_name": "US-East", "enterprise_accounts": 4200, "sla_latency_ms": 45.0, "sla_packet_loss_pct": 1.0, "sla_uptime_target_pct": 99.90, "hourly_sla_penalty_usd": 4200.0},
        {"region_id": 2, "region_name": "US-West", "enterprise_accounts": 3600, "sla_latency_ms": 48.0, "sla_packet_loss_pct": 1.0, "sla_uptime_target_pct": 99.90, "hourly_sla_penalty_usd": 3800.0},
        {"region_id": 3, "region_name": "EU-Central", "enterprise_accounts": 3900, "sla_latency_ms": 42.0, "sla_packet_loss_pct": 0.8, "sla_uptime_target_pct": 99.95, "hourly_sla_penalty_usd": 4600.0},
        {"region_id": 4, "region_name": "UK-North", "enterprise_accounts": 2400, "sla_latency_ms": 50.0, "sla_packet_loss_pct": 1.2, "sla_uptime_target_pct": 99.85, "hourly_sla_penalty_usd": 2900.0},
        {"region_id": 5, "region_name": "APAC-South", "enterprise_accounts": 3100, "sla_latency_ms": 55.0, "sla_packet_loss_pct": 1.5, "sla_uptime_target_pct": 99.85, "hourly_sla_penalty_usd": 3400.0},
    ]
    df_reg = pd.DataFrame(regions)
    df_reg.to_csv(data_dir / "dim_regions.csv", index=False)

    # 2. Dimension: Network Nodes (15 Nodes = 3 per Region)
    node_specs = [
        ("Core Router", "Gen4", 400.0, 14.0, 0.12),
        ("5G Edge Tower", "Gen3", 120.0, 22.0, 0.24),
        ("Fiber Aggregation", "Gen4", 250.0, 17.5, 0.16),
    ]
    nodes = []
    nid = 101
    for reg in regions:
        for idx, (ntype, gen, cap, base_lat, base_loss) in enumerate(node_specs):
            # Make some nodes legacy Gen2 hardware for realistic root-cause variation
            hw_gen = "Gen2" if (reg["region_id"] in (1, 4, 5) and idx == 1) else gen
            nodes.append({
                "node_id": nid,
                "node_code": f"{reg['region_name']}-{ntype.split()[0].upper()}-{idx + 1:02d}",
                "region_id": reg["region_id"],
                "node_type": ntype,
                "hardware_gen": hw_gen,
                "capacity_gbps": cap,
                "baseline_latency_ms": round(base_lat + (3.5 if hw_gen == "Gen2" else 0.0), 2),
                "baseline_loss_pct": round(base_loss + (0.08 if hw_gen == "Gen2" else 0.0), 3),
            })
            nid += 1
    df_nodes = pd.DataFrame(nodes)
    df_nodes.to_csv(data_dir / "dim_nodes.csv", index=False)

    reg_map = {r["region_id"]: r for r in regions}

    # 3. Fact: 90 Days of Hourly Telemetry (15 Nodes x 2,160 Hours = 32,400 Records)
    start_ts = datetime(2025, 10, 1, 0, 0)
    n_hours = 90 * 24

    telemetry_rows = []
    incidents = []
    inc_id = 9001

    for node in nodes:
        reg = reg_map[node["region_id"]]
        base_lat = node["baseline_latency_ms"]
        base_loss = node["baseline_loss_pct"]
        cap = node["capacity_gbps"]
        # Legacy Gen2 nodes suffer slightly more incidents
        inc_prob = 0.0085 if node["hardware_gen"] == "Gen2" else 0.0042

        # Pre-schedule realistic multi-hour anomaly windows across 4 distinct root-cause modes
        anomaly_schedule = {}  # hour_idx -> (root_cause, severity)
        h = 12
        while h < n_hours - 8:
            if rng.random() < inc_prob:
                cause = str(rng.choice(
                    ["Congestion_Peak", "Fiber_Packet_Loss", "Router_CPU_Thermal", "BGP_Jitter_Flap"],
                    p=[0.34, 0.24, 0.24, 0.18],
                ))
                dur = int(rng.integers(2, 6))
                sev = float(rng.uniform(0.85, 1.35))
                for offset in range(dur):
                    if h + offset < n_hours:
                        anomaly_schedule[h + offset] = (cause, sev, h, dur)
                h += dur + int(rng.integers(12, 36))
            else:
                h += 1

        active_incidents = {}  # start_h -> list of hourly metrics

        for hr in range(n_hours):
            ts = start_ts + timedelta(hours=hr)
            hour_of_day = ts.hour
            is_weekday = 1 if ts.weekday() < 5 else 0

            # Diurnal traffic wave (peaks 10:00–21:00)
            diurnal = 0.55 + 0.35 * np.sin(2 * np.pi * (hour_of_day - 6) / 24.0)
            if not is_weekday:
                diurnal *= 0.88

            throughput = float(np.clip(cap * diurnal * rng.normal(0.72, 0.06), cap * 0.15, cap * 0.99))
            cpu_util = float(np.clip(32.0 + 42.0 * (throughput / cap) + rng.normal(0, 3.5), 12.0, 99.5))
            latency = float(np.clip(base_lat + 10.0 * (throughput / cap) + rng.normal(0, 2.2), 5.0, 400.0))
            pkt_loss = float(np.clip(base_loss + rng.exponential(0.08), 0.0, 45.0))
            jitter = float(np.clip(2.4 + 0.08 * latency + rng.normal(0, 0.7), 0.4, 150.0))

            injected_anom = 0
            root_cause = "Normal"
            outage_mins = 0.0

            if hr in anomaly_schedule:
                cause, sev, start_h, dur = anomaly_schedule[hr]
                injected_anom = 1
                root_cause = cause
                if cause == "Congestion_Peak":
                    throughput = float(np.clip(cap * rng.uniform(0.92, 0.995), 0, cap))
                    latency = float(np.clip(latency + rng.uniform(42, 75) * sev, 10, 400))
                    cpu_util = float(np.clip(rng.uniform(76, 89), 0, 99.5))
                    pkt_loss = float(np.clip(pkt_loss + rng.uniform(1.0, 2.4) * sev, 0, 45))
                    jitter = float(np.clip(jitter + rng.uniform(6, 14) * sev, 0.5, 150))
                    outage_mins = round(float(rng.uniform(4, 14) * sev), 1)
                elif cause == "Fiber_Packet_Loss":
                    pkt_loss = float(np.clip(rng.uniform(8.5, 22.0) * sev, 2.0, 45.0))
                    latency = float(np.clip(latency + rng.uniform(25, 55) * sev, 10, 400))
                    throughput = float(np.clip(throughput * rng.uniform(0.28, 0.55), 5.0, cap))
                    cpu_util = float(np.clip(cpu_util * 0.78, 10, 99.5))
                    jitter = float(np.clip(jitter + rng.uniform(8, 18), 0.5, 150))
                    outage_mins = round(float(np.clip(rng.uniform(18, 42) * sev, 5, 60)), 1)
                elif cause == "Router_CPU_Thermal":
                    cpu_util = float(np.clip(rng.uniform(93.5, 99.8), 90, 99.9))
                    latency = float(np.clip(latency + rng.uniform(65, 125) * sev, 10, 400))
                    pkt_loss = float(np.clip(rng.uniform(2.2, 5.5) * sev, 0.5, 45))
                    jitter = float(np.clip(jitter + rng.uniform(12, 24), 0.5, 150))
                    outage_mins = round(float(np.clip(rng.uniform(10, 26) * sev, 4, 60)), 1)
                elif cause == "BGP_Jitter_Flap":
                    jitter = float(np.clip(rng.uniform(42, 92) * sev, 25, 150))
                    latency = float(np.clip(latency + rng.uniform(35, 70) * sev, 10, 400))
                    pkt_loss = float(np.clip(rng.uniform(1.8, 4.8) * sev, 0.5, 45))
                    cpu_util = float(np.clip(rng.uniform(55, 72), 10, 99.5))
                    outage_mins = round(float(np.clip(rng.uniform(6, 18) * sev, 2, 60)), 1)

            sla_breach = int((latency > reg["sla_latency_ms"]) or (pkt_loss > reg["sla_packet_loss_pct"]))
            if sla_breach == 1 and outage_mins == 0.0:
                outage_mins = round(float(rng.uniform(2.0, 6.0)), 1)
            downtime_cost = round((outage_mins / 60.0) * reg["hourly_sla_penalty_usd"] * (1.25 if sla_breach else 0.0), 2)

            telemetry_rows.append({
                "recorded_at": ts.strftime("%Y-%m-%d %H:%M:%S"),
                "node_id": node["node_id"],
                "latency_ms": round(latency, 2),
                "packet_loss_pct": round(pkt_loss, 3),
                "jitter_ms": round(jitter, 2),
                "cpu_util_pct": round(cpu_util, 2),
                "throughput_gbps": round(throughput, 2),
                "sla_breach_flag": sla_breach,
                "outage_minutes": outage_mins,
                "downtime_cost_usd": downtime_cost,
                "injected_anomaly_flag": injected_anom,
                "true_root_cause": root_cause,
            })

            if hr in anomaly_schedule:
                _, _, start_h, _ = anomaly_schedule[hr]
                active_incidents.setdefault(start_h, []).append((ts, latency, pkt_loss, outage_mins, downtime_cost, root_cause))

        for start_h, records in sorted(active_incidents.items()):
            incidents.append({
                "incident_id": inc_id,
                "node_id": node["node_id"],
                "region_id": node["region_id"],
                "start_time": records[0][0].strftime("%Y-%m-%d %H:%M:%S"),
                "duration_hours": len(records),
                "peak_latency_ms": round(max(r[1] for r in records), 2),
                "peak_packet_loss_pct": round(max(r[2] for r in records), 3),
                "total_outage_minutes": round(sum(r[3] for r in records), 1),
                "total_downtime_cost_usd": round(sum(r[4] for r in records), 2),
                "root_cause": records[0][5],
            })
            inc_id += 1

    df_tel = pd.DataFrame(telemetry_rows)
    df_inc = pd.DataFrame(incidents)
    df_tel.to_csv(data_dir / "fact_network_telemetry.csv", index=False)
    df_inc.to_csv(data_dir / "fact_sla_incidents.csv", index=False)

    print("Generated Telecom Network SLA & Anomaly Detection Dataset:")
    print(f" - {len(df_reg)} Regions, {len(df_nodes)} Network Nodes")
    print(
        f" - {len(df_tel):,} Hourly Telemetry Records | SLA Breaches: {df_tel['sla_breach_flag'].sum():,} "
        f"({df_tel['sla_breach_flag'].mean() * 100:.2f}%) | Anomalies: {df_tel['injected_anomaly_flag'].sum():,}"
    )
    print(f" - {len(df_inc)} Major SLA Incidents | Total Downtime Cost: ${df_tel['downtime_cost_usd'].sum():,.2f}")


if __name__ == "__main__":
    main()
