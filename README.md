# Sistem Optimasi Rute Bank Sampah Bersinar

Aplikasi web pendukung keputusan untuk menyusun rute dan jadwal pengumpulan sampah terpilah dengan model
**Periodic Multi-Trip CVRPTW berbasis prioritas layanan** (Google OR-Tools + Guided Local Search).
Tampilan mengikuti rancangan UI "Rancangan UI Dashboard Optimasi Rute Bank Sampah Bersinar".

## Modul

| Menu | Isi |
| --- | --- |
| 1. Command Center | Parameter skenario, jalankan optimasi, ringkasan solusi, peta rute per trip, daftar rute, Gantt, utilisasi, kepatuhan time window, BSU tidak terlayani |
| 2. Master Data BSU | Unduh template, impor Excel (pratinjau validasi, mode tambah & perbarui / ganti semua), ekspor; CRUD BSU (tambah, ubah, nonaktifkan/hapus, pilih banyak); CRUD armada; parameter operasional; impor jadwal driver (data eksisting) |
| 3. Matrix Viewer | Cek jarak/waktu antar-titik, status matriks, potongan matriks, heatmap, sebaran jarak dari depot |
| 4. KPI Analytics | 8 KPI eksisting vs optimasi, grafik jarak & trip per hari, peta sebelum–sesudah |
| 5. Monitoring & Rekap | Kalender operasional, jadwal harian per kendaraan, unduh Excel (harian, periode, per kendaraan) dan PDF KPI |

## Menjalankan dengan Docker

```bash
cp .env.example .env          # isi SECRET_KEY; isi APP_PASSWORD bila ingin halaman login
docker compose up -d --build
# buka http://localhost:8000
```

Data (SQLite, file unggahan) disimpan di volume `bsb-data` (`/data` di dalam container), jadi tidak hilang saat
container dibuat ulang. Cadangkan dengan:

```bash
docker compose cp web:/data/bsb.sqlite3 ./backup-bsb.sqlite3
```

Impor awal bisa lewat menu Master Data, atau dari baris perintah:

```bash
docker compose cp MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx web:/data/master.xlsx
docker compose exec web python manage.py impor-master /data/master.xlsx
docker compose cp JADWAL_DRIVER_SEPT26.xlsx web:/data/jadwal.xlsx
docker compose exec web python manage.py impor-jadwal /data/jadwal.xlsx
```

Peta dasar memakai tile OpenStreetMap dari internet (di browser pengguna), tanpa API key; bila gagal dimuat,
peramban otomatis beralih ke server cadangan OpenStreetMap HOT. Ganti lewat variabel `TILE_URL`
bila perlu. Tanpa internet, peta tetap menampilkan titik dan rute di atas latar polos.

## Rute jalan dan lalu lintas

| Fitur | Sumber | Perlu |
| --- | --- | --- |
| Garis rute mengikuti jalan, jarak di jalan per trip | OSRM + OpenStreetMap: layanan `osrm` (Docker) atau, bila tidak ada, server demo publik `router.project-osrm.org` | Tidak ada (server publik butuh internet) |
| ETA dan KPI memperhitungkan jam sibuk | Profil jam sibuk (Master Data → Peta jalan & lalu lintas) | Tidak ada |
| Lapisan lalu lintas di peta + ETA dan tambahan waktu macet per trip | TomTom Routing & Traffic API | `TOMTOM_API_KEY` (daftar gratis di developer.tomtom.com) |

Container `osrm` menyiapkan data jalannya sendiri saat pertama kali jalan: mengunduh data OpenStreetMap Pulau Jawa
dari Geofabrik (sekali, ±1 GB), memotongnya ke Bandung Raya, membangun graf jalan, lalu menyalakan server rute.
Proses ini 10–30 menit, tetapi deploy (termasuk di Portainer) tidak menunggunya; selama itu aplikasi memakai server
demo publik. Pantau dengan `docker compose logs -f osrm` atau log container `osrm` di Portainer. Untuk memperbarui
data jalan, set `OSM_REFRESH=1`, mulai ulang container `osrm`, lalu kembalikan ke `0`.

Catatan pemodelan:
- Optimasi tetap memakai **matriks jarak/waktu master** (sesuai tesis). Bila profil jam sibuk aktif, matriks waktu
  solver dikali rata-rata pengali selama jam operasional; simulasi jadwal dan KPI memakai pengali sesuai jam
  keberangkatan tiap ruas. Parameter ini tersimpan di setiap hasil optimasi.
- OSRM dipakai untuk menggambar rute dan membandingkan jarak di jalan dengan jarak matriks; OSRM tidak memodelkan
  kemacetan.
- TomTom tidak menerima waktu berangkat di masa lalu, jadi ETA lalu lintas memakai pola lalu lintas tipikal pada
  hari dan jam yang sama di minggu berikutnya. Lapisan lalu lintas di peta menunjukkan kondisi saat ini (live).
  Kunci API tetap di server (tile diproksikan lewat `/tiles/lalin/...`).
- Uji lokal tanpa internet: `python tests/mock_services.py 5055` lalu jalankan aplikasi dengan
  `ROUTING_URL=http://127.0.0.1:5055 TOMTOM_API_KEY=x TOMTOM_BASE=http://127.0.0.1:5055`.

## Deploy ke server lewat registry + Portainer

