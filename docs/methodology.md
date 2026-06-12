# Methodology

This document explains, in plain English, how the walkability analysis works and
how the composite walkability score is computed.

## 1. Data acquisition

All input data comes from **OpenStreetMap (OSM)** via the
[OSMnx](https://osmnx.readthedocs.io/) library — no manual downloads or API keys
are required.

* **Street network** — the *pedestrian* network for the chosen place is
  downloaded with `osmnx.graph_from_place(..., network_type="walk")`. This
  returns a directed graph where nodes are intersections/dead-ends and edges are
  walkable street segments (including footways and paths, excluding motorways).
* **Amenities** — points of interest are downloaded with
  `osmnx.features_from_place(...)` across several OSM tags and grouped into seven
  categories: **cafe, restaurant, grocery, school, transit, park, other**.

Both datasets are cached locally (`.graphml` for the graph, GeoPackage for
amenities) so repeat runs are fast and work offline.

## 2. Projection

Distances and areas cannot be measured reliably in latitude/longitude. Before
any metric is computed, the graph is reprojected to the appropriate **UTM zone**
(a metre-based coordinate system) with `osmnx.project_graph()`. All node and edge
outputs are reprojected back to **EPSG:4326** for export and web mapping.

## 3. Node-level metrics

Each of the three signals below is computed per node and **min-max normalised to
the 0–1 range** so they can be combined fairly.

### a. Local intersection density
For every node we count how many *true intersections* (nodes of degree ≥ 3) lie
within a **750 m** radius (≈ a 10-minute walk), using a KD-tree spatial index.
A finely connected grid produces high counts; cul-de-sac suburbs produce low
counts. This is a local, per-node version of the classic "intersection density"
walkability indicator.

### b. Betweenness centrality
[Betweenness centrality](https://en.wikipedia.org/wiki/Betweenness_centrality)
measures how often a node lies on the shortest path between other node pairs.
High-betweenness nodes sit on the network's main through-corridors. It is
computed with NetworkX, weighted by segment length. On large graphs an
**approximation with k = 500 source nodes** is used to keep runtime low while
preserving the spatial pattern.

### c. Amenity proximity
For every node we find the straight-line distance to the nearest amenity (again
via a KD-tree) and convert it to a 0–1 score with an exponential-decay function:

```
proximity = exp( -distance / 400 )
```

The 400 m characteristic distance corresponds to roughly a 5-minute walk, so a
node right next to a cafe scores ≈ 1 and a node 1 km from anything scores ≈ 0.08.

## 4. Composite walkability score

The composite score is the **equal-weight average** of the three normalised
signals:

```
walkability = ( norm(local_intersection_density)
              + norm(betweenness_centrality)
              + norm(amenity_proximity) ) / 3
```

The result is a 0–1 value per node: **green = more walkable, red = less
walkable** on the output maps. The score is intentionally simple and
transparent — it rewards places that are well-connected, structurally central,
and close to destinations.

> **Note / limitations.** This is a portfolio demonstration, not an official
> index such as Walk Score®. It uses straight-line (not network) distance to
> amenities for speed, equal weighting rather than empirically calibrated
> weights, and OSM data whose completeness varies by region. Edge betweenness
> shown on the maps is derived as the mean of its two endpoint node values.

## 5. Area-level summary statistics

Alongside the per-node metrics, the pipeline reports city-wide statistics in
`outputs/summary_stats.csv`, including street density (km of street per km²),
intersection density (intersections per km²), total street length, study-area
size, and the mean values of every node metric. Areas are measured against the
convex hull of the network.
