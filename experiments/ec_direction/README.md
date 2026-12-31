# Eksperimen EC — direction of improvement (tanpa web)

**Status: draf eksperimen; belum diuji dengan API.** Modul web tidak diubah. Tujuan pertama: menyelidiki apakah arah EC keliru karena konteks VOC hilang, definisi EC ambigu, atau petunjuk direction menggeneralisasi evidence lokal.

## Sumber tetap

- Produk: Aerostreet Hoops Low 2.0 (30 ulasan).
- Run CR terkoreksi: `20261230-145550-b57fd5`.
- Analisis: `H-20261231-122037-7678`, koleksi `K-ccc09641f3a0`.
- Master EC: `ec-20261231-135531-9464` (5 EC).
- Mapping otomatis: `mapping-20261231-142010-0d2c` (2 CR × 5 EC = 10 pasangan; 61 penggunaan chunk).
- Baseline: joint v0.2; model/provider/setelan persis dari manifest mapping (DeepSeek V4.1 Flash / DeepInfra).
- Eksperimen mengulang **joint assessment saja** (skor dokumen + arah), tidak memanggil ekstraksi CR/EC, embedding, retrieval, konsolidasi, usulan nol, prioritas, atau roof.

## Cara menjalankan di Windows

Tarik perubahan repo. Dari terminal di root ANDAL Web, gunakan Python dari environment yang sudah dipakai menjalankan ANDAL Web; tidak perlu membuka server atau browser.

1. Lihat baseline, jumlah pasangan dan jumlah jawaban yang direncanakan dan buat lembar evaluasi, tanpa API:

   ```powershell
   .venv\Scripts\python.exe experiments/ec_direction/run.py plan
   ```

2. Baca [context.txt](context.txt), [direction_guard.txt](direction_guard.txt), dan [PROTOCOL.md](PROTOCOL.md). Periksa definisi EC dan evidence teknis asli. Isi label independen di `data/experiments/ec_direction/expert_labels.csv` bila tersedia; boleh dibiarkan kosong sampai evaluasi. Jangan gunakan hasil varian sebagai acuan label. Label kosong tidak dihitung.

3. Bila menyetujui draf prompt dan 40 jawaban logis (10 pasangan × 4 konfigurasi × 1 repetisi), jalankan:

   ```powershell
   .venv\Scripts\python.exe experiments/ec_direction/run.py run --setuju 40
   ```

   API OpenRouter memakai key dari `.env` atau environment lokal yang sudah ada. Percobaan ulang akibat error dapat menambah panggilan aktual. Skrip melanjutkan jawaban yang belum tersimpan saat command yang sama diulang. Perubahan konfigurasi memerlukan folder output baru. Jika metadata koleksi/chunk tidak ada atau tidak cocok, berhenti; jangan mengganti chunk dengan kutipan singkat dari arsip maupun melakukan retrieval ulang. Jalankan pada komputer yang mempunyai data asli dari eksperimen web.

4. Setelah label pakar dilengkapi, jalankan kembali evaluasi tanpa API:

   ```powershell
   .venv\Scripts\python.exe experiments/ec_direction/run.py evaluate
   ```

Untuk uji stabilitas lanjutan, jika desain sudah sesuai:

```powershell
.venv\Scripts\python.exe experiments/ec_direction/run.py plan --repeats 3 --out data/experiments/ec_direction_r3
.venv\Scripts\python.exe experiments/ec_direction/run.py run --repeats 3 --setuju 120 --out data/experiments/ec_direction_r3
.venv\Scripts\python.exe experiments/ec_direction/run.py evaluate --out data/experiments/ec_direction_r3
```

## Keluaran

| File (di folder output lokal) | Isi |
|---|---|
| baseline_web.csv | Skor berdasarkan dokumen, skor final web (termasuk 0 reasoning), direction lama |
| expert_labels.csv | Label pakar terpisah; isi skor 9/3/1/0/N/A dan direction ↑/↓/◇/?/not_applicable |
| manifest.json | Identitas run, model, jadwal acak, hash skema/prompt/chunk, status verifikasi prompt asli |
| execution_log.jsonl | Log setiap percobaan API: item, varian, repetisi, waktu, model, provider, token, biaya, error |
| answers/ | Jawaban terstruktur dan hasil verifikasi kutipan per pasangan/varian/repetisi |
| comparison.csv | Raw vs verified score/direction, kondisi rentang, isu verifikasi, alasan arah |
| summary.csv | Jumlah kecocokan label, denominator, unknown, not applicable, isu bukti per konfigurasi |

Hasil berada di `data/` (diabaikan Git). Jika ingin membagikan hasil, periksa dahulu data sensitif dan hak atas kutipan teknis; cukup bagikan ringkasan yang telah diperiksa. Jangan push key, dokumen teknis, prompt terisi, atau folder data. Hasil API belum tersedia saat draf ini dibuat.
