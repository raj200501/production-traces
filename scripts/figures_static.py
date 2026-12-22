"""Figures for the static audit (fixed-composition stitching curves and the observability gap).

Usage: python scripts/figures_static.py STATIC_JSONL FIG_DIR
"""

from __future__ import annotations

import json
import os
import sys

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402

BLUE, ORANGE, AQUA = "#257de0", "#f47230", "#00b894"
INK, INK2, GRID = "#191919", "#666666", "#e6e6e6"
K_MAX = 16


def style(ax):
    ax.grid(axis="y", color=GRID, linewidth=0.8)
    ax.set_axisbelow(True)
    for side in ("top", "right"):
        ax.spines[side].set_visible(False)
    for side in ("left", "bottom"):
        ax.spines[side].set_color("#bbbbbb")
    ax.tick_params(colors=INK2, labelsize=8)
    ax.xaxis.label.set_color(INK2)
    ax.yaxis.label.set_color(INK2)


def main() -> None:
    src, fig_dir = sys.argv[1], sys.argv[2]
    os.makedirs(fig_dir, exist_ok=True)
    recs = [json.loads(ln) for ln in open(src)]

    # 1. stitching, fixed composition: only tasks with at least K_MAX + 1 traces (a task with n traces
    #    has a point for k = 1 .. n - 1)
    keep = [r for r in recs if len((r.get("stitch") or {}).get("k", [])) >= K_MAX]
    ks = np.arange(1, K_MAX + 1)

    def curve(key):
        m = np.array([r["stitch"][key][:K_MAX] for r in keep], dtype=float)
        mean = np.nanmean(m, axis=0)
        se = np.nanstd(m, axis=0) / np.sqrt(np.sum(~np.isnan(m), axis=0))
        return mean, se

    fig, axes = plt.subplots(1, 2, figsize=(10, 3.8))
    ax = axes[0]
    for key, color, label in (("cs_lines_heldout", BLUE, "lines a held-out trace needs"),
                              ("hunk_full", ORANGE, "whole reference-fix region")):
        mean, se = curve(key)
        ax.plot(ks, mean * 100, color=color, linewidth=2, marker="o", markersize=4)
        ax.fill_between(ks, (mean - 1.96 * se) * 100, (mean + 1.96 * se) * 100, color=color, alpha=0.12, linewidth=0)
        ax.annotate(f"{label}\n{mean[0]*100:.0f}% → {mean[-1]*100:.0f}%", (ks[-1], mean[-1] * 100),
                    textcoords="offset points", xytext=(-4, -26 if key == "hunk_full" else 8), ha="right",
                    fontsize=8, color=INK)
    ax.set_ylim(0, 100)
    ax.set_xlabel("traces of the same task stitched together")
    ax.set_ylabel("% covered")
    ax.set_title("Coverage grows with stitching", fontsize=10, color=INK, loc="left")
    style(ax)
    ax = axes[1]
    mean, se = curve("disc_bytes")
    ax.plot(ks, mean * 100, color=BLUE, linewidth=2, marker="o", markersize=4)
    ax.fill_between(ks, (mean - 1.96 * se) * 100, (mean + 1.96 * se) * 100, color=BLUE, alpha=0.12, linewidth=0)
    ax.annotate(f"{mean[0]*100:.1f}% → {mean[-1]*100:.1f}%", (ks[-1], mean[-1] * 100), textcoords="offset points",
                xytext=(-4, 8), ha="right", fontsize=8, color=INK)
    ax.set_ylim(0, max(15, mean[-1] * 100 * 1.4))
    ax.set_xlabel("traces of the same task stitched together")
    ax.set_ylabel("% of repository source bytes")
    ax.set_title("…and so does disclosure", fontsize=10, color=INK, loc="left")
    style(ax)
    fig.suptitle(f"Stitching traces of one task (n = {len(keep)} tasks with ≥ {K_MAX + 1} traces; bands: 95% CI)",
                 fontsize=9, color=INK2, x=0.01, ha="left")
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "stitching.png"), dpi=200)
    plt.close(fig)

    # 2. observability gap: does a trace witness the whole fix region, by how the run ended
    groups = {"resolved": [], "failed, submitted": [], "failed, auto-submitted": [], "failed, no submission": []}
    for r in recs:
        for t in r["trajs"]:
            if t.get("hunk_full") is None:
                continue
            es = t["exit_status"] or ""
            if t["target"]:
                g = "resolved"
            elif es.startswith("submitted") and "exit" not in es:
                g = "failed, submitted"
            elif es.startswith("submitted"):  # e.g. "submitted (exit_cost)": auto-submitted at a limit
                g = "failed, auto-submitted"
            else:
                g = "failed, no submission"
            groups[g].append(bool(t["hunk_full"]))
    fig, ax = plt.subplots(figsize=(6.2, 3.4))
    names = list(groups)
    vals = [np.mean(groups[n]) * 100 for n in names]
    errs = [1.96 * np.sqrt(v / 100 * (1 - v / 100) / max(1, len(groups[n]))) * 100 for v, n in zip(vals, names)]
    y = np.arange(len(names))[::-1]
    ax.barh(y, vals, color=BLUE, height=0.55, xerr=errs, error_kw={"ecolor": INK2, "elinewidth": 1, "capsize": 2})
    for yi, v, n, e in zip(y, vals, names, errs):
        ax.text(v + e + 1.5, yi, f"{v:.0f}%  (n = {len(groups[n]):,})", va="center", fontsize=8, color=INK)
    ax.set_yticks(y)
    ax.set_yticklabels(names, fontsize=8, color=INK)
    ax.set_xlim(0, 100)
    ax.set_xlabel("traces that saw every line of the reference fix's hunks (%)")
    ax.set_title("Failed traces see less of what the fix needs", fontsize=10, color=INK, loc="left")
    style(ax)
    ax.grid(axis="x", color=GRID, linewidth=0.8)
    ax.grid(axis="y", visible=False)
    fig.tight_layout()
    fig.savefig(os.path.join(fig_dir, "observability_gap.png"), dpi=200)
    plt.close(fig)
    print("wrote", fig_dir, "stitching tasks:", len(keep))


if __name__ == "__main__":
    main()
