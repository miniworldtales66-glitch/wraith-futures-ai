# WRAITH FUTURES AI

Bot Telegram **signal** berbasis Smart Money Concepts (SMC) multi-timeframe untuk
kontrak **USDT-M Futures MEXC**. Berjalan di **GitHub Actions** — tanpa laptop, VPS,
atau server berbayar.

> ⚠️ **Bot ini hanya menganalisis dan mengirim signal.** Tidak ada kode untuk membuka,
> menutup, atau mengeksekusi order, dan tidak ada API key trading. Signal adalah hasil
> analisis teknikal, **bukan jaminan profit**. Strategi **belum di-backtest**, jadi tidak
> ada klaim profitabilitas.

---

## 1. Fitur

- 3 konfigurasi strategi independen (ON/OFF dari Telegram): **D1 → H1**, **H4 → M15**, **H1 → M5**.
- HTF wajib: **Order Block + FVG + BOS**. Lalu harga harus menyentuh OB HTF.
- LTF (baru dipantau setelah OB HTF tersentuh): **Order Block + FVG + CHoCH**, lalu entry di zona OB LTF.
- SL di luar OB LTF + buffer (bisa diatur), TP default **RR 1:4** (bisa 1:2 – 1:5).
- Memindai **seluruh** kontrak USDT-M, dengan filter aktif / data lengkap / likuiditas.
- Menu **ReplyKeyboard persisten** di bawah chat (tanpa perlu mengetik perintah).
- Pengaturan, offset Telegram, dan riwayat signal **tersimpan permanen** (branch `bot-state`).
- Pencegahan signal ganda: `Symbol + HTF + LTF + Timestamp Candle + Arah + Setup ID`.
- 149 tes otomatis.

## 2. Keterbatasan (jujur, harap dibaca)

1. **Bukan bot yang selalu online.** GitHub Actions hanya menjalankan workflow sesekali. Jadwal
   minimum **5 menit** dan sering **tertunda** (kadang 10–30 menit) saat server GitHub sibuk.
2. **Tombol tidak merespons instan.** Tombol yang Anda tekan baru dibaca saat workflow
   berikutnya berjalan. Selama itu, Telegram menyimpan pesan Anda (hingga 24 jam), lalu bot
   membalas semuanya satu per satu. Offset disimpan agar tidak ada pesan diproses dua kali.
3. **Signal tidak real-time.** Signal dikirim setelah candle LTF yang menyentuh OB **close**
   (tidak memakai candle berjalan). Pada M5/M15, harga bisa sudah bergerak jauh saat Anda membaca.
4. **Mode "mendengarkan"**: tiap eksekusi tetap membaca tombol selama `listen_seconds` (default 90
   detik) setelah memindai, supaya tombol yang ditekan saat itu langsung dibalas. Ini menambah
   pemakaian menit Actions. Repository **publik** gratis tanpa batas menit; repository privat memakai
   kuota gratis bulanan (bisa habis). Kurangi dengan variabel `WRAITH_LISTEN_SECONDS=0`.
5. Jadwal GitHub otomatis **dinonaktifkan** bila repository tidak ada aktivitas selama 60 hari.
   Buka tab Actions dan aktifkan kembali bila itu terjadi.
6. Pemindaian dibatasi waktu (±150 detik per putaran). Jika ada ratusan pair, pair sisanya
   dilanjutkan di putaran berikutnya (rotasi otomatis), sehingga satu pair tidak dipindai tiap 5 menit.
   Pair yang sudah punya setup aktif selalu diprioritaskan.
7. **Algoritma SMC di sini adalah satu interpretasi yang terdokumentasi, bukan definisi
   universal.** Trader SMC lain bisa menentukan OB/BOS/CHoCH secara berbeda.
8. **Belum ada backtest.** Jangan menganggap hasilnya menguntungkan.
9. Klien MEXC **belum diuji terhadap API MEXC sungguhan** saat proyek ini dibuat (lingkungan
   pengembangan tidak bisa mengakses MEXC). Format respons mengikuti dokumentasi publik MEXC dan
   diuji dengan data tiruan. **Lakukan uji pertama (Bagian 8) dan periksa log.** Jika MEXC
   mengubah API, bagian `scanner/market_data.py` mungkin perlu disesuaikan.
10. Bila MEXC memblokir IP server GitHub (kadang terjadi pada API tertentu), scanner akan
    mencatat error di log dan tidak mengirim signal palsu.

## 3. Algoritma deteksi (semua dapat dikonfigurasi di `config.py`)

