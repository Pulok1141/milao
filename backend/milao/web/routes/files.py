"""Adding CSV files."""

from typing import Annotated

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import PlainTextResponse

from ... import history, intake
from ...say import Say
from ..deps import Analyst, Config, Db

router = APIRouter(tags=["files"])


def _known(kind: str) -> None:
    if kind not in intake.LAYOUTS:
        raise HTTPException(404, Say("There is no such kind of file.", "এমন কোনো ফাইল নেই।"))


@router.post("/import/{kind}")
def import_file(
    kind: str, db: Db, settings: Config, person: Analyst, file: Annotated[UploadFile, File()]
):
    _known(kind)
    content = file.file.read(settings.max_upload_bytes + 1)
    if len(content) > settings.max_upload_bytes:
        raise HTTPException(
            413,
            Say(
                "The file is larger than 20 MB. Split it and retry.",
                "ফাইলটি ২০ MB-এর চেয়ে বড়। ভাগ করে আবার দিন।",
            ),
        )
    result = intake.import_csv(db, kind, content, set(settings.contracts))
    history.record(db, person.email, "imported", kind, **result)
    db.commit()
    return result


@router.get("/import/{kind}/sample.csv")
def sample(kind: str):
    _known(kind)
    return PlainTextResponse(
        intake.sample_csv(kind),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={kind}.csv"},
    )
