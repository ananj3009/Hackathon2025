#!/usr/bin/env python3
"""
sample_kusto_with_azcli.py

Sample N rows from tables across multiple Kusto clusters/databases using Azure CLI for auth.

Usage:
  python sample_kusto_with_azcli.py --clusters-file clusters_focus.csv --rows 5 --outdir ./samples

Requirements:
  - Python 3.8+
  - pip install requests pandas

Auth:
  - Run `az login` beforehand (interactive) OR `az login --identity` in managed scenarios.
  - The script calls `az account get-access-token --resource https://kusto.kusto.windows.net` to get tokens.
"""

import argparse
import csv
import json
import subprocess
import os
from urllib.parse import urlparse
import requests
import pandas as pd
from typing import List

def get_az_token(resource: str = "https://kusto.kusto.windows.net") -> str:
    """Get an Azure access token using az CLI."""
    cmd = ["az", "account", "get-access-token", "--resource", resource, "-o", "json"]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"az CLI failed to get token: {proc.stderr.strip()}")
    data = json.loads(proc.stdout)
    return data["accessToken"]

def call_kusto_rest(cluster_url: str, database: str, csl: str, token: str):
    """Call Kusto REST query endpoint and return parsed JSON (or None on error)."""
    base = cluster_url.rstrip("/")
    endpoint = f"{base}/v1/rest/query"
    payload = {"db": database, "csl": csl}
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json"
    }
    resp = requests.post(endpoint, json=payload, headers=headers, timeout=60)
    if not resp.ok:
        # Surface helpful error
        raise RuntimeError(f"Kusto REST call failed [{resp.status_code}] {resp.text[:1000]}")
    return resp.json()

def parse_kusto_table(table_obj):
    """
    Convert a Kusto table object (from REST JSON) to (columns, rows).
    Kusto REST returns:
      { "Columns": [{ "ColumnName": "...", "ColumnType": "..." }, ...],
        "Rows": [ [v1, v2, ...], ... ] }
    If the shape differs, we try to handle common variants.
    """
    cols = []
    if "Columns" in table_obj and table_obj["Columns"]:
        # column name field may be "ColumnName" or "Column" or "Name"
        first_col = table_obj["Columns"][0]
        if "ColumnName" in first_col:
            cols = [c["ColumnName"] for c in table_obj["Columns"]]
        elif "Column" in first_col:
            cols = [c["Column"] for c in table_obj["Columns"]]
        elif "Name" in first_col:
            cols = [c["Name"] for c in table_obj["Columns"]]
        else:
            # fallback: use index names
            cols = [f"col{i}" for i, _ in enumerate(table_obj["Columns"])]
    elif "TableName" in table_obj and "Rows" in table_obj:
        # older shape
        cols = list(table_obj.get("Rows", [[]])[0]) if table_obj.get("Rows") else []
    else:
        cols = []

    rows = []
    for r in table_obj.get("Rows", []):
        # Ensure dynamic values are stringified
        norm = []
        for v in r:
            if v is None:
                norm.append(None)
            elif isinstance(v, (dict, list)):
                norm.append(json.dumps(v, ensure_ascii=False))
            else:
                norm.append(v)
        rows.append(norm)
    return cols, rows

def table_to_dataframe(cols: List[str], rows: List[List]):
    if not cols:
        # create generic column names
        max_len = max((len(r) for r in rows), default=0)
        cols = [f"c{i}" for i in range(max_len)]
    # pad row lengths if needed
    norm_rows = []
    for r in rows:
        if len(r) < len(cols):
            r = r + [None] * (len(cols) - len(r))
        norm_rows.append(r[:len(cols)])
    df = pd.DataFrame(norm_rows, columns=cols)
    return df

def short_name_from_url(url: str) -> str:
    p = urlparse(url)
    host = p.hostname or url
    # collapse dots to underscores
    return host.split(".")[0].replace(".", "_")