| Konsep | Definisi yang dipakai |
|---|---|
| Swing High/Low | Fractal: high lebih tinggi dari `left` candle kiri dan ≥ `right` candle kanan. Baru diketahui setelah `right` candle berikutnya close. |
| BOS | **Close** menembus swing terkonfirmasi terbaru **searah** tren sebelumnya (atau penembusan pertama). |
| CHoCH | **Close** menembus swing **berlawanan** dengan tren sebelumnya. |
| Order Block | Candle berlawanan warna **terakhir** sebelum titik awal impuls yang menembus struktur (mundur maks. `ob_lookback`). Bukan setiap candle berlawanan warna. |
| FVG | 3 candle: bullish `low[i+1] > high[i-1]`, bearish `high[i+1] < low[i-1]`; harus muncul tepat setelah OB (maks. `fvg_max_gap` candle). |
| Mitigasi OB | Candle yang rentangnya masuk zona. |
| Invalidasi OB | Candle **close** menembus sisi jauh zona (bullish: di bawah batas bawah). |
| Anti look-ahead | Struktur dibaca candle demi candle; swing hanya dipakai setelah terkonfirmasi. Ada tes yang memotong data dan membuktikan hasilnya identik. |

Parameter default: swing 3/3 (D1: 2/2), `ob_lookback=3`, `fvg_max_gap=3`, FVG minimum 0.03%.

**Aturan entry/SL/TP**
- LONG: SL = batas bawah OB LTF − buffer; TP = batas atas OB + RR × (batas atas − SL).
- SHORT: simetris (SL di atas batas atas OB + buffer).
- Acuan risiko memakai sisi zona terjauh dari SL, sehingga TP minimal bernilai RR yang
  dipilih untuk seluruh rentang entry (entry lebih dalam di zona = RR sebenarnya lebih besar).
- Signal **tidak dikirim** jika zona OB LTF lebih lebar dari 2.5%, risiko > 3%, hitungan
  tidak konsisten, OB LTF tidak beririsan dengan OB HTF, OB sudah invalid, atau sentuhan OB LTF
  sudah lebih dari 3 candle lalu.

## 4. Struktur proyek

```
wraith-futures-ai/
├── main.py                  # satu siklus: baca tombol -> scan -> simpan state
├── config.py                # semua parameter + pembacaan rahasia dari environment
├── requirements.txt
├── scanner/
│   ├── market_data.py       # klien API publik MEXC (GET saja), candle closed
│   ├── market_filter.py     # filter aktif / data lengkap / likuiditas
│   ├── structure.py         # swing, BOS, CHoCH
│   ├── order_block.py       # OB, mitigasi, invalidasi
│   ├── imbalance.py         # FVG
│   ├── smc.py               # gabungan struktur + OB + FVG
│   ├── signal_engine.py     # alur HTF -> LTF -> entry/SL/TP
│   └── runner.py            # pemindaian pasar + anti duplikasi
├── telegram_bot/
│   ├── client.py            # Telegram Bot API (getUpdates + offset)
│   ├── handlers.py          # logika tombol + otorisasi
│   ├── keyboards.py         # ReplyKeyboard persisten
│   └── messages.py          # seluruh teks Bahasa Indonesia
├── storage/state_manager.py # state JSON persisten
├── tests/                   # 149 tes
└── .github/workflows/
    ├── scanner.yml          # jadwal 5 menit + manual
    └── tests.yml            # menjalankan tes saat push
```

## 5. Cara kerja di GitHub Actions

```
tiap ±5 menit:
  1. ambil kode  ->  muat state dari branch "bot-state"
  2. baca tombol Telegram yang menumpuk (getUpdates, offset tersimpan) dan balas
  3. bila scanner AKTIF: pindai pasar MEXC, kirim signal baru
  4. simpan state kembali ke branch "bot-state"
```

Runner Actions selalu bersih di awal, jadi state **tidak** disimpan di file lokal runner,
melainkan di branch `bot-state` pada repository Anda (satu commit yatim yang ditimpa tiap
eksekusi, sehingga ukuran repository tetap kecil). `concurrency` memastikan hanya satu
eksekusi berjalan pada satu waktu.

Keamanan: hanya `TELEGRAM_CHAT_ID` yang terdaftar yang bisa mengontrol bot. Pesan dari chat
lain dibalas "Akses ditolak" tanpa mengubah apa pun. Opsional: isi `TELEGRAM_ADMIN_IDS`
untuk membatasi ke user ID tertentu (berguna bila bot dipakai di grup).

## 6. Instalasi dari HP Android (tanpa laptop)

### 6.1 Buat bot lewat BotFather
1. Buka Telegram, cari **@BotFather** (centang biru), tekan **Start**.
2. Kirim `/newbot`.
3. Ketik nama bot, mis. `Wraith Futures AI`.
4. Ketik username bot, harus berakhiran `bot`, mis. `wraith_futures_ai_bot`.
5. BotFather membalas **token** berbentuk `1234567890:AAxxxx...`. **Salin dan rahasiakan.**
   Jangan dibagikan atau ditempel di chat/publik. Jika bocor: kirim `/revoke` ke BotFather.
