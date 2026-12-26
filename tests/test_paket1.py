"""Paket-1-Regressionstests: ehrliche Schalter, Float-WAV, Tonart, Einstellungen.

Ausführen: python3 -m unittest discover -s tests
"""
import json
import os
import random
import struct
import sys
import tempfile
import unittest

import numpy as np

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from src import ohricut_kern as kern
from src import ohricut_logik as logik

SR = kern.SR


def wav_bytes(samples, audio_format=3, bits=32, channels=1, sr=SR, extensible=False, rf64=False):
    if audio_format == 3 and bits == 32:
        data = np.asarray(samples, dtype="<f4").tobytes()
    elif audio_format == 3 and bits == 64:
        data = np.asarray(samples, dtype="<f8").tobytes()
    else:
        data = np.asarray(samples, dtype="<i2").tobytes()
    block = channels * bits // 8
    if extensible:
        fmt = struct.pack("<HHIIHH", 0xFFFE, channels, sr, sr * block, block, bits)
        fmt += struct.pack("<HHI", 22, bits, 0x3)
        fmt += struct.pack("<H", audio_format) + bytes.fromhex("000000001000800000aa00389b71")
    else:
        fmt = struct.pack("<HHIIHH", audio_format, channels, sr, sr * block, block, bits)
    chunks = b"fmt " + struct.pack("<I", len(fmt)) + fmt
    if rf64:
        ds64 = struct.pack("<QQQ", 36 + len(data), len(data) // block, len(data)) + struct.pack("<I", 0)
        chunks = b"ds64" + struct.pack("<I", len(ds64)) + ds64 + chunks
        riff = b"RF64" + struct.pack("<I", 0xFFFFFFFF) + b"WAVE"
        return riff + chunks + b"data" + struct.pack("<I", 0xFFFFFFFF) + data
    body = b"WAVE" + chunks + b"data" + struct.pack("<I", len(data)) + data
    return b"RIFF" + struct.pack("<I", len(body)) + body


class FloatWavTest(unittest.TestCase):
    def lese(self, blob):
        with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as fh:
            fh.write(blob)
            pfad = fh.name
        try:
            return kern.read_wav_mono(pfad)
        finally:
            os.unlink(pfad)

    def test_float32(self):
        x, sr = self.lese(wav_bytes([0.0, 0.5, -0.5, 0.25] * 100))
        self.assertEqual(sr, SR)
        self.assertAlmostEqual(float(abs(x).max()), 0.5, places=5)

    def test_float64(self):
        x, _ = self.lese(wav_bytes([0.0, 0.25, -0.25] * 100, bits=64))
        self.assertAlmostEqual(float(abs(x).max()), 0.25, places=5)

    def test_float_extensible(self):
        x, _ = self.lese(wav_bytes([0.5, -0.5] * 100, extensible=True))
        self.assertAlmostEqual(float(abs(x).max()), 0.5, places=5)

    def test_float_rf64(self):
        x, _ = self.lese(wav_bytes([0.5, -0.5] * 100, rf64=True))
        self.assertAlmostEqual(float(abs(x).max()), 0.5, places=5)

    def test_pcm16_weiterhin(self):
        x, _ = self.lese(wav_bytes([0, 16384, -16384] * 100, audio_format=1, bits=16))
        self.assertAlmostEqual(float(abs(x).max()), 0.5, places=4)


class TonartTest(unittest.TestCase):
    def test_cache_eintraege_ohne_w(self):
        pools = {"MELODY": [{"tonart": "D Moll", "tonart_sicherheit": 90}], "VOICE": []}
        self.assertEqual(logik.ziel_tonart(pools), "D Moll")

    def test_index_ignoriert_dubletten_und_leere(self):
        index = [
            {"cat": "MELODY", "tonart": "D Moll", "tonart_sicherheit": 90, "dup_of": None, "leer": False},
            {"cat": "MELODY", "tonart": "C Dur", "tonart_sicherheit": 99, "dup_of": "s0001.wav", "leer": False},
            {"cat": "VOICE", "tonart": "C Dur", "tonart_sicherheit": 99, "dup_of": None, "leer": True},
            {"cat": "PERCUSSION", "tonart": "C Dur", "tonart_sicherheit": 99, "dup_of": None, "leer": False},
        ]
        self.assertEqual(logik.ziel_tonart_aus_index(index), "D Moll")


class EinstellungenTest(unittest.TestCase):
    def setUp(self):
        self.alt_pfad = logik.EINSTELLUNGEN_PFAD
        self.tmp = tempfile.TemporaryDirectory()
        logik.EINSTELLUNGEN_PFAD = os.path.join(self.tmp.name, "einstellungen.json")

    def tearDown(self):
        logik.EINSTELLUNGEN_PFAD = self.alt_pfad
        self.tmp.cleanup()
        logik.setze_ziel(grund=0, modus="Dur")

    def test_migration_alter_schalter(self):
        with open(logik.EINSTELLUNGEN_PFAD, "w", encoding="utf-8") as fh:
            json.dump({"uebergang_melodie": False, "uebergang_drums": False}, fh)
        e = logik.lade_einstellungen()
        self.assertFalse(e["voice_uebergang"])   # das tat der alte Schalter wirklich
        self.assertTrue(e["drum_fills"])         # Fills liefen immer
        self.assertNotIn("uebergang_melodie", e)

    def test_stimmung_bpm_takte_grundton_bleiben(self):
        e = logik.lade_einstellungen()
        e.update({"stimmung": "Minimal", "bpm": 90, "takte": 64, "grundton": 2, "modus": "Moll"})
        logik.speichere_einstellungen(e)
        neu = logik.lade_einstellungen()
        self.assertEqual((neu["stimmung"], neu["bpm"], neu["takte"]), ("Minimal", 90, 64))
        self.assertEqual(logik.ziel_string(), "D Moll")

    def test_ungueltige_werte_fallen_zurueck(self):
        with open(logik.EINSTELLUNGEN_PFAD, "w", encoding="utf-8") as fh:
            json.dump({"bpm": 9999, "stimmung": "Wild", "voice_variation": 99}, fh)
        e = logik.lade_einstellungen()
        self.assertEqual(e["bpm"], 125)
        self.assertEqual(e["stimmung"], "Entspannt")
        self.assertEqual(e["voice_variation"], 5)


def impuls_eintrag():
    x = np.zeros(2000, np.float32)
    x[0] = 0.8
    return {"x": x, "w": 1.0, "dauer": len(x) / SR, "leer": False,
            "anschlag": True, "tonart": None, "tonart_sicherheit": 0}


class SchalterTest(unittest.TestCase):
    def sequenz(self, einst):
        pools = {k: [] for k in kern.POOL_KATS}
        pools["SNARE_CLAP"] = [impuls_eintrag()]
        pools["VOICE"] = [dict(impuls_eintrag(), x=np.ones(int(0.6 * SR), np.float32) * 0.2,
                               dauer=0.6, anschlag=False)]
        basis = {"drum_modus": "straight", "sidechain": "mid", "bass_synth": False,
                 "voice_variation": 0, "melodie_variation": 0}
        basis.update(einst)
        logik.setze_ziel(grund=0, modus="Dur")
        return logik._sequenz(pools, random.Random(7), basis, 8, 125, "Energetisch",
                              {"transposition": False, "bass_verlauf": True})

    def schritte(self, mix, takt):
        step = int((60 / 125 / 4) * SR)
        return [p for p in range(16)
                if np.max(np.abs(mix[max(0, (takt * 16 + p) * step - 10):
                                     (takt * 16 + p) * step + 100])) > 0.01]

    def test_drum_fills_schalter_wirkt(self):
        mit = self.schritte(self.sequenz({"drum_fills": True, "voice_uebergang": False}), 3)
        ohne = self.schritte(self.sequenz({"drum_fills": False, "voice_uebergang": False}), 3)
        self.assertNotIn(12, mit)    # Fill-Takt: Schritt 12 gehört dem fehlenden Fill-Sample
        self.assertIn(12, ohne)      # ohne Fills spielt die normale Snare dort

    def test_voice_uebergang_schalter_wirkt(self):
        an = self.sequenz({"drum_fills": True, "voice_uebergang": True})
        aus = self.sequenz({"drum_fills": True, "voice_uebergang": False})
        self.assertFalse(np.array_equal(an, aus))


class AuswahlFehlerTest(unittest.TestCase):
    def test_unbrauchbares_sample_meldet_sich(self):
        alt = (logik.POOL_DIR, logik.CACHE_PFAD, logik.AUSWAHL_PFAD)
        with tempfile.TemporaryDirectory() as td:
            logik.POOL_DIR = os.path.join(td, "POOL")
            logik.CACHE_PFAD = os.path.join(logik.POOL_DIR, "pool_cache.json")
            logik.AUSWAHL_PFAD = os.path.join(td, "auswahl.json")
            try:
                logik.init_pool_struktur()
                # geschlossene Hat unter Mindestdauer: früher still übersprungen
                kern.write_wav(os.path.join(logik.POOL_DIR, "HIHAT", "kurz.wav"),
                               np.ones(int(0.04 * SR), np.float32) * 0.5, SR)
                auswahl = {k: [] for k in kern.POOL_KATS}
                auswahl["HIHAT"] = ["HIHAT/kurz.wav"]
                logik._schreibe_auswahl(auswahl)
                with self.assertRaises(ValueError):
                    logik.lade_auswahl_pools(125)
            finally:
                logik.POOL_DIR, logik.CACHE_PFAD, logik.AUSWAHL_PFAD = alt


if __name__ == "__main__":
    unittest.main()
