# Damla kurulum

Bu kurulum bir kere yapılır, toplam 10-15 dakika sürer.

## 1. GitHub'da gizli depo aç

1. github.com → sağ üstte **+** → **New repository**.
2. Ad: `damla`, **Private** seç, **Create repository**.
3. Bu klasördeki dosyaları o depoya yükle. En az şunlar olmalı:
   `.github/workflows/damla.yml`, `worker/probe.py`, `worker/compress.sh`, `worker/settings.py`.

   Bilgisayardan (Git kuruluysa), bu klasörde:
   ```
   git init -b main
   git add .
   git commit -m "Damla"
   git remote add origin https://github.com/KULLANICI_ADIN/damla.git
   git push -u origin main
   ```

## 2. YouTube çerezini ekle (engel yememek için)

Asıl hesabını değil, **yan bir Google hesabını** kullan.

1. Tarayıcıya "Get cookies.txt LOCALLY" eklentisini kur.
2. Gizli pencerede (incognito) youtube.com'a yan hesabınla gir.
3. Eklentiyle youtube.com çerezlerini **Netscape** biçiminde dışa aktar.
4. Gizli pencereyi **kapat**. YouTube o pencerede kalırsa çerezi yeniler ve eskisi geçersiz olur.
5. GitHub'da deponda: **Settings → Secrets and variables → Actions → New repository secret**.
   - Ad: `YT_COOKIES`
   - Değer: çerez dosyasının tüm içeriği.

Çerez birkaç hafta sonra eskiyebilir. "Bilgi alınamadı" hatası artarsa bu adımı tekrarla.

## 3. GitHub anahtarı (token) oluştur

1. github.com → **Settings → Developer settings → Personal access tokens → Fine-grained tokens → Generate new token**.
2. **Repository access:** Only select repositories → `damla`.
3. **Permissions:**
   - Actions: **Read and write**
   - Contents: **Read and write**
4. Oluştur ve anahtarı kopyala.

## 4. Uygulamayı aç

- Bir kere: `pip install cryptography`
- `Damla.bat` dosyasına çift tıkla. Tarayıcıda `http://127.0.0.1:8766` açılır.
- Sağ üstteki dişliye bas:
  - Depo: `KULLANICI_ADIN/damla`
  - Anahtar: kopyaladığın token
- Kaydet.

## Kullanım

1. YouTube linkini yapıştır, **Video** ya da **Ses** seç, **Boyutuna bak** de.
2. 1-2 dakika sonra tahmini boyut gelir. Uygunsa **Hazırla**, değilse **Vazgeç**.
3. Sıkıştırma GitHub'da yapılır. 1 saatlik video 1-2 saat sürebilir. Uygulama açık kaldığı sürece hazır olunca kendiliğinden iner.
4. Listeden tıkla, izle.

Kısayollar: Boşluk oynat/durdur · ← → 5 sn · J / L 10 sn · ↑ ↓ ses · M sessiz · F tam ekran · < > hız · 0-9 videonun o yüzdesine git.

## Ayarlar

Boyut ayarları `worker/settings.py` dosyasında:
- `VIDEO_KBPS = 75`: görüntü kalitesi. Artarsa görüntü güzelleşir, dosya büyür.
- `AUDIO_ONLY_KBPS = 32`: ses bölümünün kalitesi.

Değiştirirsen dosyayı GitHub'a tekrar yükle.

## Bilmen gerekenler

- Gizli depoda GitHub ayda yaklaşık 2000 dakika ücretsiz süre veriyor. Kabaca 15-30 saatlik video eder.
- Tek işlem en fazla yaklaşık 6 saat sürebilir. Çok uzun videolar (3 saatten fazla) yarıda kalabilir.
- Uygulama GitHub'a 20 saniyede bir küçük bir soru sorar. Bu, video başına birkaç KB veri harcar.
- Kota sayacı sadece video ve ses dosyalarını sayar.
- Hazır dosyalar `data/media` klasöründe durur. İzleyince **Sil** ile yer açabilirsin.