1. Build & push dari komputer pengembang: `.\deploy\build-push.ps1 -Registry <registry> -Tag 1.0.0`
   (Windows) atau `./deploy/build-push.sh <registry> 1.0.0`. Image dibuat untuk `linux/amd64`.
2. Portainer → Registries → tambahkan registry (bila privat).
3. Portainer → Stacks → Add stack → Web editor → tempel `deploy/portainer-stack.yml`, isi environment
   variables `IMAGE`, `SECRET_KEY`, `APP_PASSWORD` (opsional `WEB_PORT`, `TOMTOM_API_KEY`) → Deploy.
4. Versi baru: push tag baru, ubah `IMAGE` di stack → Update the stack (centang Re-pull image).
Data tersimpan di volume `bsb-data` dan `osrm-data`, tidak hilang saat stack diperbarui.

## Menjalankan tanpa Docker (pengembangan / Windows)

Tanpa Docker, rute jalan otomatis memakai server demo publik OSRM (perlu internet). Server ini gratis untuk
pemakaian ringan seperti penelitian; untuk operasional harian sebaiknya jalankan OSRM sendiri (Docker).
Pengaturan bisa ditulis di file `.env` (dibaca otomatis oleh `flask run`).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
flask --app wsgi run --debug          # http://127.0.0.1:5000
python -m pytest -q tests             # uji dasar
```

## Alur pemakaian

1. **Master Data** → unduh template → isi/rapikan → unggah → periksa pratinjau → simpan. File master yang memakai
   sheet `Waktu Tempuh (Menit)` atau nama lama `Matriks Waktu (Menit)` sama-sama diterima; kolom dibaca berdasarkan
   judul, dan kolom `Waktu pelayanan (menit)` per BSU dipakai bila ada (kosong = nilai default).
2. Unggah **jadwal driver** (jenis file: Jadwal driver) sebagai data kondisi eksisting.
3. **Command Center** → pilih jenis skenario:
   - *Perencanaan periodik*: kunjungan dibentuk dari frekuensi, hari, dan jam di master; diselesaikan per minggu.
   - *Rute ulang jadwal eksisting*: kunjungan per hari sama dengan jadwal driver; urutan dan trip dioptimasi.
4. **KPI Analytics** → bandingkan 8 KPI; **Monitoring & Rekap** → unduh jadwal.

## Model dan asumsi

- Node 0 = depot. Kendaraan virtual = hari × kendaraan × trip. Trip ke-k+1 mulai setelah trip ke-k kembali + waktu bongkar.
- Kapasitas per trip (default 1.000 kg), time window per BSU, jam operasional, hari yang diizinkan.
- Wajib vs opsional: HWS kondisional/sesuai permintaan dan individu fleksibel = opsional (penalti ∝ kg); lainnya wajib.
- Demand > kapasitas dipecah menjadi beberapa kunjungan di hari yang sama.
- Frekuensi: mingguan = tiap minggu; 2 minggu = minggu 1–2 dan 3–akhir; 3 minggu = minggu 1–3 (+ minggu 4–5 bila bulan
  punya 5 minggu); bulanan/HWS = 1 kali. "MINGGU KE n" di catatan mengunci minggunya. Kunjungan berjendela lebar dibagi
  rata per minggu berdasarkan kg.
- Solusi awal default **PARALLEL_CHEAPEST_INSERTION**, lalu **GUIDED_LOCAL_SEARCH** sampai batas waktu.
  PATH_CHEAPEST_ARC tetap bisa dipilih, tetapi pada data ini gagal membentuk solusi awal bila kunjungan dibatasi hari
  tertentu; sistem otomatis beralih ke strategi penyisipan bila itu terjadi.
- KPI eksisting dan optimasi dihitung dengan fungsi simulasi yang sama (matriks master, layanan 15 menit, bongkar 30 menit).
  Urutan eksisting mengikuti urutan baris jadwal driver; trip eksisting dipotong saat muatan melewati kapasitas.
- Hasil GLS adalah solusi feasible terbaik dalam batas waktu, bukan optimum global.
- Garis rute di peta mengikuti jalan bila OSRM aktif; tombol "Garis lurus" menampilkan urutan antartitik.

## Struktur

```
app/
  optimizer/solver.py   model OR-Tools (murni Python, bisa dipakai dari notebook)
  optimizer/kpi.py      simulasi jadwal + 8 KPI
  services/             impor/ekspor Excel, aturan master, CRUD, runner, laporan, grafik
  templates/ static/    tampilan 5 modul (Leaflet + SVG, font Plus Jakarta Sans lokal)
  views.py db.py        rute Flask dan skema SQLite
tests/                  uji aturan, solver, simulasi
```


## Wilayah administrasi BSU

Wilayah (Kota Bandung, Kab. Bandung, Kab. Bandung Barat, Kota Cimahi) dan kecamatan setiap BSU ditentukan otomatis dari
koordinatnya memakai batas wilayah BPS 2020 (sumber HDX, lisensi CC BY-IGO). Datanya sudah disertakan di
`app/data/kecamatan.json` dan `app/static/data/wilayah.geojson`; untuk membangun ulang jalankan
`python tools/build_wilayah.py <folder id32_jawa_barat>` (perlu `pip install shapely`, hanya saat membangun data).
