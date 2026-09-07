#!/usr/bin/env python3

import pandas as pd
import matplotlib.pyplot as plt
from pathlib import Path
import matplotlib.ticker as mticker

pd.options.display.float_format = "{:,.0f}".format

SLOWDOWN_FILE = Path("loops_profile_slowdown.csv")
NOSLOWDOWN_FILE = Path("loops_profile_noSlowdown.csv")
VTUNE_FILE = Path("total_pct_slowdown_per_loop.csv")

OUT_CSV = Path("sample_redistribution.csv")
OUT_PDF = Path("sample_redistribution_plot.pdf")
OUT_PNG = Path("sample_redistribution_plot.png")

TOP_N = 10


def clean_profile_df(path):
    df = pd.read_csv(path)
    df = df.dropna(how="all")
    df = df[df["samples"].notna()]

    df["samples"] = pd.to_numeric(df["samples"], errors="coerce")
    df["total_samples"] = pd.to_numeric(df["total_samples"], errors="coerce")
    df = df[df["samples"].notna()]

    for col in ["method", "notes"]:
        if col in df.columns:
            df[col] = df[col].fillna("")

    for col in ["comp_id", "loop_id"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    return df


def clean_vtune_df(path):
    df = pd.read_csv(path)
    df = df.dropna(how="all")

    for col in ["comp_id", "loop_id"]:
        df[col] = pd.to_numeric(df[col], errors="coerce").astype("Int64")

    df["median_pct_slowdown"] = pd.to_numeric(
        df["median_pct_slowdown"], errors="coerce"
    )

    return df[["comp_id", "loop_id", "median_pct_slowdown"]]


def make_label(row):
    method = str(row.get("method", "")).strip()
    notes = str(row.get("notes", "")).strip()
    comp = row.get("comp_id")
    loop = row.get("loop_id")

    if pd.notna(comp) and pd.notna(loop):
        return f"{method}\ncomp {int(comp)}, loop {int(loop)}"

    if notes == "no_marker":
        return f"{method}\nno marker"

    return method if method else "unknown"


def make_plot_label(row):
    method = str(row.get("method", "")).strip()
    notes = str(row.get("notes", "")).strip()
    loop = row.get("loop_id")

    if pd.notna(loop):
        return f"{method} " + r"$\bf{loop\ " + f"{int(loop)}" + r"}$"

    if notes == "no_marker":
        return f"{method}"

    return method if method else "unknown"


def should_keep_for_plot(row):
    method = str(row.get("method", "")).strip()
    notes = str(row.get("notes", "")).strip()
    loop = row.get("loop_id")

    allowed_loop_entries = {
        ("Run.measure", 0),
        ("Run.measure", 1),
        ("Run.measure", 2),
        ("Run.measure", 3),
        ("Run.measure", 4),
        ("Run.measure", 6),
        ("Run.measure", 5),

    }

    if pd.notna(loop):
        loop = int(loop)

        for allowed_method, allowed_loop in allowed_loop_entries:
            if allowed_method in method and loop == allowed_loop:
                return True

        return False

    allowed_external_methods = [
        "Sieve.sieve",
        "Benchmark.innerBenchmarkLoop",
    ]

    return notes == "no_marker" and any(
        allowed_method in method
        for allowed_method in allowed_external_methods
    )


def make_redistribution_plot(merged, top_n=TOP_N):
    plt.rcParams.update(
        {
            "font.size": 8,
            "axes.titlesize": 8,
            "axes.labelsize": 8,
            "xtick.labelsize": 8,
            "ytick.labelsize": 8,
            "legend.fontsize": 8,
        }
    )

    plot_source = merged.copy()

    plot_source = plot_source[
        plot_source.apply(should_keep_for_plot, axis=1)
    ].copy()

    top_pos = plot_source[
        plot_source["sample_excess_deficit"] > 0
    ].nlargest(top_n, "sample_excess_deficit")

    top_neg = plot_source[
        plot_source["sample_excess_deficit"] < 0
    ].nsmallest(top_n, "sample_excess_deficit")

    plot_df = pd.concat([top_pos, top_neg], ignore_index=True)
    plot_df = plot_df.sort_values("sample_excess_deficit", ascending=True)

    plot_df["plot_label"] = plot_df.apply(make_plot_label, axis=1)

    max_abs = plot_df["sample_excess_deficit"].abs().max()
    x_limit = max_abs * 1.1

    colours = [
        "tab:blue" if value > 0 else "tab:orange"
        for value in plot_df["sample_excess_deficit"]
    ]

    plt.figure(figsize=(6.2, 2.6))

    plt.barh(
        plot_df["plot_label"],
        plot_df["sample_excess_deficit"],
        color=colours,
        height=0.55,
    )

    plt.axvline(0, linewidth=0.8, color="black")
    plt.xlim(-x_limit, x_limit)

    ax = plt.gca()
    ax.xaxis.set_major_formatter(
        mticker.FuncFormatter(lambda x, _: f"{x:,.0f}")
    )

    plt.xlabel("Samples above/below expected")
    plt.ylabel("")

    plt.tight_layout(pad=0.3)

    plt.savefig(OUT_PDF, bbox_inches="tight")
    plt.savefig(OUT_PNG, dpi=300, bbox_inches="tight")
    plt.close()


def format_table(df):
    cols = [
        "label",
        "no_samples",
        "slow_samples",
        "expected_samples_from_total_scaling",
        "sample_excess_deficit",
    ]

    table = df[cols].copy()

    for col in cols[1:]:
        table[col] = table[col].round(0).astype(int)

    return table.to_string(index=False)


def main():
    no_df = clean_profile_df(NOSLOWDOWN_FILE)
    slow_df = clean_profile_df(SLOWDOWN_FILE)
    vtune_df = clean_vtune_df(VTUNE_FILE)

    no_total = int(no_df["total_samples"].dropna().iloc[0])
    slow_total = int(slow_df["total_samples"].dropna().iloc[0])
    total_extra_samples = slow_total - no_total
    sample_multiplier = slow_total / no_total

    key_cols = ["method", "comp_id", "loop_id", "notes"]

    no_grouped = (
        no_df.groupby(key_cols, dropna=False, as_index=False)
        .agg(no_samples=("samples", "sum"))
    )

    slow_grouped = (
        slow_df.groupby(key_cols, dropna=False, as_index=False)
        .agg(slow_samples=("samples", "sum"))
    )

    merged = pd.merge(
        no_grouped,
        slow_grouped,
        on=key_cols,
        how="outer",
    )

    merged["no_samples"] = merged["no_samples"].fillna(0)
    merged["slow_samples"] = merged["slow_samples"].fillna(0)

    merged["expected_samples_from_total_scaling"] = (
        merged["no_samples"] * sample_multiplier
    )

    merged["sample_excess_deficit"] = (
        merged["slow_samples"] - merged["expected_samples_from_total_scaling"]
    )

    merged["pct_excess_deficit_of_slowdown_total"] = (
        merged["sample_excess_deficit"] / slow_total * 100
    )

    merged["observed_pct_change"] = (
        (merged["slow_samples"] - merged["no_samples"])
        / merged["no_samples"].replace(0, pd.NA)
        * 100
    )

    merged = pd.merge(
        merged,
        vtune_df,
        on=["comp_id", "loop_id"],
        how="left",
    )

    merged["expected_samples_from_vtune"] = (
        merged["no_samples"] * (1 + merged["median_pct_slowdown"] / 100)
    )

    merged["sample_excess_deficit_vs_vtune"] = (
        merged["slow_samples"] - merged["expected_samples_from_vtune"]
    )

    merged["label"] = merged.apply(make_label, axis=1)

    merged = merged.sort_values(
        "sample_excess_deficit",
        ascending=False,
    )

    merged.to_csv(OUT_CSV, index=False)

    make_redistribution_plot(merged, TOP_N)

    positives = merged[merged["sample_excess_deficit"] > 0].copy()
    negatives = merged[merged["sample_excess_deficit"] < 0].copy()

    top_pos = positives.nlargest(TOP_N, "sample_excess_deficit")
    top_neg = negatives.nsmallest(TOP_N, "sample_excess_deficit")

    print(f"No-slowdown total samples: {no_total:,}")
    print(f"Slowdown total samples: {slow_total:,}")
    print(f"Total extra samples collected: {total_extra_samples:,}")
    print(f"Sample multiplier: {sample_multiplier:.6f}")
    print(f"Wrote: {OUT_CSV}")
    print(f"Wrote: {OUT_PDF}")
    print(f"Wrote: {OUT_PNG}")

    print("\nLargest oversampled entries:")
    print(format_table(top_pos))

    print("\nLargest undersampled entries:")
    print(format_table(top_neg))

    top_excess_total = top_pos["sample_excess_deficit"].sum()
    top_deficit_total = top_neg["sample_excess_deficit"].sum()

    top_oversampled = top_pos.iloc[0]
    top_undersampled = top_neg.iloc[0]

    print("\nSummary of displayed entries:")
    print(f"Total excess in top {TOP_N} oversampled entries: {top_excess_total:,.0f}")
    print(f"Total deficit in top {TOP_N} undersampled entries: {top_deficit_total:,.0f}")
    print(
        "Difference between displayed excess and deficit: "
        f"{top_excess_total + top_deficit_total:,.0f}"
    )
    print()
    print(
        f"Largest oversampled entry: {top_oversampled['label']} "
        f"({top_oversampled['sample_excess_deficit']:,.0f} samples)"
    )
    print(
        f"Largest undersampled entry: {top_undersampled['label']} "
        f"({top_undersampled['sample_excess_deficit']:,.0f} samples)"
    )


if __name__ == "__main__":
    main()