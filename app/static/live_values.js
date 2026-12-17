// Zahlentabelle fuer die Monitoring-Detailseite: zeigt zu jedem Observable des laufenden
// Experiments den zuletzt empfangenen Wert als Zahl - Ergaenzung zu den Kurven aus plots.js
// (Anforderung aus LABS-Backend/docs/daheim_entwickeln_ohne_pi.md: "Zahlentabelle neben den
// Kurven auf der Monitoring-Seite").
//
// Datenquelle ist derselbe SSE-Strom wie fuer die Plots: Plot_manager.on_source_event_function
// (plots.js) feuert nach jedem Update ein "monitoring-update"-CustomEvent mit den Rohdaten.
// Dadurch gibt es KEINE zweite EventSource-Verbindung - das Backend wird weiterhin nur einmal
// pro Sekunde abgefragt.
//
// Datenformat (identisch zu plots.js):
//   data.current_experiment: Name des laufenden Experiments
//   data.updates: { device: { observable: [[timestamp_s, value], ...] } }
// Die Listen enthalten nur die NEUEN Punkte seit der letzten Abfrage; eine leere Liste heisst
// "kein neuer Wert" - der zuletzt angezeigte Wert bleibt dann stehen.

export class LiveValues {
  constructor(anchor_id) {
    this.anchor = document.getElementById(anchor_id);
    this.current_experiment = null;
    this.rows = new Map(); // "device/observable" -> { value_cell, time_cell }
    this.table_body = null;
    // 26.10.2026 Drei Zellen parallel: eigene Tabelle "Cells" mit einer Spalte je Zelle (Z1, Z2, Z3)
    // und einer Zeile je Observable (psu current, mfc counter, gc H2, ...), damit die Zellen
    // nebeneinander vergleichbar sind. Alles andere (Pumpe, Liquiline, GC-Status) bleibt in der
    // normalen Tabelle darunter.
    this.cells = [];               // Spaltenreihenfolge, z.B. ["Z1", "Z2", "Z3"]
    this.cell_rows = new Map();    // "group observable" -> { tr, values: Map(cell -> { value_cell, last_timestamp }) }
    this.cell_table = null;
    this.cell_head_row = null;
    this.cell_table_body = null;
    this.start_timestamp = null; // aeltester Datenpunkt des laufenden Experiments (~ Startzeit)
    this.elapsed_span = null;
    this.elapsed_timer = null;
    // Zeitbasis vom Backend (get_updates: timestamp, experiment_started, experiment_planned_end).
    // Es werden nur DIFFERENZEN von Backend-Zeitstempeln benutzt und ab dem Empfang mit der
    // Browser-Uhr weitergezaehlt - ein Uhrenversatz zwischen Pi und Browser-PC faellt so heraus.
    this.backend_now = null;        // data.timestamp der letzten Antwort (Sekunden)
    this.received_at = null;        // Date.now() beim Empfang dieser Antwort (ms)
    this.backend_started = null;    // experiment_started (Sekunden, Backend-Uhr)
    this.backend_planned_end = null; // experiment_planned_end (Sekunden, Backend-Uhr) oder null
    this.teilschritt = null;         // laufender Teilschritt einer Kette (get_updates: teilschritt) oder null
    this.run_started = null;         // Start des ganzen Versuchs (fuer "whole run")
  }