def read_clusters_file(path: str):
    rows = []
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        for r in reader:
            cluster = r.get("cluster_url") or r.get("cluster") or r.get("Cluster")
            database = r.get("database") or r.get("Database")
            tables = (r.get("tables") or "").strip()
            if cluster and database:
                rows.append({"cluster": cluster.strip(), "database": database.strip(), "tables": tables})
    return rows

def enumerate_tables_with_showtables(cluster: str, database: str, token: str) -> List[str]:
    resp = call_kusto_rest(cluster, database, ".show tables | project TableName", token)
    # response has 'Tables' array; first table has Columns/Rows
    tables = []
    if not resp or "Tables" not in resp or not resp["Tables"]:
        return tables
    tbl = resp["Tables"][0]
    cols, rows = parse_kusto_table(tbl)
    # find the column name that contains table name (likely 'TableName' or 'Name')
    # we already parsed cols; so treat each row as single-col rows
    if len(cols) == 1:
        for r in rows:
            tables.append(r[0])
    else:
        # fallback: take first element of each row
        for r in rows:
            tables.append(r[0] if r else None)
    tables = [t for t in tables if t]
    return tables

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--clusters-file", required=True, help="CSV: cluster_url,database,tables (tables optional, semicolon sep)")
    ap.add_argument("--rows", type=int, default=5, help="rows per table to sample")
    ap.add_argument("--outdir", default="./samples", help="output directory")
    args = ap.parse_args()

    clusters = read_clusters_file(args.clusters_file)
    if not clusters:
        raise SystemExit("No clusters found in clusters file.")

    os.makedirs(args.outdir, exist_ok=True)

    # get a token once; tokens are usually valid for several minutes
    print("Obtaining az access token (requires prior 'az login')...")
    token = get_az_token()

    for entry in clusters:
        cluster = entry["cluster"]
        database = entry["database"]
        tables_field = entry["tables"]
        print(f"\n== Cluster: {cluster}  DB: {database}")

        try:
            if not tables_field:
                print("  No tables specified, enumerating via `.show tables` ...")
                tables = enumerate_tables_with_showtables(cluster, database, token)
            else:
                tables = [t.strip() for t in tables_field.split(";") if t.strip()]
        except Exception as e:
            print(f"  Failed to enumerate tables: {e}")
            continue

        if not tables:
            print("  No tables to sample(skip).")
            continue

        cluster_short = short_name_from_url(cluster)
        cluster_out = os.path.join(args.outdir, cluster_short)
        os.makedirs(cluster_out, exist_ok=True)

        combined_frames = []
        for t in tables:
            q = f"{t} | limit {args.rows}"
            print(f"  Sampling {t} ...", end=" ", flush=True)
            try:
                resp = call_kusto_rest(cluster, database, q, token)
                if not resp or "Tables" not in resp or not resp["Tables"]:
                    print("no rows/empty response")
                    continue
                # Usually primary results come in Tables[0]
                tbl_obj = resp["Tables"][0]
                cols, rows = parse_kusto_table(tbl_obj)
                if not rows:
                    print("no rows returned")
                    continue
                df = table_to_dataframe(cols, rows)
                # add SourceTable column
                df.insert(0, "SourceTable", t)
                out_csv = os.path.join(cluster_out, f"{t}.csv")
                df.to_csv(out_csv, index=False)
                print(f"wrote {len(df)} rows -> {out_csv}")
                combined_frames.append(df)
            except Exception as e:
                print(f"ERROR: {e}")

        if combined_frames:
            combined_df = pd.concat(combined_frames, ignore_index=True, sort=False)
            combined_path = os.path.join(cluster_out, "combined_samples.csv")
            combined_df.to_csv(combined_path, index=False)
            print(f"  Wrote combined samples: {combined_path}")
        else:
            print("  No tables produced sample rows for this cluster.")

if __name__ == "__main__":
    main()
