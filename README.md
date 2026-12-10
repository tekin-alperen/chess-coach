# Chess Coach

Chess.com (ve istersen Lichess) oyunlarını her gün çeker, Stockfish ile tarar, hataları türlerine ayırır ve gelişimini gösterir.

## Railway kurulumu
1. Bu klasörü bir GitHub deposuna yükle. Railway'de **New Project > Deploy from GitHub repo** ile bağla. Dockerfile otomatik bulunur, Stockfish içine kurulur.
2. Aynı projeye **Postgres** ekle (New > Database > PostgreSQL).
3. Uygulama servisinin **Variables** kısmına `DATABASE_URL` ekle ve değer olarak `${{Postgres.DATABASE_URL}}` yaz.
4. **Settings > Networking > Generate Domain** ile bir adres al ve aç.
5. Sayfayı aç. İlk açılışta oyunlar kendiliğinden inip analiz edilmeye başlar. 3 aylık oyunların taranması oyun sayına göre bir süre alır, sayfa bu sırada dolar.

Sonrasında her gün 09:00 UTC'de (New York saatiyle sabah 4) yeni oyunlar kendiliğinden çekilir. İstediğin zaman **Şimdi güncelle** de diyebilirsin.

## Profil
Kimin oyunlarının analiz edileceği kodda değil, `profile.json` dosyasında yazar:

    { "chesscom_username": "alperentekn", "lichess_username": "", "history_days": 90 }

Değiştirmek için bu dosyayı düzenleyip push etmen yeter. Railway'de `CHESSCOM_USERNAME`, `LICHESS_USERNAME` ya da `HISTORY_DAYS` değişkeni verirsen dosyadaki değerin yerine o kullanılır.

İstersen Railway'de şu değişkenleri de verebilirsin, hepsi isteğe bağlı:
- `SYNC_HOUR_UTC`: günlük çalışma saati, varsayılan 9.
- `ANALYSIS_DEPTH`: Stockfish derinliği, varsayılan 12. Düşürürsen hızlanır, yükseltirsen daha isabetli olur.
- `ENGINE_THREADS`: Stockfish çekirdek sayısı, varsayılan 1.

## Her tempo kendi kurallarıyla değerlendirilir
Özet sayfasında Bullet, Blitz, Rapid ve Günlük ayrı sekmelerdir. Kurallar `app/tempo.py` içinde:

| Tempo | Hata sayılan düşüş | Zaman baskısı |
|---|---|---|
| Bullet | kazanma şansında %30+ (sadece büyük hatalar) | 10 sn ya da sürenin %15'i altı |
| Blitz | %20+ | 20 sn ya da sürenin %10'u altı |
| Rapid | %10+ (küçük yanlışlıklar da) | 60 sn ya da sürenin %10'u altı |
| Günlük | %10+ | yok |

Saatli tempolarda ayrıca zamandan kaybedilen oyunlar, bunların kaçında pozisyonun iyi olduğu, rakibin süresi bitince kazanılan oyunlar ve ilk 10 hamlede harcanan süre gösterilir.

## Hata türleri nasıl belirleniyor
Hamle, o tempodaki eşiği aşacak kadar kazanma şansı kaybettiriyorsa türüne bakılır:
- **Boşta taş bırakma:** Hamlenden sonra rakibin en iyi cevabı korumasız ya da ucuza alınabilen bir taşını alıyor.
- **Rakibin tehdidini görmeme:** Taş zaten tehdit altındaydı ve görmedin, mat tehdidini kaçırdın ya da şah çekmeyi hesaplamadın.
- **Kaçırılan taktik:** Senin için bir mat, taş alma ya da şahla kazandıran hamle vardı ve oynamadın.
- Kalan hatalar oyunun evresine göre ayrılır: **açılış hatası**, **orta oyunda plansızlık** ya da **oyun sonu hatası**.

Bu ayrım basit kurallara dayanıyor, kusursuz değil. Ama aynı türün haftadan haftaya nasıl değiştiğini görmek için yeterli.

## Yerelde çalıştırma
    pip install -r requirements.txt     # ve Stockfish kur (STOCKFISH_PATH ile yolunu ver)
    uvicorn app.main:app --reload
