"""17.12.2026: gekuerzte Excel-Vorlage fuer Messstand II (versuchsplan_vorlagen/kolbe_msii_v1.yml) - nur die Blaetter
Setup_parameter, Exp_postprocessing, Analytics; Strom unter "current". Anlass: Experiment_261312_Kolbe_MSII_Test_I_GES.xlsx
wurde beim Upload als "passt zu keiner bekannten Vorlage" abgelehnt."""
import io
import unittest

import openpyxl

from app.experiments import versuchsplan as vp
from app.experiments import versuchsplan_befuellen as vb
from tests.test_versuchsplan_befuellen import gesamt_lauf

# Felder seit dem Feedback vom 17.12.2026: einzelne Carbonsaeuren; vol_wasser, toleranz, pause_zugabe, max_voltage
# sind im Backend fest
GESAMT = {"versuch": "", "vol_c2": "mL", "vol_c3": "mL", "vol_nc4": "mL", "vol_nc5": "mL", "vol_nc6": "mL", "vol_nc7": "mL", "vol_nc8": "mL",
          "vol_leitsalz": "mL", "vol_naoh": "mL", "ziel_ph": "pH", "zielvolumen": "mL", "rate": "mL/min",
          "spuel_gasrate": "mL/min", "spuel_minuten": "min", "current": "A", "minutes": "min"}
# 22.12.2026: kein gc_messungen mehr - der microGC misst an Messstand II immer durchgehend
GERECHNET = {"vol_c2": "0", "vol_c3": "0", "vol_nc4": "0", "vol_nc5": "0", "vol_nc7": "0", "vol_nc8": "0", "vol_nc6": "6.247", "vol_leitsalz": "25", "vol_naoh": "10.4"}


