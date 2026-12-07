import importlib.util
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
import zipfile

spec = importlib.util.spec_from_file_location("approve", Path(__file__).with_name("approve-mcfpp-library.py"))
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)

def fixture(internal_coordinate="fixture:example", extra=None):
    def text(value):
        body = value.encode()
        return struct.pack(">I", len(body)) + body
    manifest = b"".join(map(text, [internal_coordinate, "1.0.0", "mcfpp", "mcfpp.source/2", "mcfpp.runtime/1", "26.3"]))
    sections = struct.pack(">HHQI", 1, 1, len(manifest)+4, len(manifest)) + manifest
    sections += b"".join(struct.pack(">HHQ", i, 1, 0) for i in range(2, 13))
    binary = struct.pack(">8sIQI", b"MCFPLIB\0", 6, len(sections)+24, 12) + sections
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w") as archive:
        archive.writestr("bin.mclib", binary)
        archive.writestr("module.json", "{}")
        if extra:
            archive.writestr(extra, b"fixture")
    payload = raw.getvalue()
    data = dict(protocol="mcfpp-library/v1", coordinate="fixture:example", version="1.0.0",
                minecraft="26.3", classifier="mcfpp", license="MIT", repository="example/library",
                commit="f"*40, release_tag="v1.0.0", descriptor="example-1.0.0.mcfpkg",
                payload="example-1.0.0-mcfpp.zip", payload_sha256=review.digest(payload))
    model = dict(schema=1, packageId=data["coordinate"], version=data["version"], minecraft=data["minecraft"],
                 license=data["license"], artifacts=[dict(type="compiler.mcfpp.library", classifier="mcfpp",
                                                          size=len(payload), sha256=data["payload_sha256"])])
    descriptor = json.dumps(model).encode()
    data["descriptor_sha256"] = review.digest(descriptor)
    return data, descriptor, payload

class ApprovalTest(unittest.TestCase):
    def test_admin_event_and_form(self):
        data, _, _ = fixture()
        event = dict(action="labeled", label={"name":"approved-library"},
                     issue=dict(title="[MCFPP library] fixture:example@1.0.0", state="open",
                                body="### Submission\n\n" + json.dumps(data)))
        self.assertEqual(review.submission(event, True), data)
        with self.assertRaisesRegex(ValueError, "administrator"):
            review.submission(event, False)
        event["label"]["name"] = "approved-import"
        with self.assertRaisesRegex(ValueError, "approved-library"):
            review.submission(event, True)

    def test_rejects_changed_hash_relabelled_binary_and_unsafe_paths(self):
        data, desc, payload = fixture()
        with self.assertRaisesRegex(ValueError, "digest"):
            review.verify(data, desc, payload + b"x")
        with self.assertRaisesRegex(ValueError, "bin.mclib identity"):
            review.verify(*fixture("fixture:different"))
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            review.verify(*fixture(extra="datapack/a/data/../outside"))
        with self.assertRaisesRegex(ValueError, "Unsafe"):
            review.verify(*fixture(extra="provider.jar"))

    def test_stage_retries_without_overwriting_a_version(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            review.stage(*fixture(), root)
            review.stage(*fixture(), root)
            version = root/"fixture/example/1.0.0"
            self.assertEqual(len(list(version.iterdir())), 3)
            self.assertIn("<version>1.0.0</version>", (version.parent/"maven-metadata.xml").read_text())
            with self.assertRaisesRegex(ValueError, "immutable artifact differs"):
                review.stage(*fixture(extra="datapack/a/data/ns/function/different.mcfunction"), root)

if __name__ == "__main__":
    unittest.main()
