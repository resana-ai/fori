"""Exercise native release plans, immutable receipts and verified image joins."""

from __future__ import annotations

import copy
import json
import os
import runpy
import subprocess
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

FRONTENDS = {"manager", "apply"}


def pin(ch: str) -> str:
    return "sha256:" + ch * 64


def descriptors(arch: str, child: str, proof: str) -> list[dict]:
    return [
        {"platform": {"os": "linux", "architecture": arch}, "digest": pin(child)},
        {
            "platform": {"os": "unknown", "architecture": "unknown"},
            "digest": pin(proof),
            "annotations": {
                "vnd.docker.reference.type": "attestation-manifest",
                "vnd.docker.reference.digest": pin(child),
            },
        },
    ]


class NativeRelease(unittest.TestCase):
    def setUp(self) -> None:
        config = json.loads(Path(".github/release.json").read_text())
        self.chart = config["chart"]
        self.frontends = FRONTENDS
        self.target = sorted(self.frontends)[0]
        self.enterContext(
            patch.dict(
                os.environ,
                {
                    "GITHUB_REPOSITORY": "resana-ai/" + self.chart,
                    "GITHUB_SHA": "a" * 40,
                    "GITHUB_REF": "refs/tags/v1.2.3",
                    "GITHUB_EVENT_NAME": "push",
                },
                clear=True,
            )
        )
        self.execute = self.enterContext(patch.object(subprocess, "run"))
        self.execute.side_effect = AssertionError("Unexpected external command")
        self.job = runpy.run_path(".github/scripts/release.py")["Release"](
            "v1.2.3", preview=False
        )
        self.image = self.job.image(self.target)
        base = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.parts = base / "parts"
        self.parts.mkdir()
        self.receipts = base / "receipts"
        self.receipts.mkdir()
        self.outputs = {}
        self.calls = []
        self.native_row = {}
        self.registry = {}
        self.sources = []
        children = []
        for arch, outer, child, proof in (("amd64", "1", "2", "3"), ("arm64", "4", "5", "6")):
            self.sources.append(self.image + "@" + pin(outer))
            values = descriptors(arch, child, proof)
            self.registry[pin(outer)] = {"manifests": values}
            self.registry[pin(proof)] = {
                "layers": [
                    {
                        "mediaType": "application/vnd.in-toto+json",
                        "annotations": {"in-toto.io/predicate-type": predicate},
                    }
                    for predicate in ("https://spdx.dev/Document", "https://slsa.dev/provenance/v1")
                ]
            }
            children.extend(copy.deepcopy(values))
            part = self.job.record(self.target, pin(outer)) | {"arch": arch}
            (self.parts / f"{self.target}-{arch}.json").write_text(json.dumps(part))
        self.registry[pin("7")] = {"manifests": list(reversed(children))}
        self.enterContext(
            patch.dict(
                self.job.plan.__globals__,
                capture=self.capture,
                output=self.outputs.__setitem__,
            )
        )

    def capture(self, *args, **kwargs):
        if args[:2] == ("git", "rev-parse"):
            return self.job.sha
        if args[:3] == ("docker", "buildx", "bake"):
            self.assertEqual(args[-1], "--print")
            if kwargs["env"]["NATIVE_BY_DIGEST"] == "true":
                self.assertEqual(args[-2], self.target)
                self.assertFalse(any(".tags=" in arg for arg in args))
                prefix = self.target + ".platform="
                platform = next(arg[len(prefix):] for arg in args if arg.startswith(prefix))
                output = self.target + ".output="
                exporter = next(arg[len(output):] for arg in args if arg.startswith(output))
                row = {
                    "labels": {
                        "org.opencontainers.image.source": self.job.source,
                        "org.opencontainers.image.revision": self.job.sha,
                        "org.opencontainers.image.version": self.job.version,
                    },
                    "platforms": [platform],
                    "dockerfile": "deploy/docker/next.Dockerfile",
                    "output": [exporter],
                    "attest": [{"type": "provenance", "mode": "max"}, "type=sbom"],
                    **self.native_row,
                }
                return json.dumps({"target": {self.target: row}})
            graph = {}
            for name in self.job.targets:
                engine = "next" if name in self.frontends else "python"
                graph[name] = {
                    "tags": [self.job.image(name) + ":1.2.3"],
                    "labels": {"org.opencontainers.image.source": self.job.source},
                    "platforms": ["linux/amd64", "linux/arm64"],
                    "dockerfile": f"deploy/docker/{engine}.Dockerfile",
                }
            return json.dumps({"target": graph})
        if args[:5] == ("docker", "buildx", "imagetools", "inspect", "--raw"):
            prefix, digest = args[5].split("@")
            self.assertEqual(prefix, self.image)
            return json.dumps(self.registry[digest])
        if args[:4] == ("docker", "buildx", "imagetools", "create"):
            self.calls.append(args)
            self.assertEqual(list(args[-2:]), self.sources)
            self.assertEqual(args[args.index("--tag") + 1], self.image + ":1.2.3")
            path = Path(args[args.index("--metadata-file") + 1])
            path.write_text(json.dumps({"containerimage.descriptor": {"digest": pin("7")}}))
            return ""
        raise AssertionError("Unexpected command shape")

    def publish(self):
        self.job.publish_image(self.target, self.receipts, self.parts)

    def test_each_native_build_uses_one_platform_and_no_tag(self):
        for arch, cpu, digest in (("amd64", "x86_64", pin("1")), ("arm64", "aarch64", pin("4"))):
            with self.subTest(architecture=arch), patch.object(
                os, "uname", return_value=SimpleNamespace(machine=cpu)
            ):

                def check_bake(args, **kwargs):
                    self.assertEqual(args[:3], ["docker", "buildx", "bake"])
                    self.assertFalse(any(".tags=" in arg for arg in args))
                    self.assertEqual(kwargs["env"]["NATIVE_BY_DIGEST"], "true")
                    self.assertIn(self.target + ".platform=linux/" + arch, args)
                    self.assertIn(
                        self.target + ".output=type=image,name=" + self.image
                        + ",push-by-digest=true,name-canonical=true,push=true",
                        args,
                    )
                    self.assertNotIn("--push", args)
                    self.assertIn("--provenance=mode=max", args)
                    self.assertIn("--sbom=true", args)
                    self.assertEqual(args[-1], self.target)
                    path = Path(args[args.index("--metadata-file") + 1])
                    path.write_text(json.dumps({self.target: {"containerimage.digest": digest}}))

                self.execute.side_effect = check_bake
                self.job.native(self.target, arch, self.receipts)
                self.assertEqual(self.outputs["reference"], self.image + "@" + digest)
                expected = self.parts / f"{self.target}-{arch}.json"
                self.assertEqual(
                    json.loads(expected.read_text()),
                    json.loads((self.receipts / expected.name).read_text()),
                )
        self.assertEqual(self.execute.call_count, 2)
        self.assertEqual(set(json.loads(self.outputs["next_targets"])), self.frontends)

    def test_reject_unexpected_exports_before_starting_a_build(self):
        for row in (
            {"tags": ["ghcr.io/resana-ai/product/web:latest"]},
            {"platforms": ["linux/arm64"]},
            {"output": ["type=image,push=true"]},
            {"output": [{"type": "image", "name": "ghcr.io/other/wrong"}]},
            {"attest": ["type=provenance,mode=max"]},
            {"attest": ["type=sbom,disabled=true", "type=provenance,mode=max"]},
        ):
            with self.subTest(row=row), patch.dict(self.native_row, row):
                with self.assertRaises(ValueError):
                    self.job.check_native_plan(self.target, "amd64")
        self.execute.assert_not_called()

    def test_wrong_architecture_fails_before_build(self):
        with patch.object(os, "uname", return_value=SimpleNamespace(machine="x86_64")):
            with self.assertRaisesRegex(ValueError, "native runner"):
                self.job.native(self.target, "arm64", self.receipts)
        self.execute.assert_not_called()

    def test_promote_only_the_merged_index_digest(self):
        self.publish()
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(self.outputs["digest"], pin("7"))
        self.assertEqual(self.outputs["image"], self.image)
        final = json.loads((self.receipts / f"{self.target}.json").read_text())
        self.assertEqual(final, self.job.record(self.target, pin("7")))

    def test_wrong_or_partial_receipts_stop_before_tagging(self):
        file = self.parts / f"{self.target}-arm64.json"
        source = json.loads(file.read_text())
        for invalid in (
            {"arch": "amd64"},
            {"repository": "ghcr.io/other/wrong"},
            {"version": "9.9.9"},
            {"revision": "b" * 40},
            {"preview": True},
            {"target": "api"},
            {"digest": "latest"},
            {"digest": pin("1")},
        ):
            with self.subTest(fields=sorted(invalid)):
                file.write_text(json.dumps(source | invalid))
                with self.assertRaises(ValueError):
                    self.publish()
        file.unlink()
        with self.assertRaisesRegex(ValueError, "exactly two"):
            self.publish()
        self.assertEqual(self.calls, [])
        self.assertNotIn("digest", self.outputs)

    def test_missing_either_attestation_stops_before_tagging(self):
        for idx in (0, 1):
            with self.subTest(layer=idx), patch.dict(self.registry[pin("6")]):
                self.registry[pin("6")]["layers"] = [self.registry[pin("6")]["layers"][idx]]
                with self.assertRaises(ValueError):
                    self.publish()
        self.assertEqual(self.calls, [])

    def test_dropped_or_swapped_attestation_does_not_produce_final_receipt(self):
        for duplicate in (False, True):
            with self.subTest(duplicate=duplicate), patch.dict(self.registry[pin("7")]):
                entries = copy.deepcopy(self.registry[pin("7")]["manifests"])
                if duplicate:
                    entries.append(copy.deepcopy(entries[-1]))
                else:
                    entries[0]["digest"] = pin("f")
                self.registry[pin("7")]["manifests"] = entries
                with self.assertRaises(ValueError):
                    self.publish()
        self.assertEqual(list(self.receipts.iterdir()), [])
        self.assertNotIn("digest", self.outputs)


if __name__ == "__main__":
    unittest.main()
