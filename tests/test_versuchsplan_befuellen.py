"""Stufe 3: Messwerte in die Kopie der Vorlage schreiben (app/experiments/versuchsplan_befuellen.py), ohne Flask.
Lauf: .venv/Scripts/python -m unittest tests.test_versuchsplan_befuellen -v"""
import io
import os
import sys
import unittest

import openpyxl

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from app.experiments import versuchsplan as vp  # noqa: E402
from app.experiments import versuchsplan_befuellen as vb  # noqa: E402
from tests.test_versuchsplan import vorlage_bauen  # noqa: E402

T0 = 1_700_000_000.0


def kolbe_lauf(dauer_min=219, takt_s=10):
    """lauf.json + values.json eines Elektrolyse-Laufs: pH faellt linear von 9,5 auf 8,5, Spannung 4,0 V,
    Gaszaehler 0,5 mLn/s ab Start (Zaehler stand vorher bei 100), Temperatur 23,5."""
    n = int(dauer_min * 60 / takt_s) + 1
    ts = [T0 + i * takt_s for i in range(n)]
    values = {
        "liquiline": {
            "ph_ch1_value": [[t, 9.5 - (t - T0) / (dauer_min * 60)] for t in ts],
            "conductivity_value": [[t, 12.0] for t in ts],
            "temperature_value": [[t, 23.5] for t in ts],
            "ph_ch1_status": [[t, "Good"] for t in ts],
            "state": [[T0, "Busy"]],
        },
        "psu1": {"voltage": [[t, 4.0] for t in ts], "current": [[t, 0.55] for t in ts]},
        "mfc1": {"counter": [[t, 100.0 + 0.5 * (t - T0)] for t in ts], "flow": [[t, 30.0] for t in ts]},
    }
    lauf = {"experiment_id": "D-Elektrolyse-7", "experiment_type": "kolbe_elektrolyse_gc",
            "parameters": {"current": {"value": 0.55, "unit": "A"}, "minutes": {"value": dauer_min, "unit": "min"}},
            "starting_time": T0, "finishing_time": T0 + dauer_min * 60, "final_state": "Finished"}
    return lauf, values


def ausgabe_block(routine):
    plan = vp.Versuchsplan.laden(vorlage_bauen(), "x.xlsx")
    return plan.vorlage["ausgabe"][routine]


class KolbeBefuellenTests(unittest.TestCase):
    def setUp(self):
        self.vorlage = vorlage_bauen().getvalue()
        self.lauf, self.values = kolbe_lauf()
        self.bytes, self.protokoll = vb.befuellen(self.vorlage, "kolbe_elektrolyse_gc", ausgabe_block("kolbe_elektrolyse_gc"),
                                                  self.lauf, self.values)
        self.wb = openpyxl.load_workbook(io.BytesIO(self.bytes))
        self.ws = self.wb["Exp_protocol"]

    def test_zeitraster(self):
        # Zeile 3 = 0 min, Zeile 9 = 60 min, Zeile 17 = 219 min
        self.assertAlmostEqual(self.ws["C3"].value, 9.5, places=2)
        self.assertAlmostEqual(self.ws["C9"].value, 9.5 - 60 / 219, places=2)
        self.assertAlmostEqual(self.ws["C17"].value, 8.5, places=2)
        self.assertAlmostEqual(self.ws["B3"].value, 0.0, places=1)          # Gaszaehler Differenz zu t0
        self.assertAlmostEqual(self.ws["B9"].value, 0.5 * 3600, places=1)   # 60 min x 0,5 mLn/s
        self.assertEqual(self.ws["F9"].value, 4.0)
        self.assertEqual(self.ws["D9"].value, 12.0)
        self.assertEqual(self.ws["G9"].value, 23.5)
        self.assertIsNone(self.ws["E9"].value)                              # H2: keine Zuordnung
        self.assertEqual(self.ws["A9"].value, 60)                           # Zeitspalte unveraendert

    def test_ende_und_zellen(self):
        self.assertAlmostEqual(self.ws["C18"].value, 8.5, places=2)         # After Electrolysis: letzter Wert
        self.assertEqual(self.ws["F18"].value, 4.0)
        self.assertIn("D-Elektrolyse-7", str(self.ws["H3"].value))          # Vermerk
        import datetime
        self.assertEqual(self.wb["Setup_parameter"]["B2"].value.date() if hasattr(self.wb["Setup_parameter"]["B2"].value, "date")
                         else self.wb["Setup_parameter"]["B2"].value, datetime.date.fromtimestamp(T0))
        self.assertTrue(any("Exp_protocol: " in s and "Messwerte" in s for s in self.protokoll), self.protokoll)

    def test_formeln_und_eingaben_bleiben(self):
        self.assertEqual(self.wb["Setup_parameter"]["B1"].value, 26174)
        self.assertEqual(self.wb["Exp_preparation"]["B5"].value, 50)
        self.assertEqual(self.ws["A18"].value, "After Electrolysis")

    def test_kuerzerer_lauf_laesst_spaete_zeitpunkte_leer(self):
        lauf, values = kolbe_lauf(dauer_min=100)
        b, protokoll = vb.befuellen(self.vorlage, "kolbe_elektrolyse_gc", ausgabe_block("kolbe_elektrolyse_gc"), lauf, values)
        ws = openpyxl.load_workbook(io.BytesIO(b))["Exp_protocol"]
        self.assertIsNotNone(ws["C11"].value)        # 100 min
        self.assertIsNone(ws["C12"].value)           # 120 min: nach Laufende
        self.assertTrue(any("nach dem Laufende" in s for s in protokoll), protokoll)

    def test_original_unveraendert(self):
        self.assertNotEqual(self.bytes, self.vorlage)
        self.assertIsNone(openpyxl.load_workbook(io.BytesIO(self.vorlage))["Exp_protocol"]["C3"].value)


