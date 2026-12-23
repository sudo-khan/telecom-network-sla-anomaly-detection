import pandas as pd


def test_primary_keys_and_no_nulls():
    df_reg = pd.read_csv("data/dim_regions.csv")
    df_nodes = pd.read_csv("data/dim_nodes.csv")
    df_tel = pd.read_csv("data/fact_network_telemetry.csv")
    df_inc = pd.read_csv("data/fact_sla_incidents.csv")

    assert df_reg["region_id"].is_unique, "Duplicate region_id."
    assert df_nodes["node_id"].is_unique, "Duplicate node_id."
    assert df_inc["incident_id"].is_unique, "Duplicate incident_id."
    assert not df_tel.duplicated(subset=["recorded_at", "node_id"]).any(), "Duplicate (recorded_at, node_id)."
    for name, df in [("regions", df_reg), ("nodes", df_nodes), ("telemetry", df_tel), ("incidents", df_inc)]:
        assert df.isna().sum().sum() == 0, f"Unexpected nulls in {name}."


def test_foreign_key_referential_integrity():
    df_reg = pd.read_csv("data/dim_regions.csv")
    df_nodes = pd.read_csv("data/dim_nodes.csv")
    df_tel = pd.read_csv("data/fact_network_telemetry.csv")
    df_inc = pd.read_csv("data/fact_sla_incidents.csv")

    assert set(df_nodes["region_id"]).issubset(set(df_reg["region_id"])), "Invalid region_id in dim_nodes."
    assert set(df_tel["node_id"]).issubset(set(df_nodes["node_id"])), "Invalid node_id in telemetry."
    assert set(df_inc["node_id"]).issubset(set(df_nodes["node_id"])), "Invalid node_id in incidents."
    assert set(df_inc["region_id"]).issubset(set(df_reg["region_id"])), "Invalid region_id in incidents."


def test_telecom_sla_bounds():
    df_reg = pd.read_csv("data/dim_regions.csv")
    df_nodes = pd.read_csv("data/dim_nodes.csv")
    df_tel = pd.read_csv("data/fact_network_telemetry.csv")

    assert (df_tel["latency_ms"] > 0).all(), "Non-positive latency detected."
    assert df_tel["packet_loss_pct"].between(0.0, 100.0).all(), "Packet loss out of [0, 100]."
    assert df_tel["cpu_util_pct"].between(0.0, 100.0).all(), "CPU utilization out of [0, 100]."
    assert df_tel["outage_minutes"].between(0.0, 60.0).all(), "Outage minutes out of [0, 60]."
    assert (df_tel["downtime_cost_usd"] >= 0).all(), "Negative downtime cost detected."

    merged = df_tel.merge(df_nodes[["node_id", "region_id"]], on="node_id").merge(df_reg, on="region_id")
    expected_breach = ((merged["latency_ms"] > merged["sla_latency_ms"]) | (merged["packet_loss_pct"] > merged["sla_packet_loss_pct"])).astype(int)
    assert (merged["sla_breach_flag"] == expected_breach).all(), "SLA breach flag disagrees with regional thresholds."


if __name__ == "__main__":
    test_primary_keys_and_no_nulls()
    test_foreign_key_referential_integrity()
    test_telecom_sla_bounds()
    print("All 3 Telecom Network SLA Pre-Load Data Contract Suites Passed!")
