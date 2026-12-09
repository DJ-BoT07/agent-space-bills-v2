"""Upload progress: stages report under the request's token; the percentage never goes back."""

from app.pipeline import progress

TOKEN = "3f2b8c1e-0d4a-4c55-9a51-6e1f0b7a9c20"


def test_stages_and_pages_move_the_percentage_forward():
    with progress.track(TOKEN):
        progress.step("file", "Checking the file")
        assert progress.get(TOKEN)["percent"] == 0
        progress.step("layout", "Page 1 of 2", page=1, pages=2)
        assert progress.get(TOKEN)["percent"] == 3
        progress.within_page(0.5, "OCR: Tesseract, second pass")  # half of page 1 of 2: a quarter of layout
        e = progress.get(TOKEN)
        assert (e["page"], e["pages"], e["detail"]) == (1, 2, "OCR: Tesseract, second pass")
        assert e["percent"] == round(3 + 75 * 0.25)
        progress.step("layout", "Page 2 of 2", page=2, pages=2)
        progress.step("extract", "Rules", fraction=0.2)
        e = progress.get(TOKEN)
        assert e["stage"] == "extract" and e["label"] == "Finding the fields" and e["page"] is None
        progress.step("layout", "late report", fraction=0.0)  # out of order: the bar does not go back
        assert progress.get(TOKEN)["percent"] >= e["percent"]
        progress.step("save")
    assert progress.get(TOKEN)["finished"] is True


def test_without_a_token_nothing_is_recorded():
    progress.step("layout", "no request is tracked")  # a sample processed at startup: a no-op
    with progress.track("bad token!"):  # malformed: ignored, not stored
        progress.step("save")
    assert progress.get("bad token!") is None
    assert not progress.valid("x") and progress.valid(TOKEN)
