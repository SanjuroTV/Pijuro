"""What Raspberry Pi Imager is told about an image (`image/manifest`)."""
import hashlib
import json
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "image" / "manifest"
DETAILS = {"image_filename": "pijuro-1.0.img.xz", "extract_size": 30, "extract_sha256": "a" * 64, "image_download_size": 10,
           "image_download_sha256": hashlib.sha256(b"image").hexdigest(), "release_date": "2027-01-01"}


@pytest.fixture
def describe(tmp_path):
    def describe(*address):
        (tmp_path / "details.json").write_text(json.dumps(DETAILS))
        subprocess.run([sys.executable, str(SCRIPT), "1.0", str(tmp_path / "details.json"), str(tmp_path), *address], check=True)
        return json.loads((tmp_path / "pijuro-1.0.rpi-imager-manifest").read_text())["os_list"][0]
    return describe


def test_a_published_image_comes_from_its_release(describe):
    said = describe("https://media.example/v1.0")
    assert said["url"] == "https://media.example/v1.0/pijuro-1.0.img.xz"
    assert said["icon"].startswith("https://") and "file:" not in json.dumps(said)


def test_an_image_made_here_comes_from_its_folder(describe, tmp_path):
    said = describe()
    assert said["url"] == (tmp_path / "pijuro-1.0.img.xz").as_uri() and said["icon"].startswith("file:")


def test_the_checksum_is_one_that_sha256sum_reads(describe, tmp_path):
    describe()
    assert (tmp_path / "pijuro-1.0.sha256").read_text() == f"{DETAILS['image_download_sha256']}  pijuro-1.0.img.xz\n"
