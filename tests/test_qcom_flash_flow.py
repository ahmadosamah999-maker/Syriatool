"""Tests for the Qualcomm flash flow gate (pure Python, no Qt, no device)."""
import pytest

from sryatool.ui.qcom_flash_flow import QcomFlashFlow, QcomFlowError


class FakeQcom:
    def __init__(self, writing_enabled=True):
        self.writing_enabled = writing_enabled
        self.called_with = None

    def flash_rawprogram(self, xml, firmware_dir, labels, cb):
        self.called_with = (xml, firmware_dir, labels)
        return "FLASHED"


def _ready(tmp_path, **kw):
    xml = tmp_path / "rawprogram0.xml"
    xml.write_text("<data/>", encoding="utf-8")
    flow = QcomFlashFlow(
        engine=FakeQcom(), rawprogram_xml=str(xml), firmware_dir=str(tmp_path),
        confirmed_ownership=True, license_token="voucher", **kw)
    return flow


def test_ready_flow_runs_and_passes_args(tmp_path):
    flow = _ready(tmp_path, selected_labels=["boot", "system"])
    assert flow.ready_to_write() is True
    assert flow.run() == "FLASHED"
    assert flow.engine.called_with == (flow.rawprogram_xml, flow.firmware_dir, ["boot", "system"])


def test_missing_xml_blocks(tmp_path):
    flow = _ready(tmp_path)
    flow.set_rawprogram(None)
    assert flow.ready_to_write() is False
    assert any("rawprogram" in r for r in flow.blocking_reasons())


def test_nonexistent_dir_blocks(tmp_path):
    flow = _ready(tmp_path)
    flow.set_firmware_dir(str(tmp_path / "nope"))
    assert any("مجلد" in r for r in flow.blocking_reasons())


def test_read_only_blocks(tmp_path):
    flow = _ready(tmp_path)
    flow.engine.writing_enabled = False
    assert any("القراءة فقط" in r for r in flow.blocking_reasons())


def test_unconfirmed_and_no_token_block(tmp_path):
    flow = _ready(tmp_path)
    flow.confirmed_ownership = False
    flow.license_token = ""
    reasons = flow.blocking_reasons()
    assert any("ملك العميل" in r for r in reasons)
    assert any("الترخيص" in r for r in reasons)


def test_run_refuses_when_not_ready(tmp_path):
    flow = _ready(tmp_path)
    flow.license_token = ""
    with pytest.raises(QcomFlowError) as exc:
        flow.run()
    assert exc.value.reason == "not_ready"
    assert flow.engine.called_with is None  # engine never touched
