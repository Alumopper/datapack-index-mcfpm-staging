from email import policy
from email.parser import BytesParser
import importlib.util
import io
import json
from pathlib import Path
import struct
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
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

def mni_fixture(jar_entry="example/Provider.class"):
    data, descriptor, payload = fixture()
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as jar:
        jar.writestr(jar_entry, b"class fixture")
    mni = buffer.getvalue()
    data.update(protocol="mcfpp-library/v2", mni="example-1.0.0-mni.jar", mni_sha256=review.digest(mni))
    model = json.loads(descriptor)
    model["artifacts"][0]["requires"] = [{"type": "jvm.plugin", "classifier": "mni"}]
    model["artifacts"].append(dict(type="jvm.plugin", classifier="mni", extension="jar", executable=True,
                                   size=len(mni), sha256=data["mni_sha256"]))
    descriptor = json.dumps(model).encode()
    data["descriptor_sha256"] = review.digest(descriptor)
    return data, descriptor, payload, mni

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

    def test_mni_submission_freezes_only_the_hashed_provider(self):
        data, descriptor, payload, mni = mni_fixture()
        event = dict(action="labeled", label={"name":"approved-library"},
                     issue=dict(title="[MCFPP library] fixture:example@1.0.0", state="open",
                                body="### Submission\n\n" + json.dumps(data)))
        self.assertEqual(review.submission(event, True), data)
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            review.stage(data, descriptor, payload, root, mni)
            self.assertEqual((root / "fixture/example/1.0.0" / data["mni"]).read_bytes(), mni)
        with self.assertRaisesRegex(ValueError, "MNI asset digest"):
            review.verify(data, descriptor, payload, mni + b"x")
        with self.assertRaisesRegex(ValueError, "compiler API classes"):
            review.verify(*mni_fixture("META-INF/versions/25/top/mcfpp/Api.class"))

    def test_publish_verified_assets_and_retry_without_replacing_files(self):
        remote = {}
        uploads = []
        connection = Mock()
        def request(method, path, body=None, headers=None):
            if method == "GET":
                self.assertTrue(path.startswith("/repository/releases/fixture/example/1.0.0/"))
                filename = path.rsplit("/", 1)[1]
                status, content = (200, remote[filename]) if filename in remote else (404, b"")
            else:
                self.assertEqual((method, path), ("POST", "/service/rest/v1/components?repository=releases"))
                message = BytesParser(policy=policy.default).parsebytes(
                    f"Content-Type: {headers['Content-Type']}\r\n\r\n".encode() + body)
                fields, files = {}, {}
                for part in message.iter_parts():
                    name = part.get_param("name", header="content-disposition")
                    if part.get_filename():
                        files[part.get_filename()] = part.get_payload(decode=True)
                    else:
                        fields[name] = part.get_payload(decode=True).decode()
                uploads.append((fields, files))
                remote.update(files)
                status, content = 204, b""
            connection.getresponse.return_value = SimpleNamespace(status=status, read=io.BytesIO(content).read)
        connection.request.side_effect = request
        data, descriptor, payload, mni = mni_fixture()
        with tempfile.TemporaryDirectory() as work, patch.object(review, "HTTPSConnection", return_value=connection):
            root = Path(work)
            review.stage(data, descriptor, payload, root, mni)
            args = data, root, "https://example.invalid/repository/releases/", "releases", "fixture", "fixture"
            self.assertEqual(review.publish(*args), "published and verified in Nexus")
            self.assertEqual(remote, {data["descriptor"]: descriptor, data["payload"]: payload, data["mni"]: mni,
                                      "example-1.0.0.pom": review.pom_bytes(data)})
            self.assertEqual(uploads[0][0]["maven2.asset2.classifier"], "mcfpp")
            self.assertEqual(uploads[0][0]["maven2.asset1.extension"], "mcfpkg")
            self.assertEqual(uploads[0][0]["maven2.asset4.classifier"], "mni")
            self.assertEqual(review.publish(*args), "already present with identical bytes")
            self.assertEqual(len(uploads), 1)
            del remote["example-1.0.0.pom"]
            self.assertEqual(review.publish(*args), "published and verified in Nexus")
            self.assertEqual(list(uploads[1][1]), ["example-1.0.0.pom"])
            remote[data["descriptor"]] = b"different"
            with self.assertRaisesRegex(ValueError, "Existing immutable Nexus artifact differs"):
                review.publish(*args)
            self.assertEqual(len(uploads), 2)

if __name__ == "__main__":
    unittest.main()
