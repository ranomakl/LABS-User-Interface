"""Versuchsplan des Labors (Excel-Vorlage) lesen und daraus die Parameter einer Routine vorbelegen
(Stufe 1 + 2 aus docs/konzept_excel_versuchsplan_10-11-2026.md im Backend-Repo).

Die Zuordnung Eintrag -> Parameter steht NICHT im Code, sondern in YAML-Dateien unter versuchsplan_vorlagen/
(eine Datei je Vorlage, darin je Routine ein Block).

Suche statt fester Zellen (Anmerkung des Labors, 10.12.2026): ein Wert wird ueber Blatt + Eintrag in Spalte A
gefunden und aus Spalte B derselben Zeile gelesen (`suche: [Blatt, Eintrag]`, siehe zeile_finden). Eine
eingefuegte oder verschobene Zeile aendert damit nichts mehr. Feste Zellen (`zelle: Blatt!B5`) gehen weiterhin.
Eine Vorlage wird daran erkannt, dass ihre Eintraege vorhanden sind (Abschnitt `erkennung`: Blatt -> Liste
von Eintraegen), nicht an einer Versionszelle - so bleibt die Vorlage der Bediener unveraendert.

Grundsaetze:
- Es wird NIE ein Lauf angelegt oder gestartet. Das Ergebnis belegt nur das Formular "Add run" vor; der
  Bediener prueft, aendert und drueckt selbst "Add" und spaeter "Submit Stage".
- Fehlt ein Wert in der Vorlage oder gibt es fuer einen Parameter keine Zuordnung, bleibt das Feld leer und
  wird als Hinweis gemeldet. Kein stiller Standardwert.
- Formelzellen liefern nur den von Excel zuletzt gespeicherten Wert (openpyxl data_only=True). Ist der leer,
  wurde die Datei nicht in Excel gespeichert -> Fehler mit Anleitung, keine halbe Vorbelegung.

Nur openpyxl und PyYAML, kein Flask: in tests/test_versuchsplan.py ohne App testbar.
"""
from __future__ import annotations

import datetime as _dt
import io
import re
from dataclasses import dataclass, field
from pathlib import Path

import openpyxl
import yaml
from openpyxl.utils import column_index_from_string

VORLAGEN_ORDNER = Path(__file__).parent / "versuchsplan_vorlagen"
_ZELLE = re.compile(r"^(?P<blatt>[^!]+)!(?P<zelle>[A-Z]{1,3}[0-9]{1,6})(?::(?P<bis>[A-Z]{1,3}[0-9]{1,6}))?$")


class VorlageFehler(Exception):
    """Datei ist keine bekannte Vorlage oder nicht auswertbar. Die Meldung ist fuer den Bediener gedacht."""


class EintragFehlt(VorlageFehler):
    """Der gesuchte Eintrag steht nicht (oder mehrfach) in der Suchspalte des Blatts."""


def _norm(text) -> str:
    """Vergleichsform eines Eintrags: Gross/Klein egal, Leerzeichen am Rand und doppelte Leerzeichen egal."""
    return " ".join(_als_text(text).split()).lower()


def beschriftungen(ws, spalte: str = "A") -> dict:
    """{Vergleichsform: [(Zeilennummer, Text), ...]} aller belegten Zellen einer Spalte."""
    nummer = column_index_from_string(spalte)
    index = {}
    for zeile, (wert,) in enumerate(ws.iter_rows(min_col=nummer, max_col=nummer, values_only=True), start=1):
        if wert is None or _norm(wert) == "":
            continue
        index.setdefault(_norm(wert), []).append((zeile, _als_text(wert)))
    return index


