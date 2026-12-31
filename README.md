# ANDAL Web

Aplikasi web lokal untuk tim produk: unggah ulasan → proses ANDAL → telusuri kandidat HoQ sampai kutipannya → unduh Excel atau CSV.

**Status: eksploratif.** Dikembangkan untuk penelitian disertasi. Hasilnya belum divalidasi manusia.

## Menjalankan

Perlu Python 3.10 atau lebih baru dan internet. Node.js tidak diperlukan.

1. Dari folder ini, jalankan `python run.py`. Browser terbuka di http://127.0.0.1:8000.
2. Klik **+ Dataset baru**, unggah file, lalu periksa kolom dan pratinjau pembersihan.
3. Periksa halaman **Pembersihan data**.
4. Di **Run ANDAL**, pilih model, isi API key OpenRouter bila belum ada, klik **Simpan dan tes**, lalu **Mulai run**.

API key dicari berurutan: yang diisi di web, `.env` folder ini, environment komputer, lalu `.env` di folder induk. Bila **Simpan di komputer ini** dicentang, key ditulis sebagai teks biasa ke `.env` folder ini, yang diabaikan Git. Key tidak masuk log, hasil run, atau ekspor.

Pilihan: `--port 8080` bila port 8000 terpakai, `--no-browser` supaya browser tidak dibuka.

**Riwayat run di repo.** Setiap run yang selesai otomatis dicadangkan ke `riwayat/<id run>.zip`. Commit dan push folder itu lewat GitHub Desktop; aplikasi tidak melakukannya sendiri. Saat aplikasi dibuka, run di `riwayat/` yang belum ada di komputer itu dipulihkan. Isinya sama dengan ekspor, tetapi tanpa vektor embedding dan pasangan yang tersaring. File di atas 95 MB tidak disimpan, karena GitHub menolak file di atas 100 MB. **Repo ini publik:** teks ulasan dan hasil run dapat dibaca siapa pun, dan sulit dihapus setelah masuk riwayat Git. API key tidak ikut.

**EC Discovery.** Dari halaman Kandidat HoQ, klik **Lanjutkan ke EC Discovery**, pilih atau buat produk, lalu unggah dokumen teknis (PDF, Word, atau TXT berteks). Daftar pustaka dikeluarkan otomatis saat dibaca, dan yang dikeluarkan dapat diperiksa di halaman itu. Aplikasi menunjukkan jumlah panggilan sebelum berjalan. Hasilnya ada di Master EC, lengkap dengan kutipan dan letaknya di dokumen.

**House of Quality.** Dari Master EC, klik **Lanjut ke HoQ**. Mapping menilai setiap pasangan CR–EC, prioritas teknis langsung dihitung kode, lalu atap menilai setiap pasangan EC. Sel yang tidak dibahas dokumen ditanyakan sekali lagi: bila AI tidak menemukan mekanisme apa pun, ia mengusulkan 0 (ditulis 0*), yang langsung dihitung tetapi membuat peringkat berlabel sementara sampai diperiksa. Rumahnya dapat diklik sampai kutipan dan diunduh sebagai PNG, SVG, dan CSV. EC yang masih memiliki N/A tidak diperingkat. 

**Memeriksa hasil EC dan HoQ.** Pemeriksaan ada langsung di halaman tahapnya (Ekstraksi EC, Semantic consolidation, Joint assessment, Technical correlation); pada matriks, klik selnya, sama seperti pada CR. Setiap hasil dapat ditandai Setuju, Tidak setuju, atau Tinjau ulang; tidak wajib. Penilainya dicatat sebagai peneliti atau pakar. Koreksi menjadi versi baru dan jawaban AI tidak pernah ditimpa. Nilai yang diisi manusia tanpa bukti dokumen wajib disertai dasar penilaian dan ditandai M di matriks. Ringkasannya ada di halaman Evaluasi setiap kelompok, termasuk Excel. Sakelar Automatic/Corrected menukar tampilan antara jawaban AI asli dan versi terkoreksi.

**Hasil HoQ** ikut dicadangkan ke `riwayat/hoq/`, satu ZIP per modul yang selesai: hasil, manifest, log, CR sumber, keterangan dokumen, dan kutipan pendek yang menjadi bukti. Dokumen teknis, potongan teksnya, prompt terisi, dan cache jawaban tidak ikut; semuanya hanya ada di `data/`. Di komputer lain hasilnya dapat dibuka, tetapi untuk menjalankan analisis lagi dokumennya perlu diunggah lagi.

