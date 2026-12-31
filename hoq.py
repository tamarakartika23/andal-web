"""Menjalankan pipeline HoQ tanpa web: python hoq.py <perintah>. Daftar perintah: python hoq.py --help"""
import subprocess
import sys

import run

if __name__ == "__main__":
    if sys.version_info < (3, 10):
        sys.exit("Memerlukan Python 3.10 atau lebih baru.")
    run.prepare()
    sys.exit(subprocess.call([str(run.PYTHON), "-m", "backend.hoq.cli", *sys.argv[1:]], cwd=run.ROOT))
