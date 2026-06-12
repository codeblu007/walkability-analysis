"""Urban Walkability & Street Network Analysis — CLI entry point.

Runs the full pipeline for a city in one command:

    python main.py --city "Halifax, Nova Scotia, Canada"

Stages: fetch OSM data -> compute metrics -> export GeoJSON/CSV ->
render static maps -> build interactive web map.
"""

from __future__ import annotations

import logging
from pathlib import Path

import click
import pandas as pd

from src import fetch, metrics, static_maps, web_map


def _configure_logging() -> None:
    """Configure root logging at INFO with a concise, timestamped format."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-7s | %(name)s | %(message)s",
        datefmt="%H:%M:%S",
    )
    # OSMnx/urllib can be chatty; keep their noise down.
    logging.getLogger("urllib3").setLevel(logging.WARNING)
    logging.getLogger("fiona").setLevel(logging.WARNING)


@click.command(context_settings={"help_option_names": ["-h", "--help"]})
@click.option(
    "--city",
    default="Halifax, Nova Scotia, Canada",
    show_default=True,
    help="Place name understood by OpenStreetMap's geocoder.",
)
@click.option(
    "--output-dir",
    default="./outputs",
    type=click.Path(file_okay=False, path_type=Path),
    show_default=True,
    help="Directory where outputs are written.",
)
@click.option(
    "--cache/--no-cache",
    default=True,
    show_default=True,
    help="Use the local OSM download cache when available.",
)
def main(city: str, output_dir: Path, cache: bool) -> None:
    """Compute walkability metrics and maps for CITY from OpenStreetMap data."""
    _configure_logging()
    log = logging.getLogger("walkability")
    log.info("Starting walkability pipeline for %r", city)

    cache_dir = Path("data/cache")
    maps_dir = output_dir / "maps"
    web_dir = output_dir / "web"
    for directory in (output_dir, maps_dir, web_dir, cache_dir):
        directory.mkdir(parents=True, exist_ok=True)

    # --- Stage 1: fetch ------------------------------------------------------
    graph = fetch.fetch_street_network(city, cache_dir, use_cache=cache)
    amenities = fetch.fetch_amenities(city, cache_dir, use_cache=cache)

    # --- Stage 2: metrics ----------------------------------------------------
    result = metrics.compute_metrics(graph, amenities)

    # --- Stage 3: export tabular/vector outputs ------------------------------
    nodes_geojson = output_dir / "walkability_nodes.geojson"
    result.nodes.to_file(nodes_geojson, driver="GeoJSON")
    log.info("Wrote %s (%d nodes)", nodes_geojson, len(result.nodes))

    summary_csv = output_dir / "summary_stats.csv"
    pd.DataFrame(
        sorted(result.summary.items()), columns=["metric", "value"]
    ).to_csv(summary_csv, index=False)
    log.info("Wrote %s", summary_csv)

    # --- Stage 4: static maps ------------------------------------------------
    static_maps.render_all(result.nodes, result.edges, city, maps_dir)

    # --- Stage 5: interactive web map ----------------------------------------
    web_map.build_web_map(
        result.nodes, result.edges, amenities, city, web_dir / "index.html"
    )

    log.info("Pipeline complete. Outputs in %s", output_dir.resolve())


if __name__ == "__main__":
    main()
