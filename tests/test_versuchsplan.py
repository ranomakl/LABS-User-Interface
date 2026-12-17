"""Versuchsplan-Leser (app/experiments/versuchsplan.py) ohne Flask und ohne Datenbank.
Lauf: .venv/Scripts/python -m unittest tests.test_versuchsplan -v   (im Ordner LABS-User-Interface)

Die Vorlage wird mit openpyxl nachgebaut (gleiche Beschriftungen und Zellen wie die Datei des Labors,
Werte statt Formeln). Liegt die echte Vorlage unter tests/data/*.xlsx, wird sie zusaetzlich geprueft."""
import copy
import glob
import io
import os
import sys
import unittest
from pathlib import Path

import openpyxl

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))
from app.experiments import versuchsplan as vp  # noqa: E402

HIER = Path(__file__).parent

# Zellen und Werte wie in Experiment_26174_flow_cell_opt_cond_max_1-chamber_rep_1.xlsx
SETUP = {
    "A1": "Experiment number", "B1": 26174,
    "A2": "Experiment date",
    "A9": "one- or two-chamber", "B9": "One-Chamber",
    "A18": "flow rate", "B18": 100, "C18": "[mL min^-1]",
    "A23": "Carboxylic acid concentration", "B23": 1.5,
    "A26": "pH value", "B26": 9.5,
    "A27": "Pool volume", "B27": 100,
    "A29": "Measurement mode (potentiostatic / galvanostatic)", "B29": "galvanostatic",
    "A30": "voltage/current", "B30": 550, "C30": "[mA]",
    "A33": "Duration (regarding z = 1 & galvanostatic)", "B33": 219.2840909090909,
}
PREP = {
    "A5": "Water (part 1)", "B5": 50,
    "A6": "n-butanoic acid (MW: 88.1 g mol^-1; Density: 0.96 g mL^-1)", "B6": 3.4414062500000004,
    "A7": "n-Hexanoic acid (MW: 116.2 g mol^-1; Density: 0.93 g mL^-1)", "B7": 12.494623655913978,
    "A8": "n-Octanoic acid (MW: 144.2 g mol^-1; Density: 0.91 g mL^-1)", "B8": 1.9807692307692308,
    "A12": " + NaOH (10 M)",            # B12 leer: Handeintrag
    "A17": " + supporting electrolyte Na2SO4 (MW: 142.04 g mol^-1)", "B17": 3.551,
    "A18": "final pH (Tolerance of +- 0.2)",
}
PROTOKOLL = {"A1": "cumul. Time [min]", "A2": "Before", "A18": "After Electrolysis", "A19": "After Acidification",
             "A20": "After Purging"}
for i, t in enumerate([0, 10, 20, 30, 40, 50, 60, 80, 100, 120, 140, 160, 180, 200, 219], start=3):
    PROTOKOLL[f"A{i}"] = t
ANALYTICS = {"A3": "microGC method", "B3": "MicroGC_standard_method_calibrated_0726",
             "A12": "N2 purging before electrolysis", "B12": 10}


def vorlage_bauen(zeile_einfuegen=None, **aenderungen) -> io.BytesIO:
    """Nachgebaute Vorlage als Datei im Speicher. aenderungen: {"Setup_parameter!B9": "Two-Chamber", ...}
    zeile_einfuegen: {Blatt: Zeilennummer} - dort wird (nach den aenderungen) eine leere Zeile eingefuegt."""
    wb = openpyxl.Workbook()
    wb.remove(wb.active)
    for name, zellen in (("Setup_parameter", SETUP), ("Exp_preparation", PREP), ("Exp_protocol", PROTOKOLL),
                         ("Exp_postprocessing", {}), ("Analytics", ANALYTICS)):
        ws = wb.create_sheet(name)
        for zelle, wert in zellen.items():
            ws[zelle] = wert
    for ref, wert in aenderungen.items():
        blatt, zelle = ref.split("!")
        wb[blatt][zelle] = wert
    for blatt, zeile in (zeile_einfuegen or {}).items():
        wb[blatt].insert_rows(zeile)
    puffer = io.BytesIO()
    wb.save(puffer)
    puffer.seek(0)
    return puffer