def zeile_finden(ws, eintrag, spalte: str = "A", index: dict = None) -> int:
    """Zeilennummer des Eintrags in der Suchspalte (Standard A) des Blatts ws.
    Erst der ganze Eintrag (Vergleich wie _norm); gibt es den nicht, genau EINE Zelle, die mit dem Eintrag
    beginnt (z.B. 'n-butanoic acid' fuer 'n-butanoic acid (MW: 88.1 ...)'). Kein Treffer oder mehrere Treffer
    -> EintragFehlt mit den Fundstellen; es wird nie geraten."""
    if index is None:
        index = beschriftungen(ws, spalte)
    gesucht = _norm(eintrag)
    treffer = index.get(gesucht) or [t for form, liste in index.items() if form.startswith(gesucht) for t in liste]
    if len(treffer) == 1:
        return treffer[0][0]
    if not treffer:
        raise EintragFehlt(f"Eintrag {str(eintrag)!r} steht nicht in Spalte {spalte} des Blatts '{ws.title}'")
    raise EintragFehlt(f"Eintrag {str(eintrag)!r} steht mehrfach in Spalte {spalte} des Blatts '{ws.title}' (Zeilen "
                       f"{', '.join(str(z) for z, _ in sorted(treffer))}) - genauer angeben oder feste Zelle verwenden")


@dataclass
class Zeile:
    """Eine Zeile der Anzeige: was aus welcher Zelle fuer welchen Parameter gelesen wurde."""
    parameter: str
    zelle: str
    bezeichnung: str
    roh: str
    wert: str
    einheit: str
    hinweis: str = ""


@dataclass
class Ergebnis:
    routine: str
    vorlage: str
    dateiname: str
    werte: dict = field(default_factory=dict)      # Parametername -> Text fuer das Formular (nur belegte)
    zeilen: list = field(default_factory=list)     # Zeile je Parameter der Zuordnung, auch leere
    hinweise: list = field(default_factory=list)   # Warnungen (Einheit, nur_wenn, Pruefungen)
    offen: list = field(default_factory=list)      # Parameter der Routine ohne Wert -> von Hand eintragen


def _zelle_parsen(ref: str):
    m = _ZELLE.match(str(ref).strip())
    if not m:
        raise VorlageFehler(f"Zuordnungsdatei: '{ref}' ist keine Zellangabe der Form Blatt!B5 oder Blatt!A3:A17")
    return m.group("blatt"), m.group("zelle"), m.group("bis")


def _als_text(value, runden=None, ganzzahl=False) -> str:
    """Zellwert -> Text fuer das Formular. Zahlen ohne nachlaufende Nullen, Datum als JJJJ-MM-TT."""
    if value is None:
        return ""
    if isinstance(value, bool):
        return "1" if value else "0"
    if isinstance(value, _dt.datetime):
        return value.date().isoformat()
    if isinstance(value, _dt.date):
        return value.isoformat()
    if isinstance(value, (int, float)):
        if ganzzahl:
            return str(int(round(value)))
        if runden is not None:
            value = round(float(value), int(runden))
        text = f"{float(value):.10g}"
        return text
    return str(value).strip()


