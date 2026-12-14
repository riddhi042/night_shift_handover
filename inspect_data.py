import csv
import os

for filename in ["kpi_5min.csv", "cells.csv", "maintenance.csv"]:
    path = os.path.join("data", filename)

    print("\n" + "=" * 60)
    print(f"FILE: {filename}")
    print("=" * 60)

    with open(path, "r", newline="", encoding="utf-8-sig") as f:
        reader = csv.DictReader(f)

        print("\nCOLUMNS:")
        print(reader.fieldnames)

        print("\nFIRST 3 ROWS:")
        for i, row in enumerate(reader):
            print(row)
            if i == 2:
                break