class AnsatzBefuellenTests(unittest.TestCase):
    def test_naoh_und_end_ph(self):
        values = {"pump1": {"dosed_ml": [[T0, 0.0], [T0 + 100, 18.0], [T0 + 500, 29.4]]},
                  "liquiline": {"ph_value": [[T0, 3.2], [T0 + 500, 9.45]]}}
        lauf = {"experiment_id": "D-Ansatz-3", "starting_time": T0, "finishing_time": T0 + 600,
                "parameters": {"vol_carbonsaeure": {"value": 17.92, "unit": "mL"}, "vol_leitsalz": {"value": 0, "unit": "mL"}}}
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "ansatz", ausgabe_block("ansatz"), lauf, values)
        wb = openpyxl.load_workbook(io.BytesIO(b))
        self.assertAlmostEqual(wb["Exp_preparation"]["B12"].value, 29.4 - 17.92, places=3)   # NaOH = dosiert - feste Zugaben
        self.assertEqual(wb["Exp_preparation"]["B18"].value, 9.45)
        self.assertTrue(any("B12" in s and "minus" in s for s in protokoll), protokoll)

    def test_fehlende_messwerte_bleiben_leer(self):
        lauf = {"experiment_id": "x", "starting_time": T0, "finishing_time": T0 + 10, "parameters": {}}
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "ph_regelung", ausgabe_block("ph_regelung"), lauf, {})
        wb = openpyxl.load_workbook(io.BytesIO(b))
        self.assertIsNone(wb["Exp_preparation"]["B18"].value)
        self.assertTrue(any("bleibt leer" in s for s in protokoll), protokoll)