  handle_update(data) {
    // Experimentwechsel: alte Zeilen gehoeren zum alten Experiment -> Tabelle leeren
    // (gleiches Verhalten wie Plot_manager mit seinen Charts).
    // 17.12.2026: plot_key wechselt auch beim Teilschritt einer Kette (Gesamtversuch) -> Tabelle neu aufbauen.
    const key = data.plot_key || data.current_experiment;
    if (key !== this.current_experiment) {
      this.current_experiment = key;
      this.reset();
    }
    if (typeof data.timestamp === "number") {
      this.backend_now = data.timestamp;
      this.received_at = Date.now();
      this.backend_started = typeof data.experiment_started === "number" ? data.experiment_started : null;
      this.backend_planned_end = typeof data.experiment_planned_end === "number" ? data.experiment_planned_end : null;
      // Laeuft ein Teilschritt einer Kette, zaehlt die Zeit ab SEINEM Start; das geplante Ende gibt es nur, wenn
      // der Teilschritt eine feste Dauer hat (z.B. Elektrolyse), sonst keines. Die Gesamtzeit steht dahinter.
      const teil = data.teilschritt || null;
      this.teilschritt = teil;
      this.run_started = this.backend_started;
      if (teil) {
        this.backend_started = typeof teil.started === "number" ? teil.started : this.backend_started;
        this.backend_planned_end = typeof teil.planned_end === "number" ? teil.planned_end : null;
      }
    }
    for (const [device, device_values] of Object.entries(data.updates || {})) {
      for (const [observable, points] of Object.entries(device_values)) {
        if (!points || points.length === 0) {
          continue; // kein neuer Wert -> letzten stehen lassen
        }
        // Versuchszeit: die erste get_updates-Antwort enthaelt die komplette Historie seit
        // Experimentstart, der aelteste Punkt darin ist also ~ die Startzeit.
        if (this.start_timestamp === null || points[0][0] < this.start_timestamp) {
          this.start_timestamp = points[0][0];
        }
        const [timestamp, value] = points[points.length - 1];
        const split = LiveValues.split_cell(device, observable);
        if (split) {
          this.set_cell_value(`${split.group} ${split.observable}`, split.cell, value, timestamp);
        } else {
          this.set_value(device, observable, value, timestamp);
        }
      }
    }
  }

  // Geraete psu1/psu2/psu3, mfc1/mfc2/mfc3, ventil_z1..3 und GC-Observablen gc_Z1_H2 ... gehoeren
  // zu einer Zelle (gleiche Regel wie Plot_manager.split_cell in plots.js).
  static split_cell(device, observable) {
    let match = /^(psu|mfc|ventil_z)(\d+)$/.exec(device);
    if (match) {
      return { group: match[1] === "ventil_z" ? "ventil" : match[1], observable: observable, cell: `Z${match[2]}` };
    }
    match = /^gc_(Z\d+)_(.+)$/.exec(observable);
    if (device === "microgc" && match) {
      return { group: "gc", observable: match[2], cell: match[1] };
    }
    return null;
  }

  ensure_cell_table() {
    if (this.cell_table || !this.anchor) {
      return;
    }
    this.ensure_table(); // Ueberschrift + Versuchszeit zuerst
    const heading = document.createElement("h3");
    heading.innerText = "Cells";
    this.cell_table = document.createElement("table");
    this.cell_table.className = "table table-sm table-striped";
    this.cell_table.style.width = "auto";
    const thead = document.createElement("thead");
    this.cell_head_row = document.createElement("tr");
    const first = document.createElement("th");
    first.innerText = "Observable";
    this.cell_head_row.appendChild(first);
    thead.appendChild(this.cell_head_row);
    this.cell_table_body = document.createElement("tbody");
    this.cell_table.append(thead, this.cell_table_body);
    // vor der normalen Tabelle einfuegen (direkt nach der Ueberschrift)
    const main_table = this.anchor.querySelector("table");
    this.anchor.insertBefore(this.cell_table, main_table);
    this.anchor.insertBefore(heading, this.cell_table);
  }

  ensure_cell_column(cell) {
    if (this.cells.includes(cell)) {
      return;
    }
    this.cells.push(cell);
    this.cells.sort();
    // Kopfzeile neu aufbauen und jede Zeile um die Spalte ergaenzen (in sortierter Reihenfolge)
    while (this.cell_head_row.children.length > 1) {
      this.cell_head_row.removeChild(this.cell_head_row.lastChild);
    }
    for (const name of this.cells) {
      const th = document.createElement("th");
      th.innerText = name;
      th.style.textAlign = "right";
      this.cell_head_row.appendChild(th);
    }
    for (const row of this.cell_rows.values()) {
      const td = document.createElement("td");
      td.style.textAlign = "right";
      td.style.fontWeight = "600";
      td.style.fontVariantNumeric = "tabular-nums";
      td.innerText = "";
      row.values.set(cell, { value_cell: td, last_timestamp: null });
      while (row.tr.children.length > 1) {
        row.tr.removeChild(row.tr.lastChild);
      }
      for (const name of this.cells) {
        row.tr.appendChild(row.values.get(name).value_cell);
      }
    }
  }

