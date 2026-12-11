# رفع اختلاف تنظیمات و بازگشایی مستقل نسخه فعلی

مبنای این راهنما: کلیدهای تازه Django و JWT فعال‌اند، Restart انجام شده، check-db و هر دو signature موفق‌اند، Cron انتشار حذف و هر دو gate خاموش‌اند. این مراحل تکرار نمی‌شوند. هیچ فرمان این راهنما gate را روشن یا نسخه جدید را منتشر نمی‌کند. فرمان‌های هاست برای **Terminal لینوکسی cPanel** هستند؛ در PowerShell کامپیوتر اجرا نشوند.

## نتیجه بررسی کد

`Worker.validate_candidate` در `deploy/worker.py` برابری کامل fingerprint را لازم می‌داند. موفقیت signature یعنی settings بارگذاری و serialize شده؛ نه اجرای `django.setup`، سلامت URLها، middleware، Redis، دیتابیس همه appها یا کارکرد Passenger. `check-db` هم آزمون کامل برنامه نیست.

گزارش شما ۱۰ اختلاف دارد: یک added و نه changed. مقدار خصوصی هیچ‌کدام در گزارش وجود ندارد. بنابراین علت تغییر **کد پایه** روشن است، اما مقدار فعلی هاست، override نهایی و زیرگزینه متفاوت JWT/DRF بدون تشخیص هاست قابل اثبات نیست. تفاوت list/tuple یا گزینه صریح در برابر پیش‌فرض نیز می‌تواند fingerprint را عوض کند.

| تنظیم | شاهد کد و علت | تصمیم امن |
| --- | --- | --- |
| MOBILE_API_KEY_HASHES | `config/settings.py:35` تنظیم جدید را از محیط می‌خواند؛ نبود آن در current با added سازگار است. `core/security.py` digest کلید موبایل را با این فهرست مقایسه می‌کند. | تعریف جدید و مقدارهای معتبر موجود را حفظ کنید؛ فهرست خالی یعنی دسترسی موبایل بسته است. کلید Django/JWT ارتباطی با این کلید ندارد. |
| ALLOWED_HOSTS | خط ۳۴: نسخه جدید `DJANGO_ALLOWED_HOSTS` را می‌خواند و در نبود آن فقط localhost/127.0.0.1 دارد. | همان دامنه‌های واقعی و معتبر فعلی را در override خصوصی مشترک نگه دارید؛ wildcard اضافه نکنید. علت دقیق می‌تواند override جاافتاده، تفاوت محیط یا حتی نوع/ترتیب فهرست باشد. |
| CSRF_COOKIE_SECURE | خط ۳۸: در production برابر True است؛ کد پیش از commit امنیتی آن را تعیین نمی‌کرد. | True بماند؛ با HTTPS واقعی بررسی شود. |
| MEDIA_ROOT | خط ۱۶۸: `BASE_DIR / 'media'`. | مسیر مطلق واقعی آپلودهای هاست را مشترک و صریح کنید. مسیر موقت candidate از قبل نرمال می‌شود؛ این اختلاف صرفاً به‌خاطر temporary directory نیست. داده جابه‌جا نشود. |
| REST_FRAMEWORK | از خط ۱۷۲: IsAuthenticated، JSONRenderer، throttle و ChannelAuthentication اضافه شده‌اند. | سیاست جدید حفظ شود. قبل از اعمال مشترک به current، وجود و سازگاری `core.security.ChannelAuthentication` و middleware مربوط بررسی شود. |
| SECURE_HSTS_SECONDS | خط ۳۹: در production مقدار 31536000؛ قبل از تغییر امنیتی تعریف نشده بود. | سیاست یک‌ساله جدید حفظ شود؛ HTTPS/گواهی/پروکسی باید درست باشند. INCLUDE_SUBDOMAINS/PRELOAD را خودسرانه فعال نکنید. |
| SECURE_SSL_REDIRECT | خط ۳۶: در production True. | True بماند؛ loop را با اصلاح تشخیص HTTPS در پروکسی حل کنید. |
| SESSION_COOKIE_SECURE | خط ۳۷: در production True. | True بماند؛ Secure cookie با HTTP ارسال نمی‌شود. |
| SIMPLE_JWT | از خط ۱۸۹: access از ۳۰ روز به ۱۰ دقیقه، refresh از ۶۰ به ۷ روز، rotation و blacklist به True تغییر کرده‌اند؛ مقایسه نیز کل دیکشنری خام را می‌سنجد. | signer مستقل تازه، گزینه‌های اختصاصی معتبر و سیاست جدید حفظ شوند. نام SIMPLE_JWT در changed اثبات اختلاف کلید نیست؛ زیرگزینه‌ها باید بررسی شوند. |
| STATIC_ROOT | خط ۱۶۴: `BASE_DIR / 'staticfiles'`. | مقصد واقعی فایل‌های static و mapping وب‌سرور حفظ شود؛ collectstatic یا انتقال فایل برای تشخیص اجرا نشود. |