ROUTINEN = {
    "kolbe_elektrolyse_gc": {"versuch": "", "gc_messungen": "", "current": "A", "max_voltage": "V", "minutes": "min", "rate": "mL/min"},
    "ansatz": {"vol_leitsalz": "mL", "vol_wasser": "mL", "vol_carbonsaeure": "mL", "vol_naoh": "mL", "ziel_ph": "pH",
               "toleranz": "pH", "vol_gross": "mL", "vol_klein": "mL", "wartezeit_ph_messung": "s", "zielvolumen": "mL",
               "pause_zugabe": "s"},
    "ph_regelung": {"ziel_ph": "pH", "toleranz": "pH", "vol_gross": "mL", "vol_klein": "mL", "wartezeit_ph_messung": "s",
                    "startvolumen": "mL", "zielvolumen": "mL"},
    "kolbe_n2_spuelung": {"rate": "mL/min", "minutes": "min"},
}


class ErkennungTests(unittest.TestCase):
    def test_vorlage_wird_erkannt(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(), "Experiment_26174.xlsx")
        self.assertEqual(plan.vorlagendatei, "kolbe_flow_v1.yml")
        self.assertIn("ansatz", plan.routinen())
        self.assertIn("kolbe_elektrolyse_gc", plan.routinen())

    def test_fehlender_eintrag_wird_abgelehnt(self):
        datei = vorlage_bauen(**{"Setup_parameter!A27": "Reactor volume"})
        with self.assertRaises(vp.VorlageFehler) as ctx:
            vp.Versuchsplan.laden(datei, "x.xlsx")
        self.assertIn("Setup_parameter", str(ctx.exception))
        self.assertIn("Pool volume", str(ctx.exception))

    def test_erkennung_mit_fester_zelle_geht_weiter(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(), "x.xlsx")
        self.assertEqual(plan._erkennung_pruefen({"Setup_parameter!A27": "pool volume"}), [])
        self.assertEqual(len(plan._erkennung_pruefen({"Setup_parameter!A27": "flow rate"})), 1)


