"""M48 只读诊断图。内部截面、网格阶梯面和出口面分开表示。"""

from pathlib import Path

import numpy as np
from matplotlib import rc_context
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.collections import PolyCollection
from matplotlib.colors import LinearSegmentedColormap, SymLogNorm
from matplotlib.figure import Figure
from matplotlib.font_manager import fontManager
from matplotlib.ticker import MaxNLocator, NullLocator


INK, MUTED, RULE = "#173649", "#486575", "#d7e2e8"
METHODS = (
    ("SIMPLE", "M46   SIMPLE", "#34579e", "o"),
    ("Coupled", "M47   Coupled", "#007b69", "s"),
)


def _figure(title, subtitle, height):
    fig = Figure(figsize=(13.6, height), facecolor="white")
    FigureCanvasAgg(fig)
    fig.text(.047, .92, title, size=21, weight="bold", color=INK)
    fig.text(.952, .925, "GPU  500 步   /   两组均未收敛", ha="right",
             weight="bold", size=12, color="#a84324")
    fig.text(.048, .864, subtitle, size=11.5, color=MUTED)
    fig.text(.048, .024, "数据来源   M46、M47 的 Fluent 保存场   ·   final.cas.h5 与 final.dat.h5",
             size=9.5, color=MUTED)
    fig.text(.952, .024, "B0 单喷嘴   /   定温空气冷流", size=9.5, color=MUTED, ha="right")
    return fig


def _axes(ax):
    ax.spines[:].set_visible(False)
    ax.tick_params(colors=MUTED, length=0, labelsize=10, pad=5)
    ax.set_axisbelow(True)
    ax.grid(axis="y", color=RULE, lw=.8)


def _field_map(output, runs, polygons, velocities, geometry, *, longitudinal=False):
    values = [np.asarray(velocities[key], dtype=float) for key, *_ in METHODS]
    if not polygons or any(v.shape != (len(polygons),) or not np.isfinite(v).all() for v in values):
        raise ValueError("网格多边形与两组速度不匹配。")
    extent = geometry["diameter_mm"] / 2
    limit = max(1., *(float(np.max(np.abs(v))) for v in values))
    norm = SymLogNorm(linthresh=.001, linscale=.7, vmin=-limit, vmax=limit, base=10)
    cmap = LinearSegmentedColormap.from_list("outlet_flow", [
        "#092650", "#155493", "#278cc0", "#9dd4e6", "#faf9f5",
        "#f8c4a4", "#e66f42", "#b43227", "#720e25",
    ], N=513)
    z = geometry["outlet_z_mm"]
    tip = geometry["metal_end_z_mm"]
    if longitudinal:
        fig = _figure("穿过喷嘴轴线的纵剖面",
                      "沿 +Z 方向流向出口。图中为 Y ≈ 0 的单元轴向速度 W，灰色为流体域以外的区域。", 9.2)
    else:
        fig = _figure("出口法向速度分布",
                      f"出口 Z = {z:g} mm。按原始网格面着色，法向速度由 SV_FLUX 除以空气密度和面面积得到。", 9.2)
    for i, (key, label, _, _) in enumerate(METHODS):
        centre = .27 + .465 * i
        outlet = runs[key]["outlet"]
        fig.text(centre, .795, label, weight="bold", ha="center", color=INK, size=15)
        note = (f"金属末端 Z = {tip:g} mm      压力出口 Z = {z:g} mm" if longitudinal else
                f"回流面积占比  {outlet['reverse_area_fraction']:.2%}      回流量  {outlet['inward_kg_s']*1e6:.2f} mg/s")
        fig.text(centre, .755, note, ha="center", color=MUTED, size=11)
        ax = fig.add_axes([centre - .193, .237, .386, .505])
        _axes(ax)
        ax.grid(False)
        ax.spines[["bottom", "left"]].set_visible(True)
        ax.spines[["bottom", "left"]].set_color(RULE)
        faces = PolyCollection(polygons, array=values[i], norm=norm, cmap=cmap,
                               edgecolors="none", linewidths=0, antialiaseds=False)
        ax.add_collection(faces)
        ax.set_aspect("equal", adjustable="box")
        bounds = [-extent, extent]
        if longitudinal:
            ax.set_facecolor("#e1e5e9")
            ax.set(xlim=bounds, ylim=(-10, z), xlabel="X (mm)", ylabel="Z (mm)")
            ax.set_yticks([-10, 0, tip, 20, 40, z])
            ax.axhline(tip, color=INK, ls=(0, (4, 4)), lw=1)
            ax.axhline(z, color=INK, lw=1.6, clip_on=False)
        else:
            bounds = [-1.035 * extent, 1.035 * extent]
            ax.set(xlim=bounds, ylim=bounds, xlabel="X (mm)", ylabel="Y (mm)")
            ax.yaxis.set_major_locator(MaxNLocator(5, prune="both"))
        ax.xaxis.set_major_locator(MaxNLocator(5, prune="both"))

    cax = fig.add_axes([.193, .114, .614, .023])
    ticks = [-limit, -.1, -.01, -.001, 0, .001, .01, .1, limit]
    bar = fig.colorbar(faces, cax=cax, orientation="horizontal", ticks=ticks)
    bar.outline.set_visible(False)
    bar.ax.xaxis.set_minor_locator(NullLocator())
    bar.ax.set_xticks(ticks, [f"{x:g}" for x in ticks])
    bar.ax.tick_params(length=3, colors=MUTED, labelsize=10)
    fig.text(.175, .12, "负值  ·  逆向" if longitudinal else "负值  ·  回流", ha="right", color="#155493", weight="bold")
    fig.text(.825, .12, "正值  ·  正向" if longitudinal else "正值  ·  流出", color="#b43227", weight="bold")
    label = "轴向速度 W" if longitudinal else "法向速度"
    fig.text(.5, .052, label + " (m/s)    |    共用对称对数色标，±0.001 m/s 内为线性刻度",
             ha="center", color=MUTED, size=10)
    fig.savefig(output / ("longitudinal.png" if longitudinal else "outlet.png"), dpi=180)
    fig.clear()