ریشه تغییرات امنیتی در تاریخچه `60ee5e8` است. این شاهد درباره کد پایه است؛ از آن نتیجه نمی‌گیریم که تنظیمات مؤثر خصوصی current حتماً همان نسخه تاریخی است. برای MEDIA_ROOT/STATIC_ROOT نرمال‌سازی `deploy/database.py`، مسیر source موقت را به app نهایی نگاشت می‌کند؛ اختلاف باقی‌مانده نیازمند بررسی مسیر/override واقعی است.

## ابزار تشخیص محدود

فایل جدید `deploy/runtime_audit.py` کنار helperهای قبلی نصب می‌شود. از کد فعال سایت، env یا production_settings نمونه کپی نکنید. پس از انتقال فقط همین فایل جدید به clone هاست (با gateهای خاموش)، نصب:

```bash
install -m 600 /home/daftard1/repositories/dana-shop/deploy/runtime_audit.py /home/daftard1/.local/lib/dana-shop-deploy/runtime_audit.py
```

اگر انتقال از Git انجام می‌شود، فقط clone موجود را به commit بررسی‌شده حاوی ابزار برسانید؛ نیازی به نصب مجدد worker/database، adopt، Cron، تعویض کلید یا Restart نیست. ابزار جدید فقط به helperهای فعلی کنار خودش وابسته است و وارد runtime سایت نمی‌شود.

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/runtime_audit.py settings
```

این فرمان origin/main **از قبل دریافت‌شده** را می‌خواند، candidate موقت خصوصی می‌سازد و حذف می‌کند. هیچ fetch، deploy، setup برنامه، اتصال DB/Redis، تغییر Maintenance یا نمایش کلید/مقدار/hash ندارد. `success=true` یعنی تشخیص کامل شد؛ `settings_match` جداگانه نتیجه تطابق را نشان می‌دهد و جای preflight را نمی‌گیرد.

خروجی‌های مهم:

- `option_differences.REST_FRAMEWORK` و `option_differences.SIMPLE_JWT`: added/removed/changed زیرگزینه‌های شناخته‌شده، بدون مقدار. تغییر در گزینه ناشناخته با `other_options` گزارش می‌شود؛ آن را فقط در ویرایشگر خصوصی بررسی کنید.
- `django_key_matches_active_environment` و `configured_jwt_signer_matches_active_environment`: تطابق با **همان env فعال فعلی**؛ هیچ کلیدی ساخته یا تعویض نمی‌شود.
- `health_host_allowed`، `allowed_hosts_has_wildcard` و `paths`: فقط نتیجه بررسی دامنه و مسیرهای مؤثر؛ مسیر/دامنه خصوصی چاپ نمی‌شود. writable بودن با `os.access` بررسی می‌شود؛ اثبات quota یا مجوز خود وب‌سرور نیست.
- `channel_security_file_exists` و `uses_channel_authentication`: سرنخ سازگاری کد؛ وجود فایل، به‌تنهایی اثبات import/کارکرد آن نیست.
- `effective_differs_from_base`: آیا مقدار نهایی با مقدار ماژول base فرق دارد؟ برابر بودن، نبود assignment در overlay را ثابت نمی‌کند.

## تثبیت دامنه و مسیرهای واقعی بدون حدس

در هاست، این دستور فقط از تنظیمات مؤثر **current** یک فایل خصوصی جدید شامل دامنه‌ها و مسیرها می‌سازد. روی فایل موجود overwrite نمی‌کند، secret/JWT/DB/cache را export نمی‌کند و فایل فعال را تغییر نمی‌دهد. اگر دامنه یا مسیر current خودش نادرست است، ابتدا آن را خصوصی بررسی کنید؛ snapshot به‌تنهایی تأیید درستی نیست.

```bash
/opt/alt/python311/bin/python3.11 - <<'PY'
import contextlib, io, json, os, subprocess
from pathlib import Path
os.umask(0o077)
try:
    with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
        cfg_path = Path('/home/daftard1/.config/dana-shop/config.json')
        cfg = json.loads(cfg_path.read_text())
        if cfg.get('DEPLOY_ENABLED') is not False:
            raise ValueError()
        env = {**os.environ, **json.loads(Path(cfg['environment_file']).read_text()),
               'DJANGO_DEBUG': 'false', 'PYTHONDONTWRITEBYTECODE': '1'}
        code = '''import contextlib, io, json, sys
with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
    sys.path.insert(0, sys.argv[1])
    from django.conf import settings
    from pathlib import Path
    from django.http.request import validate_host
    from urllib.parse import urlsplit
    hosts=settings.ALLOWED_HOSTS
    assert isinstance(hosts,list) and hosts and '*' not in hosts
    assert validate_host(urlsplit(sys.argv[2]).hostname, hosts)
    media,static=str(settings.MEDIA_ROOT),str(settings.STATIC_ROOT)
    assert Path(media).is_absolute() and Path(static).is_absolute()
    assert Path(media).is_dir() and Path(static).is_dir()
    result={'ALLOWED_HOSTS':hosts,'MEDIA_ROOT':media,'STATIC_ROOT':static}
print(json.dumps(result))
'''
        child = subprocess.run([cfg['python'], '-c', code, cfg['app_dir'], cfg['health_url']],
                               cwd=cfg['app_dir'], env=env, capture_output=True, timeout=60)
        if child.returncode:
            raise ValueError()
        values = json.loads(child.stdout)
        target = cfg_path.parent / 'host_paths_snapshot.py'
        fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            for name in ('ALLOWED_HOSTS', 'MEDIA_ROOT', 'STATIC_ROOT'):
                stream.write(name + ' = ' + repr(values[name]) + '\n')
    print('Private host_paths_snapshot.py created; review before importing.')
