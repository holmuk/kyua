import csv
import sqlite3
import sys
from contextlib import closing
from pathlib import Path
from statistics import median


def summarize(path: Path) -> None:
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
        rows = db.execute("""
            SELECT relative_path, name, result_type, (end_time-start_time)/1000.0
            FROM test_results JOIN test_cases USING(test_case_id)
            JOIN test_programs USING(test_program_id) ORDER BY relative_path, name
        """).fetchall()

    with path.with_suffix(".csv").open("w", newline="") as output:
        writer = csv.writer(output)
        writer.writerow(["program", "case", "result", "ms"])
        writer.writerows(rows)

    passed = [ms for _, _, result, ms in rows if result == "passed"]
    if len(rows) != 35 or len(passed) != 35:
        sys.exit(f"{path.stem}: успешно {len(passed)} из {len(rows)}, ожидалось 35")

    print(f"{path.parent.name}/{path.stem}: 35/35, медиана {median(passed):.2f} мс")


if __name__ == "__main__":
    summarize(Path(sys.argv[1]).resolve())