**Komputer kedua:** clone repo, buat `.env` di sana, jalankan perintah yang sama. Run yang belum selesai dipindahkan dengan **Ekspor run ini** dan **Impor run**.

## Alur

| Tahap | Model bawaan | Catatan |
|---|---|---|
| Ekstraksi | Qwen3.5 397B non-thinking | Satu panggilan per ulasan; kutipan harus ada persis di ulasan |
| Polaritas | DeepSeek V4.1 Flash | Satu panggilan per ulasan yang memiliki CR produk |
| Embedding | text-embedding-3-large | Menyaring pasangan: top-k 10 dan kemiripan minimal 0,50; dapat dimatikan |
| Persetujuan | – | Berhenti, menampilkan jumlah pasangan, biaya, dan waktu |
| Relasi antar-CR | DeepSeek V4.1 Flash | 20 pasangan per panggilan; tanpa batas jumlah CR |
| Rumusan wakil | DeepSeek V4.1 Flash | Hanya untuk kelompok beranggota lebih dari satu |
| Prioritas | – | Skrip Python yang sama dengan skill ANDAL |

**Pembersihan data** dikerjakan kode sebelum tahap mana pun, dengan aturan `pipeline_seamless`:

1. Keluarkan ulasan tanpa teks dan ID ganda (baris pertama dipertahankan).
2. Buang baris isian template Shopee, misalnya `Kualitas:bagus`. Dapat dimatikan, dan labelnya dapat ditambah.
3. Rapikan spasi, lalu gabungkan ulasan lanjutan: `Ulasan utama: ... Ulasan lanjutan setelah 7 hari: ...`.
4. Keluarkan ulasan yang hanya berisi isian template.

Pilih kolom teks asli (`review_text`), bukan `review_text_clean`: di sana isian sudah menyatu dalam satu baris dan tidak dapat dipisahkan. Daftar label memuat 11 label riset dan 13 label tambahan yang ditemukan di populasi. Pada sampel 500, label tambahan itu mengubah 11 ulasan; satu di antaranya termasuk 30 ulasan pengembangan (21293201629). Hasil 489 ulasan lain sama persis dengan `review_text_clean_bebas`. Keluhan yang hanya ditulis di isian template ikut hilang.

**Pilihan model.** Ekstraksi, polaritas, dan relasi dapat memakai model berbeda; rumusan wakil selalu memakai model relasi. Setelannya disalin dari run riset dan diuji kecocokannya. Model sebuah tahap dapat diganti sampai tahap itu dimulai, dan dicatat di `run_manifest.json`.

| Model | Ekstraksi, polaritas | Relasi |
|---|---|---|
| Qwen3.5 397B non-thinking, DeepSeek V4.1 Flash | biaya dari log riset | biaya dari log riset |
| Qwen3.5 397B thinking, Llama 4 Maverick | biaya dari log riset | belum pernah dijalankan; biaya hanya taksiran kasar |

GPT-5.5 dan Luna belum tersedia, karena pada riset dipanggil langsung lewat OpenAI dengan API key lain.

**Pasangan yang dibandingkan** dipilih di halaman Run ANDAL, dan terkunci setelah tahap relasi dimulai:

- **Yang mirip saja (embedding)**, bawaan. Pasangan dikirim ke model relasi bila salah satu CR termasuk 10 tetangga terdekat CR lainnya dan kemiripannya minimal 0,50. Ini baseline riset, bukan parameter final. Pada 44 CR riset: 221 dari 946 pasangan, 11 dari 12 pasangan equivalent tertangkap (acuannya label DeepSeek, bukan manusia), dan prioritas akhirnya sama. Pasangan lain dicatat `tidak dibandingkan` di `pair_similarity.json` dan `21_pair_similarity.csv`, bukan `unrelated`.
- **Semua pasangan**, seperti run riset resmi.

Embedding memakai API key OpenRouter yang sama. Master CR hanya terbentuk bila semua anggotanya saling equivalent, jadi pasangan yang tersaring tidak pernah digabung. Pada data besar, kebutuhan dengan lebih dari sekitar 10 variasi rumusan dapat terpecah karena top-k tetap 10.

