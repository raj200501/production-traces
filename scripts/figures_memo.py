"""Figure: how much of the code no trace showed an LLM fill writes verbatim, per repository.

Two small multiples sharing the repository axis: phrases from messages and docstrings, and private
function and class names, each as the share the repository's own fill reproduces (blue) against the
share found in the fills of all other repositories (gray, the null). Repositories with at least 20
unforced phrases, sorted by phrase recall.

Usage: python scripts/figures_memo.py results/llmfill_memorization.json results/figures/llm_fill_recall.png
"""
from __future__ import annotations

import json
import sys

OWN, NULL = "#257de0", "#8a8a8a"  # categorical slot 1; a neutral reference
INK, INK2, GRID, BASE = "#191919", "#666666", "#e7e7e7", "#c2c2c2"


def main() -> None:
    src, out = sys.argv[1], sys.argv[2]
    d = json.load(open(src))
    rows = [r for r in d["tasks"] if not r["unfinished"] and r["unforced"] >= 20]
    rows.sort(key=lambda r: r["recalled"] / r["unforced"])  # bottom to top: highest recall on top
    import matplotlib

    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from matplotlib.lines import Line2D

    n = len(rows)
    h = 0.27 * n + 1.5
    fig, axes = plt.subplots(1, 2, figsize=(10.4, h), sharey=True, gridspec_kw={"wspace": 0.3})
    labels = [r["instance_id"].split("__")[1].rsplit("-", 1)[0] for r in rows]
    panels = [("phrases from messages and docstrings", "unforced", "recalled", "in_other_fills"),
              ("function and class names no visible text contains", "unforced_defs", "defs_recalled", "defs_in_other_fills")]
    for ax, (title, tot_k, own_k, null_k) in zip(axes, panels):
        for y, r in enumerate(rows):
            tot = r[tot_k]
            if tot < 5:
                continue  # too few to show a share
            own, null = 100 * r[own_k] / tot, 100 * r[null_k] / tot
            ax.plot([null, own], [y, y], color=BASE, linewidth=1.2, zorder=1)
            ax.plot([null], [y], "o", color=NULL, markersize=6, markeredgecolor="white", markeredgewidth=1.5, zorder=2)
            ax.plot([own], [y], "o", color=OWN, markersize=8, markeredgecolor="white", markeredgewidth=2, zorder=3)
            ax.text(103, y, f"{tot:,}", va="center", ha="left", fontsize=7, color=INK2)
        ax.set_xlim(-2, 100)
        ax.set_xticks([0, 25, 50, 75, 100])
        ax.set_xticklabels(["0", "25", "50", "75", "100%"])
        ax.set_title(title, fontsize=9, color=INK, loc="left")
        ax.grid(axis="x", color=GRID, linewidth=0.8)
        ax.set_axisbelow(True)
        for side in ("top", "right", "left"):
            ax.spines[side].set_visible(False)
        ax.spines["bottom"].set_color(BASE)
        ax.tick_params(colors=INK2, labelsize=8, length=0)
        ax.text(103, n - 0.2, "n", va="bottom", ha="left", fontsize=7, color=INK2)
    axes[0].set_yticks(range(n))
    axes[0].set_yticklabels(labels, fontsize=8, color=INK)
    s = d["summary"]
    handles = [Line2D([], [], marker="o", linestyle="", color=OWN, markersize=8, label="written verbatim by the repository's own fill"),
               Line2D([], [], marker="o", linestyle="", color=NULL, markersize=6, label="found in other repositories' fills (null)")]
    fig.legend(handles=handles, loc="upper left", bbox_to_anchor=(0.0, 1.0), ncol=2, frameon=False, fontsize=8,
               labelcolor=INK, handletextpad=0.3, columnspacing=1.6)
    fig.text(0.01, 0.005, f"Pooled over {s['fills']} fills: {s['recall_rate']:.1%} of {s['unforced_phrases']:,} phrases "
             f"(null {s['null_rate']:.2%}); {s['defs_recalled'] / s['unforced_defs']:.1%} of {s['unforced_defs']:,} names "
             f"(null {s['defs_null_in_other_fills'] / s['unforced_defs']:.1%}). Only text no visible line, test or task "
             "text contains counts.", fontsize=7.5, color=INK2, ha="left", va="bottom")
    fig.subplots_adjust(left=0.17, right=0.94, top=1 - 0.55 / h, bottom=0.62 / h)
    fig.savefig(out, dpi=200)
    plt.close(fig)


if __name__ == "__main__":
    main()