6. Buka bot baru Anda, tekan **Start** sekali (supaya bot boleh mengirim pesan ke Anda).

### 6.2 Dapatkan Chat ID
1. Di Telegram cari **@userinfobot** (atau **@RawDataBot**), tekan **Start**.
2. Bot membalas data akun; salin angka pada **Id** (mis. `123456789`). Itulah `TELEGRAM_CHAT_ID`.
3. Untuk grup: tambahkan bot Anda dan @RawDataBot ke grup, lihat `chat id` (diawali minus,
   mis. `-100123...`). Disarankan pakai chat pribadi.

### 6.3 Siapkan repository GitHub
1. Buka browser HP (disarankan mode **"Situs desktop"** di menu Chrome ⋮ agar tombol GitHub lengkap).
2. Masuk/daftar di **github.com**.
3. Tekan **+** → **New repository**. Nama: `wraith-futures-ai`. Pilih **Public**
   (Actions gratis tanpa batas menit) atau **Private**. Tekan **Create repository**.
4. **Unggah proyek.** Dari HP, GitHub tidak bisa mengunggah ZIP lalu mengekstraknya otomatis.
   Pilih salah satu cara:
   - **Cara A (disarankan): ekstrak ZIP di HP dulu.** Buka file `wraith-futures-ai.zip` di aplikasi
     **Files** / **ZArchiver** → *Ekstrak*. Di repository GitHub tekan **Add file → Upload files**,
     lalu pilih **seluruh isi folder** hasil ekstrak (termasuk subfolder `scanner`, `telegram_bot`,
     `storage`, `tests`). Tekan **Commit changes**.
   - **Cara B: aplikasi Termux/Working Copy** bila Anda terbiasa dengan git.
5. ⚠️ **Folder tersembunyi `.github`** (berisi workflow) sering tidak ikut terpilih di pemilih file
   Android. Cek di repository: harus ada `.github/workflows/scanner.yml`. Jika belum ada:
   **Add file → Create new file**, ketik nama `.github/workflows/scanner.yml` (tanda `/` otomatis
   membuat folder), tempel isi file itu, lalu **Commit**. Lakukan hal sama untuk `tests.yml` (opsional)
   dan `.gitignore`.
6. Pastikan di halaman utama repository terlihat: `main.py`, `config.py`, `requirements.txt`,
   folder `scanner`, `telegram_bot`, `storage`, `tests`, dan `.github`.

### 6.4 Masukkan rahasia ke GitHub Secrets
1. Di repository tekan tab **Settings** (di HP mungkin di menu ⋯ / geser tab ke kanan).
2. Menu kiri: **Secrets and variables → Actions**.
3. Tekan **New repository secret**.
4. **Name:** `BOT_TOKEN` — **Secret:** tempel token BotFather → **Add secret**.
5. Tekan **New repository secret** lagi. **Name:** `TELEGRAM_CHAT_ID` — **Secret:** angka chat ID → **Add secret**.
6. (Opsional) `TELEGRAM_ADMIN_IDS` — user ID yang boleh mengontrol (pisahkan koma).

> Jangan pernah menulis token di file kode atau di Issue/komentar. Nama secret harus **persis** seperti di atas.

### 6.5 Izinkan Actions menulis state
1. **Settings → Actions → General**.
2. Bagian **Workflow permissions**: pilih **Read and write permissions** → **Save**.
3. Bagian **Actions permissions**: pastikan **Allow all actions and reusable workflows** aktif.

## 7. Menjalankan GitHub Actions — tombol demi tombol

1. Buka repository → tab **Actions**.
2. Jika ada tombol hijau **"I understand my workflows, go ahead and enable them"**, tekan.
3. Di daftar kiri pilih **WRAITH FUTURES AI - Scanner**.
4. Tekan **Run workflow** (kanan) → kolom *listen_seconds* biarkan `90` → tekan tombol hijau **Run workflow**.
5. Muat ulang halaman; muncul baris baru berstatus kuning (berjalan). Tekan baris itu → tekan job **scan**.
6. Tunggu sampai ✅ hijau (±1–3 menit; lebih lama jika `listen_seconds` besar).
7. Buka Telegram → bot Anda → kirim **`/start`** sekali (hanya untuk memunculkan keyboard). Selanjutnya
   cukup pakai tombol. Tombol baru dibalas saat workflow berikutnya berjalan, atau jalankan manual lagi
   (langkah 4) dan tekan tombol di Telegram **selama 90 detik** workflow berjalan agar langsung dibalas.
