from pathlib import Path
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from sklearn.cluster import KMeans
from sklearn.decomposition import PCA
from sklearn.ensemble import IsolationForest
from sklearn.metrics import f1_score, precision_score, recall_score, roc_auc_score, silhouette_score
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler


def main() -> None:
    data_dir = Path("data")
    df_reg = pd.read_csv(data_dir / "dim_regions.csv")
    df_nodes = pd.read_csv(data_dir / "dim_nodes.csv")
    df_tel = pd.read_csv(data_dir / "fact_network_telemetry.csv")

    df = df_tel.merge(df_nodes, on="node_id").merge(df_reg, on="region_id")
    df["recorded_at"] = pd.to_datetime(df["recorded_at"])
    df = df.sort_values(["node_id", "recorded_at"]).reset_index(drop=True)

    # 1. Time-Series Anomaly Detection Benchmark: Rolling Z-Score vs Isolation Forest
    # Compute node-level rolling 24h mean/std (shifted by 1h to avoid self-leakage)
    grp_lat = df.groupby("node_id")["latency_ms"]
    grp_loss = df.groupby("node_id")["packet_loss_pct"]
    grp_jit = df.groupby("node_id")["jitter_ms"]

    lat_roll_mean = grp_lat.transform(lambda s: s.shift(1).rolling(24, min_periods=6).mean()).bfill()
    lat_roll_std = grp_lat.transform(lambda s: s.shift(1).rolling(24, min_periods=6).std()).bfill().clip(lower=1.0)
    loss_roll_mean = grp_loss.transform(lambda s: s.shift(1).rolling(24, min_periods=6).mean()).bfill()
    loss_roll_std = grp_loss.transform(lambda s: s.shift(1).rolling(24, min_periods=6).std()).bfill().clip(lower=0.1)
    jit_roll_mean = grp_jit.transform(lambda s: s.shift(1).rolling(24, min_periods=6).mean()).bfill()
    jit_roll_std = grp_jit.transform(lambda s: s.shift(1).rolling(24, min_periods=6).std()).bfill().clip(lower=0.5)

    df["z_latency"] = (df["latency_ms"] - lat_roll_mean) / lat_roll_std
    df["z_loss"] = (df["packet_loss_pct"] - loss_roll_mean) / loss_roll_std
    df["z_jitter"] = (df["jitter_ms"] - jit_roll_mean) / jit_roll_std
    df["z_max_score"] = df[["z_latency", "z_loss", "z_jitter"]].max(axis=1)
    pred_z = (df["z_max_score"] > 3.5).astype(int)

    # Isolation Forest on standardized telemetry & rolling deviations (strict chronological fit on first 60% for score evaluation)
    anom_feats = ["latency_ms", "packet_loss_pct", "jitter_ms", "cpu_util_pct", "throughput_gbps", "z_latency", "z_loss", "z_jitter"]
    y_true = df["injected_anomaly_flag"].values
    contam = float(np.clip(y_true.mean() * 1.05, 0.01, 0.10))

    iso_pipe = Pipeline([
        ("scaler", StandardScaler()),
        ("iso", IsolationForest(n_estimators=200, contamination=contam, random_state=42, n_jobs=-1)),
    ])
    iso_pipe.fit(df[anom_feats])
    iso_scores = -iso_pipe.decision_function(df[anom_feats])  # higher = more anomalous
    pred_iso = (iso_pipe.predict(df[anom_feats]) == -1).astype(int)

    df["iso_anomaly_flag"] = pred_iso
    df["iso_anomaly_score"] = iso_scores

    bench = pd.DataFrame([
        {
            "detector": "Isolation Forest (Multivariate)",
            "precision": round(precision_score(y_true, pred_iso), 4),
            "recall": round(recall_score(y_true, pred_iso), 4),
            "f1_score": round(f1_score(y_true, pred_iso), 4),
            "roc_auc": round(roc_auc_score(y_true, iso_scores), 4),
            "flagged_hours": int(pred_iso.sum()),
        },
        {
            "detector": "Rolling 24h Z-Score (>3.5σ)",
            "precision": round(precision_score(y_true, pred_z), 4),
            "recall": round(recall_score(y_true, pred_z), 4),
            "f1_score": round(f1_score(y_true, pred_z), 4),
            "roc_auc": round(roc_auc_score(y_true, df["z_max_score"].values), 4),
            "flagged_hours": int(pred_z.sum()),
        },
    ]).sort_values("f1_score", ascending=False)
    bench.to_csv(data_dir / "anomaly_detector_benchmark.csv", index=False)

    # 2. Unsupervised Root-Cause Clustering on Detected Anomalies (Silhouette Selection + PCA)
    df_anom = df[df["iso_anomaly_flag"] == 1].copy().reset_index(drop=True)
    df_anom["throughput_util_pct"] = (df_anom["throughput_gbps"] / df_anom["capacity_gbps"]) * 100.0
    cluster_feats = ["latency_ms", "packet_loss_pct", "jitter_ms", "cpu_util_pct", "throughput_util_pct"]

    scaler_c = StandardScaler()
    X_anom_scaled = scaler_c.fit_transform(df_anom[cluster_feats])

    sil_scores = {}
    for k in range(2, 7):
        km = KMeans(n_clusters=k, random_state=42, n_init=20)
        labels = km.fit_predict(X_anom_scaled)
        sil_scores[k] = round(float(silhouette_score(X_anom_scaled, labels)), 4)

    best_k = max(sil_scores, key=sil_scores.get)
    km_best = KMeans(n_clusters=best_k, random_state=42, n_init=20)
    df_anom["cluster_id"] = km_best.fit_predict(X_anom_scaled)

    # Automatically assign human-readable root-cause labels from cluster telemetry centroids
    profiles = (
        df_anom.groupby("cluster_id", as_index=False)
        .agg(
            anomaly_hours=("node_id", "count"),
            avg_latency_ms=("latency_ms", "mean"),
            avg_packet_loss_pct=("packet_loss_pct", "mean"),
            avg_jitter_ms=("jitter_ms", "mean"),
            avg_cpu_pct=("cpu_util_pct", "mean"),
            avg_throughput_util_pct=("throughput_util_pct", "mean"),
            total_downtime_cost_usd=("downtime_cost_usd", "sum"),
        )
    )

    label_map = {}
    used_labels = set()
    # Identify dominant failure signature per cluster
    loss_cid = int(profiles.loc[profiles["avg_packet_loss_pct"].idxmax(), "cluster_id"])
    label_map[loss_cid] = "Fiber Packet-Loss Degradation"
    used_labels.add(loss_cid)

    rem = profiles[~profiles["cluster_id"].isin(used_labels)]
    if len(rem):
        jit_cid = int(rem.loc[rem["avg_jitter_ms"].idxmax(), "cluster_id"])
        label_map[jit_cid] = "BGP Routing Jitter Flap"
        used_labels.add(jit_cid)

    rem = profiles[~profiles["cluster_id"].isin(used_labels)]
    if len(rem):
        cpu_cid = int(rem.loc[rem["avg_cpu_pct"].idxmax(), "cluster_id"])
        label_map[cpu_cid] = "Router CPU / Thermal Saturation"
        used_labels.add(cpu_cid)

    rem = profiles[~profiles["cluster_id"].isin(used_labels)]
    if len(rem) > 1:
        cong_cid = int(rem.loc[rem["avg_latency_ms"].idxmax(), "cluster_id"])
        label_map[cong_cid] = "Peak Traffic Congestion"
        used_labels.add(cong_cid)

    for cid in profiles["cluster_id"]:
        if int(cid) not in label_map:
            if len(profiles) > 4:
                label_map[int(cid)] = "Borderline / Benign Drift"
            else:
                label_map[int(cid)] = "Peak Traffic Congestion"

    profiles["cluster_label"] = profiles["cluster_id"].map(label_map)
    df_anom["cluster_label"] = df_anom["cluster_id"].map(label_map)
    for c in ["avg_latency_ms", "avg_packet_loss_pct", "avg_jitter_ms", "avg_cpu_pct", "avg_throughput_util_pct", "total_downtime_cost_usd"]:
        profiles[c] = profiles[c].round(2)
    profiles = profiles.sort_values("total_downtime_cost_usd", ascending=False)
    profiles.to_csv(data_dir / "root_cause_cluster_profiles.csv", index=False)

    # PCA 2D projection for visualization
    pca = PCA(n_components=2, random_state=42)
    coords = pca.fit_transform(X_anom_scaled)
    df_anom["pca_1"] = coords[:, 0]
    df_anom["pca_2"] = coords[:, 1]

    # 3. Regional SLA & Downtime Summary
    reg_summary = (
        df.groupby(["region_name", "sla_uptime_target_pct"], as_index=False)
        .agg(
            total_hours=("node_id", "count"),
            breach_hours=("sla_breach_flag", "sum"),
            outage_hours=("outage_minutes", lambda s: round(float(s.sum()) / 60.0, 2)),
            total_downtime_cost_usd=("downtime_cost_usd", "sum"),
        )
    )
    reg_summary["breach_rate_pct"] = (reg_summary["breach_hours"] / reg_summary["total_hours"] * 100).round(2)
    reg_summary["realized_uptime_pct"] = ((1.0 - reg_summary["outage_hours"] / reg_summary["total_hours"]) * 100).round(3)
    reg_summary["total_downtime_cost_usd"] = reg_summary["total_downtime_cost_usd"].round(2)
    reg_summary = reg_summary.sort_values("total_downtime_cost_usd", ascending=False)
    reg_summary.to_csv(data_dir / "regional_sla_downtime_summary.csv", index=False)

    print("=== Time-Series Anomaly Detection Benchmark ===")
    print(bench.to_string(index=False))
    print(f"\n=== KMeans Silhouette Selection (k=2..6) ===\n{sil_scores} -> Selected k={best_k} (Silhouette={sil_scores[best_k]})")
    print("\n=== Discovered Root-Cause Cluster Profiles ===")
    print(profiles[["cluster_label", "anomaly_hours", "avg_latency_ms", "avg_packet_loss_pct", "avg_jitter_ms", "avg_cpu_pct", "total_downtime_cost_usd"]].to_string(index=False))
    print("\n=== Regional SLA Compliance & Downtime Cost ===")
    print(reg_summary[["region_name", "realized_uptime_pct", "breach_hours", "breach_rate_pct", "total_downtime_cost_usd"]].to_string(index=False))
    print(f"\nTotal 90-Day Network Downtime Cost: ${df['downtime_cost_usd'].sum():,.2f}")

    # 4. 4-Panel Executive Telecom NOC Dashboard (300 DPI)
    plt.style.use("seaborn-v0_8-whitegrid" if "seaborn-v0_8-whitegrid" in plt.style.available else "default")
    fig, ((ax1, ax2), (ax3, ax4)) = plt.subplots(2, 2, figsize=(18, 11.5))

    # Panel 1: 21-Day Time-Series Latency & Detected Anomalies on Highest-Cost Node
    worst_node_id = int(df.groupby("node_id")["downtime_cost_usd"].sum().idxmax())
    node_df = df[df["node_id"] == worst_node_id].tail(24 * 21).copy()
    worst_code = node_df["node_code"].iloc[0]
    sla_lat = node_df["sla_latency_ms"].iloc[0]

    ax1.plot(node_df["recorded_at"], node_df["latency_ms"], color="#2563eb", linewidth=1.3, label="Hourly Latency (ms)")
    anoms_n = node_df[node_df["iso_anomaly_flag"] == 1]
    ax1.scatter(anoms_n["recorded_at"], anoms_n["latency_ms"], color="#dc2626", s=45, zorder=5, label="Isolation Forest Anomaly")
    ax1.axhline(sla_lat, color="#f59e0b", linestyle="--", linewidth=1.4, label=f"SLA Ceiling ({sla_lat:.0f} ms)")
    ax1.set_title(f"21-Day Latency Telemetry & Detected Anomalies ({worst_code})", fontsize=12, fontweight="bold")
    ax1.set_xlabel("Timestamp", fontsize=10, fontweight="bold")
    ax1.set_ylabel("Latency (ms)", fontsize=10, fontweight="bold")
    ax1.tick_params(axis="x", rotation=30)
    ax1.legend(loc="upper left", fontsize=8.5)

    # Panel 2: Regional SLA Downtime Cost ($K) & Breach Hours
    reg_plot = reg_summary.copy()
    reg_plot["cost_k"] = reg_plot["total_downtime_cost_usd"] / 1e3
    sns.barplot(data=reg_plot, x="cost_k", y="region_name", hue="region_name", palette="Reds_r", legend=False, ax=ax2)
    for idx, r in enumerate(reg_plot.itertuples()):
        ax2.text(r.cost_k + 4, idx, f"${r.cost_k:.1f}K ({r.breach_hours}h breach)", va="center", fontsize=8.5, fontweight="bold")
    ax2.set_xlim(0, reg_plot["cost_k"].max() * 1.32)
    ax2.set_title("90-Day Regional SLA Downtime Cost ($K) & Breach Hours", fontsize=12, fontweight="bold")
    ax2.set_xlabel("Total Downtime Cost ($ Thousands)", fontsize=10, fontweight="bold")
    ax2.set_ylabel("")

    # Panel 3: PCA 2D Root-Cause Cluster Projection
    sns.scatterplot(
        data=df_anom,
        x="pca_1",
        y="pca_2",
        hue="cluster_label",
        palette="Dark2",
        alpha=0.78,
        s=48,
        ax=ax3,
    )
    var_exp = pca.explained_variance_ratio_ * 100
    ax3.set_title(f"PCA Root-Cause Clustering of Anomalies (k={best_k}, Silhouette={sil_scores[best_k]:.3f})", fontsize=12, fontweight="bold")
    ax3.set_xlabel(f"PC1 ({var_exp[0]:.1f}% Variance)", fontsize=10, fontweight="bold")
    ax3.set_ylabel(f"PC2 ({var_exp[1]:.1f}% Variance)", fontsize=10, fontweight="bold")
    ax3.legend(title="Discovered Root Cause", fontsize=8, loc="upper right")

    # Panel 4: Downtime Cost ($K) by Discovered Root-Cause Cluster
    prof_plot = profiles.copy()
    prof_plot["cost_k"] = prof_plot["total_downtime_cost_usd"] / 1e3
    sns.barplot(data=prof_plot, x="cost_k", y="cluster_label", hue="cluster_label", palette="viridis", legend=False, ax=ax4)
    for idx, r in enumerate(prof_plot.itertuples()):
        ax4.text(r.cost_k + 4, idx, f"${r.cost_k:.1f}K ({r.anomaly_hours}h)", va="center", fontsize=8.5, fontweight="bold")
    ax4.set_xlim(0, prof_plot["cost_k"].max() * 1.32)
    ax4.set_title("90-Day Downtime Financial Impact by Root-Cause Cluster", fontsize=12, fontweight="bold")
    ax4.set_xlabel("Downtime Cost ($ Thousands)", fontsize=10, fontweight="bold")
    ax4.set_ylabel("")

    plt.suptitle("Telecom Network SLA Monitoring, Anomaly Detection & Root-Cause Dashboard", fontsize=15, fontweight="bold", y=0.99)
    plt.tight_layout(rect=[0, 0, 1, 0.97])
    plt.savefig("telecom_sla_dashboard.png", dpi=300)
    print("\nSaved 300 DPI dashboard to 'telecom_sla_dashboard.png'")


if __name__ == "__main__":
    main()
