"""Walkability and street-network metric computation.

Given a pedestrian network and amenity points, this module projects the graph
to a metric CRS, computes a set of node-level and area-level metrics, and
combines three normalised node-level signals into a composite walkability score.

Node-level signals feeding the composite score (each normalised to 0-1):

* **Local intersection density** - number of true intersections (degree >= 3)
  within a short walk of each node. A proxy for how finely connected the local
  street grid is.
* **Betweenness centrality** - how often a node lies on shortest paths through
  the network. Highlights structurally important corridors.
* **Amenity proximity** - exponential-decay distance to the nearest amenity,
  so destinations within a ~5 minute walk score highly.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

import geopandas as gpd
import networkx as nx
import numpy as np
import osmnx as ox
from scipy.spatial import cKDTree

logger = logging.getLogger(__name__)

# Tunable parameters for the walkability model.
BETWEENNESS_K = 500  # sample size for approximate betweenness on large graphs
NEIGHBORHOOD_RADIUS_M = 750  # ~10 min walk; window for local intersection density
WALK_DECAY_M = 400  # ~5 min walk; characteristic distance for amenity proximity decay
INTERSECTION_MIN_DEGREE = 3  # a node is an "intersection" at degree 3+


@dataclass
class MetricResult:
    """Container for the outputs of :func:`compute_metrics`."""

    nodes: gpd.GeoDataFrame  # node-level metrics, EPSG:4326
    edges: gpd.GeoDataFrame  # edges with betweenness, EPSG:4326
    summary: dict = field(default_factory=dict)  # area-level summary statistics


def _normalize(values: np.ndarray) -> np.ndarray:
    """Min-max scale an array to the 0-1 range, robust to constant input."""
    values = np.asarray(values, dtype=float)
    finite = values[np.isfinite(values)]
    if finite.size == 0:
        return np.zeros_like(values)
    lo, hi = float(finite.min()), float(finite.max())
    if hi - lo < 1e-12:
        return np.zeros_like(values)
    scaled = (values - lo) / (hi - lo)
    return np.clip(np.nan_to_num(scaled, nan=0.0), 0.0, 1.0)


def compute_metrics(
    graph: nx.MultiDiGraph, amenities: gpd.GeoDataFrame
) -> MetricResult:
    """Compute node-level and area-level walkability metrics.

    Args:
        graph: Unprojected (EPSG:4326) pedestrian network from :mod:`src.fetch`.
        amenities: Amenity points (EPSG:4326) from :mod:`src.fetch`.

    Returns:
        A :class:`MetricResult` with node metrics, edge betweenness, and a
        dictionary of area-level summary statistics.
    """
    logger.info("Projecting graph to a metric CRS for distance/area computation")
    graph_proj = ox.project_graph(graph)
    nodes, edges = ox.graph_to_gdfs(graph_proj, nodes=True, edges=True)
    crs_proj = nodes.crs
    logger.info("Projected to %s; computing metrics", crs_proj)

    # --- Connectivity: degree from the simple undirected graph ---------------
    simple = nx.Graph(graph_proj)
    degree = dict(simple.degree())
    nodes["degree"] = nodes.index.map(degree).astype(int)

    coords = np.column_stack([nodes.geometry.x.values, nodes.geometry.y.values])

    # --- Local intersection density (count of degree>=3 nodes nearby) --------
    is_intersection = nodes["degree"].values >= INTERSECTION_MIN_DEGREE
    intersection_coords = coords[is_intersection]
    if len(intersection_coords) > 0:
        tree = cKDTree(intersection_coords)
        local_counts = tree.query_ball_point(
            coords, r=NEIGHBORHOOD_RADIUS_M, return_length=True
        )
    else:
        local_counts = np.zeros(len(nodes))
    nodes["local_intersections"] = local_counts.astype(int)

    # --- Betweenness centrality (approximate on large graphs) ----------------
    k = min(BETWEENNESS_K, graph_proj.number_of_nodes())
    logger.info("Computing approximate betweenness centrality (k=%d)", k)
    betweenness = nx.betweenness_centrality(
        graph_proj, k=k, weight="length", normalized=True, seed=1
    )
    nodes["betweenness"] = nodes.index.map(betweenness).astype(float)

    # --- Amenity proximity (exp-decay distance to nearest amenity) -----------
    if len(amenities) > 0:
        amen_proj = amenities.to_crs(crs_proj)
        amen_coords = np.column_stack(
            [amen_proj.geometry.x.values, amen_proj.geometry.y.values]
        )
        amen_tree = cKDTree(amen_coords)
        nearest_dist, _ = amen_tree.query(coords, k=1)
        nodes["amenity_dist_m"] = nearest_dist
        proximity = np.exp(-nearest_dist / WALK_DECAY_M)
    else:
        logger.warning("No amenities found; amenity proximity set to 0")
        nodes["amenity_dist_m"] = np.nan
        proximity = np.zeros(len(nodes))
    nodes["amenity_proximity"] = proximity

    # --- Composite walkability score (equal-weight mean of 3 signals) --------
    norm_density = _normalize(nodes["local_intersections"].values)
    norm_betweenness = _normalize(nodes["betweenness"].values)
    norm_proximity = _normalize(nodes["amenity_proximity"].values)
    nodes["walkability"] = (norm_density + norm_betweenness + norm_proximity) / 3.0

    # --- Edge betweenness for visualisation (mean of endpoint values) --------
    u = edges.index.get_level_values(0)
    v = edges.index.get_level_values(1)
    bc = nodes["betweenness"]
    edges["betweenness"] = (
        u.map(bc).to_numpy() + v.map(bc).to_numpy()
    ) / 2.0

    # --- Area-level summary statistics ---------------------------------------
    hull = nodes.geometry.union_all().convex_hull
    area_km2 = hull.area / 1_000_000.0
    total_length_km = float(edges["length"].sum()) / 1000.0
    n_intersections = int(is_intersection.sum())
    summary = {
        "place_nodes": int(len(nodes)),
        "place_edges": int(len(edges)),
        "intersections": n_intersections,
        "study_area_km2": round(area_km2, 3),
        "street_length_km": round(total_length_km, 2),
        "street_density_km_per_km2": round(total_length_km / area_km2, 3)
        if area_km2 > 0
        else 0.0,
        "intersection_density_per_km2": round(n_intersections / area_km2, 3)
        if area_km2 > 0
        else 0.0,
        "mean_node_degree": round(float(nodes["degree"].mean()), 3),
        "mean_betweenness": round(float(nodes["betweenness"].mean()), 6),
        "mean_amenity_dist_m": round(float(np.nanmean(nodes["amenity_dist_m"])), 1)
        if len(amenities) > 0
        else None,
        "mean_walkability": round(float(nodes["walkability"].mean()), 4),
        "amenities_total": int(len(amenities)),
    }
    logger.info("Summary statistics: %s", summary)

    # --- Reproject to EPSG:4326 for export -----------------------------------
    nodes_out = nodes.to_crs(epsg=4326).copy()
    nodes_out["node_id"] = nodes_out.index.astype("int64")
    keep = [
        "node_id",
        "degree",
        "local_intersections",
        "betweenness",
        "amenity_dist_m",
        "amenity_proximity",
        "walkability",
        "geometry",
    ]
    nodes_out = nodes_out[keep].reset_index(drop=True)

    edges_out = edges.to_crs(epsg=4326)[["betweenness", "length", "geometry"]].copy()
    edges_out = edges_out.reset_index(drop=True)

    return MetricResult(nodes=nodes_out, edges=edges_out, summary=summary)