class SucheBefuellenTests(unittest.TestCase):
    """Suche statt fester Zellen (10.12.2026): mit eingefuegten Zeilen landen die Werte beim selben Eintrag."""

    def test_kolbe_mit_eingefuegten_zeilen(self):
        vorlage = vorlage_bauen(zeile_einfuegen={"Exp_protocol": 2, "Setup_parameter": 1}).getvalue()
        lauf, values = kolbe_lauf()
        b, protokoll = vb.befuellen(vorlage, "kolbe_elektrolyse_gc", ausgabe_block("kolbe_elektrolyse_gc"), lauf, values)
        wb = openpyxl.load_workbook(io.BytesIO(b))
        ws = wb["Exp_protocol"]
        self.assertEqual(ws["A10"].value, 60)                               # 60 min steht jetzt in Zeile 10
        self.assertAlmostEqual(ws["C10"].value, 9.5 - 60 / 219, places=2)
        self.assertAlmostEqual(ws["C18"].value, 8.5, places=2)              # 219 min, Zeile 18 statt 17
        self.assertEqual(ws["A19"].value, "After Electrolysis")
        self.assertAlmostEqual(ws["C19"].value, 8.5, places=2)              # letzter Wert beim Eintrag, nicht in Zeile 18
        self.assertEqual(ws["F19"].value, 4.0)
        self.assertEqual(wb["Setup_parameter"]["A3"].value, "Experiment date")
        self.assertIsNotNone(wb["Setup_parameter"]["B3"].value)             # Datum beim Eintrag
        self.assertEqual(wb["Setup_parameter"]["B2"].value, 26174)             # Versuchsnummer nicht ueberschrieben

    def test_ansatz_mit_eingefuegter_zeile(self):
        values = {"pump1": {"dosed_ml": [[T0, 0.0], [T0 + 500, 29.4]]}, "liquiline": {"ph_value": [[T0 + 500, 9.45]]}}
        lauf = {"experiment_id": "D-Ansatz-3", "starting_time": T0, "finishing_time": T0 + 600,
                "parameters": {"vol_carbonsaeure": {"value": 17.92, "unit": "mL"}}}
        vorlage = vorlage_bauen(zeile_einfuegen={"Exp_preparation": 9}).getvalue()
        b, protokoll = vb.befuellen(vorlage, "ansatz", ausgabe_block("ansatz"), lauf, values)
        ws = openpyxl.load_workbook(io.BytesIO(b))["Exp_preparation"]
        self.assertAlmostEqual(ws["B13"].value, 29.4 - 17.92, places=3)     # "+ NaOH (10 M)" eine Zeile tiefer
        self.assertEqual(ws["B19"].value, 9.45)                             # "final pH ..."
        self.assertIsNone(ws["B12"].value)
        self.assertTrue(any("B13" in s and "NaOH" in s for s in protokoll), protokoll)

    def test_eintrag_fehlt_bleibt_leer_mit_meldung(self):
        lauf = {"experiment_id": "x", "starting_time": T0, "finishing_time": T0 + 10, "parameters": {}}
        ausgabe = {"zellen": {"end_ph": {"suche": ["Exp_preparation", "gibt es nicht"], "observable": "liquiline.ph_value"}}}
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "ph_regelung", ausgabe, lauf,
                                    {"liquiline": {"ph_value": [[T0, 9.0]]}})
        self.assertTrue(any("end_ph bleibt leer" in s and "gibt es nicht" in s for s in protokoll), protokoll)


def gesamt_lauf(ansatz_min=40, elektrolyse_min=219, post_min=30, takt_s=10):
    """Gesamtversuch an Messstand II: Ansatz (pH steigt auf 9,5; 29,4 mL dosiert), dann Elektrolyse (Netzteil an,
    pH faellt linear auf 8,5, Gaszaehler 0,5 mLn/s, vorher schon 300 mLn von der Spuelung), dann Post-Handling
    (Netzteil aus, dosed_ml beginnt mit dem Cyclohexan neu, pH irgendwo)."""
    t_el = T0 + ansatz_min * 60
    t_aus = t_el + elektrolyse_min * 60
    t_fertig = t_aus + post_min * 60
    ts = [T0 + i * takt_s for i in range(int((t_fertig - T0) / takt_s) + 1)]

    def ph(t):
        if t < t_el:
            return 3.0 + 6.5 * min(1.0, (t - T0) / (0.8 * ansatz_min * 60))
        if t <= t_aus:
            return 9.5 - (t - t_el) / (elektrolyse_min * 60)
        return 7.0
    values = {
        "liquiline": {"ph_value": [[t, ph(t)] for t in ts]},
        "psu1": {"current": [[t, 0.55] for t in ts if t_el <= t <= t_aus],
                 "voltage": [[t, 4.0] for t in ts if t_el <= t <= t_aus]},
        "mfc2": {"counter": [[t, 300.0 + 0.5 * max(0.0, min(t, t_aus) - t_el)] for t in ts]},
        "pump1": {"dosed_ml": [[T0, 0.0], [T0 + 600, 18.0], [T0 + 1500, 29.4], [t_aus + 300, 0.0], [t_aus + 400, 20.0]]},
    }
    lauf = {"experiment_id": "D-Gesamt-1", "experiment_type": "gesamtversuch_1k", "starting_time": T0,
            "finishing_time": t_fertig, "final_state": "Finished",
            "parameters": {"vol_carbonsaeure": {"value": 17.92, "unit": "mL"}, "vol_leitsalz": {"value": 0, "unit": "mL"},
                           "minutes": {"value": elektrolyse_min, "unit": "min"}}}
    return lauf, values


