import base64
import json
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from unittest.mock import patch

import pytest


ROOT = Path(__file__).resolve().parents[1]


def _load_ocr(sent):
    class TencentCloudSDKException(Exception):
        pass

    class TableOCRRequest:
        def from_json_string(self, s):
            self.raw_json = s
            self.parsed = json.loads(s)

    class OcrClient:
        def __init__(self, credential, region, profile):
            pass

        def TableOCR(self, req):
            # run() reuses one request, so capture its values at each call.
            sent.append((req.raw_json, req.parsed))
            data = base64.b64encode(b"fake workbook").decode("ascii")
            return {"Response": {"Data": data}}

    modules = {}

    def module(name):
        if name not in modules:
            modules[name] = ModuleType(name)
            parent, _, child = name.rpartition(".")
            if parent:
                setattr(module(parent), child, modules[name])
        return modules[name]

    module("tencentcloud.common.credential").Credential = lambda sid, key: object()
    module("tencentcloud.common.profile.http_profile").HttpProfile = SimpleNamespace
    module("tencentcloud.common.profile.client_profile").ClientProfile = SimpleNamespace
    errors = module("tencentcloud.common.exception.tencent_cloud_sdk_exception")
    errors.TencentCloudSDKException = TencentCloudSDKException
    module("tencentcloud.ocr.v20181119.models").TableOCRRequest = TableOCRRequest
    module("tencentcloud.ocr.v20181119.ocr_client").OcrClient = OcrClient
    module("pandas").read_excel = lambda stream: SimpleNamespace(to_excel=lambda path: None)

    with patch.dict(sys.modules, modules), patch.object(sys, "path", [str(ROOT), *sys.path]):
        sys.modules.pop("run_table_ocr", None)
        import run_table_ocr

        return run_table_ocr


@pytest.mark.parametrize(
    "images",
    [
        pytest.param([("png", b"\x89PNG\x00\xff")], id="single"),
        pytest.param([("jpeg", b"\xff\xd8\xff"), ("png", b"\x00\xfb\xff\x01")], id="pair"),
        pytest.param([], id="empty"),
    ],
)
def test_image_requests(tmp_path, images):
    tmp_path = tmp_path.resolve()
    assert tmp_path != ROOT and ROOT not in tmp_path.parents
    sent = []
    ocr = _load_ocr(sent)
    files = []
    expected = []
    for index, (ext, data) in enumerate(images):
        path = tmp_path / f"image-{index}.{ext}"
        path.write_bytes(data)
        files.append(str(path))
        encoded = base64.b64encode(data).decode("ascii")
        expected.append({"ImageBase64": f"data:image/{ext};base64,{encoded}"})

    ocr.run("offline-id", "offline-key", files)

    assert len(sent) == len(images)
    for (raw_json, parsed), payload in zip(sent, expected):
        assert isinstance(raw_json, str)
        assert json.loads(raw_json) == parsed == payload
