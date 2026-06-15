# 🚶 Urban Walkability & Street Network Analysis

![Python](https://img.shields.io/badge/Python-3.11%2B-3776AB?logo=python&logoColor=white)
![OSMnx](https://img.shields.io/badge/OSMnx-2.x-7B1FA2)
![GeoPandas](https://img.shields.io/badge/GeoPandas-1.x-139C5A)
![NetworkX](https://img.shields.io/badge/NetworkX-3.x-FF6F00)
![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)

Compute and visualise walkability and street-network metrics for any city using
nothing but **open OpenStreetMap data**. One command downloads the pedestrian
network, derives a transparent composite walkability score, and produces three
publication-quality maps plus an interactive web map.

**▶️ [Live interactive demo](https://codeblu007.github.io/walkability-analysis)** &nbsp;·&nbsp; [Methodology](docs/methodology.md)

![Composite walkability score](docs/images/03_walkability_score.png)

---

## What it does

For a chosen city it computes, **per intersection**, three normalised signals —
local intersection density, betweenness centrality, and proximity to amenities —
and averages them into a 0–1 **composite walkability score** (green = walkable,
red = not). It also reports city-wide statistics like street and intersection
density. See **[docs/methodology.md](docs/methodology.md)** for the full method.

| Street network (betweenness) | Intersection density | Walkability score |
|:---:|:---:|:---:|
| ![](docs/images/01_street_network.png) | ![](docs/images/02_intersection_density.png) | ![](docs/images/03_walkability_score.png) |

## How to run

```bash
# 1. Clone and enter the repo
git clone https://github.com/codeblu007/walkability-analysis.git
cd walkability-analysis

# 2. Create a virtual environment and install dependencies
python -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 3. Run the full pipeline (default city: Halifax, Nova Scotia)
python main.py --city "Halifax, Nova Scotia, Canada"
```

The first run downloads data from OpenStreetMap; subsequent runs load from the
local cache. Outputs land in `./outputs/`.

### CLI options

| Option | Default | Description |
|--------|---------|-------------|
| `--city` | `"Halifax, Nova Scotia, Canada"` | Any place name OSM's geocoder understands. |
| `--output-dir` | `./outputs` | Where outputs are written. |
| `--cache / --no-cache` | `--cache` | Reuse the local OSM download cache. |

> Smaller, denser cities (e.g. `"Lunenburg, Nova Scotia, Canada"`) produce the
> crispest maps and the fastest runs.

## Outputs

Running the pipeline produces:

```
outputs/
├── walkability_nodes.geojson      # per-node metrics (degree, betweenness, score…)
├── summary_stats.csv              # city-wide summary statistics
├── maps/
│   ├── 01_street_network.png      # edges coloured by betweenness (dark theme)
│   ├── 02_intersection_density.png# KDE heatmap over satellite imagery
│   └── 03_walkability_score.png   # node scatter coloured by walkability
└── web/
    └── index.html                 # interactive Folium map (3 toggleable layers)
```

## Methodology (in brief)

```
walkability = mean( norm(local_intersection_density),
                    norm(betweenness_centrality),
                    norm(amenity_proximity) )
```

Each signal is min-max normalised to 0–1. Local intersection density counts
degree-≥3 nodes within 750 m; amenity proximity is an exponential decay of the
distance to the nearest amenity (`exp(-d/400)`). Full details, including
limitations, are in **[docs/methodology.md](docs/methodology.md)**.

## Tech stack

**OSMnx** (OSM download + graph) · **NetworkX** (centrality) ·
**GeoPandas / Shapely** (vector ops) · **SciPy** (KD-tree, KDE) ·
**Matplotlib + contextily** (static maps) · **Folium** (interactive map) ·
**Click** (CLI).

## Data sources

* Street network & amenities: **© OpenStreetMap contributors**
  ([ODbL](https://www.openstreetmap.org/copyright)), accessed via
  [OSMnx](https://github.com/gboeing/osmnx).
* Basemaps: Esri World Imagery and CartoDB, via
  [contextily](https://github.com/geopandas/contextily).

## About

Built by [Ashwin Chandrasekar](https://www.linkedin.com/in/ashwin-chandrasekar)
Part of my GIS portfolio — [see all projects](https://codeblu007.github.io)

Licensed under the [MIT License](LICENSE).
