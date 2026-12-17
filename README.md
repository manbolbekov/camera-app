# Kuzatuv Kameralari

Windows desktop ilovasi: RTSP/IP kameralarni jonli ko‘rish, harakatni aniqlash,
video yozish va saqlangan yozuvlarni ijro etish.

## Ishga tushirish

PowerShell’da loyiha papkasidan:

```powershell
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
.\.venv\Scripts\python.exe .\camera-app.py
```

Ilovada **Kamera qo‘shish** tugmasi orqali kamera nomi va RTSP manzilini kiriting.
Manzil kamerangiz ishlab chiqaruvchisiga xos bo‘ladi, masalan:

```text
rtsp://foydalanuvchi:parol@192.168.1.20:554/stream1
```

Har bir kamera uchun harakat aniqlashni yoqib/o‘chirish va yozishni qo‘lda
boshlash/to‘xtatish mumkin. Harakat aniqlanganda ilova hodisani qayd etib,
yozuvni harakat tugagach sakkiz soniyadan keyin yakunlaydi. Yozuvlar Windows
foydalanuvchisining lokal `AppData\Local\KuzatuvKameralari\recordings` papkasida
saqlanadi va tizimdagi standart video pleerda ochiladi.

Kamera manzillari, shu jumladan manzil ichiga kiritilgan parol, lokal
`AppData\Local\KuzatuvKameralari\cameras.json` sozlama faylida matn ko‘rinishida
saqlanadi. Bu faylni boshqalar bilan ulashmang.
