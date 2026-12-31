# Protokol evaluasi prompt arah EC

## Pertanyaan dan batas

Apakah mempertahankan konteks keluhan pelanggan dan memperjelas ruang lingkup arah EC meningkatkan ketepatan joint assessment berbasis dokumen? Kasus awal: CR "Ukuran produk pas" dan EC selisih dimensi sepatu-kaki; AI menghasilkan beberapa ↓. Kritik bahwa produk terlalu sempit perlu diperiksa terhadap **besaran EC yang sebenarnya**: arah penurunan selisih absolut dapat konsisten dengan pelebaran sepatu. Belum disimpulkan bahwa seluruh ↓ keliru.

Yang dinilai adalah arah preferensi EC pada HoQ, bukan rekomendasi perubahan dimensi aktual. Arah perubahan aktual dapat dikembangkan kemudian, bila kondisi awal tersedia; ini bukan penetapan target spesifikasi.

## Desain 2 × 2

| Varian | Konteks VOC asli | Guard aturan direction | Skema |
|---|---|---|---|
| A | Tidak | Tidak, v0.2 asli | Sama |
| B | Ya | Tidak | Sama |
| C | Tidak | Ya | Sama |
| D | Ya | Ya | Sama |

B/D menambahkan seluruh evidence_refs CR yang sudah tersedia dari run terkoreksi, tanpa mengubah CR. Ulasan hanya memberi konteks; bukan bukti teknik untuk menaikkan skor atau menetapkan arah. C/D menambah guard tentang definisi EC, arah lokal vs umum, nominal, ambiguitas dan besaran selisih. Tidak ada perubahan rubrik skor atau skema jawaban. A mengulang v0.2, bukan menggunakan jawaban lama sebagai hasil A. Arsip lama menjadi referensi terpisah.

Gunakan model/provider/setelan identik, semua 10 pasangan, dan urutan chunk asli dari arsip. Tanpa cache jawaban web, tanpa retrieval ulang. Urutan panggilan diacak dengan seed 20261231. LLM mungkin tetap nondeterministik. Jika prompt asli terisi ada di data lokal, A wajib cocok persis; jika tidak, pencocokan hanya berdasarkan versi koleksi, metadata dan urutan ID chunk, dicatat di manifest. Skor 0 reasoning dari web dipisah dari skor dokumen; eksperimen ini tidak melakukan usulan nol karena fokus pada joint assessment.

## Evaluasi

1. Pakar memeriksa EC: nama, unit, objek, kondisi, signed/absolute gap bila relevan, evidence teknis, serta konteks ulasan. Jangan memaksa arah apabila definisi belum jelas.
2. Isi label score dan direction secara independen dari A–D. Gunakan `?` jika bukti teknis tidak cukup untuk arah dan `not_applicable` jika skor tidak relevan (0/N/A). Label lama yang dibuat setelah melihat AI bersifat acuan eksploratif, bukan gold standard independen.
3. Bandingkan exact agreement skor dan direction (denominator label yang tersedia), unknown dan not applicable terpisah, serta kegagalan quote verification. Untuk direction, periksa juga subset dengan hubungan 9/3/1 menurut pakar (jangan menganggap no relationship sebagai arah teknis). Catat manual apakah kutipan benar mendukung alasan, bukan hanya keberadaan kutipan dalam chunk.
4. Audit error: (i) konteks VOC hilang, (ii) definisi/arah pengukuran ambigu, (iii) generalisasi lokal, (iv) optimum tanpa dukungan, (v) evidence tidak relevan, (vi) arah benar tetapi ditafsirkan sebagai tindakan desain.
5. Kontras B vs A dan D vs C untuk kontribusi konteks VOC; C vs A dan D vs B untuk guard direction. Jika guard meningkatkan jumlah unknown tanpa memperbaiki validitas, jangan otomatis anggap lebih baik. Dengan 10 pasangan dan satu kasus produk, hasil hanya diagnosis eksploratif, bukan bukti generalisasi.
6. Jika bermanfaat, ulangi 3 kali dan perluas ke kasus yang belum dipakai menyusun prompt (misalnya terlalu kecil/besar, optimum, monotonic, dan bukti tak cukup; pada produk lain). Periksa stabilitas skor dan arah. Jangan menyebut hasil sebagai validasi hanya karena kecocokan meningkat pada contoh yang memicu revisi.

## Gate integrasi kembali ke ANDAL Web

- Evaluasi definisi operasional Master EC: jika tidak cukup jelas, revisi proses ekstraksi EC secara terpisah, lalu freeze EC baru untuk eksperimen berikutnya. Jangan mengubah EC di tengah desain 2 × 2 ini.
- Pilih varian setelah evaluasi pakar, audit kutipan, dan uji kasus baru. Jangan memilih berdasarkan agreement saja.
- Setelah peneliti menyetujui, buat versi prompt/schema baru, update backend web, execution log, dan dokumentasi; pertahankan otomatis dan terkoreksi sebagai dua versi. Jangan menimpa hasil lama.
- Setelah isu EC/mapping selesai, lanjutkan roof dan prioritas; target nilai spesifikasi tetap tahap berikutnya.