except Exception as error:
    print(json.dumps({'success': False, 'exception': type(error).__name__}))
    raise SystemExit(1)
PY
```

این فایل باید با mapping واقعی Document Root/Alias در cPanel و مسیر واقعی آپلودها مطابق باشد. فقط در پنل/ویرایشگر خصوصی ببینید؛ نیازی به ارسال فایل نیست. بررسی خواندنی mapping و quota:

```bash
df -h /home/daftard1/daftardana_pro
df -i /home/daftard1/daftardana_pro
nano /home/daftard1/.config/dana-shop/host_paths_snapshot.py
nano /home/daftard1/.config/dana-shop/production_settings.py
```

بعد از تأیید، **بعد از آخرین override مربوط** در production_settings موجود این import را اضافه کنید؛ فایل موجود و بقیه overrideها را با نمونه مخزن جایگزین نکنید:

```python
from host_paths_snapshot import ALLOWED_HOSTS, MEDIA_ROOT, STATIC_ROOT
```

این کار تنظیمات current را ثابت و candidate را به همان مسیرها/دامنه‌های واقعی متصل می‌کند. اگر STORAGES یا Alias جداگانه دارد، همان mapping هم باید با این مسیرها سازگار باشد؛ تغییر آن‌ها در نبود شاهد مجاز نیست. snapshot در پوشه خصوصی کنار production_settings باقی می‌ماند و در Git قرار نمی‌گیرد.

## سیاست‌های امنیتی و محدودیت واقعی همگرایی

پس از تأیید HTTPS واقعی هاست، این سیاست‌ها را در overlay مشترک حفظ کنید:

```python
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
SECURE_HSTS_SECONDS = 31536000
```

`MOBILE_API_KEY_HASHES` را در هر دو نسخه از **مقدار محیطی موجود** تعریف کنید؛ اگر موبایل هنوز پیکربندی نشده، خالی بماند و دسترسی موبایل بسته بماند. هیچ کلیدی تولید نمی‌شود:

```python
MOBILE_API_KEY_HASHES = [
    item.strip() for item in os.getenv('MOBILE_API_KEY_HASHES', '').split(',') if item.strip()
]
```

`os` باید قبلاً import شده باشد. بلوک‌های فعال SECRET_KEY، SECRET_KEY_FALLBACKS و SIGNING_KEY جدید را دست نزنید. نبود SECRET_KEY در changed فقط برابری دو اجرای CLI را ثابت می‌کند؛ تطابق Passenger با env فعال از مسیر سلامت بررسی می‌شود.

برای DRF/JWT، override کامل و قدیمی دیکشنری را روی candidate تحمیل نکنید. base جدید باید permission، renderer، throttle، ChannelAuthentication، access ده‌دقیقه‌ای، refresh هفت‌روزه، rotation و blacklist را نگه دارد. گزینه‌های اختصاصی معتبر هاست، مانند SIGNING_KEY تازه، ALGORITHM/ISSUER/AUDIENCE موجود و نرخ‌های بررسی‌شده، باید در merge خصوصی حفظ شوند. صرفاً عوض‌کردن signer، lifetime/rotation را یکسان نمی‌کند. اگر `SIGNING_KEY` در زیرگزینه‌های changed نیست، آن را دوباره تنظیم یا rotate نکنید.

**اگر current هنوز کد قدیمی دارد، صفرشدن تمام اختلاف‌ها با تغییر تنظیمات به‌تنهایی تضمین‌پذیر نیست.** `core.security.ChannelAuthentication` وابسته به middleware تعیین کانال است. فعال‌کردن rotation/blacklist نیز به app و جدول‌های token_blacklist نیاز دارد. نوشتن دیکشنری جدید در current فاقد این اجزا می‌تواند برنامه را خراب کند یا تصور کاذب blacklist بسازد. `signature` این وابستگی‌ها را initialize نمی‌کند.

دو مسیر معتبر:

1. اگر current اجزای لازم را **از قبل** دارد، سیاست مشترک جدید را با حفظ overrideهای واقعی اعمال و سلامت current و سپس برابری candidate را بررسی کنید.
2. اگر ندارد، اختلاف DRF/JWT یک **مهاجرت امنیتی واقعی کد و schema** است. نسخه فعلی را مستقل سالم‌سازی/بازگشایی کنید؛ candidate را آماده نگه دارید. همگرایی کامل نیازمند backport بررسی‌شده و تراکنش نگهداری مجاز جداگانه برای اجزای امنیتی و schema است؛ این راهنما آن را اجرا نمی‌کند. صرف کپی `core/security.py` کافی نیست. کد مدیریت‌شده یا Manifest را دستی تغییر ندهید و adopt را برای قبول آن اجرا نکنید.

اگر در آینده قرار است خود انتشار اجازه تغییر سیاست امنیتی بدهد، آن باید طراحی جداگانه با نسخه مبدأ/مقصد ثابت، سیاست قبل/بعد بررسی‌شده و تست‌های رد downgrade داشته باشد؛ یک allowlist صرف بر اساس نام setting یا حذف REST_FRAMEWORK/SIMPLE_JWT از guard قابل قبول نیست. **با قواعد فعلی guard، تا اجرای یک مسیر معتبر، preflight باید ناموفق بماند.**

بعد از تغییر واقعی و بررسی‌شده، فقط تشخیص و preflight را اجرا کنید. مرحله preflight fetch انجام می‌دهد ولی deploy یا migration نمی‌کند:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/runtime_audit.py settings
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-preflight
```

