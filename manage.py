"""Perintah bantu: impor data dari baris perintah.

Contoh:
    python manage.py impor-master data/MASTER_DATA_BANK_SAMPAH_BERSINAR.xlsx
    python manage.py impor-jadwal data/JADWAL_DRIVER_SEPT26.xlsx
"""
import os
import sys

from app import create_app
from app.db import connect
from app.services import data, excel_io


def main(argv):
    if len(argv) < 3 or argv[1] not in ("impor-master", "impor-jadwal"):
        print(__doc__)
        return 1
    app = create_app()
    con = connect(app.config["DATABASE"])
    if argv[1] == "impor-master":
        parsed = excel_io.parse_master(argv[2])
        for row, msg in parsed["errors"]:
            print(f"ERROR baris {row}: {msg}")
        info = data.apply_master(con, parsed, "replace", os.path.basename(argv[2]))
        print(f"{info['valid']} baris master diimpor.")
        for t in info["issues"]:
            print(" -", t)
    else:
        info = data.apply_jadwal(con, excel_io.parse_jadwal(argv[2]), os.path.basename(argv[2]))
        print(f"{info['baris']} kunjungan eksisting ({info['hari']} hari) diimpor; tidak cocok: {info['n_tidak_cocok']}")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
