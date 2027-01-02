"""The source code that's published beside an image (`image/sources`), from stand-ins for the archives."""
import hashlib
import importlib.machinery
import importlib.util
import json
import lzma
import tarfile
import urllib.error
from pathlib import Path

import pytest

SCRIPT = str(Path(__file__).resolve().parent.parent / "image" / "sources")
LOADER = importlib.machinery.SourceFileLoader("image_sources", SCRIPT)
NEW, OLD = b"the newest source" * 10, b"an older source" * 10


@pytest.fixture
def collect(tmp_path, monkeypatch):
    sources = importlib.util.module_from_spec(importlib.util.spec_from_loader("image_sources", LOADER))
    monkeypatch.setattr("sys.dont_write_bytecode", True)
    LOADER.exec_module(sources)
    entry = f"Package: film\nVersion: 1:2.0-1\nDirectory: pool/f\nChecksums-Sha256:\n {hashlib.sha256(NEW).hexdigest()} {len(NEW)} film_2.0.tar.xz\n"
    there = {
        "https://debian.example/dists/trixie/Sources.xz": lzma.compress(entry.encode()),
        "https://debian.example/pool/f/film_2.0.tar.xz": NEW,
        "https://history.example/mr/package/film/1.0-1/srcfiles?fileinfo=1": json.dumps(
            {"fileinfo": {hashlib.sha1(OLD).hexdigest(): [{"name": "film_1.0.tar.xz"}]}}).encode(),
        f"https://history.example/file/{hashlib.sha1(OLD).hexdigest()}": OLD,
    }

    def get(address, to=None):
        if address not in there:
            raise urllib.error.HTTPError(address, 404, "Not Found", None, None)
        return Path(to).write_bytes(there[address]) if to else there[address]

    monkeypatch.setattr(sources, "get", get)
    monkeypatch.setattr(sources, "LISTS", [("https://debian.example", "trixie/Sources.xz")])
    monkeypatch.setattr(sources, "HISTORY", "https://history.example")

    def collect(text, largest=10 ** 6):
        (tmp_path / "pijuro-1.0.sources").write_text(text)
        monkeypatch.setattr(sources, "LARGEST", largest)
        monkeypatch.setattr("sys.argv", ["sources", str(tmp_path / "pijuro-1.0.sources"), str(tmp_path)])
        sources.main()
        return {path.name: tarfile.open(path).getnames() for path in sorted(tmp_path.glob("*.tar"))}

    collect.there = there
    return collect


def test_it_gets_the_exact_versions(collect):
    said = collect("film 1:2.0-1\nfilm 1.0-1\npijuro 1.0\n")
    assert said == {"pijuro-1.0-sources-1.tar": ["pijuro-1.0-sources/film_1%3a2.0-1/film_2.0.tar.xz", "pijuro-1.0-sources/film_1.0-1/film_1.0.tar.xz"]}


def test_it_makes_parts_that_fit_a_release(collect):
    assert [len(names) for names in collect("film 1:2.0-1\nfilm 1.0-1\n", largest=2500).values()] == [1, 1]


def test_nothing_is_left_out_silently(collect):
    with pytest.raises(SystemExit, match="film 3.0-1"):
        collect("film 1:2.0-1\nfilm 3.0-1\n")
    collect.there["https://debian.example/pool/f/film_2.0.tar.xz"] = b"something else"
    with pytest.raises(SystemExit, match="isn't what the list says"):
        collect("film 1:2.0-1\n")
