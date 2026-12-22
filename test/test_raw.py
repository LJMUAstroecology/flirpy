import os

import numpy as np
import pytest

from flirpy.io.fff import Fff
from flirpy.util.exiftool import Exiftool
from flirpy.util.raw import from_string_or_float, raw2temp


class TestRaw2Temp:
    def setup_method(self):
        folder = os.path.dirname(os.path.abspath(__file__))
        self.test_data_fff = os.path.join(folder, "test_data", "frame_000000.fff")
        self.test_data_meta = os.path.join(folder, "test_data", "frame_000000.txt")
        self.frame = Fff(self.test_data_fff)

    def test_from_string_or_float(self):
        assert from_string_or_float(20.5) == pytest.approx(20.5)
        assert from_string_or_float(20) == pytest.approx(20.0)
        assert from_string_or_float(np.float32(22.0)) == pytest.approx(22.0)
        assert from_string_or_float("20.0 C") == pytest.approx(20.0)
        assert from_string_or_float(" 30.0 %\n") == pytest.approx(30.0)
        assert from_string_or_float("50.00 m") == pytest.approx(50.0)

    def test_raw2temp_matches_fff_and_exiftool_meta(self):
        et_meta = Exiftool.meta_from_file(self.test_data_meta)

        img_fff = self.frame.get_radiometric_image()
        img_et = raw2temp(self.frame.get_image(), et_meta)

        # Minor differences come only from ExifTool rounding printed floats
        assert np.allclose(img_fff, img_et, atol=0.05)

    def test_raw2temp_humidity_percent_vs_ratio(self):
        raw = self.frame.get_image()
        expected = self.frame.get_radiometric_image()

        for value in (0.30, 30.0, "30.0 %"):
            meta = dict(self.frame.meta)
            meta["Relative Humidity"] = value
            assert np.allclose(raw2temp(raw, meta), expected)