8. Tekan **🔎 Mulai Scanner**. Setelah itu workflow terjadwal (±5 menit) akan memindai otomatis.
9. Untuk mengecek hasil: tombol **📊 Status Scanner**, **📡 Sinyal Terbaru**, **💹 Daftar Pair**.

> Tidak perlu mengetik perintah selain `/start` pertama kali (hanya untuk menampilkan menu).

## 8. Uji pertama (wajib) dan cara memeriksa log

Setelah run pertama, periksa log untuk memastikan MEXC dapat dijangkau:

1. **Actions →** pilih run terbaru → job **scan**.
2. Buka langkah **"Jalankan bot (tombol Telegram + scanner)"** (tekan panah untuk memperluas).
3. Cari baris:
   - `Memulai pemindaian ...` lalu `Pemindaian selesai: layak=N dipindai=M error=E signal=S`
   - `layak` seharusnya ratusan (jumlah pair yang lolos filter). Jika `layak=0`, periksa Bagian 9.
4. Bila langkah berwarna ❌ merah, buka langkah itu dan baca baris terakhir (lihat tabel di bawah).

## 9. Pemecahan masalah

| Gejala di log / Telegram | Penyebab | Solusi |
|---|---|---|
| `BOT_TOKEN belum diatur` | Secret salah nama / belum dibuat | Buat ulang secret `BOT_TOKEN` (huruf besar semua) |
| `TELEGRAM_CHAT_ID belum diatur` | Secret belum dibuat | Buat secret `TELEGRAM_CHAT_ID` |
| `Telegram bermasalah: ... Unauthorized` | Token salah / sudah di-revoke | Salin token baru dari BotFather, perbarui secret |
| `... chat not found` / pesan tak masuk | Anda belum menekan Start di bot | Buka bot, tekan Start; cek Chat ID |
| `Akses ditolak` di Telegram | Chat ID tidak cocok dengan secret | Perbaiki `TELEGRAM_CHAT_ID` |
| `Gagal mengambil daftar kontrak: ...` | MEXC tidak terjangkau / memblokir / API berubah | Tunggu & coba lagi; bila terus, buka issue pada `scanner/market_data.py` |
| `API MEXC terus gagal (12 kali beruntun)` | Gangguan jaringan / rate limit | Otomatis dicoba lagi di siklus berikutnya |
| `Permission denied ... bot-state` / push gagal | Izin tulis belum aktif | Bagian 6.5 langkah 2 (Read and write) |
| Workflow tidak jalan terjadwal | Repo baru/jadwal tertunda / nonaktif 60 hari | Jalankan manual sekali; cek tab Actions |
| Tombol tidak merespons | Normal: menunggu siklus berikutnya | Tunggu ±5–10 menit atau jalankan manual |
| Tidak ada signal berhari-hari | Syarat SMC ketat (sengaja) | Wajar; longgarkan filter likuiditas atau aktifkan lebih banyak strategi |

Menjalankan tes: tab **Actions → WRAITH FUTURES AI - Tes → Run workflow** (menjalankan `pytest`).

## 10. Menu Telegram

| Tombol | Fungsi |
|---|---|
| 🔎 Mulai Scanner | Mengaktifkan pemindaian sesuai strategi aktif |
| ⏸️ Hentikan Scanner | Menghentikan pemindaian |
| ⚙️ Pengaturan Strategi | D1→H1, H4→M15, H1→M5 ON/OFF, Risk Reward (1:2–1:5), Buffer SL (0.05–0.50%), Filter likuiditas (turnover 24 jam), Kembali |
| 📊 Status Scanner | Status, jumlah pair, setup HTF, OB ditunggu, LTF dipantau, signal terkirim, waktu scan terakhir |
| 📡 Sinyal Terbaru | 5 signal terakhir beserta detail analisis |
| 📈 Statistik Signal | LONG, SHORT, setup valid/invalid, total terkirim |
| 💹 Daftar Pair | Pair yang dipantau dan status analisisnya |
| ℹ️ Bantuan | Panduan seluruh tombol |

Semua pengaturan tersimpan permanen dan tidak kembali ke default saat workflow berjalan ulang.

## 11. Pengembangan lokal (opsional)

```bash
pip install -r requirements-dev.txt
python -m pytest                       # jalankan 149 tes
python main.py run --dry-run --no-scan # cetak ke layar, tanpa Telegram
```

Variabel opsional (Settings → Secrets and variables → Actions → **Variables**):
`WRAITH_LISTEN_SECONDS` (default 90), `WRAITH_SCAN_BUDGET_SECONDS` (default 150).

## 12. Lisensi dan penafian

Proyek edukasi. Trading futures berleverage berisiko tinggi dan dapat menyebabkan kehilangan
seluruh modal. Gunakan hasil bot sebagai bahan analisis, bukan nasihat keuangan.
