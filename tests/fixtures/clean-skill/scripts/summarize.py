"""Print simple statistics for each column of a CSV file."""

import csv
import statistics
import sys


def main(path):
    with open(path, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    for column in rows[0] if rows else []:
        values = [r[column] for r in rows if r[column] != ""]
        try:
            numbers = [float(v) for v in values]
            print(column, "mean", round(statistics.mean(numbers), 2))
        except ValueError:
            print(column, "distinct", len(set(values)))


if __name__ == "__main__":
    main(sys.argv[1])
