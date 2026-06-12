"""Publication-quality static maps (matplotlib + contextily).

Produces three 2400x1600 PNG maps:

1. Street network coloured by edge betweenness centrality (dark background).
2. Intersection-density kernel heatmap over a satellite basemap.
3. Composite walkability score as a node scatter over a dark basemap.
"""

from __future__ import annotations

import logging
import math
from pathlib import Path

import contextily as cx
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")  # headless backend; no display required
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap  # noqa: E402
from scipy.stats import gaussian_kde  # noqa: E402

logger = logging.getLogger(__name__)

FIGSIZE = (16, 10.667)  # -> 2400 x 1600 px at 150 DPI
DPI = 150
DARK_BG = "#1a1a2e"
CREDIT = "Data © OpenStreetMap contributors • Analysis: OSMnx / NetworkX"

# Low end is a visible steel-blue (not near-black) so quiet streets still read
# against the dark background; high end is bright cyan for busy corridors.
NAVY_CYAN = LinearSegmentedColormap.from_list(
    "navy_cyan", ["#39507e", "#3f7fc4", "#24c6da", "#aefff2"]
)


def _web_mercator(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Reproject to EPSG:3857 (Web Mercator) for use with contextily basemaps."""
    return gdf.to_crs(epsg=3857)


def _mean_latitude(gdf_4326: gpd.GeoDataFrame) -> float:
    """Return the mean latitude of a layer, for Mercator scale-bar correction."""
    b = gdf_4326.total_bounds
    return (b[1] + b[3]) / 2.0


def _add_scale_bar(
    ax: plt.Axes, ground_m: float, mean_lat: float, mercator: bool, color: str
) -> None:
    """Draw a simple scale bar sized for ``ground_m`` metres on the ground.

    On Web Mercator the projected distance for a ground distance is inflated by
    ``1 / cos(lat)``, so we correct the bar width accordingly.
    """
    units = ground_m / math.cos(math.radians(mean_lat)) if mercator else ground_m
    x0, x1 = ax.get_xlim()
    y0, y1 = ax.get_ylim()
    bx = x0 + (x1 - x0) * 0.05
    by = y0 + (y1 - y0) * 0.05
    ax.plot([bx, bx + units], [by, by], color=color, lw=3, solid_capstyle="butt")
    label = f"{ground_m / 1000:g} km" if ground_m >= 1000 else f"{ground_m:g} m"
    ax.text(
        bx + units / 2,
        by + (y1 - y0) * 0.012,
        label,
        color=color,
        ha="center",
        va="bottom",
        fontsize=11,
        fontweight="bold",
    )


def _add_north_arrow(ax: plt.Axes, color: str) -> None:
    """Draw a small north arrow in the upper-left corner."""
    ax.annotate(
        "N",
        xy=(0.045, 0.94),
        xytext=(0.045, 0.86),
        xycoords="axes fraction",
        textcoords="axes fraction",
        ha="center",
        va="center",
        fontsize=15,
        fontweight="bold",
        color=color,
        arrowprops=dict(arrowstyle="-|>", color=color, lw=2.2),
    )


def _finalize(ax: plt.Axes, title: str, text_color: str) -> None:
    """Apply shared title, credit, and axis styling to a finished map."""
    ax.set_title(title, color=text_color, fontsize=22, fontweight="bold", pad=14)
    ax.set_axis_off()
    ax.text(
        0.99,
        0.012,
        CREDIT,
        transform=ax.transAxes,
        ha="right",
        va="bottom",
        fontsize=9,
        color=text_color,
        alpha=0.75,
    )


def _add_basemap(ax: plt.Axes, prefer_satellite: bool) -> None:
    """Add a contextily basemap, degrading gracefully if tiles are unavailable."""
    sources = (
        [cx.providers.Esri.WorldImagery, cx.providers.CartoDB.DarkMatter]
        if prefer_satellite
        else [cx.providers.CartoDB.DarkMatter]
    )
    for source in sources:
        try:
            cx.add_basemap(ax, source=source, attribution=False)
            return
        except Exception as exc:  # network / tile errors -> try next, else skip
            logger.warning("Basemap %s failed (%s); trying fallback", source, exc)
    logger.warning("No basemap could be loaded; using solid dark background")
    ax.set_facecolor(DARK_BG)


def map_street_network(
    edges_4326: gpd.GeoDataFrame, place: str, out_path: Path
) -> Path:
    """Map 1: street network coloured by edge betweenness on a dark background."""
    logger.info("Rendering street-network map -> %s", out_path)
    edges = edges_4326.to_crs(edges_4326.estimate_utm_crs()).copy()
    # Betweenness is heavily right-skewed; colour by percentile rank so the whole
    # network stays legible while the busiest corridors still pop.
    edges["bc_rank"] = edges["betweenness"].rank(pct=True)
    edges = edges.sort_values("bc_rank")  # draw busy corridors on top
    line_widths = 0.35 + edges["bc_rank"].to_numpy() * 1.7

    fig, ax = plt.subplots(figsize=FIGSIZE, dpi=DPI)
    fig.patch.set_facecolor(DARK_BG)
    ax.set_facecolor(DARK_BG)
    edges.plot(
        ax=ax,
        column="bc_rank",
        cmap=NAVY_CYAN,
        linewidth=line_widths,
        legend=False,
    )
    ax.set_aspect("equal")
    mean_lat = _mean_latitude(edges_4326)
    _add_scale_bar(ax, 2000, mean_lat, mercator=False, color="#9fb3ff")
    _add_north_arrow(ax, "#9fb3ff")
    _finalize(ax, f"Street Network — {place}", "#e8ecff")
    _save(fig, out_path)
    return out_path


def map_intersection_density(
    nodes_4326: gpd.GeoDataFrame, place: str, out_path: Path
) -> Path:
    """Map 2: kernel-density heatmap of intersections over a satellite basemap."""
    logger.info("Rendering intersection-density map -> %s", out_path)
    inter = nodes_4326[nodes_4326["degree"] >= 3]
    inter_merc = _web_mercator(inter)
    fig, ax = plt.subplots(figsize=FIGSIZE, dpi=DPI)
    fig.patch.set_facecolor(DARK_BG)

    xs = inter_merc.geometry.x.values
    ys = inter_merc.geometry.y.values
    # set extent first so the basemap and heatmap align
    pad_x = (xs.max() - xs.min()) * 0.04
    pad_y = (ys.max() - ys.min()) * 0.04
    ax.set_xlim(xs.min() - pad_x, xs.max() + pad_x)
    ax.set_ylim(ys.min() - pad_y, ys.max() + pad_y)
    ax.set_aspect("equal")
    _add_basemap(ax, prefer_satellite=True)

    # Fit a 2-D KDE (sampled for speed) and evaluate on a grid.
    sample = np.column_stack([xs, ys])
    if len(sample) > 5000:
        idx = np.linspace(0, len(sample) - 1, 5000).astype(int)
        sample = sample[idx]
    kde = gaussian_kde(sample.T)
    gx = np.linspace(*ax.get_xlim(), 320)
    gy = np.linspace(*ax.get_ylim(), 320)
    mesh_x, mesh_y = np.meshgrid(gx, gy)
    z = kde(np.vstack([mesh_x.ravel(), mesh_y.ravel()])).reshape(mesh_x.shape)
    z_norm = z / z.max()
    alpha = np.clip((z_norm - 0.06) / 0.94, 0, 1)  # fade out sparse areas
    ax.imshow(
        z_norm,
        extent=(*ax.get_xlim(), *ax.get_ylim()),
        origin="lower",
        cmap="YlOrRd",
        alpha=alpha,
        zorder=5,
    )
    _add_scale_bar(ax, 2000, _mean_latitude(inter), mercator=True, color="#ffffff")
    _add_north_arrow(ax, "#ffffff")
    _finalize(ax, f"Intersection Density — {place}", "#ffffff")
    _save(fig, out_path)
    return out_path


def map_walkability_score(
    nodes_4326: gpd.GeoDataFrame, place: str, out_path: Path
) -> Path:
    """Map 3: composite walkability score as a node scatter over a dark basemap."""
    logger.info("Rendering walkability-score map -> %s", out_path)
    nodes_merc = _web_mercator(nodes_4326)
    fig, ax = plt.subplots(figsize=FIGSIZE, dpi=DPI)
    fig.patch.set_facecolor(DARK_BG)

    nodes_sorted = nodes_merc.sort_values("walkability")
    xs = nodes_sorted.geometry.x.values
    ys = nodes_sorted.geometry.y.values
    pad_x = (xs.max() - xs.min()) * 0.04
    pad_y = (ys.max() - ys.min()) * 0.04
    ax.set_xlim(xs.min() - pad_x, xs.max() + pad_x)
    ax.set_ylim(ys.min() - pad_y, ys.max() + pad_y)
    ax.set_aspect("equal")
    _add_basemap(ax, prefer_satellite=False)

    sc = ax.scatter(
        xs,
        ys,
        c=nodes_sorted["walkability"].values,
        cmap="RdYlGn",
        s=7,
        alpha=0.85,
        edgecolors="none",
        zorder=5,
    )
    cbar = fig.colorbar(sc, ax=ax, fraction=0.03, pad=0.01)
    cbar.set_label("Walkability score (0–1)", color="#ffffff", fontsize=12)
    cbar.ax.yaxis.set_tick_params(color="#ffffff")
    plt.setp(plt.getp(cbar.ax.axes, "yticklabels"), color="#ffffff")

    _add_scale_bar(ax, 2000, _mean_latitude(nodes_4326), mercator=True, color="#ffffff")
    _add_north_arrow(ax, "#ffffff")
    _finalize(ax, f"Composite Walkability Score — {place}", "#ffffff")
    _save(fig, out_path)
    return out_path


def _save(fig: plt.Figure, out_path: Path) -> None:
    """Save a figure tightly to ``out_path`` and close it."""
    out_path.parent.mkdir(parents=True, exist_ok=True)
    fig.savefig(
        out_path,
        dpi=DPI,
        bbox_inches="tight",
        facecolor=fig.get_facecolor(),
        pad_inches=0.15,
    )
    plt.close(fig)


def render_all(
    nodes_4326: gpd.GeoDataFrame,
    edges_4326: gpd.GeoDataFrame,
    place: str,
    maps_dir: Path,
) -> list[Path]:
    """Render all three static maps and return their paths."""
    maps_dir.mkdir(parents=True, exist_ok=True)
    return [
        map_street_network(edges_4326, place, maps_dir / "01_street_network.png"),
        map_intersection_density(
            nodes_4326, place, maps_dir / "02_intersection_density.png"
        ),
        map_walkability_score(
            nodes_4326, place, maps_dir / "03_walkability_score.png"
        ),
    ]
