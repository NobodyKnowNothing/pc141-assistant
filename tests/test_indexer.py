"""The indexer: incremental builds, labels kept across builds, warnings instead of failures."""
import json
import shutil
from datetime import date

import pytest

from indexer.build import build
from indexer.output import FORMAT, check_index, from_bundle, to_bundle, write_index
from rag import Corpus

from .conftest import EXAMS_URL, LOOKUP, PAGES, Fetcher, FakeModels, MemoryStore, run

TODAY = date(2026, 11, 20)


def rebuild(tmp_path, files, models, store, **kw):
    kw = {"today": TODAY, "fetch": Fetcher(), "pages": PAGES, **kw}
    return run(build(models, store, out_dir=tmp_path / "index", files_dir=files, **kw))


def test_a_first_build_labels_embeds_and_indexes_every_section(built):
    out, models, store = built
    corpus = Corpus(out)
    m = corpus.manifest
    assert m["format"] == FORMAT and m["sections"] == {"pc141": 5, "laurier": 2, "unlabelled": 0}
    assert [d["file"] for d in m["documents"]] == ["PC141 Lab Manual.pdf", "PC141 Lab Syllabus.pdf"]
    assert {c["title"] for c in corpus.chunks if c["kind"] == "pc141"} == {"PC141 Lab Manual", "PC141 Lab Syllabus"}  # the file name is the citation name
    assert models.calls["generate"] == 5 and len(json.loads(store.data["labels"])) == 5
    assert all(p["fetched"] == "2026-11-20" for p in m["laurier"]) and m["warnings"] == []


def test_an_unchanged_rebuild_makes_no_model_calls_from_index_or_from_the_saved_bundle(tmp_path, course_files, built):
    files, _ = course_files
    out, _, store = built
    models = FakeModels()
    fetch = Fetcher()
    rebuild(tmp_path, files, models, store, fetch=fetch)
    assert models.calls == {"embed": 0, "rerank": 0, "generate": 0} and fetch.fetched == []

    # On Cloudflare's build machines there's no index/: the bundle saved after the last deploy seeds it.
    store.data["index"] = to_bundle(out)
    shutil.rmtree(out)
    models = FakeModels()
    rebuild(tmp_path, files, models, store, fetch=fetch)
    assert models.calls == {"embed": 0, "rerank": 0, "generate": 0} and fetch.fetched == []


def test_a_changed_pdf_relabels_and_reembeds_only_its_changed_sections(tmp_path, course_files, built):
    files, sections = course_files
    _, _, store = built
    sections["PC141 Lab Manual.pdf"][0]["text"] = "Item Weight (%) In-lab Tasks 50 Post-lab 50"
    models = FakeModels()
    rebuild(tmp_path, files, models, store)
    assert models.calls["generate"] == 1
    assert 0 < models.calls["embed"] <= 4  # the section's search text and its label's phrases


def test_added_and_deleted_pdfs_are_picked_up_from_the_folder(tmp_path, course_files, built):
    files, sections = course_files
    _, _, store = built
    (files / "PC141 Lab Manual.pdf").unlink()
    sections["PC141 Tutorial Rules.pdf"] = [{"section": "Tutorials", "pages": [1], "text": "Tutorials are every Friday."}]
    (files / "PC141 Tutorial Rules.pdf").write_bytes(b"%PDF")
    m = rebuild(tmp_path, files, FakeModels(), store)
    assert [d["file"] for d in m["documents"]] == ["PC141 Lab Syllabus.pdf", "PC141 Tutorial Rules.pdf"]
    assert len(json.loads(store.data["labels"])) == 5  # the deleted PDF's labels are dropped


def test_unusable_files_are_skipped_with_a_warning_not_a_failed_build(tmp_path, course_files, built):
    files, _ = course_files
    _, _, store = built
    (files / "scan.pdf").write_bytes(b"%PDF")  # no readable text
    (files / "notes.docx").write_bytes(b"x")
    m = rebuild(tmp_path, files, FakeModels(), store)
    text = " ".join(m["warnings"])
    assert "scan.pdf was skipped: it has no readable text" in text
    assert "notes.docx was ignored: only PDFs are used" in text
    assert len(m["documents"]) == 2


def test_file_names_windows_cant_use_are_flagged():
    # GitHub accepts these names, but a Windows clone of the repo can't create the file.
    from indexer.build import BAD_NAME

    assert all(BAD_NAME.search(n) for n in ["Lab: Week 3", "Marks?", 'A "quote"', "Trailing dot.", "Trailing space "])
    assert not any(BAD_NAME.search(n) for n in ["PC141 Lab Syllabus (Fall 2026)", "PC141 Lab Manual - Estimation and Bounding"])


