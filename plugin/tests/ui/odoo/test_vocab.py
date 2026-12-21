from oqa.ui import vocab


def test_defaults_and_workspace_override_extend_without_losing_the_defaults():
    vocab.configure(None)
    assert "保存して閉じる" in vocab.get("save_labels") and vocab.selector("favorite_delete").startswith(".fa-trash-o")
    vocab.configure({"save_labels": ["Speichern"], "archive_words": "archivieren", "favorite_delete": ".my-trash"})
    try:
        assert vocab.get("save_labels")[0] == "Speichern" and "Save" in vocab.get("save_labels")
        assert vocab.selector("favorite_delete").split(", ")[0] == ".my-trash" and ".fa-trash-o" in vocab.selector("favorite_delete")
        import re
        assert re.search(vocab.get("archive_words"), "Archivieren", re.I) and re.search(vocab.get("archive_words"), "アーカイブ")
    finally:
        vocab.configure(None)