  set_cell_value(row_key, cell, value, timestamp) {
    this.ensure_cell_table();
    let row = this.cell_rows.get(row_key);
    if (!row) {
      const tr = document.createElement("tr");
      const label = document.createElement("td");
      label.innerText = row_key;
      tr.appendChild(label);
      row = { tr: tr, values: new Map() };
      this.cell_rows.set(row_key, row);
      this.cell_table_body.appendChild(tr);
      for (const name of this.cells) {
        const td = document.createElement("td");
        td.style.textAlign = "right";
        td.style.fontWeight = "600";
        td.style.fontVariantNumeric = "tabular-nums";
        row.values.set(name, { value_cell: td, last_timestamp: null });
        tr.appendChild(td);
      }
    }
    this.ensure_cell_column(cell);
    const entry = row.values.get(cell);
    entry.value_cell.innerText = this.format_value(value);
    entry.last_timestamp = timestamp;
    this.render_cell_age(entry);
  }

  // Wie render_age: >5 s ohne neuen Wert -> rot (Alter steht im Tooltip).
  render_cell_age(entry) {
    if (entry.last_timestamp === null) {
      return;
    }
    const age = Math.max(0, Math.round(Date.now() / 1000 - entry.last_timestamp));
    const stale = age > 5;
    entry.value_cell.style.color = stale ? "#c00" : "";
    entry.value_cell.title = age <= 1 ? "now" : `${age} s ago`;
  }

  reset() {
    this.rows.clear();
    this.table_body = null;
    this.cells = [];
    this.cell_rows.clear();
    this.cell_table = null;
    this.cell_head_row = null;
    this.cell_table_body = null;
    this.start_timestamp = null;
    this.backend_now = null;
    this.received_at = null;
    this.backend_started = null;
    this.backend_planned_end = null;
    this.elapsed_span = null;
    if (this.elapsed_timer !== null) {
      clearInterval(this.elapsed_timer);
      this.elapsed_timer = null;
    }
    if (this.anchor) {
      this.anchor.innerHTML = "";
    }
  }

  ensure_table() {
    if (this.table_body || !this.anchor) {
      return;
    }
    const heading = document.createElement("h2");
    heading.innerText = "Current values";
    // Versuchszeit neben der Ueberschrift, tickt sekuendlich weiter (auch zwischen zwei Updates)
    this.elapsed_span = document.createElement("span");
    this.elapsed_span.style.fontSize = "60%";
    this.elapsed_span.style.fontWeight = "normal";
    this.elapsed_span.style.marginLeft = "1em";
    this.elapsed_span.style.fontVariantNumeric = "tabular-nums";
    heading.appendChild(this.elapsed_span);
    this.elapsed_timer = setInterval(() => this.update_elapsed(), 1000);
    const table = document.createElement("table");
    table.className = "table table-sm table-striped";
    table.style.width = "auto";
    table.innerHTML =
      "<thead><tr><th>Device</th><th>Observable</th><th>Value</th><th>Updated</th></tr></thead>";
    this.table_body = document.createElement("tbody");
    table.appendChild(this.table_body);
    this.anchor.appendChild(heading);
    this.anchor.appendChild(table);
  }

  set_value(device, observable, value, timestamp) {
    this.ensure_table();
    const key = `${device}/${observable}`;
    let row = this.rows.get(key);
    if (!row) {
      const tr = document.createElement("tr");
      const device_cell = document.createElement("td");
      device_cell.innerText = device;
      const observable_cell = document.createElement("td");
      observable_cell.innerText = observable;
      const value_cell = document.createElement("td");
      value_cell.style.fontWeight = "600";
      value_cell.style.textAlign = "right";
      value_cell.style.fontVariantNumeric = "tabular-nums";
      const time_cell = document.createElement("td");
      tr.append(device_cell, observable_cell, value_cell, time_cell);
      this.table_body.appendChild(tr);
      row = { value_cell: value_cell, time_cell: time_cell, last_timestamp: null };
      this.rows.set(key, row);
    }
    row.value_cell.innerText = this.format_value(value);
    row.last_timestamp = timestamp;
    this.render_age(row);
  }