class GesamtversuchBefuellenTests(unittest.TestCase):
    """16.12.2026: Download fuer gesamtversuch_1k - das Zeitraster zaehlt ab 'Netzteil an', nicht ab Laufstart."""

    def befuellt(self, **kw):
        lauf, values = gesamt_lauf(**kw)
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "gesamtversuch_1k", ausgabe_block("gesamtversuch_1k"), lauf, values)
        return openpyxl.load_workbook(io.BytesIO(b)), protokoll

    def test_zeitraster_ab_elektrolysebeginn(self):
        wb, protokoll = self.befuellt()
        ws = wb["Exp_protocol"]
        self.assertAlmostEqual(ws["C3"].value, 9.5, places=2)                 # 0 min = Netzteil an, nicht Laufstart (pH 3)
        self.assertAlmostEqual(ws["C9"].value, 9.5 - 60 / 219, places=2)      # 60 min nach Netzteil an
        self.assertAlmostEqual(ws["C17"].value, 8.5, places=2)                # 219 min
        self.assertAlmostEqual(ws["B3"].value, 0.0, places=1)                 # Gas ab Netzteil an, ohne die Spuelung
        self.assertAlmostEqual(ws["B9"].value, 0.5 * 3600, places=1)
        self.assertEqual(ws["F9"].value, 4.0)
        self.assertIsNone(ws["D9"].value)                                     # Leitfaehigkeit: gibt es an Messstand II nicht
        self.assertTrue(any("Beginn 40.0 min nach dem Start" in s and "Dauer 219.0 min" in s for s in protokoll), protokoll)

    def test_ende_ist_das_elektrolyseende_nicht_das_laufende(self):
        wb, _ = self.befuellt()
        ws = wb["Exp_protocol"]
        self.assertAlmostEqual(ws["C18"].value, 8.5, places=2)                # After Electrolysis: nicht pH 7 vom Post-Handling
        self.assertEqual(ws["F18"].value, 4.0)

    def test_werte_vor_der_elektrolyse(self):
        wb, protokoll = self.befuellt()
        self.assertAlmostEqual(wb["Exp_preparation"]["B12"].value, 29.4 - 17.92, places=3)   # NaOH aus dem Ansatz,
        self.assertAlmostEqual(wb["Exp_preparation"]["B18"].value, 9.5, places=2)            # nicht das Cyclohexan danach
        self.assertAlmostEqual(wb["Exp_protocol"]["C2"].value, 9.5, places=2)                # "Before"
        self.assertIsNotNone(wb["Setup_parameter"]["B2"].value)
        self.assertIn("D-Gesamt-1", str(wb["Exp_protocol"]["H3"].value))

    def test_kuerzere_elektrolyse_laesst_spaete_zeitpunkte_leer(self):
        wb, protokoll = self.befuellt(elektrolyse_min=100)
        ws = wb["Exp_protocol"]
        self.assertIsNotNone(ws["C11"].value)                                 # 100 min
        self.assertIsNone(ws["C12"].value)                                    # 120 min: Netzteil schon aus, obwohl der Lauf weitergeht
        self.assertTrue(any("nach dem Laufende" in s for s in protokoll), protokoll)

    def test_lauf_ohne_elektrolyse(self):
        """Abbruch im Ansatz: Netzteil war nie an -> Raster und Vorher-Werte leer, mit Meldung; kein Absturz."""
        lauf, values = gesamt_lauf()
        values["psu1"] = {"current": [], "voltage": []}
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "gesamtversuch_1k", ausgabe_block("gesamtversuch_1k"), lauf, values)
        wb = openpyxl.load_workbook(io.BytesIO(b))
        self.assertIsNone(wb["Exp_protocol"]["C3"].value)
        self.assertIsNone(wb["Exp_preparation"]["B18"].value)
        self.assertTrue(any("Keine Elektrolyse im Lauf" in s for s in protokoll), protokoll)

    def test_routinen_ohne_nullpunkt_unveraendert(self):
        lauf, values = kolbe_lauf()
        b, _ = vb.befuellen(vorlage_bauen().getvalue(), "kolbe_elektrolyse_gc", ausgabe_block("kolbe_elektrolyse_gc"), lauf, values)
        ws = openpyxl.load_workbook(io.BytesIO(b))["Exp_protocol"]
        self.assertAlmostEqual(ws["C3"].value, 9.5, places=2)
        self.assertAlmostEqual(ws["C18"].value, 8.5, places=2)