def test_a_folder_without_any_readable_pdf_fails_the_build(tmp_path, course_files):
    files, _ = course_files
    for p in files.iterdir():
        p.unlink()
    with pytest.raises(RuntimeError, match="no readable PDF"):
        rebuild(tmp_path, files, FakeModels(), MemoryStore())
    assert not (tmp_path / "index").exists()


def test_labels_beyond_the_cap_wait_for_the_next_build_and_the_section_is_still_indexed(tmp_path, course_files, monkeypatch):
    import config

    files, _ = course_files
    monkeypatch.setattr(config, "MAX_LABELS_PER_BUILD", 3)
    store = MemoryStore()
    m = rebuild(tmp_path, files, FakeModels(), store)
    assert m["sections"]["unlabelled"] == 2 and any("labelled per build" in w for w in m["warnings"])
    assert len(Corpus(tmp_path / "index").course) == 5
    m = rebuild(tmp_path, files, FakeModels(), store)
    assert m["sections"]["unlabelled"] == 0


def test_running_out_of_allowance_while_labelling_keeps_the_labels_already_made(tmp_path, course_files):
    files, _ = course_files
    store = MemoryStore()
    m = rebuild(tmp_path, files, FakeModels(quota_after=2), store)
    assert m["sections"]["unlabelled"] == 3 and any("allowance ran out" in w for w in m["warnings"])
    assert len(json.loads(store.data["labels"])) == 2
    models = FakeModels()
    m = rebuild(tmp_path, files, models, store)
    assert models.calls["generate"] == 3 and m["sections"]["unlabelled"] == 0


def test_laurier_pages_are_refetched_once_a_new_term_starts(tmp_path, course_files, built):
    files, _ = course_files
    _, _, store = built
    fetch = Fetcher()
    rebuild(tmp_path, files, FakeModels(), store, today=date(2026, 12, 31), fetch=fetch)
    assert fetch.fetched == []
    m = rebuild(tmp_path, files, FakeModels(), store, today=date(2027, 1, 2), fetch=fetch)
    assert fetch.fetched == LOOKUP + [EXAMS_URL, PAGES[1]["url"]] and all(p["fetched"] == "2027-01-02" for p in m["laurier"])


def test_a_failed_or_shrunken_refetch_keeps_the_previous_copy(tmp_path, course_files, built):
    files, _ = course_files
    _, _, store = built
    fetch = Fetcher()
    del fetch.html[EXAMS_URL]
    fetch.html[PAGES[1]["url"]] = "<html><body><main><h2>Penalties</h2><p>Zero.</p></main></body></html>"
    m = rebuild(tmp_path, files, FakeModels(), store, refresh_laurier=True, fetch=fetch)
    assert [p["fetched"] for p in m["laurier"]] == ["2026-11-20", "2026-11-20"]
    assert sum("couldn't be refreshed" in w for w in m["warnings"]) == 2
    assert "grade of zero on the work" in json.dumps(Corpus(tmp_path / "index").chunks)


def test_a_page_whose_url_changed_is_fetched_again(tmp_path, course_files, built):
    files, _ = course_files
    _, _, store = built
    moved = [PAGES[0], dict(PAGES[1], url="https://www.wlu.ca/policy-1-moved.html")]
    fetch = Fetcher({**Fetcher().html, "https://www.wlu.ca/policy-1-moved.html": Fetcher().html[PAGES[1]["url"]]})
    rebuild(tmp_path, files, FakeModels(), store, pages=moved, fetch=fetch)
    assert fetch.fetched == ["https://www.wlu.ca/policy-1-moved.html"]


def test_a_changed_embedding_model_reembeds_everything(tmp_path, course_files, built):
    files, _ = course_files
    _, _, store = built
    models = FakeModels()
    models.name = {**FakeModels.name, "embed": "another-model"}
    rebuild(tmp_path, files, models, store)
    assert models.calls["embed"] > 7 and models.calls["generate"] == 0


def test_the_index_is_checked_before_it_replaces_the_old_one(built):
    out, _, _ = built
    corpus = Corpus(out)
    sections = corpus.chunks
    vectors = corpus.course_vectors + corpus.laurier_vectors
    with pytest.raises(ValueError, match="vectors.bin has"):
        write_index(out, corpus.manifest, sections, [[0, "extra phrase"]], vectors)
    check_index(out)  # the previous index is untouched


def test_a_bundle_round_trips(built):
    out, _, _ = built
    manifest, sections, phrases, vectors = from_bundle(to_bundle(out))
    corpus = Corpus(out)
    assert sections == corpus.chunks and len(vectors) == len(sections) + len(phrases)
    assert from_bundle(json.dumps({"manifest": {"format": FORMAT + 1}})) is None