class Versuchsplan:
    def __init__(self, wb_werte, wb_formeln, vorlage: dict, vorlagendatei: str, dateiname: str):
        self._werte = wb_werte
        self._formeln = wb_formeln
        self.vorlage = vorlage
        self.vorlagendatei = vorlagendatei
        self.dateiname = dateiname
        self._index = {}                               # (Blatt, Spalte) -> beschriftungen(), je Datei einmal

    # -- Laden -----------------------------------------------------------------------------------------

    @staticmethod
    def vorlagen(ordner: Path = VORLAGEN_ORDNER) -> list:
        """[(Dateiname, Inhalt)] aller Zuordnungsdateien, alphabetisch."""
        out = []
        for pfad in sorted(Path(ordner).glob("*.yml")):
            with open(pfad, encoding="utf-8") as handle:
                inhalt = yaml.safe_load(handle) or {}
            if "vorlage" not in inhalt or "erkennung" not in inhalt["vorlage"]:
                raise VorlageFehler(f"Zuordnungsdatei {pfad.name}: Abschnitt vorlage/erkennung fehlt")
            out.append((pfad.name, inhalt))
        if not out:
            raise VorlageFehler(f"Keine Zuordnungsdatei (*.yml) in {ordner}")
        return out

    @classmethod
    def laden(cls, datei, dateiname: str = "", ordner: Path = VORLAGEN_ORDNER) -> "Versuchsplan":
        """datei: Pfad oder Dateiobjekt (z.B. Flask FileStorage.stream). Erkennt die Vorlage an den
        Beschriftungen; passt keine, VorlageFehler mit den Abweichungen der aehnlichsten Vorlage."""
        if hasattr(datei, "read"):
            daten = datei.read()
        else:
            dateiname = dateiname or Path(datei).name
            with open(datei, "rb") as handle:
                daten = handle.read()
        try:
            wb_werte = openpyxl.load_workbook(io.BytesIO(daten), data_only=True, read_only=True)
            wb_formeln = openpyxl.load_workbook(io.BytesIO(daten), data_only=False, read_only=True)
        except Exception as exc:  # noqa: BLE001 - openpyxl wirft verschiedene Typen
            raise VorlageFehler(f"'{dateiname}' laesst sich nicht als Excel-Datei (.xlsx) lesen: {exc}") from exc
        plan = cls(wb_werte, wb_formeln, {}, "", dateiname)
        beste, beste_fehler = None, None
        for name, vorlage in cls.vorlagen(ordner):
            fehler = plan._erkennung_pruefen(vorlage["vorlage"]["erkennung"])
            if not fehler:
                plan.vorlage, plan.vorlagendatei = vorlage, name
                return plan
            if beste_fehler is None or len(fehler) < len(beste_fehler):
                beste, beste_fehler = name, fehler
        raise VorlageFehler(
            f"'{dateiname}' passt zu keiner bekannten Vorlage. Naechste Vorlage {beste}, dort stimmen nicht: "
            + "; ".join(beste_fehler[:6]) + (" ..." if len(beste_fehler) > 6 else "")
            + ". Vorlage unveraendert verwenden oder die Zuordnungsdatei anpassen.")

    def _erkennung_pruefen(self, erkennung: dict) -> list:
        fehler = []
        for ref, erwartet in erkennung.items():
            if isinstance(erwartet, (list, tuple)):        # Blatt: [Eintraege, die in Spalte A stehen muessen]
                for eintrag in erwartet:
                    try:
                        self.aufloesen([ref, eintrag])
                    except VorlageFehler as exc:
                        fehler.append(str(exc))
                continue
            try:
                gelesen = self._roh(ref, formel_pruefen=False)
            except VorlageFehler as exc:
                fehler.append(str(exc))
                continue
            if _als_text(gelesen).strip().lower() != str(erwartet).strip().lower():
                fehler.append(f"{ref} = {_als_text(gelesen)!r}, erwartet {str(erwartet)!r}")
        return fehler

    # -- Zellen lesen ----------------------------------------------------------------------------------

    def _blatt(self, blatt: str):
        if blatt not in self._werte.sheetnames:
            raise VorlageFehler(f"Blatt '{blatt}' fehlt in der Datei (vorhanden: {', '.join(self._werte.sheetnames)})")
        return self._werte[blatt]

    def aufloesen(self, ref, spalte: str = "B", suchspalte: str = "A") -> str:
        """Suche [Blatt, Eintrag] -> Zellangabe 'Blatt!<spalte><Zeile des Eintrags>'. Eine Zellangabe (Text)
        bleibt, wie sie ist."""
        if not isinstance(ref, (list, tuple)):
            return str(ref)
        if len(ref) != 2:
            raise VorlageFehler(f"Zuordnungsdatei: Suche {ref!r} muss [Blatt, Eintrag] sein")
        blatt, eintrag = str(ref[0]), ref[1]
        ws = self._blatt(blatt)
        if (blatt, suchspalte) not in self._index:
            self._index[(blatt, suchspalte)] = beschriftungen(ws, suchspalte)
        return f"{blatt}!{spalte}{zeile_finden(ws, eintrag, suchspalte, self._index[(blatt, suchspalte)])}"

    def _ziel(self, zu: dict) -> str:
        """Zellangabe eines Eintrags der Zuordnung: `suche: [Blatt, Eintrag]` (+ spalte, suchspalte) oder `zelle`."""
        if "suche" in zu:
            return self.aufloesen(zu["suche"], zu.get("spalte", "B"), zu.get("suchspalte", "A"))
        if "zelle" not in zu:
            raise VorlageFehler(f"Zuordnungsdatei: {zu!r} braucht suche: [Blatt, Eintrag] oder zelle: Blatt!B5")
        return str(zu["zelle"])

    def _roh(self, ref: str, formel_pruefen: bool = True):
        """Gespeicherter Wert einer Zelle. Bereich (A3:A17) -> Liste ohne leere Zellen."""
        blatt, zelle, bis = _zelle_parsen(ref)
        ws = self._blatt(blatt)
        if bis:
            return [c.value for row in ws[f"{zelle}:{bis}"] for c in row if c.value is not None]
        wert = ws[zelle].value
        if wert is None and formel_pruefen:
            formel = self._formeln[blatt][zelle].value
            if isinstance(formel, str) and formel.startswith("="):
                raise VorlageFehler(
                    f"Zelle {ref} enthaelt eine Formel ({formel[:40]}), aber keinen gespeicherten Wert. Die Datei in "
                    f"Excel oeffnen, speichern und erneut hochladen.")
        return wert

    def bezeichnung(self, ref: str) -> str:
        """Beschriftung links neben der Zelle (Spalte A derselben Zeile), fuer die Anzeige."""
        try:
            blatt, zelle, _ = _zelle_parsen(ref)
            zeile = re.sub(r"[A-Z]+", "", zelle)
            return _als_text(self._werte[blatt][f"A{zeile}"].value)
        except (VorlageFehler, KeyError):
            return ""

    # -- Routine vorbelegen ----------------------------------------------------------------------------

    def routinen(self) -> list:
        return list((self.vorlage.get("routinen") or {}).keys())

    def fuer_routine(self, routinenname: str, parameter: dict) -> Ergebnis:
        """parameter: {Parametername: Einheit} der Routine, wie im Frontend gespeichert (aus der Station).
        Liefert None-frei: fuer jeden Parameter der Routine entweder einen Wert oder einen Eintrag in `offen`."""
        block = (self.vorlage.get("routinen") or {}).get(routinenname)
        if block is None:
            raise VorlageFehler(
                f"Fuer die Routine '{routinenname}' gibt es in {self.vorlagendatei} keine Zuordnung. "
                f"Zugeordnet sind: {', '.join(self.routinen()) or 'keine'}.")
        ergebnis = Ergebnis(routine=routinenname, vorlage=self.vorlage["vorlage"].get("name", self.vorlagendatei),
                            dateiname=self.dateiname)
        for pruefung in (self.vorlage["vorlage"].get("pruefungen") or []) + (block.get("pruefungen") or []):
            try:
                ref = self._ziel(pruefung)
            except EintragFehlt as exc:
                ergebnis.hinweise.append(f"Pruefung nicht moeglich: {exc}. {pruefung.get('meldung', '')}".strip())
                continue
            gelesen = _als_text(self._roh(ref, formel_pruefen=False))
            if gelesen.strip().lower() != str(pruefung["erwartet"]).strip().lower():
                ergebnis.hinweise.append(
                    f"{self._anzeige(ref, pruefung)} = {gelesen!r}, erwartet {pruefung['erwartet']!r}: "
                    f"{pruefung.get('meldung', '')}".strip())
        nur_wenn = block.get("nur_wenn")
        if nur_wenn:
            try:
                ref = self._ziel(nur_wenn)
                gelesen = _als_text(self._roh(ref, formel_pruefen=False))
                if gelesen.strip().lower() != str(nur_wenn["wert"]).strip().lower():
                    ergebnis.hinweise.append(
                        f"Die Vorlage sagt {self._anzeige(ref, nur_wenn)} = {gelesen!r}; die Routine {routinenname} "
                        f"ist fuer {nur_wenn['wert']!r} gedacht. Routine pruefen.")
            except EintragFehlt as exc:
                ergebnis.hinweise.append(f"{exc} - ob die Routine {routinenname} zur Vorlage passt, ist nicht pruefbar.")
        zuordnungen = block.get("parameter") or {}
        for name, einheit in parameter.items():
            zu = zuordnungen.get(name)
            if zu is None:
                ergebnis.offen.append(name)
                ergebnis.zeilen.append(Zeile(name, "-", "", "", "", einheit or "",
                                             "steht nicht in der Vorlage - von Hand eintragen"))
                continue
            if zu.get("einheit_routine") not in (None, "") and (einheit or "") != zu["einheit_routine"]:
                ergebnis.hinweise.append(
                    f"{name}: die Station meldet die Einheit {einheit!r}, die Zuordnung rechnet mit "
                    f"{zu['einheit_routine']!r} - Faktor pruefen.")
            hinweis = zu.get("hinweis", "")
            try:
                zelle_text, roh_text, wert = self._parameter_lesen(zu)
            except EintragFehlt as exc:                # Eintrag umbenannt/geloescht: nur dieses Feld bleibt leer
                ergebnis.offen.append(name)
                ergebnis.zeilen.append(Zeile(name, "-", "", "", "", einheit or zu.get("einheit_routine") or "",
                                             f"{exc} - von Hand eintragen"))
                continue
            if wert == "":
                ergebnis.offen.append(name)
                hinweis = (hinweis + " " if hinweis else "") + "Zelle leer - von Hand eintragen"
            else:
                ergebnis.werte[name] = wert
            ergebnis.zeilen.append(Zeile(name, zelle_text, self.bezeichnung(zelle_text.split(",")[0]) if "!" in zelle_text and ":" not in zelle_text else "",
                                         roh_text, wert, einheit or zu.get("einheit_routine") or "", hinweis.strip()))
        for name in zuordnungen:
            if name not in parameter:
                ergebnis.hinweise.append(
                    f"Die Zuordnung kennt den Parameter {name!r}, die Routine {routinenname} an der Station aber nicht "
                    f"(Routine im Frontend neu laden?).")
        return ergebnis

    @staticmethod
    def _anzeige(ref: str, zu: dict) -> str:
        """Zellangabe fuer Meldungen, bei einer Suche mit dem gesuchten Eintrag dahinter."""
        return f"{ref} ({zu['suche'][1]})" if "suche" in zu else ref

    def _parameter_lesen(self, zu: dict):
        """-> (Zellangabe fuer die Anzeige, Rohwert als Text, fertiger Wert als Text oder '')."""
        faktor = zu.get("faktor")
        runden, ganzzahl = zu.get("runden"), bool(zu.get("ganzzahl"))
        if "summe" in zu:                              # Liste aus Zellangaben und/oder Suchen [Blatt, Eintrag]
            refs = [self.aufloesen(ref, zu.get("spalte", "B"), zu.get("suchspalte", "A")) for ref in zu["summe"]]
            teile = [self._roh(ref) for ref in refs]
            zahlen = [float(t) for t in teile if t not in (None, "")]
            if not zahlen:
                return ", ".join(refs), "", ""
            summe = sum(zahlen)
            if faktor:
                summe *= float(faktor)
            return ", ".join(refs), " + ".join(_als_text(t, 4) for t in teile), _als_text(summe, runden, ganzzahl)
        if "zahlen" in zu:                             # alle Zahlen einer Spalte: "Blatt!A" (z.B. Zeitraster)
            blatt, _, spalte = str(zu["zahlen"]).partition("!")
            if not re.fullmatch(r"[A-Z]{1,3}", spalte):
                raise VorlageFehler(f"Zuordnungsdatei: zahlen: {zu['zahlen']!r} muss Blatt!Spalte sein (z.B. Exp_protocol!A)")
            nummer = column_index_from_string(spalte)
            werte = [w for (w,) in self._blatt(blatt).iter_rows(min_col=nummer, max_col=nummer, values_only=True)
                     if isinstance(w, (int, float)) and not isinstance(w, bool)]
            trenner = zu.get("trenner", ";")
            return (f"{blatt}!{spalte}:{spalte}", trenner.join(_als_text(w) for w in werte),
                    trenner.join(_als_text(w, runden, ganzzahl) for w in werte))
        if "zellen" in zu:
            werte = self._roh(zu["zellen"])
            trenner = zu.get("trenner", ";")
            return zu["zellen"], trenner.join(_als_text(w) for w in werte), trenner.join(_als_text(w, runden, ganzzahl) for w in werte)
        ref = self._ziel(zu)
        roh = self._roh(ref)
        if roh in (None, ""):
            return ref, "", ""
        if zu.get("text"):
            return ref, _als_text(roh), _als_text(roh)
        if faktor:
            try:
                roh_zahl = float(roh)
            except (TypeError, ValueError):
                raise VorlageFehler(f"Zelle {ref} = {roh!r} ist keine Zahl, soll aber mit {faktor} umgerechnet werden")
            return ref, _als_text(roh, 4), _als_text(roh_zahl * float(faktor), runden, ganzzahl)
        return ref, _als_text(roh, 4), _als_text(roh, runden, ganzzahl)
