"""17.12.2026: gekuerzte Excel-Vorlage fuer Messstand II (versuchsplan_vorlagen/kolbe_msii_v1.yml) - nur die Blaetter
Setup_parameter, Exp_postprocessing, Analytics; Strom unter "current". Anlass: Experiment_261312_Kolbe_MSII_Test_I_GES.xlsx
wurde beim Upload als "passt zu keiner bekannten Vorlage" abgelehnt."""
import io
import unittest

import openpyxl

from app.experiments import versuchsplan as vp
from app.experiments import versuchsplan_befuellen as vb
from tests.test_versuchsplan_befuellen import gesamt_lauf

GESAMT = {"versuch": "", "vol_carbonsaeure": "mL", "vol_leitsalz": "mL", "vol_wasser": "mL", "vol_naoh": "mL",
          "ziel_ph": "pH", "toleranz": "pH", "zielvolumen": "mL", "pause_zugabe": "s", "rate": "mL/min",
          "spuel_gasrate": "mL/min", "spuel_minuten": "min", "current": "A", "max_voltage": "V", "minutes": "min",
          "gc_messungen": "Anzahl, 0 = durchgehend"}


def msii_vorlage(**aenderungen):
    wb = openpyxl.Workbook()
    setup = wb.active
    setup.title = "Setup_parameter"
    for zeile in [("Experiment number", 261312), ("Experiment date", None), ("one- or two-chamber", "One-Chamber"),
                  ("flow rate", 100, "[mL min^-1]"), ("Carboxylic acid concentration", 0.5), ("pH value", 7),
                  ("Pool volume", 100, "[mL]"), ("Measurement mode", "galvanostatic"), ("current", 1650, "[mA]"),
                  ("Duration (regarding z = 1 & galvanostatic)", 24.364898989898993, "[min]")]:
        setup.append(zeile)
    wb.create_sheet("Exp_postprocessing").append(("Date Postprocessing",))
    analytics = wb.create_sheet("Analytics")
    for zeile in [("microGC method", "MicroGC_standard_method_calibrated_0726"), ("max. flow rate", 20),
                  ("N2 purging before electrolysis", 5, "[min]")]:
        analytics.append(zeile)
    for ref, wert in aenderungen.items():
        blatt, zelle = ref.split("!")
        wb[blatt][zelle] = wert
    puffer = io.BytesIO()
    wb.save(puffer)
    puffer.seek(0)
    return puffer


class MsiiVorlageTests(unittest.TestCase):
    def test_wird_erkannt_und_belegt_vor(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(), "Experiment_261312_Kolbe_MSII_Test_I_GES.xlsx")
        self.assertEqual(plan.vorlagendatei, "kolbe_msii_v1.yml")
        e = plan.fuer_routine("gesamtversuch_1k", GESAMT)
        self.assertEqual(e.werte, {"versuch": "261312", "ziel_ph": "7", "zielvolumen": "100", "rate": "100",
                                   "spuel_minuten": "5", "current": "1.65", "minutes": "24.4"})
        self.assertEqual(e.offen, ["vol_carbonsaeure", "vol_leitsalz", "vol_wasser", "vol_naoh", "toleranz",
                                   "pause_zugabe", "spuel_gasrate", "max_voltage", "gc_messungen"])
        self.assertEqual(e.hinweise, [])

    def test_ohne_gc(self):
        parameter = {k: v for k, v in GESAMT.items() if k not in ("versuch", "gc_messungen")}
        plan = vp.Versuchsplan.laden(msii_vorlage(), "x.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k_ohne_gc", parameter)
        self.assertEqual(e.werte, {"ziel_ph": "7", "zielvolumen": "100", "rate": "100", "spuel_minuten": "5",
                                   "current": "1.65", "minutes": "24.4"})
        self.assertEqual(e.hinweise, [])

    def test_ansatz_neu(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(), "x.xlsx")
        e = plan.fuer_routine("ansatz_neu", {"vol_carbonsaeure": "mL", "ziel_ph": "pH", "zielvolumen": "mL"})
        self.assertEqual(e.werte, {"ziel_ph": "7", "zielvolumen": "100"})

    def test_zweikammer_plan_warnt(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(**{"Setup_parameter!B3": "Two-Chamber"}), "x.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k", GESAMT)
        self.assertTrue(any("Two-Chamber" in h for h in e.hinweise), e.hinweise)

    def test_download_traegt_das_datum_ein(self):
        daten = msii_vorlage().getvalue()
        plan = vp.Versuchsplan.laden(io.BytesIO(daten), "x.xlsx")
        lauf, values = gesamt_lauf()
        for routine in ("gesamtversuch_1k", "gesamtversuch_1k_ohne_gc"):
            ausgabe = plan.vorlage["ausgabe"][routine]
            ergebnis, protokoll = vb.befuellen(daten, routine, ausgabe, lauf, values)
            ws = openpyxl.load_workbook(io.BytesIO(ergebnis))["Setup_parameter"]
            self.assertIsNotNone(ws["B2"].value, protokoll)