Tanpa penyaring, jumlah pasangan tumbuh kuadratik, n(n−1)/2. Dengan rata-rata biaya riset, 44 CR = 946 pasangan (sekitar $0,29), 200 CR = 19.900 pasangan (sekitar $6 dan 4 jam). Dengan embedding, jumlahnya paling banyak 10 kali jumlah CR.

Jawaban yang lolos disimpan per panggilan. Run yang gagal atau dihentikan dilanjutkan tanpa mengulang dan membayar panggilan itu lagi.

## Hasil

Setelah run selesai, **Overview** menyediakan **Unduh semua (ZIP)** dengan isi seperti keluaran skill ANDAL: `ANDAL_Hasil_Lengkap.xlsx`, `CSV_ANDAL/`, `run/` (JSON asli dan `run_results`), gambar (PNG 300 dpi dan SVG), serta execution log. Excel, CSV, dan setiap gambar juga dapat diunduh sendiri. Di komputer, data run ada di `data/<id run>/`; folder ini tidak ikut ke Git.

## Prompt

Halaman **Prompt** menampilkan prompt keempat tahap: template, contoh yang benar-benar dikirim (paling banyak 50 per tahap), model, setelan, dan kode versinya. Prompt tidak dapat diubah dari web, supaya run tetap dapat dibandingkan.

**Nama produk ikut dikirim ke AI**, jadi tulis sama persis di setiap run yang akan dibandingkan. Keterangan lain ditulis di **Catatan run**, yang tidak dikirim.

## Pemeriksaan hasil AI

Pada run yang selesai, halaman **Ekstraksi CR**, **Polaritas**, dan **Konsolidasi** punya tampilan **Periksa** dan **Tabel**. Setiap hasil ditandai Setuju, Tidak setuju (dengan koreksinya), atau Tinjau ulang. CR yang terlewat dapat ditambahkan dengan kutipan yang persis ada di ulasan. Urutan yang disarankan: ekstraksi, polaritas, lalu konsolidasi, karena mengoreksi CR membatalkan tanda di tahap sesudahnya.

**Buat versi terkoreksi** membuat run baru; hasil asli AI tidak diubah. Jawaban run asal dipakai lagi, dan AI hanya ditanya tentang CR yang dikoreksi atau ditambahkan. Jadi, beda hasil kedua versi hanya berasal dari koreksi dan jawaban AI atas CR itu. Yang belum ditandai memakai jawaban AI.

Halaman **Evaluasi** merangkum ketiga tahap: tingkat persetujuan dengan rentang 95% (Wilson), kebutuhan yang ditemukan AI, skor polaritas AI terhadap skor peneliti, dan jenis koreksi. Tersedia Excel dan tiga gambar (PNG 300 dpi dan SVG); semuanya ikut **Unduh semua** dan halaman demo. Kebutuhan yang ditemukan hanya dihitung dari ulasan yang dicentang **Ulasan ini selesai diperiksa**.

Tingkat persetujuan bukan akurasi: penilainya satu orang yang sudah melihat jawaban AI, dan CR yang terlewat tidak ikut dihitung. Pemeriksaan disimpan di `riwayat/<id run>_pemeriksaan.json`, jadi ikut di-commit.

## Dibuka dari perangkat lain

- **Menjalankan analisis di komputer lain** (misalnya di kampus): clone repo ini di sana, lalu jalankan `python run.py`. Di komputer bersama, jangan centang **Simpan di komputer ini** saat mengisi API key.
- **Membagikan hasil:** di halaman Run ANDAL, **Buat halaman demo (ZIP)** mengubah satu run yang selesai menjadi situs statis. Taruh isinya di folder `docs/` repo ini, lalu aktifkan GitHub Pages dari `main` dan `/docs`. Halaman itu tetap terbuka walaupun komputer Anda mati, dan siapa pun yang membukanya dapat membaca teks ulasannya.

## Perbedaan dari run riset