فقط وقتی اختلاف‌ها واقعاً رفع شدند:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py preflight
```

## تشخیص HTTPS و Passenger

```bash
curl --silent --show-error --output /dev/null --write-out 'HTTPS %{http_code}\n' --max-time 30 'https://daftardana.shop/?runtime-check=1'
curl --silent --show-error --output /dev/null --write-out 'HTTP %{http_code}\n' --max-time 30 'http://daftardana.shop/?runtime-check=1'
```

از `-k`، چاپ cookie، Authorization، env، diffsettings یا لاگ خام استفاده نکنید. در Maintenance، 503 به همراه `X-Dana-Maintenance: 1` اثبات اجرای guard است، **نه سلامت factory Django یا درستی HTTPS داخل Django**. CLI زیر نیز synthetic HTTPS می‌سازد و proxy واقعی را اثبات نمی‌کند.

در cPanel بررسی کنید فایل startup، entrypoint، Python و مسیر app همان‌های config خصوصی باشند و JSON فعال **پیش از import Django** بار شود. تغییر PYTHONPATH پس از آغاز process، sys.path همان process را خودکار عوض نمی‌کند. از پشتیبانی هاست مشخص کنید TLS کجا terminate می‌شود، `wsgi.url_scheme` برای درخواست HTTPS چیست، header قابل اعتماد چیست، آیا header کاربر پاک/بازنویسی می‌شود و آیا دسترسی مستقیم به backend مسدود است.

فقط پس از تأیید این قرارداد، در صورت نیاز `SECURE_PROXY_SSL_HEADER` را مطابق header واقعی تعیین کنید. نمونه `('HTTP_X_FORWARDED_PROTO', 'https')` توصیه عمومی برای هر هاست نیست. redirect loop را با `SECURE_SSL_REDIRECT=False` حل نکنید. [هشدار رسمی Django درباره اعتماد به proxy header](https://docs.djangoproject.com/en/5.2/ref/settings/#secure-proxy-ssl-header).

## سلامت و بازگشایی مستقل current با کلیدهای موجود

**این مسیر منتظر موفقیت preflight candidate نمی‌ماند.** Cron و gateها همان‌طور خاموش می‌مانند. ابتدا، بدون حذف فایل Maintenance:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/runtime_audit.py health-current
```

