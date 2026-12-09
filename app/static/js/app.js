/* Interaksi ringan: peta Leaflet, polling status optimasi, pilih banyak baris, dialog. */
(function () {
  "use strict";
  var BSB = (window.BSB = {});

  function readJSON(id) {
    var el = document.getElementById(id);
    return el ? JSON.parse(el.textContent) : null;
  }
  BSB.readJSON = readJSON;

  function baseMap(el) {
    var map = L.map(el, { zoomControl: true, attributionControl: true, preferCanvas: true });
    // Peta dasar; bila banyak tile gagal dimuat, beralih otomatis ke server cadangan OpenStreetMap.
    var fallbacks = ["https://{s}.tile.openstreetmap.fr/hot/{z}/{x}/{y}.png"];
    var base = L.tileLayer(window.TILE_URL, { maxZoom: 19, attribution: window.TILE_ATTR, className: "basetiles" }).addTo(map);
    var errs = 0;
    base.on("tileerror", function () {
      errs += 1;
      if (errs === 6 && fallbacks.length) { base.setUrl(fallbacks.shift()); errs = 0; }
    });
    L.control.scale({ imperial: false, position: "bottomright" }).addTo(map);
    return map;
  }

  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (c) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
    });
  }

  function depotMarker(map, d) {
    if (!d) return null;
    var icon = L.divIcon({ className: "depoticon", iconSize: [16, 16] });
    return L.marker([d.lat, d.lng], { icon: icon, zIndexOffset: 1000, title: "Depot Pusat" })
      .bindPopup("<b>" + esc(d.nama) + "</b><br>Depot pusat").addTo(map);
  }

  function pointsLayer(pts, opts) {
    opts = opts || {};
    var layer = L.layerGroup();
    (pts || []).forEach(function (p) {
      var m = L.circleMarker([p.lat, p.lng], {
        radius: opts.radius || 3.5, color: p.c || "#9AAA9F", weight: 0,
        fillColor: p.c || "#9AAA9F", fillOpacity: opts.opacity || 0.55
      });
      if (p.nama) m.bindPopup("<b>" + esc(p.nama) + "</b><br>N" + p.id + (p.kat ? " · " + esc(p.kat) : "") + (p.kg != null ? "<br>Demand: " + esc(p.kg) + " kg" : ""));
      m.addTo(layer);
    });
    return layer;
  }

  function popupHtml(r, s, etaLalin) {
    return "<b>" + esc(s.nama) + "</b><br>Kode: " + esc(s.kode) + "<br>Muatan: " + esc(s.kg) + " kg<br>Time window: " + esc(s.tw) +
      "<br>Estimasi tiba: " + esc(s.tiba) + (etaLalin ? "<br>Estimasi tiba (lalu lintas TomTom): <b>" + esc(etaLalin) + "</b>" : "") +
      "<br>" + esc(r.label) + ", urutan " + s.no;
  }

  /* Peta rute: data = {depot, pts, routes:[{key,color,label,coords,stops}], roadUrl}.
     Garis lurus digambar dulu, lalu diganti geometri jalan (OSRM) begitu /api/jalan menjawab. */
  BSB.routeMap = function (el, data, opts) {
    opts = opts || {};
    var map = baseMap(el);
    var bounds = [];
    if (opts.showPoints !== false && data.pts) pointsLayer(data.pts, { radius: 3, opacity: 0.45 }).addTo(map);
    var groups = {}, items = [];
    (data.routes || []).forEach(function (r) {
      var g = L.layerGroup();
      var straight = L.polyline(r.coords, { color: r.color, weight: opts.small ? 2.5 : 3.5, opacity: 0.9, dashArray: data.roadUrl ? "6 6" : null });
      straight.addTo(g);
      var markers = r.stops.map(function (s) {
        var icon = L.divIcon({ className: "", html: '<div class="stopicon" style="border-color:' + r.color + '">' + (opts.small ? "" : s.no) + "</div>", iconSize: [22, 22], iconAnchor: [11, 11] });
        bounds.push([s.lat, s.lng]);
        return L.marker([s.lat, s.lng], { icon: icon, title: s.nama, zIndexOffset: 500 }).bindPopup(popupHtml(r, s)).addTo(g);
      });
      g.addTo(map);
      items.push({ r: r, g: g, straight: straight, road: null, markers: markers });
      (groups[r.key] = groups[r.key] || []).push(g);
    });
    map.items = items;
    map.mode = "jalan";
    depotMarker(map, data.depot);
    if (data.depot) bounds.push([data.depot.lat, data.depot.lng]);
    if (bounds.length > 1) map.fitBounds(bounds, { padding: [24, 24] });
    else if (data.depot) map.setView([data.depot.lat, data.depot.lng], 12);
    map.filterVehicle = function (key) {
      Object.keys(groups).forEach(function (k) {
        groups[k].forEach(function (g) { if (!key || key === k) g.addTo(map); else map.removeLayer(g); });
      });
    };
    map.setMode = function (mode) {
      map.mode = mode;
      items.forEach(function (it) {
        if (!it.road) return;
        if (mode === "jalan") { it.g.removeLayer(it.straight); it.g.addLayer(it.road); }
        else { it.g.removeLayer(it.road); it.g.addLayer(it.straight); }
      });
    };

    /* Lapisan lalu lintas TomTom (via proxy server) */
    if (window.TRAFFIC_TILES && opts.traffic !== false) {
      var tl = L.tileLayer(window.TRAFFIC_TILES, { maxZoom: 19, opacity: 0.8, zIndex: 5, attribution: "Lalu lintas &copy; TomTom" });
      if (!opts.small) tl.addTo(map);
      L.control.layers(null, { "Lalu lintas (TomTom, live)": tl }, { collapsed: false, position: "topright" }).addTo(map);
    }

    if (data.roadUrl) {
      fetch(data.roadUrl).then(function (r) { return r.json(); }).then(function (res) {
        var fb = [];
        res.routes.forEach(function (rr, i) {
          var it = items[i];
          if (!it) return;
          if (rr.coords && rr.coords.length > 1) {
            it.road = L.polyline(rr.coords, { color: it.r.color, weight: opts.small ? 3 : 4.5, opacity: 0.92 });
            rr.coords.forEach(function (c) { fb.push(c); });
          }
          if (rr.eta) it.markers.forEach(function (m, k) { m.setPopupContent(popupHtml(it.r, it.r.stops[k], rr.eta[k])); });
          it.info = rr;
        });
        map.setMode(map.mode);
        if (fb.length > 1) map.fitBounds(fb, { padding: [24, 24] });
        if (opts.onRoads) opts.onRoads(res, map);
      }).catch(function () { if (opts.onRoads) opts.onRoads(null, map); });
    }
    return map;
  };

  /* Peta sebaran BSU (master) dengan klaster wilayah.
     Zoom jauh: gelembung per kab/kota; zoom sedang: per kecamatan; zoom dekat: titik BSU.
     Klik peta mengisi koordinat form bila ada. */
  BSB.pointsMap = function (el, data) {
    var map = baseMap(el);
    var pts = data.pts || [], colors = data.wilColor || {};
    var titik = pointsLayer(pts, { radius: 4, opacity: 0.75 });
    var bubbles = L.layerGroup(), batas = null, mode = "klaster", bounds = {};
    depotMarker(map, data.depot);
    var b = pts.map(function (p) { return [p.lat, p.lng]; });
    if (b.length) map.fitBounds(b, { padding: [16, 16] });
    else if (data.depot) map.setView([data.depot.lat, data.depot.lng], 12);

    function groupBy(key) {
      var g = {};
      pts.forEach(function (p) {
        var k = key(p); if (!k) return;
        var o = g[k] || (g[k] = { n: 0, lat: 0, lng: 0, w: p.w, k: p.k, pts: [] });
        o.n += 1; o.pts.push([p.lat, p.lng]);
      });
      // Posisi gelembung = titik BSU paling "tengah" (medoid), supaya selalu jatuh di dalam wilayahnya.
      Object.keys(g).forEach(function (k) {
        var o = g[k], best = null, bd = Infinity, cos = Math.cos(o.pts[0][0] * Math.PI / 180);
        var cand = o.pts.length > 400 ? o.pts.filter(function (_, i) { return i % Math.ceil(o.pts.length / 400) === 0; }) : o.pts;
        cand.forEach(function (a) {
          var d = 0;
          o.pts.forEach(function (q) { var dx = (a[1] - q[1]) * cos, dy = a[0] - q[0]; d += Math.sqrt(dx * dx + dy * dy); });
          if (d < bd) { bd = d; best = a; }
        });
        o.lat = best[0]; o.lng = best[1];
      });
      return g;
    }
    var perWil = groupBy(function (p) { return p.w; });
    var perKec = groupBy(function (p) { return p.k ? p.w + "|" + p.k : null; });
    Object.keys(perWil).forEach(function (w) { bounds[w] = L.latLngBounds(perWil[w].pts); });

    function bubble(o, label, size, showName) {
      var c = colors[o.w] || "#64748B";
      var html = '<div class="wilbubble" style="width:' + size + "px;height:" + size + "px;background:" + c + ";font-size:" + (size > 50 ? 17 : 13) + 'px">' + o.n +
        '</div>' + (showName ? '<div class="wilname' + (size > 50 ? " big" : "") + '">' + esc(label) + "</div>" : "");
      var m = L.marker([o.lat, o.lng], { icon: L.divIcon({ className: "wilicon", html: html, iconSize: [size, size] }), title: label + ": " + o.n + " BSU", keyboard: true });
      m.on("click", function () { map.fitBounds(L.latLngBounds(o.pts), { padding: [30, 30], maxZoom: 16 }); });
      return m;
    }
    // Geser gelembung yang bertumpuk (di koordinat layar) agar tidak saling menutupi.
    function sebar(items, gap) {
      var P = items.map(function (it) { var q = map.latLngToLayerPoint([it.o.lat, it.o.lng]); return { x: q.x, y: q.y, r: it.size / 2 }; });
      for (var iter = 0; iter < 60; iter++) {
        var moved = false;
        for (var i = 0; i < P.length; i++) for (var j = i + 1; j < P.length; j++) {
          var dx = P[j].x - P[i].x, dy = P[j].y - P[i].y, d = Math.sqrt(dx * dx + dy * dy) || 0.01, need = P[i].r + P[j].r + gap;
          if (d < need) {
            var push = (need - d) / 2, ux = dx / d, uy = dy / d;
            if (d === 0.01) { ux = Math.cos(i + j); uy = Math.sin(i + j); }
            P[i].x -= ux * push; P[i].y -= uy * push; P[j].x += ux * push; P[j].y += uy * push; moved = true;
          }
        }
        if (!moved) break;
      }
      return items.map(function (it, i) {
        var ll = map.layerPointToLatLng([P[i].x, P[i].y]);
        return { o: { n: it.o.n, lat: ll.lat, lng: ll.lng, w: it.o.w, k: it.o.k, pts: it.o.pts }, label: it.label, size: it.size };
      });
    }
    function lebih(n, a, b2) { return Math.round(Math.min(b2, a + Math.sqrt(n) * 4)); }
    function render() {
      bubbles.clearLayers();
      var z = map.getZoom();
      if (mode === "titik" || z >= 14) {
        if (!map.hasLayer(titik)) titik.addTo(map);
        return;
      }
      if (map.hasLayer(titik)) map.removeLayer(titik);
      if (z <= 11) {
        sebar(Object.keys(perWil).map(function (w) { return { o: perWil[w], label: w, size: lebih(perWil[w].n, 46, 84) }; }), 22)
          .forEach(function (it) { bubble(it.o, it.label, it.size, true).addTo(bubbles); });
      } else {
        sebar(Object.keys(perKec).map(function (k) { var o = perKec[k]; return { o: o, label: o.k, size: lebih(o.n, 30, 56) }; }), z >= 13 ? 16 : 4)
          .forEach(function (it) { var o = it.o; bubble(o, o.k, it.size, z >= 13).bindTooltip("Kec. " + esc(o.k) + " (" + esc(o.w) + "): " + o.n + " BSU", { direction: "top" }).addTo(bubbles); });
        pts.filter(function (p) { return !p.k; }).forEach(function (p) {
          L.circleMarker([p.lat, p.lng], { radius: 5, weight: 0, fillColor: p.c, fillOpacity: 0.85 }).bindPopup("<b>" + esc(p.nama) + "</b>").addTo(bubbles);
        });
      }
    }
    bubbles.addTo(map);
    if (data.wilayahUrl) {
      fetch(data.wilayahUrl).then(function (r) { return r.json(); }).then(function (gj) {
        batas = L.geoJSON(gj, {
          interactive: false,
          style: function (f) { var c = colors[f.properties.wilayah] || "#64748B"; return { color: c, weight: 2, opacity: 0.85, fillColor: c, fillOpacity: 0.07, dashArray: "6 4" }; }
        }).addTo(map);
        batas.bringToBack();
        gj.features.forEach(function (f) {
          var w = f.properties.wilayah;
          bounds[w] = bounds[w] || L.geoJSON(f).getBounds();
        });
        render();
      }).catch(function () { render(); });
    } else render();
    map.on("zoomend", render);

    document.querySelectorAll("[data-mapmode]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        mode = btn.dataset.mapmode;
        document.querySelectorAll("[data-mapmode]").forEach(function (x) { var on = x === btn; x.classList.toggle("on", on); x.setAttribute("aria-pressed", on ? "true" : "false"); });
        render();
      });
    });
    document.querySelectorAll("[data-wil]").forEach(function (btn) {
      btn.addEventListener("click", function () { var bb = bounds[btn.dataset.wil]; if (bb && bb.isValid()) map.fitBounds(bb, { padding: [20, 20] }); });
    });

    var lat = document.getElementById("f-lat"), lng = document.getElementById("f-lng"), pin = null;
    if (lat && lng) {
      map.on("click", function (e) {
        lat.value = e.latlng.lat.toFixed(6);
        lng.value = e.latlng.lng.toFixed(6);
        if (pin) map.removeLayer(pin);
        pin = L.marker(e.latlng, { title: "Koordinat baru" }).addTo(map);
      });
    }
    return map;
  };

  /* Polling status run */
  function poll() {
    var box = document.getElementById("runstatus");
    if (!box || !box.dataset.run) return;
    var url = box.dataset.url;
    function tick() {
      fetch(url).then(function (r) { return r.json(); }).then(function (s) {
        var bar = box.querySelector(".progress div");
        var msg = box.querySelector(".msg");
        if (bar) bar.style.width = Math.round((s.progress || 0) * 100) + "%";
        if (msg) msg.textContent = s.message || s.status;
        if (s.status === "selesai" || s.status === "gagal") window.location.reload();
        else setTimeout(tick, 2000);
      }).catch(function () { setTimeout(tick, 4000); });
    }
    setTimeout(tick, 1500);
  }

  /* Pilih banyak baris */
  function bulk() {
    var all = document.getElementById("selall");
    var boxes = Array.prototype.slice.call(document.querySelectorAll("input.rowsel"));
    var bar = document.getElementById("bulkbar");
    if (!boxes.length || !bar) return;
    function sync() {
      var n = boxes.filter(function (b) { return b.checked; }).length;
      bar.hidden = n === 0;
      bar.querySelector(".cnt").textContent = n + " baris dipilih";
      boxes.forEach(function (b) { b.closest("tr").classList.toggle("sel", b.checked); });
    }
    boxes.forEach(function (b) { b.addEventListener("change", sync); });
    if (all) all.addEventListener("change", function () { boxes.forEach(function (b) { b.checked = all.checked; }); sync(); });
    sync();
  }

  /* Dialog hapus BSU dan dialog kendaraan */
  function dialogs() {
    document.querySelectorAll("[data-open-dialog]").forEach(function (btn) {
      btn.addEventListener("click", function () {
        var dlg = document.getElementById(btn.dataset.openDialog);
        if (!dlg) return;
        Object.keys(btn.dataset).forEach(function (k) {
          if (k.indexOf("set") === 0) {
            var name = k.slice(3).toLowerCase();
            dlg.querySelectorAll('[data-fill="' + name + '"]').forEach(function (t) {
              if ("value" in t && t.tagName !== "SPAN" && t.tagName !== "B") t.value = btn.dataset[k];
              else t.textContent = btn.dataset[k];
            });
          }
        });
        if (btn.dataset.bulk) {
          var ids = Array.prototype.slice.call(document.querySelectorAll("input.rowsel:checked")).map(function (b) { return b.value; });
          dlg.querySelectorAll('[data-fill="ids"]').forEach(function (t) { t.value = ids.join(","); });
          dlg.querySelectorAll('[data-fill="nama"]').forEach(function (t) { t.textContent = ids.length + " BSU terpilih"; });
        }
        dlg.showModal();
      });
    });
    document.querySelectorAll("dialog [data-close]").forEach(function (b) {
      b.addEventListener("click", function () { b.closest("dialog").close(); });
    });
    document.querySelectorAll('dialog input[name="mode"]').forEach(function (r) {
      r.addEventListener("change", function () {
        var dlg = r.closest("dialog"), sub = dlg.querySelector("button[type=submit]");
        if (sub) sub.textContent = r.value === "permanen" ? "Hapus permanen" : "Nonaktifkan BSU";
      });
    });
  }

  document.addEventListener("DOMContentLoaded", function () { poll(); bulk(); dialogs(); });
})();