class SucheTests(unittest.TestCase):
    """Suche statt fester Zellen (10.12.2026): Blatt + Eintrag in Spalte A -> Wert aus Spalte B derselben Zeile."""

    def test_eingefuegte_zeilen_aendern_nichts(self):
        verschoben = vorlage_bauen(zeile_einfuegen={"Setup_parameter": 3, "Exp_preparation": 2, "Analytics": 1,
                                                    "Exp_protocol": 2})
        plan = vp.Versuchsplan.laden(verschoben, "x.xlsx")
        original = vp.Versuchsplan.laden(vorlage_bauen(), "x.xlsx")
        for routine in ("kolbe_elektrolyse_gc", "ansatz", "kolbe_n2_spuelung"):
            self.assertEqual(plan.fuer_routine(routine, ROUTINEN[routine]).werte,
                             original.fuer_routine(routine, ROUTINEN[routine]).werte, routine)
        zeile = {z.parameter: z for z in plan.fuer_routine("kolbe_elektrolyse_gc", ROUTINEN["kolbe_elektrolyse_gc"]).zeilen}
        self.assertEqual(zeile["rate"].zelle, "Setup_parameter!B19")        # gefunden, eine Zeile tiefer
        self.assertEqual(zeile["rate"].bezeichnung, "flow rate")

    def test_aufloesen(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(), "x.xlsx")
        self.assertEqual(plan.aufloesen(["Setup_parameter", "flow rate"]), "Setup_parameter!B18")
        self.assertEqual(plan.aufloesen(["Setup_parameter", "  FLOW   Rate "]), "Setup_parameter!B18")
        self.assertEqual(plan.aufloesen(["Setup_parameter", "flow rate"], spalte="C"), "Setup_parameter!C18")
        self.assertEqual(plan.aufloesen(["Exp_preparation", "n-butanoic acid"]), "Exp_preparation!B6")   # Anfang
        self.assertEqual(plan.aufloesen(["Exp_preparation", "+ NaOH (10 M)"]), "Exp_preparation!B12")  # Leerzeichen davor
        self.assertEqual(plan.aufloesen("Setup_parameter!B5"), "Setup_parameter!B5")                    # feste Zelle bleibt

    def test_ganzer_eintrag_geht_vor_anfang(self):
        datei = vorlage_bauen(**{"Setup_parameter!A40": "flow rate (old)", "Setup_parameter!B40": 1})
        self.assertEqual(vp.Versuchsplan.laden(datei, "x.xlsx").aufloesen(["Setup_parameter", "flow rate"]),
                         "Setup_parameter!B18")

    def test_eintrag_fehlt_oder_mehrfach(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Analytics!A21": "time point", "Analytics!A32": "time point"}), "x.xlsx")
        with self.assertRaises(vp.EintragFehlt) as ctx:
            plan.aufloesen(["Analytics", "time point"])
        self.assertIn("mehrfach", str(ctx.exception))
        self.assertIn("21, 32", str(ctx.exception))
        with self.assertRaises(vp.EintragFehlt) as ctx:
            plan.aufloesen(["Analytics", "gibt es nicht"])
        self.assertIn("steht nicht", str(ctx.exception))
        with self.assertRaises(vp.VorlageFehler):
            plan.aufloesen(["Kein_Blatt", "flow rate"])

    def test_fehlender_eintrag_laesst_nur_dieses_feld_leer(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(), "x.xlsx")
        plan.vorlage = copy.deepcopy(plan.vorlage)         # Zuordnung sucht einen Eintrag, den die Datei nicht hat
        plan.vorlage["routinen"]["kolbe_gc_messung"]["parameter"]["method"]["suche"] = ["Analytics", "microGC method (new)"]
        e = plan.fuer_routine("kolbe_gc_messung", {"method": "", "name": "", "tags": ""})
        self.assertEqual(e.werte, {"name": "26174"})
        self.assertEqual(e.offen, ["method", "tags"])
        zeile = {z.parameter: z for z in e.zeilen}
        self.assertIn("microGC method", zeile["method"].hinweis)
        self.assertIn("von Hand", zeile["method"].hinweis)

    def test_keine_excel_datei(self):
        with self.assertRaises(vp.VorlageFehler):
            vp.Versuchsplan.laden(io.BytesIO(b"kein excel"), "x.xlsx")

    def test_formel_ohne_gespeicherten_wert(self):
        wb = openpyxl.load_workbook(vorlage_bauen())
        wb["Setup_parameter"]["B33"] = "=(B23*B11/1000)*96485"      # Formel, kein Ergebnis gespeichert
        puffer = io.BytesIO()
        wb.save(puffer)
        puffer.seek(0)
        plan = vp.Versuchsplan.laden(puffer, "x.xlsx")
        with self.assertRaises(vp.VorlageFehler) as ctx:
            plan.fuer_routine("kolbe_elektrolyse_gc", ROUTINEN["kolbe_elektrolyse_gc"])
        self.assertIn("in Excel oeffnen", str(ctx.exception))


class KolbeTests(unittest.TestCase):
    def setUp(self):
        self.plan = vp.Versuchsplan.laden(vorlage_bauen(), "Experiment_26174.xlsx")

    def test_elektrolyse_gc(self):
        e = self.plan.fuer_routine("kolbe_elektrolyse_gc", ROUTINEN["kolbe_elektrolyse_gc"])
        self.assertEqual(e.werte, {"versuch": "26174", "rate": "100", "current": "0.55", "minutes": "219.3",
                                   "gc_messungen": "0;10;20;30;40;50;60;80;100;120;140;160;180;200;219"})
        self.assertEqual(e.offen, ["max_voltage"])
        self.assertEqual([h for h in e.hinweise if "Two-Chamber" in h], [])
        zeile = {z.parameter: z for z in e.zeilen}
        self.assertEqual(zeile["current"].roh, "550")
        self.assertEqual(zeile["current"].bezeichnung, "voltage/current")
        self.assertIn("von Hand", zeile["max_voltage"].hinweis)

    def test_zweikammer_warnung(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Setup_parameter!B9": "Two-Chamber"}), "x.xlsx")
        e = plan.fuer_routine("kolbe_elektrolyse_gc", ROUTINEN["kolbe_elektrolyse_gc"])
        self.assertTrue(any("Two-Chamber" in h and "One-Chamber" in h for h in e.hinweise), e.hinweise)

    def test_messmodus_pruefung(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Setup_parameter!B29": "potentiostatic"}), "x.xlsx")
        e = plan.fuer_routine("kolbe_n2_spuelung", ROUTINEN["kolbe_n2_spuelung"])
        self.assertTrue(any("galvanostatisch" in h for h in e.hinweise), e.hinweise)
        self.assertEqual(e.werte, {"rate": "100", "minutes": "10"})

    def test_einheit_der_station_anders_als_erwartet(self):
        e = self.plan.fuer_routine("kolbe_elektrolyse_gc", {**ROUTINEN["kolbe_elektrolyse_gc"], "current": "mA"})
        self.assertTrue(any("current" in h and "Faktor" in h for h in e.hinweise), e.hinweise)

    def test_routine_ohne_zuordnung(self):
        with self.assertRaises(vp.VorlageFehler) as ctx:
            self.plan.fuer_routine("test_pump1_flow", {"rate": "mL/min"})
        self.assertIn("keine Zuordnung", str(ctx.exception))

    def test_parameter_in_zuordnung_aber_nicht_an_der_station(self):
        e = self.plan.fuer_routine("kolbe_n2_spuelung", {"rate": "mL/min"})     # minutes fehlt an der Station
        self.assertTrue(any("minutes" in h and "neu laden" in h for h in e.hinweise), e.hinweise)


class AnsatzTests(unittest.TestCase):
    def setUp(self):
        self.plan = vp.Versuchsplan.laden(vorlage_bauen(), "Experiment_26174.xlsx")

    def test_ansatz(self):
        e = self.plan.fuer_routine("ansatz", ROUTINEN["ansatz"])
        self.assertEqual(e.werte, {"vol_wasser": "50", "vol_carbonsaeure": "17.92", "ziel_ph": "9.5", "zielvolumen": "100"})
        self.assertEqual(e.offen, ["vol_leitsalz", "vol_naoh", "toleranz", "vol_gross", "vol_klein",
                                   "wartezeit_ph_messung", "pause_zugabe"])
        zeile = {z.parameter: z for z in e.zeilen}
        self.assertEqual(zeile["vol_carbonsaeure"].roh, "3.4414 + 12.4946 + 1.9808")
        self.assertIn("Zelle leer", zeile["vol_naoh"].hinweis)
        self.assertIn("Port 6", zeile["vol_carbonsaeure"].hinweis)

    def test_naoh_eingetragen(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Exp_preparation!B12": 10}), "x.xlsx")
        e = plan.fuer_routine("ansatz", ROUTINEN["ansatz"])
        self.assertEqual(e.werte["vol_naoh"], "10")
        self.assertNotIn("vol_naoh", e.offen)

    def test_ph_regelung(self):
        e = self.plan.fuer_routine("ph_regelung", ROUTINEN["ph_regelung"])
        self.assertEqual(e.werte, {"ziel_ph": "9.5", "zielvolumen": "100"})
        self.assertEqual(len(e.offen), 5)


class GesamtversuchTests(unittest.TestCase):
    """15.12.2026: gesamtversuch_1k (Messstand II) - ein Plan belegt den ganzen Versuch vor."""
    PARAMETER = {"versuch": "", "vol_carbonsaeure": "mL", "vol_leitsalz": "mL", "vol_wasser": "mL", "vol_naoh": "mL",
                 "ziel_ph": "pH", "toleranz": "pH", "vol_gross": "mL", "vol_klein": "mL", "wartezeit_ph_messung": "s",
                 "zielvolumen": "mL", "pause_zugabe": "s", "rate": "mL/min", "spuel_gasrate": "mL/min",
                 "spuel_minuten": "min", "current": "A", "max_voltage": "V", "minutes": "min", "gc_messungen": "",
                 "vol_cyclohexan": "mL", "vol_wasser_1": "mL", "vol_wasser_2": "mL", "leeren_start": "min",
                 "leeren_cyclohexan": "min", "leeren_wasser_1": "min", "leeren_wasser_2": "min", "n2_minuten": "min"}

    def test_vorbelegung(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Exp_preparation!B12": 10}), "Experiment_26174.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k", self.PARAMETER)
        self.assertEqual(e.werte, {
            "versuch": "26174", "vol_wasser": "50", "vol_carbonsaeure": "17.92", "vol_naoh": "10", "ziel_ph": "9.5",
            "zielvolumen": "100", "rate": "100", "spuel_minuten": "10", "current": "0.55", "minutes": "219.3",
            "gc_messungen": "0;10;20;30;40;50;60;80;100;120;140;160;180;200;219"})
        self.assertEqual(set(e.offen), set(self.PARAMETER) - set(e.werte))
        self.assertEqual(e.hinweise, [], "alle Parameter der Zuordnung gibt es an der Routine, Einheiten stimmen")

    def test_zweikammer_plan_warnt(self):
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Setup_parameter!B9": "Two-Chamber"}), "x.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k", self.PARAMETER)
        self.assertTrue(any("Two-Chamber" in h for h in e.hinweise), e.hinweise)

    def test_ohne_gc(self):
        # 17.12.2026: gesamtversuch_1k_ohne_gc - dieselbe Vorbelegung ohne versuch und gc_messungen
        parameter = {k: v for k, v in self.PARAMETER.items() if k not in ("versuch", "gc_messungen")}
        plan = vp.Versuchsplan.laden(vorlage_bauen(**{"Exp_preparation!B12": 10}), "Experiment_26174.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k_ohne_gc", parameter)
        self.assertEqual(e.werte, {
            "vol_wasser": "50", "vol_carbonsaeure": "17.92", "vol_naoh": "10", "ziel_ph": "9.5",
            "zielvolumen": "100", "rate": "100", "spuel_minuten": "10", "current": "0.55", "minutes": "219.3"})
        self.assertEqual(e.hinweise, [])
        self.assertEqual(plan.vorlage["ausgabe"]["gesamtversuch_1k_ohne_gc"], plan.vorlage["ausgabe"]["gesamtversuch_1k"])


class EchteVorlageTests(unittest.TestCase):
    """Nur wenn eine echte Vorlage unter tests/data liegt (nicht im Repo)."""

    def test_echte_dateien(self):
        dateien = glob.glob(str(HIER / "data" / "*.xlsx"))
        if not dateien:
            self.skipTest("keine echte Vorlage unter tests/data")
        for pfad in dateien:
            plan = vp.Versuchsplan.laden(pfad)
            e = plan.fuer_routine("kolbe_elektrolyse_gc", ROUTINEN["kolbe_elektrolyse_gc"])
            self.assertIn("minutes", e.werte, pfad)
            e = plan.fuer_routine("ansatz", ROUTINEN["ansatz"])
            self.assertIn("vol_carbonsaeure", e.werte, pfad)


if __name__ == "__main__":
    unittest.main()