ابزار Manifest کد فعلی را تأیید می‌کند و با Python همان venv، فایل واقعی `passenger_wsgi.py` را در یک process جدا بار می‌کند. سپس factory مستند `load_application()` را مستقیم **فقط در آن process** فراخوانی می‌کند؛ guard عمومی سایت دور زده یا تغییر نمی‌کند. محیط اولیه این process از JSON خصوصی worker می‌آید؛ بنابراین این آزمون، بارگذاری همان JSON توسط processهای واقعی Passenger را به‌تنهایی اثبات نمی‌کند. آن بخش را در startup/پنل و آزمون واقعی بررسی کنید. اگر startup شما factory دیگری دارد، ابزار با reason روشن متوقف می‌شود؛ آن را کورکورانه جایگزین نکنید. تابع factory واقعی باید در ابزار با بررسی اختصاصی پشتیبانی شود.

بررسی‌ها: DEBUG=False، تطابق SECRET_KEY و signer مؤثر SimpleJWT و backend cacheشده با env **فعلی**، fallback خالی، امضا/اعتبارسنجی در حافظه بدون چاپ token، `django.setup` واقعی factory، system/deploy checks با فقط ID هشدارها، سازگاری تاریخچه و نبود migration معوق **برای کد فعلی**، Redis PING و رندر کامل GET `/` و `/login/` روی WSGI با HTTPS مصنوعی. جدول توکن یا session پاک نمی‌شود، توکن کاربری/OTP صادر نمی‌شود و migrate/collectstatic/pip/restart اجرا نمی‌شود.

هشدارها با `check_ids` گزارش می‌شوند و باید با توجه به کد فعلی بررسی شوند؛ success به معنی صفر هشدار نیست. cache سفارشی با reason بررسی اختصاصی متوقف می‌شود؛ برای عبور ابزار، backend را عوض نکنید. Redis PING اثبات نوشتن cache، ظرفیت، کارکرد OTP یا تمام قابلیت‌های Redis نیست. GET و AppConfig.ready سفارشی ممکن است side effect داشته باشند؛ کد استاندارد فعلی برای این probe عملیاتی مثل سفارش یا پرداخت فراخوانی نمی‌کند. این ابزار sandbox اجرای کد دلخواه startup نیست.

