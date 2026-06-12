"""Interactive Folium web map builder.

Produces a single self-contained ``index.html`` with three toggleable layers:

1. Street edges coloured by betweenness centrality.
2. Node markers coloured by composite walkability score (with stat popups).
3. Amenity points coloured by category.

Plus a fullscreen button, a minimap, a layer control, and legends. Because a
city-scale pedestrian network has tens of thousands of nodes/edges (far too many
for a browser), the node and edge layers are adaptively capped; every cap is
logged so nothing is dropped silently.
"""

from __future__ import annotations

import logging
from pathlib import Path

import branca.colormap as cmlib
import folium
import geopandas as gpd
import matplotlib
import numpy as np
import pandas as pd
from folium.plugins import Fullscreen, MiniMap

logger = logging.getLogger(__name__)

_RDYLGN = matplotlib.colormaps["RdYlGn"]

MAX_EDGES = 18_000  # cap on edges drawn in the browser
MAX_NODES = 3_500  # cap on node markers drawn in the browser
MAX_AMENITIES = 4_500  # cap on amenity markers drawn in the browser

CATEGORY_COLORS = {
    "cafe": "#e6c200",
    "restaurant": "#ff7043",
    "grocery": "#26a69a",
    "school": "#ab47bc",
    "transit": "#42a5f5",
    "park": "#66bb6a",
    "other": "#bdbdbd",
}


def _walkability_color(value: float) -> str:
    """Map a 0-1 walkability score to a hex colour on the RdYlGn ramp."""
    rgba = _RDYLGN(float(np.clip(value, 0, 1)))
    return matplotlib.colors.to_hex(rgba)