def _sections(output, runs):
    fig = _figure("沿轴向的回流与质量流量",
                  "左图按平面截取单元的面积统计。右图汇总阶梯面上的 SV_FLUX，混入出口面的截面不画流量。", 7.8)
    area, mass = fig.subplots(1, 2)
    fig.subplots_adjust(left=.082, right=.957, top=.675, bottom=.302, wspace=.22)
    for ax, title, note in (
        (area, "内部截面的回流面积占比 (%)", "实线   W < 0           虚线   W < -0.001 m/s"),
        (mass, "阶梯面的质量流量 (mg/s)", "实线   正向流量        虚线   逆向流量的绝对值"),
    ):
        _axes(ax)
        ax.text(0, 1.22, title, transform=ax.transAxes, size=14, weight="bold", color=INK)
        ax.text(0, 1.085, note, transform=ax.transAxes, size=10.5, color=MUTED)
        ax.set_xlabel("轴向位置 Z (mm)", labelpad=8)
        ax.xaxis.set_major_locator(MaxNLocator(6))
        ax.margins(x=.035, y=.09)

    for i, (key, label, color, marker) in enumerate(METHODS):
        rows = sorted(runs[key]["sections"], key=lambda p: p["z_mm"])
        z = [p["z_mm"] for p in rows]
        for ax, field, factor, dashed in (
            (area, "reverse_area_fraction", 100, False),
            (area, "strong_reverse_area_fraction", 100, True),
            (mass, "cut_outward_kg_s", 1e6, False),
            (mass, "cut_inward_kg_s", 1e6, True),
        ):
            y = [np.nan if ax is mass and p["outlet_faces_in_cut"] else factor * p[field] for p in rows]
            ax.plot(z, y, color=color, lw=1.9, marker=marker, ms=5.2 if i == 0 else 4,
                    ls=(0, (4, 2.5)) if dashed else "-", mfc="white" if dashed else color,
                    label=label if not dashed else None)
    area.set_ylim(0, 102)
    mass.set_ylim(bottom=0)
    mass.set_xlim(area.get_xlim())
    fig.legend(*area.get_legend_handles_labels(), loc="upper right", ncol=2, frameon=False,
               bbox_to_anchor=(.965, .86), fontsize=11.5, labelcolor="linecolor")

    z = runs["SIMPLE"]["outlet"].get("z_mm")
    location = f"   Z = {z:g} mm" if z is not None else ""
    fig.text(.048, .163, "网格出口" + location, weight="bold", color=INK, size=12)
    fig.text(.048, .108, "按面通量正负判向", color=MUTED, size=10.5)
    for i, (key, label, color, _) in enumerate(METHODS):
        x = .287 + .355 * i
        outlet = runs[key]["outlet"]
        fig.text(x, .163, f"{label}      回流面积占比  {outlet['reverse_area_fraction']:.2%}",
                 color=color, weight="bold", size=11.5)
        fig.text(x, .108, f"流出  {outlet['outward_kg_s']*1e6:.2f} mg/s       回流  {outlet['inward_kg_s']*1e6:.2f} mg/s",
                 color=INK, size=11)
    fig.savefig(output / "sections.png", dpi=180)
    fig.clear()


def plot_review(output: Path, runs: dict, geometry, outlet, longitudinal) -> None:
    """Render actual outlet polygons and separate axial diagnostics, without interpolation."""
    fonts = {font.name for font in fontManager.ttflist}
    family = next((name for name in ("Microsoft YaHei", "Noto Sans CJK SC", "Noto Sans SC",
                                     "Source Han Sans SC", "PingFang SC", "SimHei") if name in fonts),
                  "sans-serif")
    with rc_context({"font.family": family, "axes.unicode_minus": False, "font.size": 11,
                     "text.color": INK, "axes.labelcolor": INK}):
        _field_map(output, runs, *outlet, geometry)
        _field_map(output, runs, *longitudinal, geometry, longitudinal=True)
        _sections(output, runs)
