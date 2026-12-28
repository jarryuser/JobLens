import os
import tempfile
from pathlib import Path

from .csv_export import write_csv
from .filtering import SearchProfile
from .search import search_jobs


def export_csv(
    database_url: str,
    *,
    dataset: str,
    profile: SearchProfile,
    output: Path,
    overwrite: bool = False,
) -> dict:
    result = search_jobs(database_url, dataset=dataset, profile=profile, include_mismatches=True)
    temporary_path = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="",
            dir=output.parent,
            prefix=".joblens-",
            suffix=".csv",
            delete=False,
        ) as stream:
            temporary_path = Path(stream.name)
            summary = write_csv(result, stream)
        if overwrite:
            os.replace(temporary_path, output)
        else:
            os.link(temporary_path, output)
        return {"dataset": dataset, "output": str(output), "counts": result["counts"], **summary}
    finally:
        if temporary_path is not None:
            temporary_path.unlink(missing_ok=True)