def _sample_nodes(nodes: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Down-sample nodes to ``MAX_NODES``, prioritising real intersections."""
    if len(nodes) <= MAX_NODES:
        return nodes
    inter = nodes[nodes["degree"] >= 3]
    if len(inter) >= MAX_NODES:
        chosen = inter.sample(n=MAX_NODES, random_state=1)
    else:
        rest = nodes[nodes["degree"] < 3].sample(
            n=MAX_NODES - len(inter), random_state=1
        )
        chosen = gpd.GeoDataFrame(pd.concat([inter, rest]), crs=nodes.crs)
    logger.info(
        "Node layer capped: showing %d of %d nodes (intersections prioritised)",
        len(chosen),
        len(nodes),
    )
    return chosen


def _prepare_edges(edges: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Simplify edge geometry, cap to busiest corridors, add a rank for colour."""
    edges = edges.copy()
    edges["geometry"] = edges.geometry.simplify(0.00012, preserve_topology=False)
    if len(edges) > MAX_EDGES:
        edges = edges.sort_values("betweenness", ascending=False).head(MAX_EDGES)
        logger.info(
            "Edge layer capped: showing %d busiest of total edges", MAX_EDGES
        )
    # Percentile rank gives a legible colour spread despite the skewed values.
    edges["bc_rank"] = edges["betweenness"].rank(pct=True)
    return edges


def _amenity_legend_html() -> str:
    """Build a floating HTML legend for amenity categories + walkability ramp."""
    rows = "".join(
        f'<div style="margin:2px 0;"><span style="display:inline-block;width:11px;'
        f'height:11px;border-radius:50%;background:{color};margin-right:6px;'
        f'"></span>{cat.title()}</div>'
        for cat, color in CATEGORY_COLORS.items()
    )
    return f"""
    <div style="position:fixed;bottom:24px;left:12px;z-index:9999;
        background:rgba(20,22,34,0.88);color:#e8ecff;padding:10px 12px;
        border-radius:8px;font:12px/1.4 'Segoe UI',sans-serif;
        box-shadow:0 2px 10px rgba(0,0,0,0.5);">
      <div style="font-weight:700;margin-bottom:4px;">Amenities</div>
      {rows}
      <div style="font-weight:700;margin:6px 0 2px;">Walkability</div>
      <div style="height:10px;width:140px;border-radius:5px;
        background:linear-gradient(to right,#a50026,#fee08b,#006837);"></div>
      <div style="display:flex;justify-content:space-between;width:140px;">
        <span>low</span><span>high</span></div>
    </div>
    """


def build_web_map(
    nodes_4326: gpd.GeoDataFrame,
    edges_4326: gpd.GeoDataFrame,
    amenities_4326: gpd.GeoDataFrame,
    place: str,
    out_path: Path,
) -> Path:
    """Build the interactive web map and write it to ``out_path``.

    Args:
        nodes_4326: Node metrics in EPSG:4326.
        edges_4326: Edges with betweenness in EPSG:4326.
        amenities_4326: Amenity points in EPSG:4326.
        place: Place name for the title.
        out_path: Destination ``index.html`` path.

    Returns:
        The path the map was written to.
    """
    logger.info("Building interactive web map -> %s", out_path)
    bounds = nodes_4326.total_bounds  # minx, miny, maxx, maxy
    center = [(bounds[1] + bounds[3]) / 2, (bounds[0] + bounds[2]) / 2]

    m = folium.Map(
        location=center,
        zoom_start=13,
        tiles="CartoDB dark_matter",
        prefer_canvas=True,
        control_scale=True,
    )

    # --- Layer 1: street edges coloured by betweenness -----------------------
    edges = _prepare_edges(edges_4326)
    edge_cm = cmlib.LinearColormap(
        ["#39507e", "#3f7fc4", "#24c6da", "#aefff2"],
        vmin=0.0,
        vmax=1.0,
        caption="Edge betweenness centrality (percentile)",
    )
    edge_layer = folium.FeatureGroup(name="Street network (betweenness)", show=True)
    folium.GeoJson(
        edges[["bc_rank", "geometry"]].to_json(),
        style_function=lambda feat: {
            "color": edge_cm(feat["properties"]["bc_rank"]),
            "weight": 0.5 + feat["properties"]["bc_rank"] * 1.6,
            "opacity": 0.85,
        },
    ).add_to(edge_layer)
    edge_layer.add_to(m)
    edge_cm.add_to(m)

    # --- Layer 2: node markers coloured by walkability score -----------------
    node_layer = folium.FeatureGroup(name="Walkability score (nodes)", show=True)
    for _, row in _sample_nodes(nodes_4326).iterrows():
        popup = folium.Popup(
            html=(
                f"<b>Node {int(row['node_id'])}</b><br>"
                f"Walkability: <b>{row['walkability']:.2f}</b><br>"
                f"Intersection degree: {int(row['degree'])}<br>"
                f"Betweenness: {row['betweenness']:.4f}"
            ),
            max_width=240,
        )
        folium.CircleMarker(
            location=[row.geometry.y, row.geometry.x],
            radius=3.5,
            color=None,
            fill=True,
            fill_color=_walkability_color(row["walkability"]),
            fill_opacity=0.85,
            popup=popup,
        ).add_to(node_layer)
    node_layer.add_to(m)

    # --- Layer 3: amenity points coloured by category ------------------------
    amenity_layer = folium.FeatureGroup(name="Amenities", show=False)
    amen = amenities_4326
    if len(amen) > MAX_AMENITIES:
        amen = amen.sample(n=MAX_AMENITIES, random_state=1)
        logger.info(
            "Amenity layer capped: showing %d of %d amenities",
            MAX_AMENITIES,
            len(amenities_4326),
        )
    for _, row in amen.iterrows():
        cat = row.get("category", "other")
        name = row.get("name") or "(unnamed)"
        folium.CircleMarker(
            location=[row.geometry.y, row.geometry.x],
            radius=2.5,
            color=None,
            fill=True,
            fill_color=CATEGORY_COLORS.get(cat, "#bdbdbd"),
            fill_opacity=0.9,
            popup=folium.Popup(f"<b>{name}</b><br>{cat.title()}", max_width=200),
        ).add_to(amenity_layer)
    amenity_layer.add_to(m)

    # --- Controls, plugins, legends, title -----------------------------------
    Fullscreen(position="topleft").add_to(m)
    MiniMap(tile_layer="CartoDB dark_matter", position="bottomright").add_to(m)
    folium.LayerControl(position="topright", collapsed=False).add_to(m)
    m.get_root().html.add_child(folium.Element(_amenity_legend_html()))
    title_html = (
        f'<div style="position:fixed;top:10px;left:50%;transform:translateX(-50%);'
        f'z-index:9999;background:rgba(20,22,34,0.88);color:#e8ecff;'
        f'padding:6px 16px;border-radius:8px;font:600 16px \'Segoe UI\',sans-serif;'
        f'box-shadow:0 2px 10px rgba(0,0,0,0.5);">Walkability — {place}</div>'
    )
    m.get_root().html.add_child(folium.Element(title_html))

    out_path.parent.mkdir(parents=True, exist_ok=True)
    m.save(str(out_path))
    logger.info("Web map written to %s", out_path)
    return out_path