اگر بررسی‌ها موفق و هشدارها تعیین تکلیف شده‌اند و Restart قبلی تمام workerهای Passenger را با env تازه بالا آورده، **بازگشایی فعلی**:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py resume
```

این فرمان با lock، Manifest و check Django کار می‌کند، Maintenance را برمی‌دارد، Passenger را برای بازگشایی خبر می‌کند و GET health را می‌سنجد؛ در شکست health، Maintenance را دوباره برقرار می‌کند. preflight، نصب کد، migration و روشن‌کردن gate انجام نمی‌دهد. این restart بخشی از بازگشایی موجود است؛ مرحله موفق تعویض کلید را تکرار نکنید. اگر در این راهنما تنظیماتی تغییر دادید، reload آن تغییرات هم لازم است؛ به worker قدیمی با settings cacheشده اعتماد نکنید.

فرمان resume فقط یک تلاش HTTP دارد و خطای spawn موقت هم می‌تواند آن را به Maintenance برگرداند. پس خروجی، لاگ خصوصی operator و وضعیت marker را بررسی کنید؛ صرف exit code را موفقیت ندانید. لاگ خام را به چت نفرستید.

پس از resume، پاسخ واقعی HTTPS از Passenger را بدون دنبال‌کردن redirect و بدون چاپ headerهای حساس بررسی کنید:

```bash
/opt/alt/python311/bin/python3.11 - <<'PY'
import json, time, urllib.error, urllib.request
class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None
opener = urllib.request.build_opener(NoRedirect())
ok = True
for path in ('/', '/login/'):
    request = urllib.request.Request('https://daftardana.shop' + path + '?health=' + str(time.time_ns()),
                                     headers={'Cache-Control': 'no-cache'})
    try:
        with opener.open(request, timeout=30) as response:
            passed = response.status == 200 and response.headers.get('X-Dana-Maintenance') != '1'
            print(json.dumps({'page': 'home' if path == '/' else 'login', 'status': response.status,
                              'maintenance': response.headers.get('X-Dana-Maintenance') == '1', 'passed': passed}))
            ok = ok and passed
    except urllib.error.HTTPError as error:
        print(json.dumps({'passed': False, 'status': error.code}))
        ok = False
    except Exception:
        print(json.dumps({'passed': False, 'reason': 'https_request_failed'}))
        ok = False
raise SystemExit(0 if ok else 1)
PY
```

با حساب آزمایشی از **خود مرورگر و اپ**، ورود تازه، OTP، سبد و در صورت وجود کانال موبایل، access/refresh تازه را بررسی کنید؛ endpoint صدور توکن را با curl و secret در argv امتحان نکنید. تست منفی session و token قدیمی را با همان نمونه‌های محفوظ در مرورگر/اپ انجام دهید؛ کلید بازنشسته را برنگردانید. آزمون امضای CLI به‌تنهایی رد همه tokenهای قبلی یا تازه‌شدن کلید تمام processهای Passenger را اثبات نمی‌کند. وضعیت همه processها را از پنل/لاگ خصوصی و در صورت نیاز پشتیبانی تأیید کنید. [چرایی cache شدن برنامه در Passenger](https://www.phusionpassenger.com/docs/advanced_guides/troubleshooting/standalone/restart_app.html).

اگر بعد از بازگشایی مشکلی دیدید، فقط Maintenance را برگردانید؛ کلیدها و gateها را تغییر ندهید:

```bash
touch /home/daftard1/.local/share/dana-shop/maintenance
```

بازگشایی current تضمین امنیتی معادل candidate نیست؛ صرفاً اجازه می‌دهد سلامت نسخه فعلی و انتقال کلیدها را مستقل از انتشار آینده ارزیابی کنید. [پیش‌نیاز app برای blacklist و رفتار rotation در SimpleJWT](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html#blacklist-after-rotation).
