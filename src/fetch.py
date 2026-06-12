"""Data fetching for the walkability analysis.

Downloads the pedestrian street network and amenity points for a place from
OpenStreetMap via OSMnx, and caches them locally so repeat runs are fast and
offline-friendly.
"""

from __future__ import annotations

import logging
import re
from pathlib import Path

import geopandas as gpd
import networkx as nx
import osmnx as ox

logger = logging.getLogger(__name__)

# OSM tags treated as "amenities" for the walkability analysis. Each row that
# matches one of these key/value pairs becomes a point of interest.
AMENITY_TAGS: dict[str, list[str]] = {
    "amenity": [
        "cafe",
        "restaurant",
        "fast_food",
        "school",
        "college",
        "university",
        "library",
        "pharmacy",
        "bus_station",
    ],
    "shop": ["supermarket", "grocery", "convenience", "greengrocer"],
    "leisure": ["park", "playground"],
    "highway": ["bus_stop"],
    "railway": ["station", "tram_stop", "halt"],
    "public_transport": ["station", "stop_position", "platform"],
}

# Human-readable category each amenity is grouped into for the web map legend.
CATEGORY_ORDER = ["cafe", "restaurant", "grocery", "school", "transit", "park", "other"]


def slugify_place(place: str) -> str:
    """Turn a place name into a filesystem-safe slug for cache filenames.

    Args:
        place: A place query such as ``"Halifax, Nova Scotia, Canada"``.

    Returns:
        A lowercase, underscore-separated slug, e.g. ``"halifax_nova_scotia_canada"``.
    """
    slug = re.sub(r"[^a-z0-9]+", "_", place.lower()).strip("_")
    return slug or "place"


def _configure_osmnx(cache_dir: Path) -> None:
    """Point OSMnx at our cache directory and quiet its console logging."""
    ox.settings.use_cache = True
    ox.settings.log_console = False
    ox.settings.cache_folder = str(cache_dir / "osmnx_http_cache")


def fetch_street_network(
    place: str, cache_dir: Path, use_cache: bool = True
) -> nx.MultiDiGraph:
    """Download (or load from cache) the walkable street network for a place.

    The graph is stored unprojected (EPSG:4326). Projection happens later, in
    :mod:`src.metrics`, immediately before any distance/area computation.

    Args:
        place: Place query understood by OSM's Nominatim geocoder.
        cache_dir: Directory where the ``.graphml`` cache file is written.
        use_cache: If ``True`` and a cache file exists, load it instead of
            downloading.

    Returns:
        A NetworkX ``MultiDiGraph`` of the pedestrian network.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    _configure_osmnx(cache_dir)

    graph_path = cache_dir / f"{slugify_place(place)}_walk.graphml"
    if use_cache and graph_path.exists():
        logger.info("Loading cached street network from %s", graph_path)
        return ox.load_graphml(graph_path)

    logger.info("Downloading walkable street network for %r from OpenStreetMap", place)
    graph = ox.graph_from_place(place, network_type="walk", simplify=True)
    logger.info(
        "Downloaded network: %d nodes, %d edges",
        graph.number_of_nodes(),
        graph.number_of_edges(),
    )
    ox.save_graphml(graph, graph_path)
    logger.info("Cached street network to %s", graph_path)
    return graph


def _categorize(row: gpd.GeoSeries) -> str:
    """Map a raw OSM feature row to a single human-readable amenity category."""
    amenity = row.get("amenity")
    shop = row.get("shop")
    leisure = row.get("leisure")
    highway = row.get("highway")
    railway = row.get("railway")
    public_transport = row.get("public_transport")

    if amenity == "cafe":
        return "cafe"
    if amenity in {"restaurant", "fast_food"}:
        return "restaurant"
    if amenity in {"school", "college", "university"}:
        return "school"
    if amenity == "bus_station":
        return "transit"
    if shop in {"supermarket", "grocery", "convenience", "greengrocer"}:
        return "grocery"
    if leisure in {"park", "playground"}:
        return "park"
    if highway == "bus_stop":
        return "transit"
    if railway in {"station", "tram_stop", "halt"} or public_transport in {
        "station",
        "stop_position",
        "platform",
    }:
        return "transit"
    return "other"


def fetch_amenities(
    place: str, cache_dir: Path, use_cache: bool = True
) -> gpd.GeoDataFrame:
    """Download (or load from cache) amenity points for a place.

    All features are reduced to a single representative point so the result is a
    clean, single-geometry-type GeoDataFrame in EPSG:4326 with ``category`` and
    ``name`` columns.

    Args:
        place: Place query understood by OSM's Nominatim geocoder.
        cache_dir: Directory where the GeoPackage cache file is written.
        use_cache: If ``True`` and a cache file exists, load it instead of
            downloading.

    Returns:
        A point ``GeoDataFrame`` with columns ``[category, name, geometry]``.
    """
    cache_dir.mkdir(parents=True, exist_ok=True)
    _configure_osmnx(cache_dir)

    cache_path = cache_dir / f"{slugify_place(place)}_amenities.gpkg"
    if use_cache and cache_path.exists():
        logger.info("Loading cached amenities from %s", cache_path)
        return gpd.read_file(cache_path)

    logger.info("Downloading amenities for %r from OpenStreetMap", place)
    features = ox.features_from_place(place, tags=AMENITY_TAGS)
    features = features.reset_index()
    logger.info("Downloaded %d raw amenity features", len(features))

    # Reduce every geometry (point/line/polygon) to one representative point.
    points = features.copy()
    points["geometry"] = points.geometry.representative_point()
    points["category"] = points.apply(_categorize, axis=1)
    name_col = points["name"] if "name" in points.columns else ""
    amenities = gpd.GeoDataFrame(
        {
            "category": points["category"].values,
            "name": name_col if isinstance(name_col, str) else name_col.fillna(""),
            "geometry": points.geometry.values,
        },
        crs=features.crs,
    )
    amenities = amenities[amenities.geometry.notna()].to_crs(epsg=4326)

    counts = amenities["category"].value_counts().to_dict()
    logger.info("Amenity counts by category: %s", counts)

    amenities.to_file(cache_path, driver="GPKG")
    logger.info("Cached amenities to %s", cache_path)
    return amenities