class KumuliertesH2Tests(unittest.TestCase):
    """16.12.2026 (Angabe des Labors): kumuliertes H2 = Zaehler des Katholytgases (zweiter Bronkhorst, Annahme
    100 % H2), nur bei der Zwei-Kammer-Zelle und nur, wenn im Blatt Analytics 'H2 gas measurement' = Yes steht."""

    def lauf_2k(self):
        lauf, values = kolbe_lauf()
        values["mfc3"] = values["mfc1"]                                          # Anolytgas: 0,5 mLn/s
        values["mfc1"] = {"counter": [[t, 50.0 + 0.25 * (t - T0)] for t, _ in values["mfc3"]["counter"]]}  # Katholytgas
        return lauf, values

    def befuellt(self, h2):
        vorlage = vorlage_bauen(**{"Analytics!A15": "H2 gas measurement", "Analytics!B15": h2}).getvalue()
        b, protokoll = vb.befuellen(vorlage, "kolbe_elektrolyse_2k", ausgabe_block("kolbe_elektrolyse_2k"), *self.lauf_2k())
        return openpyxl.load_workbook(io.BytesIO(b))["Exp_protocol"], protokoll

    def test_h2_eingetragen_wenn_im_plan_yes(self):
        ws, protokoll = self.befuellt("Yes")
        self.assertAlmostEqual(ws["E3"].value, 0.0, places=1)
        self.assertAlmostEqual(ws["E9"].value, 0.25 * 3600, places=1)           # 60 min Katholytgas
        self.assertAlmostEqual(ws["B9"].value, 0.5 * 3600, places=1)            # Anolytgas unveraendert in Spalte B
        self.assertTrue(any("Spalte E wird befuellt" in s and "100 % H2" in s for s in protokoll), protokoll)

    def test_h2_leer_wenn_im_plan_no(self):
        ws, protokoll = self.befuellt("No")
        self.assertIsNone(ws["E9"].value)
        self.assertAlmostEqual(ws["B9"].value, 0.5 * 3600, places=1)
        self.assertTrue(any("Spalte E" in s and "bleibt leer" in s for s in protokoll), protokoll)

    def test_h2_leer_wenn_der_eintrag_im_plan_fehlt(self):
        b, protokoll = vb.befuellen(vorlage_bauen().getvalue(), "kolbe_elektrolyse_2k", ausgabe_block("kolbe_elektrolyse_2k"),
                                    *self.lauf_2k())
        self.assertIsNone(openpyxl.load_workbook(io.BytesIO(b))["Exp_protocol"]["E9"].value)
        self.assertTrue(any("Spalte E" in s and "bleibt leer" in s for s in protokoll), protokoll)

    def test_einkammer_hat_keine_h2_spalte(self):
        vorlage = vorlage_bauen(**{"Analytics!A15": "H2 gas measurement", "Analytics!B15": "Yes"}).getvalue()
        b, _ = vb.befuellen(vorlage, "kolbe_elektrolyse_gc", ausgabe_block("kolbe_elektrolyse_gc"), *kolbe_lauf())
        self.assertIsNone(openpyxl.load_workbook(io.BytesIO(b))["Exp_protocol"]["E9"].value)


class FehlerTests(unittest.TestCase):
    def test_ohne_startzeit(self):
        with self.assertRaises(vb.BefuellenFehler):
            vb.befuellen(vorlage_bauen().getvalue(), "ansatz", ausgabe_block("ansatz"), {"experiment_id": "x"}, {})

    def test_ohne_ausgabe_block(self):
        with self.assertRaises(vb.BefuellenFehler):
            vb.befuellen(vorlage_bauen().getvalue(), "zugabe", None, {"starting_time": T0}, {})

    def test_iso_startzeit(self):
        lauf = {"experiment_id": "x", "starting_time": "2026-11-18 10:00:00", "finishing_time": "2026-11-18 10:10:00", "parameters": {}}
        b, _ = vb.befuellen(vorlage_bauen().getvalue(), "ph_regelung", ausgabe_block("ph_regelung"), lauf,
                            {"liquiline": {"ph_value": [[1_800_000_000.0, 9.0]]}})
        self.assertEqual(openpyxl.load_workbook(io.BytesIO(b))["Exp_preparation"]["B18"].value, 9.0)


if __name__ == "__main__":
    unittest.main()
