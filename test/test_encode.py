import pytest

from flirpy.util.encode import Encoder16


class TestEncoder16:
    def test_custom_n_and_w(self):
        enc = Encoder16(n=16, w=256)
        assert enc.n == 16.0
        assert enc.w == 256.0
        assert len(enc.lut) == 256

        for d in range(256):
            assert enc.decode(enc.encode(d)) == pytest.approx(d + 0.5)