def msii_vorlage(**aenderungen):
    wb = openpyxl.Workbook()
    setup = wb.active
    setup.title = "Setup_parameter"
    for zeile in [("Experiment number", 261312), ("Experiment date", None), ("one- or two-chamber", "One-Chamber"),
                  ("flow rate", 100, "[mL min^-1]"), ("Carboxylic acid(s)", "n-C6"),
                  ("Carboxylic acid ratio (molar)", 1), ("Carboxylic acid concentration", 0.5, "[mol L^-1]"),
                  ("Supporting electrolyte concentration", 0.25, "[mol L^-1]"), ("pH value", 7),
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
        self.assertEqual(e.werte, {**GERECHNET, "versuch": "261312", "ziel_ph": "7", "zielvolumen": "100", "rate": "100",
                                   "spuel_gasrate": "20", "spuel_minuten": "5", "current": "1.65", "minutes": "24.4"})
        self.assertEqual(e.offen, [])                         # alles kommt aus dem Plan
        self.assertEqual(e.hinweise, [])

    def test_ohne_gc(self):
        parameter = {k: v for k, v in GESAMT.items() if k != "versuch"}
        plan = vp.Versuchsplan.laden(msii_vorlage(), "x.xlsx")
        e = plan.fuer_routine("gesamtversuch_1k_ohne_gc", parameter)
        self.assertEqual(e.werte, {**GERECHNET, "ziel_ph": "7", "zielvolumen": "100", "rate": "100",
                                   "spuel_gasrate": "20", "spuel_minuten": "5", "current": "1.65", "minutes": "24.4"})
        self.assertEqual(e.offen, [])
        self.assertEqual(e.hinweise, [])

    def test_ansatz_neu(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(), "x.xlsx")
        e = plan.fuer_routine("ansatz_neu", {"vol_nc6": "mL", "vol_leitsalz": "mL", "vol_naoh": "mL", "ziel_ph": "pH",
                                             "zielvolumen": "mL"})
        self.assertEqual(e.werte, {"vol_nc6": "6.247", "vol_leitsalz": "25", "vol_naoh": "10.4", "ziel_ph": "7",
                                   "zielvolumen": "100"})

    # Zeilen der Testvorlage: B5 Saeuren, B6 Ratio, B7 Konzentration, B8 Leitsalz, B10 Pool volume
    SAEUREN = {k: "mL" for k in ("vol_c2", "vol_c3", "vol_nc4", "vol_nc5", "vol_nc6", "vol_nc7", "vol_nc8")}

    def test_mehrere_saeuren_nach_ratio(self):
        # Vorgabe 17.12.2026: Saeuren mit ; getrennt, Ratio darunter in derselben Reihenfolge.
        # Anteil x c x V / 1000 x Molmasse / Dichte: n-C4 1/4, n-C6 1/4, n-C8 2/4 von 0,5 mol/L in 100 mL
        plan = vp.Versuchsplan.laden(msii_vorlage(**{"Setup_parameter!B5": "n-C4; n-c6;n-C8",
                                                     "Setup_parameter!B6": "1; 1; 2"}), "x.xlsx")
        e = plan.fuer_routine("ansatz_neu", self.SAEUREN)
        self.assertEqual(e.werte, {"vol_c2": "0", "vol_c3": "0", "vol_nc5": "0", "vol_nc7": "0",
                                   "vol_nc4": "1.147",      # 0,25 x 0,5 x 0,1 x 88,1 / 0,96
                                   "vol_nc6": "1.562",      # 0,25 x 0,5 x 0,1 x 116,2 / 0,93
                                   "vol_nc8": "3.962"})     # 0,5  x 0,5 x 0,1 x 144,2 / 0,91
        zeile = {z.parameter: z for z in e.zeilen}
        self.assertIn("Anteil 0.5 x 0.5 mol/L x 100 mL x 144.2 g/mol / 0.91 g/mL", zeile["vol_nc8"].roh)
        self.assertIn("steht nicht im Plan", zeile["vol_c2"].roh)

    def test_ratio_mit_doppelpunkt_und_anderes_volumen(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(**{"Setup_parameter!B5": "C2;n-C8", "Setup_parameter!B6": "3:1",
                                                     "Setup_parameter!B10": 200}), "x.xlsx")
        e = plan.fuer_routine("ansatz_neu", {**self.SAEUREN, "vol_naoh": "mL", "vol_leitsalz": "mL"})
        self.assertEqual(e.werte["vol_c2"], "4.293")         # 0,75 x 0,5 x 0,2 x 60,1 / 1,05
        self.assertEqual(e.werte["vol_nc8"], "3.962")        # 0,25 x 0,5 x 0,2 x 144,2 / 0,91
        self.assertEqual((e.werte["vol_naoh"], e.werte["vol_leitsalz"]), ("20.8", "50"))   # 0,5 x 200 x 2 / 10 x 1,04

    def test_fehler_in_saeuren_oder_ratio_werden_gemeldet(self):
        for aenderung, text in (({"Setup_parameter!B5": "n-C6; C12"}, "'C12' ist nicht bekannt"),
                                ({"Setup_parameter!B5": "n-C4; n-C6"}, "je Saeure genau ein Wert"),
                                ({"Setup_parameter!B6": "1; 2"}, "je Saeure genau ein Wert"),
                                ({"Setup_parameter!B5": "n-C6; n-C6", "Setup_parameter!B6": "1;1"}, "doppelt"),
                                ({"Setup_parameter!B6": "viel"}, "aus Zahlen"),
                                ({"Setup_parameter!B6": 0}, "Summe > 0")):
            plan = vp.Versuchsplan.laden(msii_vorlage(**aenderung), "x.xlsx")
            with self.assertRaises(vp.VorlageFehler, msg=str(aenderung)) as fehler:
                plan.fuer_routine("ansatz_neu", self.SAEUREN)
            self.assertIn(text, str(fehler.exception))

    def test_leere_zelle_laesst_das_feld_offen(self):
        plan = vp.Versuchsplan.laden(msii_vorlage(**{"Setup_parameter!B8": None, "Setup_parameter!B5": None}), "x.xlsx")
        e = plan.fuer_routine("ansatz_neu", {"vol_nc6": "mL", "vol_leitsalz": "mL", "vol_naoh": "mL"})
        self.assertEqual(e.werte, {"vol_naoh": "10.4"})
        self.assertEqual(e.offen, ["vol_nc6", "vol_leitsalz"])

    def test_formel_rechnen_nur_rechnen(self):
        self.assertEqual(vp.formel_rechnen("c * V / (10 * 2)", {"c": 0.5, "V": 100}), 2.5)
        self.assertAlmostEqual(vp.formel_rechnen("c * V * 2 / 10 * 1.04", {"c": 0.5, "V": 100}), 10.4)
        for boese in ("__import__('os')", "c ** 2", "x * 2", "c.real", "1/0"):
            self.assertRaises(vp.VorlageFehler, vp.formel_rechnen, boese, {"c": 1})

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
