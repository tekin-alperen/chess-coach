"""Each time control is judged by its own rules.

Bullet: there is no time to calculate deeply, so only real blunders count as mistakes and
clock handling is judged separately. Blitz sits in between. Rapid and daily games give time
to think, so smaller inaccuracies count too and time trouble means something else."""

GROUPS = {"ultraBullet": "bullet", "bullet": "bullet", "blitz": "blitz", "rapid": "rapid",
          "classical": "rapid", "daily": "daily", "correspondence": "daily"}
ORDER = ["bullet", "blitz", "rapid", "daily"]
NAMES = {"bullet": "Bullet", "blitz": "Blitz", "rapid": "Rapid", "daily": "Günlük"}

RULES = {
    "bullet": dict(
        min_drop=30,            # winning-chance drop (%) that counts as a mistake here
        trouble_abs=10,         # seconds left that count as time trouble
        trouble_pct=0.15,       # ... or this share of the starting clock
        min_week_games=10,      # games per week needed for week-to-week comments
        has_clock=True,
        intro="Bullet'ta derin hesap için zaman yok. Burada sadece büyük hatalar (kazanma "
              "şansını %30'dan fazla düşüren hamleler) sayılıyor. Küçük pozisyon hataları "
              "görmezden geliniyor, saat yönetimi ayrıca değerlendiriliyor.",
    ),
    "blitz": dict(
        min_drop=20, trouble_abs=20, trouble_pct=0.10, min_week_games=6, has_clock=True,
        intro="Blitz'te kazanma şansını %20'den fazla düşüren hamleler hata sayılıyor. "
              "Saat önemli ama oyunun kalitesi de ölçülüyor.",
    ),
    "rapid": dict(
        min_drop=10, trouble_abs=60, trouble_pct=0.10, min_week_games=3, has_clock=True,
        intro="Rapid'de düşünmeye vaktin var. Bu yüzden küçük yanlışlıklar da (kazanma şansını "
              "%10'dan fazla düşürenler) sayılıyor. Zaman baskısında hata yapmak burada "
              "zamanı kötü dağıttığını gösterir.",
    ),
    "daily": dict(
        min_drop=10, trouble_abs=None, trouble_pct=None, min_week_games=2, has_clock=False,
        intro="Günlük oyunlarda saat baskısı yok, her hamleyi düşünebilirsin. Burada her "
              "yanlışlık sayılıyor ve saatle ilgili ölçüler gösterilmiyor.",
    ),
}

TIPS = {
    "bullet": {
        "hanging_piece": "Bullet'ta taş bırakma çoğu zaman acele premove'dan gelir. Rakip "
                         "taşına saldırınca premove yapma, bir saniye bak.",
        "missed_threat": "Hızlı oynarken rakibin son hamlesine tek bakış at: şah çekiyor mu, "
                         "taş alıyor mu? Sadece buna bakmak bile çok hatayı keser.",
        "missed_tactic": "Bullet'ta karmaşık taktik aramana gerek yok; sadece boşta duran rakip "
                         "taşlarını ve şah çekmeleri kontrol et.",
        "opening_error": "Bullet'ta hep aynı açılışı oyna. Tanıdık pozisyon saat kazandırır.",
        "middlegame_plan": "Orta oyunda basit oyna: taş değiş, pozisyonu sadeleştir. Bullet'ta "
                           "sade pozisyon saat demektir.",
        "endgame_error": "Oyun sonuna saat avantajıyla girdiysen riske girme, güvenli hamlelerle "
                         "rakibin saatini bitir.",
    },
    "blitz": {
        "hanging_piece": "Hamleyi oynamadan önce taşın gittiği kareyi rakip alabilir mi diye bak. "
                         "Blitz'te bu kontrol 1-2 saniyeye mal olur, taş kaybı oyuna.",
        "missed_threat": "Rakibin her hamlesinde ilk soru: bu hamle neyi tehdit ediyor? Sonra kendi "
                         "planına geç.",
        "missed_tactic": "Kritik anlarda (taş alma, şah çekme imkanı varken) birkaç saniye ayır. "
                         "Günlük taktik bulmacası burada en hızlı geri dönüşü verir.",
        "opening_error": "Blitz'te 2-3 açılışta rahat olman yeter. Bu açılışlarda ilk 8-10 "
                         "hamlenin fikrini bil, ezber değil.",
        "middlegame_plan": "Plan bulamadığında en kötü duran taşını iyileştir. Blitz'te bu "
                           "hızlı ve güvenli bir karar.",
        "endgame_error": "Oyun sonlarında şahını aktifleştir, piyon yarışlarını say.",
    },
    "rapid": {
        "hanging_piece": "Rapid'de vaktin var: her hamleden önce taşlarının korunup korunmadığını "
                         "kontrol etmeyi alışkanlık yap.",
        "missed_threat": "Rakibin hamlesinden sonra tüm şah çekme, taş alma ve tehditlerini listele. "
                         "Rapid'de bunu atlamak için bir sebep yok.",
        "missed_tactic": "Zorlayıcı hamleleri (şah, alma, tehdit) her hamlede sistemli tara. Rapid "
                         "taktik görme becerisinin en çok ödüllendirildiği tempo.",
        "opening_error": "Oynadığın açılışların ana fikirlerini öğren, hangi piyon yapısına "
                         "gittiğini ve tipik planları bil.",
        "middlegame_plan": "Pozisyonu değerlendir: zayıf kareler, açık hatlar, kötü taşlar. Bir "
                           "plan seç ve birkaç hamle ona sadık kal.",
        "endgame_error": "Temel oyun sonlarını (kale oyun sonları, piyon oyun sonları) çalış. "
                         "Rapid'de oyunlar sık sık buraya kadar gelir.",
    },
}
TIPS["daily"] = dict(TIPS["rapid"])
TIPS["daily"]["hanging_piece"] = ("Günlük oyunda taş bırakmanın bahanesi yok. Hamleyi göndermeden "
                                  "önce tahtayı analiz tahtasında değil kafanda bir kez daha kontrol et.")


def group_of(time_class: str | None) -> str:
    return GROUPS.get(time_class or "", "blitz")


def in_time_trouble(group: str, clock: float | None, start: float | None) -> bool:
    r = RULES[group]
    if not r["has_clock"] or clock is None:
        return False
    if clock < r["trouble_abs"]:
        return True
    return bool(start and clock < r["trouble_pct"] * start)