  // "Updated" zeigt das ALTER des Werts, nicht die Uhrzeit: solange alle Geraete liefern,
  // steht ueberall dasselbe - informativ wird die Spalte genau dann, wenn ein Wert NICHT
  // mehr nachkommt (Polling gestoppt, Geraet haengt). Deshalb: >5 s ohne Update -> rot.
  render_age(row) {
    if (row.last_timestamp === null) {
      return;
    }
    const age = Math.max(0, Math.round(Date.now() / 1000 - row.last_timestamp));
    row.time_cell.innerText = age <= 1 ? "now" : `${age} s ago`;
    const stale = age > 5;
    row.time_cell.style.color = stale ? "#c00" : "#888";
    row.time_cell.style.fontWeight = stale ? "600" : "normal";
  }

  update_elapsed() {
    for (const row of this.rows.values()) {
      this.render_age(row);
    }
    for (const row of this.cell_rows.values()) {
      for (const entry of row.values.values()) {
        this.render_cell_age(entry);
      }
    }
    if (!this.elapsed_span) {
      return;
    }
    // geschaetzte Backend-Zeit jetzt = letzter Backend-Zeitstempel + seither vergangene Browserzeit
    const backend_now = this.backend_now === null ? null : this.backend_now + (Date.now() - this.received_at) / 1000;
    let elapsed = null;
    if (backend_now !== null && this.backend_started !== null) {
      elapsed = backend_now - this.backend_started;
    } else if (this.start_timestamp !== null) {
      elapsed = Date.now() / 1000 - this.start_timestamp; // Rueckfall: aeltester Datenpunkt
    }
    if (elapsed === null) {
      return;
    }
    let text = `running for ${this.format_duration(elapsed)}`;
    if (this.teilschritt) {
      const teil = this.teilschritt;
      let schritt = `step ${teil.nummer} of ${teil.anzahl}: ${teil.name}`;
      if (teil.unterschritt) {
        schritt += ` (${teil.unterschritt.nummer}/${teil.unterschritt.anzahl}: ${teil.unterschritt.name})`;
      }
      text = `${schritt} · ${text}`;
    }
    if (backend_now !== null && this.backend_planned_end !== null) {
      const remaining = this.backend_planned_end - backend_now;
      const end_clock = new Date(Date.now() + remaining * 1000);
      const hhmm = `${String(end_clock.getHours()).padStart(2, "0")}:${String(end_clock.getMinutes()).padStart(2, "0")}`;
      text += remaining >= 0
        ? ` · ends ~${hhmm} (in ${this.format_duration(remaining)})`
        : ` · planned end ${hhmm} (overdue ${this.format_duration(-remaining)})`;
    }
    if (this.teilschritt && backend_now !== null && typeof this.run_started === "number") {
      text += ` · whole run ${this.format_duration(backend_now - this.run_started)}`;
    }
    this.elapsed_span.innerText = text;
  }

  // Sekunden -> "MM:SS" bzw. "H:MM:SS"
  format_duration(total_seconds) {
    let seconds = Math.max(0, Math.floor(total_seconds));
    const hours = Math.floor(seconds / 3600);
    const minutes = Math.floor((seconds % 3600) / 60);
    seconds = seconds % 60;
    const mmss = `${String(minutes).padStart(2, "0")}:${String(seconds).padStart(2, "0")}`;
    return hours > 0 ? `${hours}:${mmss}` : mmss;
  }

  format_value(value) {
    if (typeof value === "number" && Number.isFinite(value)) {
      // auf 3 Nachkommastellen runden, ohne nachlaufende Nullen anzuzeigen
      return String(Math.round(value * 1000) / 1000);
    }
    return String(value); // Booleans (running/clockwise) und Strings unveraendert
  }
}
