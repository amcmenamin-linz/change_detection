#!/usr/bin/env python3
"""
Compare GeoParquet releases and write added / removed / updated changelogs.

Each release is a folder (local, S3 prefix) of one ``<table>.parquet`` per layer,
or a single Parquet file (local or HTTPS). Tables present in both releases are
joined on ``id`` (or ``topo_id``) with DuckDB:

* **added** - ids only in the current release.
* **removed** - ids only in the previous release.
* **updated** - ids in both whose compared columns differ; ``change_reason`` lists
  the changed columns. Only columns named in ``all_ordered_columns`` are compared.

Use ``generate_datachange_cli.py`` to run it from the command line; ``main`` below
is a hard-coded example.
"""

import glob
import json
import os

import duckdb
import pandas as pd
import pyarrow as pa  # type: ignore
import pyarrow.parquet as pq  # type: ignore


class GeoParquetTableDiffComparer:
    """Compare table data between two release folders of parquet/geoparquet files."""

    def __init__(
        self,
        current_release_name: str,
        previous_release_name: str,
        release_date: str,
        current_release_path: str,
        previous_release_path: str,
        use_hive_partitioning: bool,
        change_logs_path: str,
        include_bbox: bool = False,
        export_per_layer: bool = True,
    ):
        self.conn = duckdb.connect()
        self.current_release_name = current_release_name
        self.previous_release_name = previous_release_name
        self.release_date = release_date
        self.current_release_path = current_release_path
        self.previous_release_path = previous_release_path
        self.use_hive_partitioning = use_hive_partitioning
        self.change_logs_path = change_logs_path
        self.include_bbox = include_bbox
        self.export_per_layer = export_per_layer

    def _is_s3_path(self, path: str) -> bool:
        """True for an ``s3://`` path."""
        return path.lower().startswith("s3://")

    def _is_http_path(self, path: str) -> bool:
        """True for an ``http://`` or ``https://`` URL."""
        lower_path = path.lower()
        return lower_path.startswith("http://") or lower_path.startswith("https://")

    def _is_remote_path(self, path: str) -> bool:
        """True for an S3 or HTTP(S) path, which needs the DuckDB ``httpfs`` extension."""
        return self._is_s3_path(path) or self._is_http_path(path)

    def _is_parquet_file_path(self, path: str) -> bool:
        """True when the release path is a single ``.parquet`` file, not a folder."""
        return path.lower().endswith(".parquet")

    def configure_s3_from_env(self):
        """Enable DuckDB remote file access with optional AWS-style environment variables."""
        self.conn.execute("INSTALL httpfs")
        self.conn.execute("LOAD httpfs")

        env_to_setting = {
            "AWS_REGION": "s3_region",
            "AWS_DEFAULT_REGION": "s3_region",
            "AWS_ACCESS_KEY_ID": "s3_access_key_id",
            "AWS_SECRET_ACCESS_KEY": "s3_secret_access_key",
            "AWS_SESSION_TOKEN": "s3_session_token",
            "AWS_ENDPOINT_URL": "s3_endpoint",
        }

        for env_key, setting in env_to_setting.items():
            value = os.getenv(env_key)
            if value:
                escaped_value = value.replace("'", "''")
                self.conn.execute(f"SET {setting}='{escaped_value}'")

    def close(self):
        """Close the DuckDB connection."""
        self.conn.close()

    def list_release_tables(self, release_path: str) -> dict[str, str]:
        """Return a map of table_name -> parquet file path for one release folder."""
        if self._is_parquet_file_path(release_path):
            table_name = os.path.splitext(os.path.basename(release_path))[0]
            return {table_name: release_path}

        if self._is_remote_path(release_path):
            search_path = release_path.rstrip("/") + "/*.parquet"
            files = [row[0] for row in self.conn.execute("SELECT file FROM glob(?)", [search_path]).fetchall()]
        else:
            files = glob.glob(os.path.join(release_path, "*.parquet"))

        table_files = {}
        for file_path in files:
            table_name = os.path.splitext(os.path.basename(file_path))[0]
            table_files[table_name] = file_path
        return table_files

    def all_ordered_columns(self, primary_key_type: str = "int") -> list[str]:
        """Return the columns that may be compared, in output order.

        Columns not in this list are ignored when looking for updates.
        """
        ordered_list = [
            "code", "composition", "construction_type", "created_at", "definition",
            "desc_code", "description", "designation", "edition", "elevation",
            "example_class", "example_name", "feature_type", "formation", "geometry", "group_name",
            "height", "hierarchy", "highway_number", "id", "info_display", "lane_count",
            "lid_type", "metadata", "name", "orientation", "perennial", "revised",
            "road_access", "sheet_code", "sheet_name", "size", "species", "status",
            "substance_extracted", "subtype", "support_type", "surface", "t50_fid",
            "tank_type", "temperature_indicator", "theme", "topo_id", "track_type", "trig_type",
            "tunnel_use", "tunnel_use2", "type", "updated_at", "vehicle_type",
            "visibility", "way_count", "width_indicator",
        ]

        if primary_key_type == "uuid":
            ordered_list.remove("id")
        return ordered_list

    def get_non_compare_columns(self) -> list[str]:
        """Columns excluded from update comparison."""
        return [
           # "id",
            "updated_at",
            "created_at"
        ]

    def get_table_columns(self, parquet_path: str) -> list[str]:
        """Get parquet column names using DuckDB."""
        query = "SELECT * FROM read_parquet(?) LIMIT 0"
        result_df = self.conn.execute(query, [parquet_path]).fetchdf()
        return list(result_df.columns)

    def _get_bbox_select(self, alias: str, columns: set[str]) -> str:
        """Return the optional bounding-box select expression."""
        if self.include_bbox and "bbox" in columns:
            return f"{alias}.bbox AS bbox,"
        return ""

    def _to_geoparquet_table(self, df: pd.DataFrame, source_parquet: str) -> pa.Table:
        """Convert a changelog to an Arrow table with GeoParquet metadata.

        The ``geo`` metadata (CRS, encoding) is copied from ``source_parquet``. Its
        ``bbox`` and ``geometry_types`` describe the source, not the changelog (which
        can hold removed features or several layers), so they are reset.
        """
        table = pa.Table.from_pandas(df, preserve_index=False)
        source_schema = pq.read_schema(source_parquet)
        metadata = dict(source_schema.metadata or {})

        geo_metadata = metadata.get(b"geo")
        if geo_metadata:
            geo = json.loads(geo_metadata)
            geometry_metadata = geo.get("columns", {}).get(geo.get("primary_column"), {})
            geometry_metadata.pop("bbox", None)
            # An empty list means "unknown / any type" in the GeoParquet spec.
            geometry_metadata["geometry_types"] = []
            if not self.include_bbox:
                geometry_metadata.pop("covering", None)
            metadata[b"geo"] = json.dumps(geo, separators=(",", ":")).encode("utf-8")

        table = table.replace_schema_metadata(metadata)
        return table

    def _write_geoparquet(self, df: pd.DataFrame, output_file: str, source_parquet: str) -> None:
        """Write a changelog with the source GeoParquet metadata."""
        pq.write_table(self._to_geoparquet_table(df, source_parquet), output_file)

    def _quote_ident(self, identifier: str) -> str:
        """DuckDB-safe quoted identifier."""
        return '"' + identifier.replace('"', '""') + '"'

    def _get_primary_key(self, current_columns: set[str], previous_columns: set[str]) -> str | None:
        """Return the shared record identifier used to compare release rows."""
        for column in ("id", "topo_id"):
            if column in current_columns and column in previous_columns:
                return column
        return None

    def _get_feature_type_expression(self, alias: str, columns: set[str]) -> str:
        """Return a normalized type expression for changelog output."""
        for column in ("type", "feature_type"):
            if column in columns:
                return f"{alias}.{self._quote_ident(column)} AS type"
        return "CAST(NULL AS VARCHAR) AS type"

    def get_compare_columns(self, current_parquet: str, previous_parquet: str) -> list[str]:
        """Get ordered comparable columns present in both parquet files."""
        non_compare_columns = self.get_non_compare_columns()
        current_columns = set(self.get_table_columns(current_parquet))
        previous_columns = set(self.get_table_columns(previous_parquet))
        common_columns = current_columns.intersection(previous_columns)

        compare_columns = [
            col
            for col in self.all_ordered_columns()
            if col in common_columns and col not in non_compare_columns
        ]
        return compare_columns

    def compare_table_data(
        self,
        table: str,
        current_parquet: str,
        previous_parquet: str,
        release_date: str | None = None,
    ) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """Compare one table between releases.

        Returns ``(added, removed, updated)`` DataFrames. ``release_date``
        (``YYYY-MM-DD``) adds ``year``, ``month`` and ``day`` columns, which hive
        partitioning needs. Tables with neither ``id`` nor ``topo_id`` return empty
        frames.
        """
        current_columns = set(self.get_table_columns(current_parquet))
        previous_columns = set(self.get_table_columns(previous_parquet))
        primary_key = self._get_primary_key(current_columns, previous_columns)

        if primary_key is None:
            empty = pd.DataFrame(columns=["id", "table_name", "type", "change_reason"])
            return empty, empty.copy(), empty.copy()

        quoted_primary_key = self._quote_ident(primary_key)
        current_type = self._get_feature_type_expression("b", current_columns)
        previous_type = self._get_feature_type_expression("a", previous_columns)
        current_bbox = self._get_bbox_select("b", current_columns)
        previous_bbox = self._get_bbox_select("a", previous_columns)

        # INSERTS - records in current release but not in previous
        query_insert = f"""
            SELECT
                CAST(b.{quoted_primary_key} AS VARCHAR) AS id,
                ? AS table_name,
                {current_type},
                b.geometry,
                {current_bbox}
                CAST(NULL AS VARCHAR) AS change_reason,
                'added' AS change_type
            FROM read_parquet(?) AS b
            LEFT JOIN read_parquet(?) AS a ON a.{quoted_primary_key} = b.{quoted_primary_key}
            WHERE a.{quoted_primary_key} IS NULL
        """
        insert_df = self.conn.execute(query_insert, [table, current_parquet, previous_parquet]).fetchdf()

        # DELETES - records in previous release but not in current
        query_delete = f"""
            SELECT
                CAST(a.{quoted_primary_key} AS VARCHAR) AS id,
                ? AS table_name,
                {previous_type},
                a.geometry,
                {previous_bbox}
                CAST(NULL AS VARCHAR) AS change_reason,
                'removed' AS change_type
            FROM read_parquet(?) AS a
            LEFT JOIN read_parquet(?) AS b ON a.{quoted_primary_key} = b.{quoted_primary_key}
            WHERE b.{quoted_primary_key} IS NULL
        """
        delete_df = self.conn.execute(query_delete, [table, previous_parquet, current_parquet]).fetchdf()

        # UPDATES - records in both releases with changed comparable fields
        compare_columns = self.get_compare_columns(current_parquet, previous_parquet)
        compare_columns = [col for col in compare_columns if col != primary_key]

        if compare_columns:
            distinct_conditions = " OR ".join(
                [
                    f"a.{self._quote_ident(col)} IS DISTINCT FROM b.{self._quote_ident(col)}"
                    for col in compare_columns
                ]
            )
            change_reason = "concat_ws(', ', " + ", ".join(
                [
                    f"CASE WHEN a.{self._quote_ident(col)} IS DISTINCT FROM b.{self._quote_ident(col)} "
                    f"THEN '{col.replace(chr(39), chr(39) + chr(39))}' END"
                    for col in compare_columns
                ]
            ) + ") AS change_reason"
            query_update = f"""
                SELECT
                    CAST(a.{quoted_primary_key} AS VARCHAR) AS id,
                    ? AS table_name,
                    {current_type},
                    b.geometry,
                    {current_bbox}
                    {change_reason},
                    'updated' AS change_type
                FROM read_parquet(?) AS a
                JOIN read_parquet(?) AS b ON a.{quoted_primary_key} = b.{quoted_primary_key}
                WHERE {distinct_conditions}
            """
            update_df = self.conn.execute(query_update, [table, previous_parquet, current_parquet]).fetchdf()
        else:
            update_df = pd.DataFrame(columns=["id", "table_name", "type", "change_reason"])

        if release_date:
            year, month, day = release_date.split("-")
            for df in [insert_df, delete_df, update_df]:
                if not df.empty:
                    df["year"] = year
                    df["month"] = month
                    df["day"] = day

        return insert_df, delete_df, update_df

    def run(self) -> None:
        """Compare all shared tables (except ``collections``) and write the outputs.

        Writes ``<output>/<current release>/<current release>_changelog.log`` with
        per-table counts, plus changelog Parquet files: one per table and change type
        (default), one per change type (``export_per_layer=False``), or hive
        partitions by ``year/month/day/change_type``.
        """
        try:
            if self._is_remote_path(self.current_release_path) or self._is_remote_path(self.previous_release_path):
                self.configure_s3_from_env()

            if not os.path.exists(self.change_logs_path):
                os.makedirs(self.change_logs_path)

            current_tables = self.list_release_tables(self.current_release_path)
            previous_tables = self.list_release_tables(self.previous_release_path)

            common_tables = sorted(set(current_tables).intersection(previous_tables))
            common_tables = [table for table in common_tables if table != "collections"]

            if not common_tables:
                raise RuntimeError("No common parquet tables found between current and previous release folders")

            df_order = ["added", "removed", "updated"]
            added_dfs: list[pd.DataFrame] = []
            removed_dfs: list[pd.DataFrame] = []
            updated_dfs: list[pd.DataFrame] = []

            for idx, table in enumerate(common_tables, start=1):
                print(f"Comparing table: {table}")
                insert_df, delete_df, update_df = self.compare_table_data(
                    table=table,
                    current_parquet=current_tables[table],
                    previous_parquet=previous_tables[table],
                    release_date=self.release_date,
                )

                added_dfs.append(insert_df)
                removed_dfs.append(delete_df)
                updated_dfs.append(update_df)

            all_dfs = dict(zip(
                df_order,
                [
                    pd.concat(added_dfs, ignore_index=True),
                    pd.concat(removed_dfs, ignore_index=True),
                    pd.concat(updated_dfs, ignore_index=True),
                ],
            ))

            release_output_path = os.path.join(self.change_logs_path, self.current_release_name)
            os.makedirs(release_output_path, exist_ok=True)
            log_lines = [
                f"Data change comparison: {self.previous_release_name} -> {self.current_release_name}",
                f"Release date: {self.release_date}",
                "",
            ]
            for table in common_tables:
                counts = {
                    change_type: int((df["table_name"] == table).sum())
                    for change_type, df in all_dfs.items()
                }
                total_changes = sum(counts.values())
                status = "CHANGES" if total_changes else "NO CHANGES"
                log_lines.append(
                    f"{table}: {status} | added={counts['added']} | "
                    f"removed={counts['removed']} | updated={counts['updated']}"
                )

            log_file = os.path.join(
                release_output_path,
                f"{self.current_release_name}_changelog.log",
            )
            with open(log_file, "w", encoding="utf-8") as log:
                log.write("\n".join(log_lines) + "\n")
            print(f"Wrote layer change log to {log_file}")

            if self.export_per_layer:
                for table in common_tables:
                    table_source = current_tables[table]
                    for change_type, df in all_dfs.items():
                        layer_df = df[df["table_name"] == table]
                        if layer_df.empty:
                            continue

                        if not self.use_hive_partitioning:
                            output_file = os.path.join(
                                release_output_path,
                                f"{self.current_release_name}_{table}_{change_type}_changelog.parquet",
                            )
                            os.makedirs(os.path.dirname(output_file), exist_ok=True)
                            self._write_geoparquet(layer_df, output_file, table_source)
                            print(f"Exported {table} {change_type} changes to {output_file}")
                        else:
                            partition_path = os.path.join(
                                release_output_path,
                                table,
                            ).replace("\\", "/")
                            os.makedirs(partition_path, exist_ok=True)
                            pq.write_to_dataset(
                                self._to_geoparquet_table(layer_df, table_source),
                                root_path=partition_path,
                                partition_cols=["year", "month", "day", "change_type"],
                            )
                            print(f"Exported {table} changes with partitioning to {partition_path}")
            else:
                for change_type, df in all_dfs.items():
                    if df.empty:
                        print(f"No {change_type} changes detected")
                        continue

                    if not self.use_hive_partitioning:
                        output_file = os.path.join(
                            release_output_path,
                            f"{self.current_release_name}_{change_type}_changelog.parquet",
                        )
                        os.makedirs(os.path.dirname(output_file), exist_ok=True)
                        self._write_geoparquet(
                            df,
                            output_file,
                            current_tables[common_tables[0]],
                        )
                        print(f"Exported {change_type} changes to {output_file}")
                    else:
                        partition_path = release_output_path
                        os.makedirs(partition_path, exist_ok=True)
                        partition_path = partition_path.replace("\\", "/")
                        pq.write_to_dataset(
                            self._to_geoparquet_table(
                                df,
                                current_tables[common_tables[0]],
                            ),
                            root_path=partition_path,
                            partition_cols=["year", "month", "day", "change_type"],
                        )
                        print(f"Exported {change_type} changes with partitioning to {partition_path}")

            print("Comparison complete!")
        finally:
            self.close()


def main() -> None:
    """Example run comparing two local release folders (paths are hard-coded)."""

    comparator = GeoParquetTableDiffComparer(
        current_release_name="release66",
        previous_release_name="release40",
        release_date="2026-05-01",
        current_release_path=r"C:/Data/temp",
        previous_release_path=r"C:/Data/temp/release40",
        use_hive_partitioning=False,
        change_logs_path=r"c:/temp/data-changes",
    )

    comparator.run()

def main_s3() -> None:
    """Example run comparing two single-file HTTPS releases."""

    comparator = GeoParquetTableDiffComparer(
        current_release_name="release64",
        previous_release_name="release62",
        release_date="2025-09-25",
        current_release_path=r"https://d1jzh93b1t1cv.cloudfront.net/data/building/pull_request/pr-22/building.parquet",
        previous_release_path=r"https://d1jzh93b1t1cv.cloudfront.net/data/building/latest/building.parquet",
        use_hive_partitioning=False,
        change_logs_path=r"c:/temp/data-changes",
    )

    comparator.run()


if __name__ == "__main__":
    main()
    #main_s3()