- Prompt polaritas hanya memuat CR produk; pada riset, semua CR ulasan itu ikut dikirim.
- Pembagian pasangan ke dalam batch berbeda, karena tidak ada batch uji awal.
- Run riset resmi membandingkan semua pasangan. Web menyaringnya dengan embedding, kecuali **Semua pasangan** dipilih.
- Embedding dipanggil lewat OpenRouter (penyedia OpenAI), sedangkan riset memanggil OpenAI langsung.
- Pembersih membuang lebih banyak label template daripada run riset.

## Isi folder

| Lokasi | Isi |
|---|---|
| `run.py` | Menyiapkan `.venv` dan menjalankan server |
| `backend/app.py` | Alamat API |
| `backend/runs.py` | Menyimpan, menjalankan, melanjutkan, dan memindahkan run |
| `backend/cleaning.py` | Pembersihan data |
| `backend/demo.py` | Halaman demo statis |
| `backend/figures.py` | Gambar PNG dan SVG |
| `backend/evaluation.py` | Ringkasan pemeriksaan, Excel, dan gambarnya |
| `backend/review.py` | Pemeriksaan peneliti dan versi terkoreksi |
| `backend/sent.py` | Prompt yang dikirim, untuk halaman Prompt |
| `backend/stages.py` | Aturan deterministik ANDAL |
| `backend/llm.py` | Pemanggil OpenRouter dan skema jawaban |
| `backend/config.py` | Daftar model, parameter, perkiraan biaya, ukuran batch |
| `backend/prompts/` | Salinan prompt arsip, tidak diubah |
| `backend/hoq/` | Modul House of Quality: dokumen teknis, EC, CR–EC mapping, atap, dan prioritas teknis; tersedia lewat web dan CLI `python hoq.py`. Prompt produksi dikunci berdasarkan versi yang disetujui. |
| `experiments/ec_direction/` | Eksperimen prompt joint assessment EC terisolasi tanpa web (A–D); tidak mengubah pipeline produksi. |
| `backend/andal/` | Skrip prioritas dan ekspor dari skill |
| `frontend/src/` | Tampilan React (satu file per halaman); hasil build ada di `frontend/dist/` |
| `data/` | Hasil run di komputer ini; tidak masuk Git |
| `riwayat/` | Cadangan run yang selesai; masuk Git |
| `tests/data/` | 30 ulasan pengembangan, vektor embedding, dan hasil risetnya, tanpa ID akun pembeli |

## Mengubah kode

Pengujian tidak memanggil API. Model tiruan menjawab dari hasil riset 30 ulasan di `tests/data/`, lalu hasilnya dibandingkan dengan hasil resmi: 44 kandidat, 36 Master CR, 2 kandidat HoQ, semua skor sama. Prompt, skema, dan setelan model juga dicocokkan dengan run riset.

    .venv/bin/python -m unittest discover tests        (Windows: .venv\Scripts\python)

Untuk mengubah tampilan, pasang Node.js, lalu di `frontend/` jalankan `npm install` dan `npm run dev` selagi `run.py` berjalan. Akhiri dengan `npm run build`, dan commit `dist/`.

## Batas

- Hanya dapat dibuka dari komputer yang menjalankannya. Untuk dipakai bersama perlu login dan pengaturan jaringan.
- Satu run pada satu waktu.
- Teks ulasan dikirim ke OpenRouter dan DeepInfra, dan rumusan CR ke OpenAI bila embedding dipakai. Kolom lain, misalnya nama pembeli, tidak disimpan dan tidak dikirim.

## Rencana

Pipeline CR, EC Discovery, mapping, dan prioritas teknis sudah tersedia; hasil pilot dan evaluasi manusia masih bersifat eksploratif. Per 31 Desember 2026, pengembangan direction EC dipisahkan sementara dari aplikasi untuk menguji hilangnya konteks VOC, definisi EC, dan generalisasi evidence teknis.

### Eksperimen EC tanpa web

Lihat [README eksperimen](experiments/ec_direction/README.md) dan [protokol penelitian](experiments/ec_direction/PROTOCOL.md). Eksperimen memakai CR terkoreksi dan Master EC serta urutan chunk mapping dari pilot Aerostreet Hoops Low 2.0 (30 ulasan), membandingkan empat varian prompt. Jalankan `python experiments/ec_direction/run.py plan` (tanpa API). Prompt produksi dan hasil lama tidak diubah. Integrasi kembali setelah evaluasi dan persetujuan peneliti.
