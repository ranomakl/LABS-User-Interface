"""Stationsseite: Schalter "Dauerbetrieb" und Knoepfe "Glas A/B getauscht" (Messstand II, 21.12.2026).
Die Routen reichen den Befehl an das Backend der Station weiter; der Stationsstatus traegt den Stand der Glaeser.
Lauf: .venv/Scripts/python -m unittest tests.test_dauerbetrieb -v   (im Ordner LABS-User-Interface)"""
import json
import os
import sys
import unittest
from unittest import mock

import requests

sys.path.append(os.path.join(os.path.dirname(__file__), ".."))

from app import create_app, db  # noqa: E402
from app.experiments.models import ExperimentalStation  # noqa: E402
from app.monitoring import views  # noqa: E402

app = create_app(environment="testing")


class Antwort:
    def __init__(self, daten, status=200):
        self.status_code = status
        self.text = daten if isinstance(daten, str) else json.dumps(daten)
        self.content = self.text.encode()


UEBERSICHT = {"status": "Busy", "running_experiment_name": "v-1", "total_experiments_queued": 3,
              "current_run_number": 2, "step_mode": False, "finished_runs": 1, "next_experiment_name": "v-3",
              "teilschritt": None,
              "auffangglaeser": {"A": "voll", "B": "frisch", "naechstes": "B", "aktiv": None, "wartet": None}}


class DauerbetriebTests(unittest.TestCase):
    def setUp(self):
        self.client = app.test_client()
        self.app_ctx = app.app_context()
        self.app_ctx.push()
        db.create_all()
        self.station = ExperimentalStation(name="Messstand II", address="127.0.0.1:11123", api_key="x", location="Labor")
        self.station.save()

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        self.app_ctx.pop()

    def test_status_traegt_glaeser_und_schrittmodus(self):
        with mock.patch.object(views.requests, "post", return_value=Antwort(UEBERSICHT)):
            status = self.client.get(f"/api/monitoring/station_status/{self.station.id}").get_json()
        self.assertEqual(status["auffangglaeser"]["A"], "voll")
        self.assertIs(status["step_mode"], False)

    def test_status_ohne_glaeser_und_offline(self):
        ohne = {k: v for k, v in UEBERSICHT.items() if k != "auffangglaeser"}      # Messstand I, altes Backend
        with mock.patch.object(views.requests, "post", return_value=Antwort(ohne)):
            self.assertIsNone(self.client.get(f"/api/monitoring/station_status/{self.station.id}").get_json()["auffangglaeser"])
        with mock.patch.object(views.requests, "post", side_effect=requests.exceptions.ConnectionError("weg")):
            self.assertIsNone(self.client.get(f"/api/monitoring/station_status/{self.station.id}").get_json()["auffangglaeser"])

    def test_dauerbetrieb_an_und_aus(self):
        with mock.patch.object(views.requests, "post", return_value=Antwort({"step_mode": False})) as post:
            antwort = self.client.post(f"/api/monitoring/dauerbetrieb/{self.station.id}/1")
        self.assertEqual((antwort.status_code, antwort.get_json()), (200, {"step_mode": False}))
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11123/api/set_step_mode")
        self.assertEqual(post.call_args.kwargs["data"], {"step_mode": "false"})     # an = Schrittmodus aus
        with mock.patch.object(views.requests, "post", return_value=Antwort({"step_mode": True})) as post:
            self.client.post(f"/api/monitoring/dauerbetrieb/{self.station.id}/0")
        self.assertEqual(post.call_args.kwargs["data"], {"step_mode": "true"})

    def test_glas_getauscht(self):
        stand = {"A": "frisch", "B": "voll", "naechstes": "A", "aktiv": None, "wartet": None}
        with mock.patch.object(views.requests, "post", return_value=Antwort(stand)) as post:
            antwort = self.client.post(f"/api/monitoring/glas_getauscht/{self.station.id}/A")
        self.assertEqual(antwort.get_json(), stand)
        self.assertEqual(post.call_args.args[0], "http://127.0.0.1:11123/api/glas_getauscht")
        self.assertEqual(post.call_args.kwargs["data"], {"glas": '"A"'})
        self.assertEqual(self.client.post(f"/api/monitoring/glas_getauscht/{self.station.id}/C").status_code, 400)

    def test_fehler_des_backends_kommt_als_text_an(self):
        text = "Glas B wird gerade befuellt - erst nach dem Ende des Versuchs tauschen und bestaetigen."
        with mock.patch.object(views.requests, "post", return_value=Antwort(text, status=500)):
            antwort = self.client.post(f"/api/monitoring/glas_getauscht/{self.station.id}/B")
        self.assertEqual((antwort.status_code, antwort.get_json()["error"]), (502, text))
        with mock.patch.object(views.requests, "post", side_effect=requests.exceptions.ConnectionError("weg")):
            antwort = self.client.post(f"/api/monitoring/dauerbetrieb/{self.station.id}/1")
        self.assertEqual(antwort.status_code, 502)

    def test_nur_per_post(self):
        self.assertEqual(self.client.get(f"/api/monitoring/dauerbetrieb/{self.station.id}/1").status_code, 405)
        self.assertEqual(self.client.get(f"/api/monitoring/glas_getauscht/{self.station.id}/A").status_code, 405)


if __name__ == "__main__":
    unittest.main()
