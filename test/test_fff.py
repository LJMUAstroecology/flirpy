import os
import re
import struct
import subprocess

import numpy as np
import pytest

from flirpy.io.fff import _FFF_RECORD_STRUCT, Fff, FffHeader, FffRecord  # noqa: I001
from flirpy.util.exiftool import Exiftool
from flirpy.util.raw import from_string_or_float


class TestFff:
    def setup_method(self):

        folder = os.path.dirname(os.path.abspath(__file__))
        self.test_data_fff = os.path.join(folder, "test_data", "frame_000000.fff")
        self.test_data_fff_le = os.path.join(folder, "test_data", "frame_000000_le.fff")
        self.test_data_meta = os.path.join(folder, "test_data", "frame_000000.txt")

        self.frame = Fff(self.test_data_fff)

    def test_read_image(self):
        image = self.frame.get_image()
        assert len(image.shape) == 2
        assert image.dtype == np.uint16

    def test_read_radiometric_image(self):
        image = self.frame.get_radiometric_image()
        assert len(image.shape) == 2
        assert image.dtype == np.float64

    def test_fff_gps(self):
        coord = self.frame.meta["gps"]
        assert len(coord) == 9

    def test_from_bytes(self):

        with open(self.test_data_fff, "rb") as infile:
            self.frame = Fff(infile.read())

            # Check GPS for sanity
            assert len(self.frame.meta["gps"]) == 9

    def test_camera_info_temperatures(self):
        et_meta = Exiftool.meta_from_file(self.test_data_meta)
        meta = self.frame.meta

        temp_field_map = {
            "Reflected Apparent Temperature": "Reflected Apparent Temperature",
            "Atmospheric Temperature": "Atmospheric Temperature",
            "IR Window Temperature": "IR Window Temperature",
            "CameraTemperatureRangeMax": "Camera Temperature Range Max",
            "CameraTemperatureRangeMin": "Camera Temperature Range Min",
            "CameraTemperatureMaxClip": "Camera Temperature Max Clip",
            "CameraTemperatureMinClip": "Camera Temperature Min Clip",
            "CameraTemperatureMaxWarn": "Camera Temperature Max Warn",
            "CameraTemperatureMinWarn": "Camera Temperature Min Warn",
            "CameraTemperatureMaxSaturated": "Camera Temperature Max Saturated",
            "CameraTemperatureMinSaturated": "Camera Temperature Min Saturated",
        }

        for fff_key, et_key in temp_field_map.items():
            expected = from_string_or_float(et_meta[et_key])
            assert meta[fff_key] == pytest.approx(expected, abs=1e-4)

    def test_camera_info_strings(self):
        et_meta = Exiftool.meta_from_file(self.test_data_meta)
        meta = self.frame.meta

        string_field_map = {
            "CameraModel": "Camera Model",
            "CameraPartNumber": "Camera Part Number",
            "CameraSerialNumber": "Camera Serial Number",
            "CameraSoftware": "Camera Software",
        }

        for fff_key, et_key in string_field_map.items():
            expected = et_meta[et_key].strip().encode("ascii")
            assert meta[fff_key].rstrip(b"\x00") == expected

        le_frame = Fff(self.test_data_fff_le)
        assert le_frame.meta["CameraSerialNumber"].rstrip(b"\x00") == b"62109905"
        assert le_frame.meta["CameraSoftware"].rstrip(b"\x00") == b"27.0.0"
        assert le_frame.meta["Reflected Apparent Temperature"] == pytest.approx(
            22.0, abs=1e-4
        )

    def test_relative_humidity_percentage_conversion(self):
        cam_record = next(r for r in self.frame.records if r.record_type == 0x20)
        rh_offset = cam_record.record_offset + 0x3C
        patched = bytearray(self.frame.data)

        for value in (0.30, 30.0):
            struct.pack_into("<f", patched, rh_offset, value)
            frame = Fff(bytes(patched))
            assert frame.meta["Relative Humidity"] == pytest.approx(0.30, abs=1e-5)


def _parse_exiftool_endian(output):
    """Parse endianness from exiftool -v3 output.

    Returns None if the exiftool version is too old to report endianness
    """
    m = re.search(r"BinaryData directory, (\d+) bytes, (\w+)-endian", output)
    if m is None:
        return None
    return m.group(2) == "Big"


def _parse_exiftool_record_count(output):
    m = re.search(r"FFF directory with (\d+) entries", output)
    assert m
    return int(m.group(1))


def _parse_exiftool_records(output):
    """Parse records from exiftool -v3 output.

    Lines like:
      | 0) FLIR Record 0x01, offset 0x0200, length 0xa0020
      | 3) FLIR Record 0x00 (empty)
    """
    records = []

    # Gnarly regex that does the job since exiftool doesn't output in
    # an easily parse-able format.
    for m in re.finditer(
        r"\|\s+(\d+)\)\s+FLIR Record (0x[0-9a-fA-F]+)"
        r"(?:,\s+offset (0x[0-9a-fA-F]+),\s+length (0x[0-9a-fA-F]+))?",
        output,
    ):
        rec_type = int(m.group(2), 16)
        rec_offset = int(m.group(3), 16) if m.group(3) else 0
        rec_length = int(m.group(4), 16) if m.group(4) else 0
        records.append((rec_type, rec_offset, rec_length))
    return records


def _run_exiftool(path):
    try:
        result = subprocess.run(
            ["exiftool", "-v3", path],
            capture_output=True,
            text=True,
            check=False,
        )
    except FileNotFoundError:
        pytest.skip("exiftool not available")
    if result.returncode != 0:
        pytest.skip("exiftool not available")
    return result.stdout


def _check_header_vs_exiftool(path):
    """Compare our FffHeader/FffRecord parsing against exiftool for a single file."""
    output = _run_exiftool(path)

    with open(path, "rb") as f:
        data = f.read()

    bigendian = FffHeader.detect_bigendian(data)
    et_endian = _parse_exiftool_endian(output)
    if et_endian is not None:
        assert bigendian == et_endian, "endian mismatch"

    header = FffHeader.from_buffer(data, bigendian=bigendian)
    assert header.record_count == _parse_exiftool_record_count(output), (
        "record count mismatch"
    )

    exiftool_records = _parse_exiftool_records(output)
    assert len(exiftool_records) == header.record_count

    for i in range(header.record_count):
        offset = header.record_dir_offset + i * _FFF_RECORD_STRUCT.size
        rec = FffRecord.from_buffer(data, offset, bigendian)
        et_type, et_offset, et_length = exiftool_records[i]

        assert rec.record_type == et_type, f"Record {i}: type mismatch"
        assert rec.record_offset == et_offset, f"Record {i}: offset mismatch"
        assert rec.record_length == et_length, f"Record {i}: length mismatch"


_TEST_DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "test_data")


class TestFffHeaderBigEndian:
    """Verify FffHeader/FffRecord parsing against exiftool (big-endian file)."""

    def test_header_vs_exiftool(self):
        _check_header_vs_exiftool(os.path.join(_TEST_DATA, "test.seq"))


class TestFffHeaderLittleEndian:
    """Verify FffHeader/FffRecord parsing against exiftool (little-endian file)."""

    def test_header_vs_exiftool(self):
        _check_header_vs_exiftool(os.path.join(_TEST_DATA, "frame_000000_le.fff"))
