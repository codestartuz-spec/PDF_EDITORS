# PDF Muharrir

Brauzer ichida ishlaydigan PDF dastur: kesish, birlashtirish, taxrirlash, skanerni tozalash, Excel va Word'ga o'tkazish.
PDF fayllar serverga yuborilmaydi va hech qayerda saqlanmaydi.

## Ishga tushirish

`ishga_tushirish.bat` faylini ikki marta bosing yoki:

    python app.py

Sayt http://localhost:8000 manzilida ochiladi. Python 3.9 yoki yangirog'i kifoya, `pip install` kerak emas.

## Imkoniyatlar

| Oyna | Nima qiladi |
|---|---|
| Sahifalar | fayllarni birlashtirish, sahifalarni surib tartiblash, burish, o'chirish, nusxalash, ajratib olish; skanerni to'g'rilash, fonini tozalash, matnini tanish |
| Taxrirlash | mavjud satrni o'zgartirish, surish va kattalashtirish, jadval yoki belgilangan qismni ko'chirish, matn, rasm (qirqib), imzo va muhr qo'yish, joyni butunlay o'chirish, belgilash, belgilangan qismni boshqa sahifaga o'tkazish yoki rasm qilib saqlash, chetini kesish |
| Excel va Word | jadval va matnni o'qish, skanerni tanish (OCR), ekranda tuzatish, `.xlsx` va `.docx` yuklab olish |
| Yuklab olish | bitta PDF, kerakli sahifalar, bo'laklar (ZIP), PNG, qidiriladigan PDF, hajmini kichraytirish |

Tugallanmagan ish brauzerning o'z xotirasida (IndexedDB) 7 kungacha turadi, keyin o'chadi. Serverga yuborilmaydi.

## Tuzilishi

- `app.py` - server, faqat Python standart kutubxonasi. Faqat fayl tarqatadi, yuklash yo'li yo'q.
- `web/engine/` - PDF yadrosi, Python. Brauzerda Pyodide (WebAssembly) orqali ishlaydi.
- `web/js/` - interfeys. Sichqoncha, chizish va oynalar uchun JavaScript kerak.
- `web/vendor/` - tayyor kutubxonalar (58 MB). `python tools/vendor.py` ularni qaytadan yuklab oladi.
- `tests/` - sinovlar: `pip install pytest pypdfium2 pillow numpy fonttools xlsxwriter openpyxl reportlab pypdf`, keyin `pytest`.

## Serverga qo'yish

Butun papkani ko'chiring. cPanel'da "Setup Python App" `passenger_wsgi.py` ni ishga tushiradi,
boshqa serverda `gunicorn app:application`. Sayt qidiruv tizimlariga yopiq (noindex), lekin parol yo'q:
havolani bilgan odam ochishi mumkin.

## Kutubxonalar litsenziyasi

Hammasi bepul: Pyodide (MPL-2.0), PDFium va pypdfium2 (BSD-3 / Apache-2.0), NumPy (BSD-3),
Pillow (MIT-CMU), fontTools (MIT), pypdf (BSD-3), XlsxWriter (BSD-2), Tesseract va tesseract.js (Apache-2.0),
Liberation va Onest shriftlari (OFL), Lucide belgilar (ISC).
