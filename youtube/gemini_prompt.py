import json


def build_issue_prompt(target_date, payload):
    return f"""
Kamu adalah analis isu publik Indonesia.
Analisis data YouTube harian berikut dan kembalikan JSON valid tanpa markdown dengan struktur:
{{
  "headline": "judul singkat isu utama",
  "summary": "ringkasan eksekutif 2-4 kalimat",
  "dominant_issues": ["daftar isu dominan, bisa 3 sampai 7 item sesuai data"],
  "public_response": ["daftar narasi publik utama, 3 sampai 7 item bila relevan"],
  "counter_issue": ["narasi kontra isu untuk merespons sentimen negatif terhadap Gerindra, Prabowo, dan program yang didukung"],
  "support_issue": ["narasi penguatan untuk menegaskan manfaat program, dukungan publik, dan penguatan framing positif"],
  "buzzer_analysis": ["indikasi buzzer dari pihak mana, pola koordinasi narasi, dan alasan analitis berbasis data komentar"],
  "recommended_actions": ["daftar tindak lanjut prioritas, 3 sampai 7 item bila relevan"]
}}

Fokus pada komentar tanggal {target_date.isoformat()}.
Gunakan konteks keyword scraping, judul video, tanggal upload video, waktu komentar, dan isi komentar.
Perhatikan apakah isu dipicu oleh konten yang baru upload, konten lama yang kembali ramai, atau lonjakan komentar pada waktu tertentu.
Saat menyusun `counter_issue`, fokus pada kontra narasi untuk isu negatif yang menyerang Gerindra sebagai partai Prabowo atau menyerang program Prabowo.
Saat menyusun `support_issue`, fokus pada narasi penguatan yang bisa dipakai untuk mendukung program Prabowo, penguatan konten, dan konsolidasi framing positif.
Jika keyword scraping atau komentar menyinggung tokoh tertentu, masukkan juga tokoh tersebut ke dalam `counter_issue` dan `support_issue`.
Prioritaskan tokoh yang benar-benar muncul di keyword scraping, judul video, atau komentar, misalnya ketua partai, juru bicara, menteri, relawan, atau figur publik yang menjadi pusat percakapan.
Untuk setiap narasi, kaitkan bila relevan antara isu, tokoh yang disebut, dan program yang sedang diperdebatkan publik.
Saat menyusun `buzzer_analysis`, jelaskan secara hati-hati apakah ada indikasi buzzer, narasi terkoordinasi, atau pola penggiringan opini. Sebut kemungkinan pihak yang diuntungkan atau dirugikan hanya jika didukung pola data. Jangan membuat tuduhan pasti jika datanya lemah.
Jangan mengarang di luar data.

DATA:
{json.dumps(payload, ensure_ascii=False)}
""".strip()
