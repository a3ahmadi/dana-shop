# CI/CD بدون SSH ورودی؛ cPanel پارس وب سرور

## ادامه از اختلاف‌های مشخص‌شده و سلامت مستقل نسخه فعلی

برای وضعیت «کلیدهای تازه فعال، check-db و هر دو signature موفق، یک added و نه changed»، از [راهنمای رفع اختلاف و بازگشایی مستقل current](PREFLIGHT_RECOVERY.md) استفاده کنید. این راهنما علت‌های کد، تشخیص امن زیرگزینه‌های DRF/JWT و سلامت factory واقعی Passenger را پوشش می‌دهد. بازگشایی current به موفقیت preflight candidate وابسته نیست؛ مراحل تعویض کلید، adopt و راه‌اندازی Cron در بخش‌های قدیمی‌تر را تکرار نکنید. هیچ gate انتشار در این مسیر فعال نمی‌شود.

## هر دو signature موفق‌اند اما settings_comparison متفاوت است: گزارش فقط نام‌ها

این بخش مخصوص وضعیت فعلی است: کلیدها تعویض شده‌اند، current و candidate هر دو signature_fingerprint موفق دارند، سایت در Maintenance و هر دو gate خاموش‌اند. **کلید، production.env.json، production_settings.py، Manifest، DB و فایل‌های فعال را برای این بررسی تغییر ندهید.** هیچ restart، resume، migrate یا adopt لازم نیست.

diagnose-preflight اکنون در مرحله settings_comparison فقط نام تنظیمات تحت پوشش محافظ را دسته‌بندی می‌کند. نمونه خروجی (نام‌ها صرفاً نمونه‌اند و علت واقعی هاست را نشان نمی‌دهند):

```json
{
  "stage": "settings_comparison",
  "status": "failed",
  "reason": "effective_production_settings_differ",
  "added": ["OTP_CUSTOM_POLICY"],
  "removed": ["EMAIL_OLD_POLICY"],
  "changed": ["CACHES", "SIMPLE_JWT"]
}
```

- added: تنظیم مؤثر فقط در candidate موجود است.
- removed: تنظیم مؤثر فقط در current موجود است.
- changed: تنظیم در هر دو موجود است، اما مقدار نرمال‌شده آن متفاوت است.

این مقایسه تنظیمات مؤثر Django است، نه diff خطوط سورس. اگر یک setting در فایل candidate حذف شده اما Django برای آن default دارد، همچنان موجود محسوب می‌شود؛ در صورت تفاوت مقدار در changed قرار می‌گیرد. نبود یک تنظیم اختیاری و مقدار صریح None متمایزند. گزارش فقط نام سطح بالای setting را می‌دهد؛ مثلاً تغییر هر گزینهٔ JWT با نام SIMPLE_JWT گزارش می‌شود. کلیدهای داخلی DB، aliasها، مسیرها، مقادیر، رمز، کلید امنیتی، hash و fingerprint در این گزارش چاپ نمی‌شوند. هیچ مقدار محرمانه‌ای را برای رفع اختلاف ارسال نکنید.

محافظ همان مقایسه کامل را نگه می‌دارد. نام‌ها از metadata خصوصی هر تنظیم استخراج می‌شوند؛ metadata و digestها فقط در ارتباط داخلی processها مصرف می‌شوند و وارد خروجی عمومی/فایل تشخیص نمی‌شوند. برابری metadata نمی‌تواند اختلاف fingerprint کامل را نادیده بگیرد. اگر metadata با fingerprint سازگار نباشد، comparison_metadata_inconsistent گزارش و preflight متوقف می‌شود. نسخه قدیمی helper فاقد metadata پذیرفته نمی‌شود؛ هر دو فایل worker.py و database.py باید هم‌زمان به‌روز شوند.

### فقط به‌روزرسانی ابزارها؛ بدون تکرار مراحل موفق

روی کامپیوتر، در پروژه:

```bash
git add deploy/database.py deploy/worker.py deploy/tests/test_preflight_diagnose.py DEPLOYMENT.md
git commit -m "fix: report named preflight setting differences safely"
git push origin main
```

هر دو gate خاموش بمانند. پس از سبزشدن CI، در Terminal cPanel فقط clone موجود و دو helper خصوصی را به‌روز کنید:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/database.py
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/worker.py
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{database,worker}.py
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-preflight
```

از همان Python پایه تأییدشده استفاده کنید. در خروجی فقط رکورد settings_comparison و سه فهرست added/removed/changed را بررسی/ارسال کنید. exit code یک با reason تفاوت تنظیمات انتظار می‌رود؛ به معنی شکستن ابزار نیست. اگر مراحل پیش‌نیاز failed باشند، comparison skipped می‌شود و فهرست اختلاف قطعی ارائه نمی‌شود. ابزار فایل فعال سایت یا کلیدها را تغییر نمی‌دهد؛ تنها candidate موقت را در state خصوصی می‌سازد و حذف می‌کند. Maintenance و هر دو gate همان‌طور باقی می‌مانند.

اگر خروجی طولانی است، آن را در مسیر خصوصی ذخیره و فقط رکورد مقایسه را بخوانید؛ به‌خاطر exit code یک، دستور دوم را با شرط موفقیت به اولی زنجیر نکنید:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-preflight > /home/daftard1/.local/share/dana-shop/logs/preflight-diff.json
```

سپس جداگانه:

```bash
/opt/alt/python311/bin/python3.11 - <<'PY'
import json
from pathlib import Path
report = json.loads(Path('/home/daftard1/.local/share/dana-shop/logs/preflight-diff.json').read_text())
comparison = next((step for step in report.get('steps', []) if step.get('stage') == 'settings_comparison'), None)
if comparison is None:
    print({'status': 'unavailable', 'reason': 'inspect_failed_stages'})
else:
    fields = ('stage', 'status', 'reason', 'added', 'removed', 'changed')
    print(json.dumps({key: comparison[key] for key in fields if key in comparison}, indent=2))
PY
```

### نرمال‌سازی مسیرها و مرز آن

- مسیر موقت source برای MEDIA_ROOT، STATIC_ROOT و NAME دیتابیس SQLite به مسیر نهایی app نگاشت می‌شود؛ شامل حالتی که مقدار دقیقاً خود BASE_DIR است.
- نقطهٔ اضافی، separator تکراری و slash انتهایی در فیلدهای شناخته‌شده مسیر، اختلاف کاذب نمی‌سازند. Path و رشتهٔ همان مسیر نیز یکسان مقایسه می‌شوند. None/رشته خالی و نوع‌های غیرمسیر به هم تبدیل نمی‌شوند.
- location در OPTIONS فقط برای backendهای شناخته‌شده filesystem در STORAGES (FileSystemStorage، StaticFilesStorage و ManifestStaticFilesStorage) نگاشت می‌شود.
- LOCATION در CACHES فقط برای FileBasedCache نرمال می‌شود. URL Redis/Memcached، نام DB در MySQL، credentialها و location مربوط به S3/cloud که ممکن است prefix شیء باشد دست‌نخورده می‌مانند.
- از replace کلی مسیر candidate در همه رشته‌ها استفاده نمی‌شود؛ مسیر هم‌نام مثل candidate-other/media با candidate/media اشتباه گرفته نمی‌شود. مسیرهای داده resolve نمی‌شوند و symlinkها دنبال نمی‌شوند. قطعه .. حذف نمی‌شود چون در حضور symlink معنای مسیر را عوض می‌کند. مسیر نسبی نیز خودکار مطلق یا به BASE_DIR نسبت داده نمی‌شود.
- backend سفارشی ناشناخته یا مسیری که با این قواعد پوشش داده نشده است، برای عبور از guard حدس زده نمی‌شود. اگر نام آن در changed آمد، تعریف مؤثرش را در ویرایشگر خصوصی بررسی کنید؛ اختلاف را با حذف setting از محافظ یا نرمال‌سازی عمومی پنهان نکنید.

تست‌ها نام دقیق added/removed/changed و تفاوت None/عدم وجود، عدم افشای canary/مقدار/hash، نگاشت مسیر موقت filesystem، حفظ اختلاف مسیر خارجی، دست‌نخوردن Redis/cloud/credentialها، حفظ محافظ fingerprint، و ثابت‌ماندن Maintenance، gate، Manifest و فایل فعال را پوشش می‌دهند. این ابزار تنها نام علت اختلاف را روشن می‌کند؛ هیچ تنظیمی را خودکار همسان نمی‌کند.

## SECRET_KEY نسخه candidate نامعتبر است؛ انتقال امن بدون تضعیف preflight

این بخش مخصوص وضعیت فعلی است: diagnose-preflight برای current موفق است و candidate در signature_settings_load با django_secret_key_invalid متوقف می‌شود. هیچ کلیدی خودکار عوض نشده و انتشار همچنان خاموش است. فایل production.env.json از نظر JSON معتبر بودن، به معنای معتبر بودن کلید داخل آن نیست.

### شرایط دقیق و تشخیص بدون نمایش کلید

config/settings.py در production (DEBUG=false) کلید را از DJANGO_SECRET_KEY می‌گیرد و قبل از برگشتن به overlay خصوصی اعتبارسنجی می‌کند:

1. مقدار باید غیرخالی باشد.
2. طول باید حداقل ۵۰ کاراکتر باشد؛ len پایتون ملاک است، نه byte.
3. مقدار نباید با پیشوند دقیق و حساس به بزرگی حروف `django-insecure-` شروع شود.

در کد فعلی trim، حذف پیشوند یا آزمون entropy انجام نمی‌شود. فاصله نیز جزو طول است؛ تکرار یک حرف ممکن است این guard را پاس کند، ولی کلید امنی نیست. بررسی deploy خود Django حداقل ۵ کاراکتر متمایز هم می‌خواهد (security.W009 و برای fallbackها security.W025). کوچک‌کردن حد طول، DEBUG=true، حذف prefix check، افزودن فاصله یا بریدن پیشوند برای عبور از guard راه‌حل نیست؛ تغییر حتی یک کاراکتر، از نظر رمزنگاری تعویض کلید است.

SECRET_KEY که بعد از `from config.settings import *` در production_settings.py تعریف شود، نمی‌تواند خطای import base را برطرف کند؛ ابتدا DJANGO_SECRET_KEY محیط candidate باید معتبر باشد. پس از آن نیز کلید **مؤثر current** و candidate باید واقعاً یکسان باشند؛ preflight اجازه نمی‌دهد صرفاً کلید candidate را عوض کنید و live را با کلید قبلی نگه دارید.

برای بررسی فقط booleanها، ابزار جدید key_check.py اضافه شده است. روی کامپیوتر اصلاحات را ثبت کنید، با هر دو gate خاموش:

```bash
git add deploy/key_check.py deploy/tests/test_key_check.py deploy/tests/test_preflight_diagnose.py deploy/database.py core/test_key_rotation.py DEPLOYMENT.md
git commit -m "security: document guarded secret rotation and add private key checks"
git push origin main
```

پس از موفقیت CI، در Terminal cPanel فقط clone موجود و helper خصوصی را به‌روز کنید:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/database.py
cp /home/daftard1/repositories/dana-shop/deploy/key_check.py /home/daftard1/.local/lib/dana-shop-deploy/key_check.py
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{database,key_check}.py
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/key_check.py check --check-history
```

از همان Python پایه تأییدشده استفاده کنید. خروجی فقط نوع/وجود مقدار، رعایت حد طول، وجود prefix، تنوع حداقلی و تطابق با کلید literal در تاریخچه settings را گزارش می‌کند؛ مقدار، hash و طول دقیق چاپ نمی‌شود. خروج با کد یک برای کلید مردود یا کلید یافت‌شده در تاریخچه عمدی است. اگر error کلی با نام Exception آمد، بررسی کامل نشده است.

check-history فقط assignmentهای literal مربوط به SECRET_KEY در تاریخچه config/settings.py را بررسی می‌کند؛ false به معنی اثبات افشانشدن نیست. اگر matches_literal_key_in_settings_history=true بود، کلید را افشاشده فرض کنید و آن را در fallback یا JWT نگه ندارید. هیچ dump از محیط، diffsettings یا چاپ SECRET_KEY اجرا نکنید.

### اثر تعویض بر session، JWT و OTP

- نشست‌های احراز هویت و داده session با کنارگذاشتن کلید قبلی ممکن است نامعتبر شوند؛ در این پروژه cart و checkout هم در session هستند و ممکن است نیاز به بازسازی داشته باشند. سفارش‌ها، کاربران، آدرس‌ها و hash رمز عبور با تغییر کلید حذف نمی‌شوند.
- پروژه از SimpleJWT با پیش‌فرض HS256 و SIGNING_KEY=SECRET_KEY استفاده می‌کند. در تنظیمات مخزن access ده دقیقه و refresh هفت روز است. تعویض signer بدون اعتماد به قبلی، هر دو نوع token قبلی را فوراً رد می‌کند؛ نیازی به حذف جدول JWT یا session نیست. اگر private SIMPLE_JWT قبلاً SIGNING_KEY مستقل تعریف کرده، تعویض SECRET_KEY به‌تنهایی JWT را عوض نمی‌کند.
- SECRET_KEY_FALLBACKS مربوط به امضاهای Django است و SimpleJWT به‌صورت خودکار آن را برای JWT امتحان نمی‌کند. صرف افزودن DJANGO_JWT_SIGNING_KEY به JSON هم کافی نیست؛ باید به SIMPLE_JWT سیم‌کشی شود.
- hash کدهای OTP در accounts/services.py از SECRET_KEY استفاده می‌کند؛ کدهای صادرشده قبلی پس از rotation معتبر نیستند و باید OTP جدید درخواست شود. طول عمر فعلی OTP برابر ۱۲۰ ثانیه است.

برای کلید کوتاه، ضعیف، با سابقه انتشار یا نامطمئن، مسیر پیشنهادی **کلید تصادفی تازه، fallback خالی و ورود مجدد مرورگر/موبایل** است. حفظ کلید مشکوک برای جلوگیری از logout، اعتماد به همان کلید را ادامه می‌دهد و امن نیست. این مسیر کاربران را حذف نمی‌کند ولی حفظ نشست/cart قبلی را هم وعده نمی‌دهد.

### اکنون فقط آماده‌سازی؛ فایل فعال و سایت تغییر نمی‌کنند

با gateهای خاموش، این دستور دو کلید مستقل با secrets.token_urlsafe(64) می‌سازد؛ داخل فایل خصوصی next می‌نویسد و هرگز کلید را چاپ نمی‌کند:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/key_check.py prepare
```

فقط اگر خروجی prepared=true و activated=false دریافت شد ادامه دهید. اگر FileExistsError یا خطای دیگری آمد، همین‌جا متوقف شوید و فایل‌های next موجود را بررسی کنید؛ دستورهای بعدی را برای دورزدن خطا اجرا نکنید.

```bash
cp -p -n /home/daftard1/.config/dana-shop/production_settings.py /home/daftard1/.config/dana-shop/production_settings.next.py
chmod 600 /home/daftard1/.config/dana-shop/production_settings.next.py
nano /home/daftard1/.config/dana-shop/production_settings.next.py
```

فایل `/home/daftard1/.config/dana-shop/production.env.next.json` ساخته می‌شود؛ production.env.json و config.json عوض نمی‌شوند. اگر next از قبل وجود داشته باشد دستور عمداً FileExistsError می‌دهد؛ آن را کورکورانه overwrite/حذف نکنید. مقدارهای دیگر مانند Redis و پرداخت حفظ می‌شوند. اگر این نام فایل را از قبل در کاربرد دیگری دارید، قبل از cp فایل next مربوط به settings را هم بررسی کنید.

در انتهای **نسخه next** تنظیمات، پس از overrideهای موجود، برای HMAC فعلی پروژه این بلوک را بگذارید؛ کلید literal وارد کد نکنید:

```python
import os
from django.core.exceptions import ImproperlyConfigured

SECRET_KEY = os.environ['DJANGO_SECRET_KEY']
SECRET_KEY_FALLBACKS = []  # کلید قدیمی مشکوک پذیرفته نمی‌شود.
_jwt_signer = os.environ['DJANGO_JWT_SIGNING_KEY']
if (len(_jwt_signer) < 50 or len(set(_jwt_signer)) < 5
        or _jwt_signer.startswith('django-insecure-')):
    raise ImproperlyConfigured('Production JWT signing key is invalid.')
SIMPLE_JWT = {**SIMPLE_JWT, 'SIGNING_KEY': _jwt_signer}
```

الگوریتم، lifetime و سایر گزینه‌های JWT حفظ می‌شوند. این بلوک برای الگوریتم‌های HMAC مانند HS256 است؛ اگر private production واقعاً از RSA/JWK استفاده می‌کند، با متن تصادفی جای کلید RSA را نگیرید و rotation آن signer را جداگانه طراحی کنید. تمام overrideهای DB و storage در نسخه next باید حفظ شوند.

برای بررسی syntax بدون چاپ خطی که ممکن است password داخل آن باشد:

```bash
/opt/alt/python311/bin/python3.11 - <<'PY'
import ast
from pathlib import Path
try:
    ast.parse(Path('/home/daftard1/.config/dana-shop/production_settings.next.py').read_text())
except Exception as error:
    print({'syntax_ok': False, 'exception': type(error).__name__, 'line': getattr(error, 'lineno', None)})
    raise SystemExit(1)
print({'syntax_ok': True})
PY
```

تا اینجا هیچ کلید فعالی تغییر نکرده است. طبیعی است که candidate هنوز با محیط فعال قدیمی خطای کلید بدهد؛ فایل next هنوز فعال نشده است.

### اعمال rotation در زمان maintenance آینده؛ اکنون خودکار اجرا نشود

این عملیات عمداً نشست/توکن قدیمی را نامعتبر می‌کند و نیاز به زمان‌بندی و اطلاع‌رسانی ورود مجدد دارد؛ با انتشار کد یکسان نیست. هر دو DEPLOY_ENABLED همچنان false می‌مانند. قبل از شروع، نویسنده‌های خارج از وب و Cron انتشار را موقتاً متوقف کنید، از پایان درخواست‌های جاری مطمئن شوید و فضای خصوصی کافی داشته باشید.

```bash
touch /home/daftard1/.local/share/dana-shop/maintenance
curl -i https://daftardana.shop/
```

فقط پس از دیدن 503 و X-Dana-Maintenance: 1 و تخلیه درخواست‌های درحال اجرا، از فایل‌های فعال نسخه خصوصی برای بررسی حادثه بگیرید؛ این بکاپ مجوز بازگرداندن کلید افشاشده نیست:

```bash
umask 077
ROTATION_BACKUP=$(mktemp -d /home/daftard1/.local/share/dana-shop/backups/key-rotation-XXXXXXXX)
cp -p /home/daftard1/.config/dana-shop/production.env.json "$ROTATION_BACKUP/"
cp -p /home/daftard1/.config/dana-shop/production_settings.py "$ROTATION_BACKUP/"
mv /home/daftard1/.config/dana-shop/production_settings.next.py /home/daftard1/.config/dana-shop/production_settings.py
mv /home/daftard1/.config/dana-shop/production.env.next.json /home/daftard1/.config/dana-shop/production.env.json
chmod 600 /home/daftard1/.config/dana-shop/{production.env.json,production_settings.py}
```

فقط دو فایل خصوصی آماده‌شده جایگزین می‌شوند؛ هیچ migration یا DB UPDATE انجام نمی‌شود. تعویض دو فایل تراکنشی نیست؛ اگر وسط آن خطا شد، maintenance را نگه دارید و انتقال به **همان کلید تازه** را کامل کنید. حالا در Setup Python App دکمه Restart را بزنید و از reload همه processهای Passenger با محیط جدید اطمینان حاصل کنید؛ process قدیمی نباید با کلید قبلی ترافیک بگیرد. startup باید همان JSON فعال را پیش از import برنامه بارگذاری کند؛ صرف تغییر JSON بدون reload کافی نیست.

با maintenance روشن، فقط این دو بررسی را اجرا کنید:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-preflight
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py preflight
```

current و candidate باید هر دو کلید مؤثر تازه و fallback/JWT policy یکسان داشته باشند. اگر comparison شکست خورد، همگام‌سازی تنظیمات خصوصی را اصلاح کنید؛ SECRET_KEY یا SIMPLE_JWT را از مقایسه حذف نکنید. SECRET_KEY_FALLBACKS نیز اکنون صریحاً در signature محافظت می‌شود. نیازی به adopt مجدد نیست.

پس از موفقیت و اطمینان از reload کامل، با فرمان resume قبلی سایت را باز کنید؛ این فرمان DB را migrate نمی‌کند و gate انتشار را روشن نمی‌کند:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py resume
curl -I https://daftardana.shop/
```

ورود جدید مرورگر و موبایل باید موفق، session و access/refresh قدیمی باید رد شوند و OTP تازه کار کند. token یا cookie را برای آزمون در command line/لاگ نگذارید؛ از خود مرورگر و اپ با حساب آزمایشی استفاده کنید. در صورت شکست، سایت را در maintenance نگه دارید و پیکربندی را با کلید تازه اصلاح کنید؛ rollback کد نباید کلید بازنشسته را دوباره فعال کند. بازگرداندن old env یا قراردادن old key در fallback می‌تواند امضاهای قدیمی را دوباره معتبر کند.

### فقط اگر کلید قدیمی واقعاً قوی باشد و افشا نشده باشد

اگر صرفاً حد طول سیاست جدید با یک کلید رمزنگاری‌شده قویِ قدیمی سازگار نیست و بررسی مستقل افشا نشدن آن را تأیید کرده، انتقال تدریجی Django با SECRET_KEY_FALLBACKS ممکن است. fallback باید موقت باشد و زمان حذف بر اساس SESSION_COOKIE_AGE واقعی و کاربردهای signing تعیین شود، نه صرفاً refresh هفت‌روزه JWT. اگر کلید در تاریخچه بوده، entropy نامعلوم/کم دارد یا W025 می‌دهد، این گزینه توصیه نمی‌شود.

JWT راهکار مستقل می‌خواهد: نگه‌داشتن signer قدیمی فقط تا زمانی tokenهای قدیمی را معتبر می‌گذارد که همچنان به آن کلید اعتماد کنید؛ این روش برای کلید مشکوک مجاز نیست. SimpleJWT fallback خودکار چندکلیدی ندارد. برای سناریوی فعلی، مسیر پیش‌فرض بالا (ورود مجدد با signer مستقل تازه) ساده‌تر و امن‌تر است. ابزار prepare هیچ old fallback یا پذیرش چندکلیدی ایجاد نمی‌کند.

منابع: [Django SECRET_KEY و rotation](https://docs.djangoproject.com/en/5.2/ref/settings/#secret-key)، [Django SECRET_KEY_FALLBACKS](https://docs.djangoproject.com/en/5.2/ref/settings/#secret-key-fallbacks)، [SimpleJWT SIGNING_KEY](https://django-rest-framework-simplejwt.readthedocs.io/en/stable/settings.html#signing-key).

## وقتی diagnose-db موفق است ولی runtime-signature شکست می‌خورد

نسخه 847f304 در مسیر runtime-signature بررسی‌هایی بیشتر از اتصال DB انجام می‌دهد: محل خصوصی settings، ساخت backend، DEBUG با نوع bool و مقدار False، استخراج تنظیمات، نرمال‌سازی مسیرها و serialization تمام تنظیمات انتخاب‌شده. موفقیت diagnose-db تضمین نمی‌کند این مراحل هم موفق باشند. خطای گزارش‌شده در original=signature(self.app) یعنی شکست هنوز روی کد فعلی است؛ اختلاف candidate هنوز علت اثبات‌شده نیست.

ابزار جدید `diagnose-preflight` دقیقاً همان تابع مشترک runtime-signature را روی نسخه فعلی و candidate اجرا می‌کند؛ مسیر تشخیصی جداگانه با قواعد آسان‌تر ندارد. قواعد قبلی حفظ و STORAGES نیز به حفاظت افزوده شده است. Runtime-signature اکنون خروجی ساختاریافته دارد؛ **worker.py و database.py باید با هم به‌روز شوند**. محافظ تنظیمات، چک DEBUG، محل production و کنترل backend را حذف نکنید.

### فقط به‌روزرسانی دو ابزار و اجرای تشخیص

روی کامپیوتر:

```bash
git add deploy/worker.py deploy/database.py deploy/tests/test_preflight_diagnose.py DEPLOYMENT.md
git commit -m "fix: diagnose preflight runtime settings safely"
git push origin main
```

پس از سبزشدن CI، در Terminal cPanel:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/database.py
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/worker.py
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{database,worker}.py
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-preflight
```

مسیر Python پایه همان مسیر قبلاً تأییدشده شماست. هیچ فایل واقعی config یا production را از مخزن کپی نکنید. gateهای GitHub و هاست false بمانند. این فرمان fetch یا checkout نمی‌کند؛ از origin/main که در فرمان‌های بالا دریافت شده استفاده می‌کند. Manifest را نمی‌سازد یا بازنویسی نمی‌کند؛ adopt، مراحل اتصال، diagnose-db و راه‌اندازی Cron را تکرار نکنید.

فرمان از کد فعلی و archive همان SHA در origin/main استفاده می‌کند. candidate تنها داخل دایرکتوری موقت خصوصی ساخته و حذف می‌شود. هیچ نصب کد، pip، migration، dump، restore، restart، maintenance، ساخت storage یا اتصال Redis/MySQL انجام نمی‌شود. backend فقط import/construct می‌شود؛ cursor/ensure_connection فراخوانی نمی‌شود. AppConfig.ready و django.setup هم اجرا نمی‌شوند. نوشتن pyc در source با PYTHONDONTWRITEBYTECODE=1 غیرفعال است. مثل همه بارگذاری‌های settings، خود کد سفارشی تنظیمات باید فاقد side effect باشد؛ ابزار نمی‌تواند عملیات دلخواه داخل یک settings سفارشی را تضمیناً خنثی کند.

### خواندن خروجی و اقدام متناسب

خروجی JSON دارای scope=current یا scope=candidate است؛ تنها اولین failed هر scope را همراه exception و reason بررسی کنید. skipped پیامد شکست پیش‌نیاز است. exit code صفر یعنی همه مراحل و مقایسه موفق، یک یعنی بررسی ناموفق. هیچ مقدار تنظیمات، متن Exception، source line، raw stdout/stderr یا fingerprint در خروجی عمومی نیست؛ حتی اگر settings یا یک object هنگام import/str اطلاعات چاپ کند، در گزارش تشخیصی بازتاب داده نمی‌شود.

| مرحله | معنی / اقدام |
| --- | --- |
| preflight_bootstrap | فایل config، فایل محیط خصوصی یا ساخت Worker مشکل دارد؛ نوع Exception گزارش می‌شود. |
| signature_import_path | ریشه source یا sys.prefix مشکل دارد؛ root انتخاب‌شده صریحاً اول sys.path قرار می‌گیرد. |
| signature_settings_location | ماژول production پیدا نشده، permission مناسب نیست یا برای MySQL داخل app قرار دارد. |
| signature_settings_load | خطای import، SyntaxError یا متغیر production ضروری؛ فقط نوع/شماره خط یا reason ثابت گزارش می‌شود. |
| signature_backend_import | مشکل driver/bootstrap/backend؛ هنوز اتصال DB باز نشده است. |
| signature_production_debug | مقدار مؤثر DEBUG دقیقاً bool False نیست؛ diagnose-db قبلی این شرط را نداشت. |
| setting.CACHES / setting.STORAGES و دیگر settingها | خطا هنگام دسترسی به همان تنظیم؛ مقدار آن چاپ نمی‌شود. |
| normalize.MEDIA_ROOT / normalize.STATIC_ROOT | تبدیل مسیر همان تنظیم مشکل دارد. |
| serialize.CACHES / serialize.STORAGES / serialize.SIMPLE_JWT و غیره | object یا ساختار تنظیم در JSON تبدیل نمی‌شود؛ ممکن است __str__ سفارشی خطا دهد یا کلیدهای mapping با sort_keys ناسازگار باشند. |
| signature_fingerprint | مرحله نهایی فقط بعد از موفقیت تمام مراحل اجرا می‌شود؛ digest صرفاً IPC خصوصی است. |
| candidate_archive / manifest_validation | source محلی یا تغییرات کد روی هاست مانع بررسی است؛ manifest را برای دورزدن خطا بازنویسی نکنید. |
| settings_comparison | هر دو signature ساخته شده‌اند ولی مقادیر مؤثر تفاوت دارند؛ هیچ value یا hash چاپ نمی‌شود. |

اقدام را فقط بر اساس failed واقعی انجام دهید:

- اگر reason برابر production_debug_must_be_false بود، در ویرایشگر خصوصی بررسی کنید DEBUG در production_settings دقیقاً `False` باشد، نه True و نه رشته `"false"`. فعلاً تنظیم را خودکار تغییر نمی‌دهیم؛ علت باید از گزارش تأیید شود. وجود DJANGO_DEBUG=false در JSON به‌تنهایی hardcode یا تبدیل اشتباه bool در Python را اصلاح نمی‌کند.
- برای settings_module_missing/location، PYTHONPATH فایل محیط خصوصی و محل production_settings.py را بررسی کنید؛ مجوز را عمومی یا فایل را به document root منتقل نکنید.
- برای backend_import، driver و bootstrap فعلی PyMySQL/MySQLdb را در ماژول خصوصی بررسی کنید. django.setup را کورکورانه اضافه نکنید.
- برای storage/cache، تعریف STORAGES و CACHES باید configuration باشد، نه instance زنده client یا storage. URL/رمز Redis یا کلید storage را چاپ نکنید. تشخیص به سرویس آن‌ها وصل نمی‌شود؛ خطای serialization به‌تنهایی اثبات قطع Redis/storage نیست. هیچ اتصال خارجی را صرفاً برای رفع signature تغییر ندهید.
- برای media/static، نوع و مقدار مسیر را فقط در ویرایشگر خصوصی بررسی کنید؛ برای عبور از preflight آن‌ها را به مسیر دیگری منتقل نکنید.
- اگر هر دو scope موفق و تنها comparison ناموفق است، overrideهای production نسخه جدید را حفظ کنید؛ حذف یک setting از مقایسه، بازنویسی Manifest یا قبول خودکار اختلاف راه‌حل نیست.

بعد از رفع علت مشخص‌شده، فقط diagnose-preflight و سپس preflight را دوباره اجرا کنید؛ نیازی به migrate یا بازسازی manifest نیست. رفع واقعی خطای هاست تا دریافت گزارش جدید قطعی نیست.

برای ثبت خروجی در فایل خصوصی و مقایسه با Cron، در صورت نیاز همین فرمان را با redirect به logs/preflight-diagnose.json اجرا کنید یا یک Cron موقت با همین executable بسازید؛ بعد از یک اجرا حذف کنید. هیچ نیازی به activate دستی virtualenv، SSH ورودی یا تغییر سایت زنده نیست.

تست‌ها موارد زیر را پوشش می‌دهند: شکست DEBUG روی نسخه فعلی، خطای serialization cache و storage با canary محرمانه، خطای MEDIA_ROOT، مقایسه ناموفق storage با حفظ محافظ، و موفقیت با Redis/storage/appهایی که اصلاً قابل import نیستند تا ثابت شود instance/registry/connection ساخته نشده است. تست‌ها همچنین ثابت می‌کنند DB فایل جدید، media، maintenance، pyc یا تغییر Manifest ایجاد نمی‌شود.

## بازبینی پیش از اولین انتشار؛ ادامه از وضعیت آماده‌شده

تمام مراحل اتصال، Manifest، Cron، Passenger و Webhook انجام شده‌اند؛ **آن‌ها را تکرار نکنید و adopt را دوباره اجرا نکنید**. انتشار فعلاً در هر دو سمت خاموش می‌ماند. فرمان‌های بخش فعال‌سازی پایین فقط برای زمان انتشار آینده‌اند؛ اکنون اجرا نکنید.

### نتیجه بازبینی و دو هشدار MySQL

- `mysql.W002`: اتصال strict mode ندارد. خاموش‌کردن هشدار راه‌حل نیست؛ strict mode باید برای session اتصال برقرار باشد. helper جدید نیز قبل از انتشار این موضوع را کنترل می‌کند.
- `models.W036`: MySQL قید unique شرطی قبلی را ایجاد نمی‌کند. migration جدید `orders/0007_mysql_pending_uniqueness.py` ستون محاسبه‌شده ذخیره‌شده می‌سازد: برای pending مقدار user_id و برای بقیه NULL؛ unique معمولی روی آن برقرار می‌شود. در نتیجه چند سفارش غیرpending مجاز و pending تکراری حتی با SQL/bulk update ممنوع است. ایجاد سفارش نیز ردیف کاربر را lock می‌کند.
- migration قبل از تغییر ساختار، pendingهای تکراری را بررسی می‌کند. در صورت وجود **هیچ سفارشی را حذف، ادغام یا لغو نمی‌کند** و متوقف می‌شود. تعیین تکلیف آن‌ها تصمیم کسب‌وکاری جداگانه است. preflight هم این وضعیت را قبل از maintenance تشخیص می‌دهد.
- HMAC-SHA256، timestamp، محدودیت repository/main، بررسی موفقیت دو job همان SHA/attempt، lock و idempotency حفظ شده‌اند. SHA قدیمی با main جدید جایگزین نمی‌شود.
- کد فقط از فهرست runtime نصب می‌شود. تنظیمات خصوصی خارج از app و فایل startup، .htaccess، .env، media و دیتابیس از Git جایگزین نمی‌شوند. static فقط با collectstatic تغییر می‌کند.
- کنترل جدید قبل از نصب، تنظیمات مؤثر نسخه فعلی و candidate را مقایسه می‌کند: DATABASES (با credentialها)، SECRET_KEY، DEBUG، CACHES، مسیر media/static، AUTH_USER_MODEL، دامنه‌ها و تنظیمات پرداخت/پیامک/موبایل. فقط hash در حافظه process جابه‌جا می‌شود؛ مقدارها یا hash در لاگ چاپ نمی‌شوند. تفاوت یا خطای بارگذاری candidate باعث توقف **پیش از maintenance و نصب** می‌شود. برای MySQL، ماژول production باید فایل خصوصی خارج از app باشد.
- snapshot کد، virtualenv، MySQL و media قبل از نصب کامل می‌شود. فایل جدید private-production.tar.gz از پوشه خصوصی تنظیمات نیز کپی می‌گیرد؛ آن هم محرمانه است و خودکار restore نمی‌شود. failure بکاپ اجازه install نمی‌دهد و maintenance روشن می‌ماند.
- restore خودکار نداریم. restore MySQL مخرب و غیراتمیک است؛ با gate خاموش، تطابق هویت/ checksum، نسخه نجات و تأیید SHA اجرا می‌شود. شکست وسط DDL/import نیازمند رسیدگی اپراتور است. تضمین مطلق در برابر خرابی دیسک، quota، نویسنده هم‌زمان یا داده‌های ناسازگار وجود ندارد؛ بکاپ خارج از هاست و توقف تمام نویسنده‌ها لازم است.

### اکنون: نصب اصلاحات بدون انتشار

روی کامپیوتر فقط اصلاحات این بازبینی را ثبت کنید:

```bash
git add .github/workflows/ci-cd.yml deploy orders config/mysql_test_settings.py DEPLOYMENT.md
git diff --cached --stat
git commit -m "fix: harden first deployment and enforce MySQL pending order uniqueness"
git push origin main
```

هر دو gate false بمانند. CI جدید باید هم تست‌های Django و هم MySQL backup and recovery را سبز کند؛ job MySQL اکنون migration و تمام تست‌های برنامه را نیز روی دیتابیس یک‌بارمصرف MySQL اجرا می‌کند، از جمله تست pending تکراری تاریخی. schema یا داده‌های هاست با این تست‌ها تغییر نمی‌کنند.

در Terminal هاست فقط ابزار خصوصی را به‌روز کنید، نه پوشه فعال سایت و نه فایل‌های واقعی production:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/database.py
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/worker.py
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{database,worker}.py
```

فایل خصوصی موجود را با نمونه مخزن overwrite نکنید. فقط برای رفع W002، در ویرایشگر خصوصی:

```bash
nano /home/daftard1/.config/dana-shop/production_settings.py
```

بعد از تعریف DATABASES واقعی، این تنظیم را **با حفظ تمام OPTIONS فعلی** اضافه کنید:

```python
DATABASES['default'].setdefault('OPTIONS', {})
DATABASES['default']['OPTIONS']['init_command'] = "SET SESSION sql_mode = CONCAT_WS(',', @@SESSION.sql_mode, 'STRICT_TRANS_TABLES')"
```

این دستور فقط session اتصال جدید را تغییر می‌دهد و modeهای قبلی را حفظ می‌کند؛ هیچ SET GLOBAL، تغییر schema یا داده ندارد. اگر init_command سفارشی دیگری از قبل دارید آن را کورکورانه حذف نکنید؛ ابتدا نیاز آن را بررسی کنید. تشخیص امن تنها همین دستور strict ثابت را مجاز می‌داند و SQL سفارشی دیگر را رد می‌کند. تا پیش از نصب helper جدید آن را اضافه نکنید. مقدارهای database/user/password/SECRET_KEY را تغییر ندهید و همه overrideهای اختصاصی فعلی را نگه دارید. اگر SECRET_KEY فقط در settings قدیمی بوده، همان مقدار را در environment خصوصی صریح کنید تا base جدید هم همان مقدار را ببیند.

اکنون با Python پایه تأییدشده (مسیر زیر را فقط اگر در هاست متفاوت است عوض کنید):

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-db
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py check-db
CANDIDATE_SHA=$(git -C /home/daftard1/repositories/dana-shop rev-parse origin/main)
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py preflight "$CANDIDATE_SHA"
```

preflight فایل‌های candidate را فقط در پوشه موقت خصوصی می‌سازد و حذف می‌کند؛ سایت، Manifest، DB، صف، maintenance و Passenger را تغییر نمی‌دهد. fetch و SELECT مجاز انجام می‌شوند. باید `Preflight passed for commit: <SHA>` بگیرید. اگر settings تفاوت داشت، private overrideها/محیط را کامل کنید؛ برای دورزدن خطا Manifest یا مقایسه settings را حذف نکنید. خطای duplicate_pending_orders نیازمند بررسی سفارش‌هاست؛ هیچ DELETE/UPDATE خودکار اجرا نکنید. فعلاً روی هاست migrate اجرا نکنید؛ migration باید بعد از snapshot انتشار اجرا شود.

تا اینجا پایان اقدامات فعلی است. gateها خاموش‌اند و مراحل موفق قبلی تکرار نمی‌شوند.

### نخستین انتشار آینده؛ اکنون فعال نکنید

فقط وقتی هر دو job جدید موفق، preflight همان SHA موفق، quota کافی و نسخه بکاپ خارج از هاست دارید:

1. زمان کم‌ترافیک انتخاب کنید. Cronها و processهای دیگری که DB/media می‌نویسند را متوقف کنید و از پایان درخواست‌های طولانی مطمئن شوید. Cron انتشار باقی بماند. فقط guard وب، نویسنده‌های خارج از وب را متوقف نمی‌کند.
2. مقدار SHA سبزشده و موفق در preflight را ثبت کنید. تا پایان انتشار main را تغییر ندهید.
3. صف خصوصی را با File Manager بررسی کنید؛ رکورد queued/running یا maintenance حل‌نشده نباید وجود داشته باشد. رکوردهای قدیمی را کورکورانه پاک یا queued نکنید.
4. در فایل config خصوصی فقط DEPLOY_ENABLED را true کنید؛ بقیه تنظیمات را حفظ کنید:

```bash
nano /home/daftard1/.config/dana-shop/config.json
```

5. در GitHub → Settings → Secrets and variables → Actions → Variables مقدار DEPLOY_ENABLED را true کنید. سپس Actions → CI / CD → Run workflow → main را اجرا کنید. آن SHA دوباره تست می‌شود و بعد از موفقیت هر دو job درخواست ارسال می‌شود. Re-run اجرای مربوط به SHA قدیمی را انتخاب نکنید.
6. worker خودکار دوباره CI، main، Manifest، settings و DB را بررسی می‌کند؛ maintenance را فعال می‌کند، snapshot می‌گیرد و سپس pip/check/migrate/collectstatic/restart را انجام می‌دهد. اگر main عوض شده باشد انتشار قدیمی superseded می‌شود؛ هیچ نسخه تست‌نشده‌ای منتشر نمی‌شود.

### مشاهده نتیجه؛ در زمان انتشار

در Terminal، SHA واقعی انتخاب‌شده را جایگزین کنید:

```bash
RELEASE_SHA='REPLACE_WITH_EXACT_40_CHARACTER_COMMIT_SHA'
tail -n 100 /home/daftard1/.local/share/dana-shop/logs/"$RELEASE_SHA".log
cat /home/daftard1/.local/share/dana-shop/queue/"$RELEASE_SHA".json
ls -la /home/daftard1/.local/share/dana-shop/backups/"$RELEASE_SHA"
curl -I https://daftardana.shop/
```

انتظار: job انتشار GitHub موفق، queue.status=success، Manifest دارای همان SHA، بکاپ دارای complete و database.sql و database.json و snapshotها، نبود marker maintenance و پاسخ سایت ۲۰۰. queue فقط metadata دارد؛ لاگ و تمام بکاپ‌ها همچنان خصوصی‌اند و نباید عمومی ارسال شوند. Manifest کامل را در چت نفرستید؛ فقط SHA آن را بررسی کنید. سپس ورود، صفحه محصول، سبد خرید، ایجاد سفارش و روش امن آزمون پرداخت را بررسی کنید؛ ۲۰۰ به‌تنهایی صحت تجاری را اثبات نمی‌کند.

اگر برای اولین انتشار می‌خواهید پس از موفقیت باز هم انتشار خودکار خاموش بماند، هر دو gate را دوباره false کنید؛ این کار سایت منتشرشده را برنمی‌گرداند. سپس نویسنده‌های تجاری متوقف‌شده را بر اساس نتیجه بررسی‌ها فعال کنید.

### بازیابی شکست؛ بدون اقدام کور

اول gate گیت‌هاب و config هاست را false و Cron انتشار را موقتاً غیرفعال کنید. منتظر پایان/توقف کنترل‌شده worker بمانید؛ rollback همان lock را می‌گیرد. تا تعیین وضعیت، maintenance را دستی پاک نکنید و migrate را دوباره اجرا نکنید؛ MySQL DDL ممکن است نیمه‌اعمال‌شده باشد.

```bash
FAILED_SHA='REPLACE_WITH_EXACT_40_CHARACTER_FAILED_COMMIT_SHA'
ls -la /home/daftard1/.local/share/dana-shop/backups/"$FAILED_SHA"
tail -n 100 /home/daftard1/.local/share/dana-shop/logs/"$FAILED_SHA".log
```

- خطا قبل از maintenance/settings preflight: کد و DB تغییر نکرده‌اند؛ علت را اصلاح کنید و commit جدید بسازید.
- بکاپ شکست خورده و complete/incoming.json وجود ندارد: نصب شروع نشده است. ابتدا لاگ و Manifest را بررسی کنید؛ از snapshot ناقص restore نکنید. اگر کد سالم و DB دست‌نخورده‌اند، resume می‌تواند سایت را باز کند.
- complete و incoming.json موجود، migration-started غایب: rollback کد/virtualenv بدون تغییر DB:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py rollback "$FAILED_SHA"
```

- migration-started موجود: حتی اگر migrate خطا داده باشد ممکن است schema تغییر کرده باشد. برای restore کامل، ابتدا تمام نویسنده‌ها متوقف و سفارش‌های احتمالی پس از snapshot بررسی شوند. **فقط با پذیرش از دست رفتن داده‌های بعد از snapshot در مقصد**:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py rollback "$FAILED_SHA" --restore-db --confirm-db-restore "$FAILED_SHA"
```

restore ابتدا identity و checksum را کنترل و snapshot نجات pre-restore-* می‌سازد، سپس DB را بازسازی می‌کند. شکست restore ممکن است DB را ناقص بگذارد؛ maintenance روشن می‌ماند و باید از snapshot کامل/نسخه نجات با هماهنگی پشتیبانی بازیابی شود. private-production.tar.gz، media و تنظیمات اختصاصی خودکار جایگزین نمی‌شوند. پس از rollback موفق و بررسی اپراتور:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py resume
curl -I https://daftardana.shop/
```

اگر انتشار قبلاً موفق شده و سفارش‌های تازه ثبت شده‌اند، بازگشت معمول با git revert و انتشار اصلاحی سازگار با schema، به‌جای restore قدیمی DB، داده‌های جدید را حفظ می‌کند. پس از بازیابی، وضعیت رکوردهای running/failed و علت اصلی باید بررسی شوند؛ بازگرداندن کورکورانه آن‌ها به queued مجاز نیست.

منابع هشدارها: [Django system checks](https://docs.djangoproject.com/en/6.0/ref/checks/)، [Django database SQL mode](https://docs.djangoproject.com/en/4.2/ref/databases/#mysql-sql-mode). migration قدیمی اعمال‌شده و هشدارهای تاریخی آن بازنویسی نشده‌اند؛ قید جدید در migration بعدی اضافه می‌شود.

## تشخیص امن خطای check-db؛ بدون تکرار راه‌اندازی

اگر check-db فقط پیام عمومی stderr suppressed می‌دهد، از diagnose-db استفاده کنید. این فرمان پیش از ساخت Worker اجرا می‌شود تا خطای config، مسیر یا فایل محیط هم قابل تشخیص باشد. DEPLOY_ENABLED در config باید دقیقاً false باشد؛ تشخیص آن را تغییر نمی‌دهد. هیچ migration، dump، restore، restart، maintenance یا پردازش صف اجرا نمی‌شود. تنها فایل موقت 0600 برای SELECT 1 با client ساخته و سپس حذف می‌شود.

روی کامپیوتر، فقط اصلاحات تشخیصی را ارسال کنید:

```bash
git add deploy/worker.py deploy/database.py deploy/tests/test_diagnose.py DEPLOYMENT.md
git commit -m "fix: add safe stage-by-stage production database diagnostics"
git push origin main
```

پس از سبزشدن CI، در Terminal cPanel فقط clone موجود و دو فایل نصب‌شده را به‌روز کنید. فایل‌های config.json، production.env.json و production_settings.py را overwrite نکنید:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/database.py
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/worker.py
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{database,worker}.py
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-db
```

از همان Python پایه‌ای استفاده کنید که قبلاً تأیید کرده‌اید؛ اگر مسیر متفاوت است فقط مسیر executable اول فرمان را عوض کنید. virtualenv را دستی activate نکنید؛ هدف آزمودن اجرای مستقیم Python تنظیم‌شده در config است، درست مانند Cron. diagnose-db با exit code صفر یعنی تمام مراحل موفق؛ exit code یک یعنی حداقل یک مرحله failed/skipped بوده، نه خطای عمومی قبلی.

خروجی JSON مرحله‌ها را جدا می‌کند:

| مرحله | بررسی |
| --- | --- |
| config_file | وجود، خواندن و permission فایل config و خاموش‌بودن انتشار |
| path_app_dir / path_repo_dir / path_venv_dir / path_state_dir | دسترسی به هر مسیر و خصوصی‌بودن state |
| interpreter_files | خواندن/اجرای Python، pyvenv.cfg و helper |
| production_environment | JSON رشته‌ای خصوصی و وجود DJANGO_SETTINGS_MODULE |
| virtualenv | تطابق واقعی sys.prefix با venv_dir و Python 3.11 بدون activate |
| django_import | نصب و import کردن Django در همان interpreter |
| production_settings | پیداشدن، permission و بارگذاری settings؛ بدون چاپ آن |
| database_engine | backend شناخته‌شده و تطابق expected_database_engine |
| select_one | اتصال Django و اجرای SELECT 1؛ برای SQLite اتصال mode=ro |
| table_metadata / backup_policy | خواندن information_schema، سیاست InnoDB و routine/event |
| mysql_tools | اجرای version/help، وجود flagهای لازم و هم‌خانواده‌بودن client/dump |
| mysql_client_select_one | اتصال خود client با فایل رمز موقت و فقط SELECT 1 |
| inspect | اجرای همان inspect واقعی پس از عبور از پیش‌نیازها |

نام Exception و کد عددی mysql_errno از زنجیره خطا، os_errno، خطای خروج subprocess یا شماره خط SyntaxError گزارش می‌شوند. متن Exception، args، traceback، خط سورس، stderr، نام DB، user، host، password و token گزارش نمی‌شوند. stdout/stderr چاپ‌شده توسط settings و importها هم از خروجی تشخیص کنار گذاشته می‌شوند. skipped یعنی پیش‌نیاز آن مرحله شکست خورده؛ اولین failed را بررسی کنید. اگر SELECT 1 شکست بخورد، بررسی ابزارها همچنان مستقل انجام می‌شود.

مثلاً OperationalError با mysql_errno=1045 به رد احراز هویت/مجوز اتصال اشاره دارد؛ 1049 نام دیتابیس نامعتبر، 2002/2003 مشکل اتصال یا socket، و 1142 رد دسترسی عملیات است. کد، مرحله و نام Exception را کنار هم بررسی کنید؛ متن محرمانه خطای اصلی لازم نیست. engine_mismatch یعنی Cron تنظیمات backend دیگری را بار کرده است. virtualenv_prefix_mismatch یعنی executable تنظیم‌شده virtualenv مورد انتظار را فعال نمی‌کند؛ نصب بودن Python 3.11 به‌تنهایی کافی نیست. module_missing / production_settings_missing / django_missing و SyntaxError نیز مرحله مشکل‌دار را مشخص می‌کنند.

برای مقایسه با محیط Cron، یک Cron موقت بسازید؛ بعد از یک اجرا حذفش کنید:

```cron
* * * * * /opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py diagnose-db >> /home/daftard1/.local/share/dana-shop/logs/db-diagnose.log 2>&1
```

در فیلد Command فقط قسمت بعد از پنج ستاره قرار می‌گیرد. دایرکتوری logs خصوصی قبلاً ساخته شده است. خروجی ساختاریافته Terminal و این لاگ قابل مقایسه‌اند؛ برای رفع خطا خاموش‌سازی stderr را حذف نکنید و هیچ printenv یا چاپ کامل settings انجام ندهید.

**درباره django.setup():** این helper فقط django.conf.settings و اتصال سطح پایین/SQL مستقیم را استفاده می‌کند و مدل‌ها/ORM را import نمی‌کند. برای این مسیر محدود registry لازم نیست؛ setup عمداً اجرا نمی‌شود تا AppConfig.ready فراخوانی نشود. کدهایی که مدل/ORM یا registry لازم دارند باید setup استاندارد داشته باشند. اگر خود production_settings مدل‌ها را زودهنگام import کند، آن import را از فایل تنظیمات خارج کنید؛ setup را کورکورانه برای پنهان‌کردن مشکل اضافه نکنید. OPTIONS.init_command فقط برای دستور ثابتِ strict session که در بخش بازبینی آمده مجاز است؛ SQL سفارشی دیگر رد می‌شود. settings و bootstrap سفارشی باید فاقد عملیات نوشتن باشند؛ هیچ ابزار تشخیصی نمی‌تواند جلوی side effect دلخواه در کد تنظیمات را تضمین کند.

**درباره مسیر import:** helper از پوشه خصوصی اجرا می‌شود؛ اکنون app_dir به sys.path اضافه می‌شود تا به cwd متکی نباشد. مسیر فایل production_settings همچنان باید در PYTHONPATH فایل محیط خصوصی باشد. اجرای مستقیم Python virtualenv بدون activate پشتیبانی می‌شود، به شرطی که sys.prefix واقعاً تطبیق داشته باشد؛ diagnose-db همین را در process فرزند می‌آزماید.

تست‌ها import در یک virtualenv واقعی بدون activate، فایل settings نویزی و SyntaxError، عدم تغییر فایل SQLite، حفظ کد خطای MySQL بدون متن محرمانه و SELECT-only بودن client را پوشش می‌دهند. نسخه قبلی check-db به‌تنهایی علت شکست هاست را مشخص نمی‌کرد؛ بعد از نصب این نسخه، خروجی JSON تشخیص لازم است. این قابلیت مجوزهای کامل dump/restore را اثبات نمی‌کند؛ فقط ابزارها و SELECT/metadata را می‌آزماید.

یادداشت رفع خطای CI: job بکاپ MySQL روی ubuntu-24.04 ثابت شده است. clientهای ازپیش‌نصب‌شده MySQL استفاده و وابستگی‌های build با --no-upgrade نصب می‌شوند؛ نصب مجدد mysql-client که ممکن بود mysql-server میزبان runner را ارتقا دهد حذف شده است. دیتابیس تست همچنان سرویس یک‌بارمصرف mysql:8.0 است. این اصلاح به تغییر هاست یا دیتابیس اصلی نیاز ندارد.

## ادامه از مرحله چهارم: MySQL و نبود فایل .env

GitHub Actions، بررسی ابزارها، clone در `/home/daftard1/repositories/dana-shop`، fetch، پوشه‌های خصوصی و بکاپ اولیه ۴۲MB قبلاً انجام شده‌اند؛ **آن‌ها را تکرار نکنید**. بکاپ tar پروژه الزاماً شامل دیتابیس MySQL نیست. نبود `.env` دلیل خرابی نیست؛ تنظیمات ممکن است در Environment variables پنل، startup یا فایل settings اختصاصی باشند. به‌هیچ‌وجه برای آزمایش، MySQL را به SQLite تغییر ندهید.

### ۴ـالف. ارسال اصلاحات و به‌روزکردن فقط ابزار خصوصی

هر دو gate خاموش بمانند و اگر Cron انتشار نصب شده آن را موقتاً غیرفعال کنید. روی کامپیوتر:

```bash
git add .github/workflows/ci-cd.yml .gitignore deploy DEPLOYMENT.md
git diff --cached --stat
git commit -m "ci: support private production settings and MySQL backup recovery"
git push origin main
```

در Actions علاوه بر تست قبلی، job **MySQL backup and recovery** باید سبز شود. این job فقط دیتابیس یک‌بارمصرف `deploy_test` داخل GitHub را می‌نویسد؛ به هاست وصل نیست. سپس در Terminal cPanel، با ابزارهای قبلاً تأییدشده:

```bash
git -C /home/daftard1/repositories/dana-shop fetch origin main
git -C /home/daftard1/repositories/dana-shop merge --ff-only origin/main
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/{worker,database}.py
```

این دستورات کد سایت فعال و DB را تغییر نمی‌دهند. فایل config موجود را با نمونه جدید overwrite نکنید؛ فقط فیلدهای جدید زیر را به JSON موجود اضافه کنید و مقادیر قبلی را حفظ کنید:

```json
"environment_file": "/home/daftard1/.config/dana-shop/production.env.json",
"expected_database_engine": "django.db.backends.mysql",
"mysql_dump": "",
"mysql_client": ""
```

`DEPLOY_ENABLED` همچنان false باشد. برای SQLite، backend مورد انتظار باید صریحاً `django.db.backends.sqlite3` باشد؛ تشخیص خودکار هرگز اجازه fallback از MySQL به SQLite نمی‌دهد.

### ۴ـب. شناسایی و انتقال تنظیمات واقعی، بدون چاپ secret

در **Setup Python App** نام متغیرهای Environment را ببینید. فایل startup و settings فعلی را فقط در ویرایشگر خصوصی پنل بررسی کنید. مشخص کنید `DJANGO_SETTINGS_MODULE` چیست و DATABASES، SECRET_KEY، Redis، پرداخت و پیامک از کجا تأمین می‌شوند. از `printenv`، `manage.py diffsettings` یا چاپ کامل DATABASES استفاده نکنید؛ ممکن است رمزها وارد خروجی/لاگ شوند.

فایل محیط خصوصی ایجاد کنید:

```bash
umask 077
cp /home/daftard1/repositories/dana-shop/deploy/production.env.example.json /home/daftard1/.config/dana-shop/production.env.json
nano /home/daftard1/.config/dana-shop/production.env.json
chmod 600 /home/daftard1/.config/dana-shop/production.env.json
```

تمام مقادیر این JSON باید string باشند. نمونه، DJANGO_SETTINGS_MODULE را `production_settings` و PYTHONPATH را شامل پوشه تنظیمات خصوصی و app قرار می‌دهد. متغیرهای واقعی پنل مانند DJANGO_SECRET_KEY، دامنه‌ها، Redis و پرداخت را با **همان مقادیر فعلی** داخل این فایل خصوصی وارد کنید؛ secret جدید نسازید و مقادیر را در فرمان shell یا چت قرار ندهید. اگر تنظیمات فعلی در کد hardcode شده‌اند، آن‌ها را با دقت به محیط/overlay خصوصی منتقل کنید. خطای syntax یا مقدار ناقص باعث توقف check می‌شود.

تنظیمات production مستقل از کد منتشرشده لازم است، چون `config/settings.py` مخزن فعلی پیش‌فرض SQLite دارد و با انتشار ممکن است جای تنظیمات سفارشی هاست بنشیند. فایل overlay خصوصی را آماده کنید:

```bash
cp /home/daftard1/repositories/dana-shop/deploy/production_settings.example.py /home/daftard1/.config/dana-shop/production_settings.py
nano /home/daftard1/.config/dana-shop/production_settings.py
chmod 600 /home/daftard1/.config/dana-shop/production_settings.py
```

داخل آن، DATABASES واقعی فعلی، OPTIONS اتصال/TLS و همه overrideهای اختصاصی هاست را از تنظیمات موجود منتقل کنید؛ مقدارهای REPLACE نمونه قابل استفاده نیستند. فایل با `from config.settings import *` شروع می‌شود و overrideها بعد از آن قرار می‌گیرند. اگر PyMySQL استفاده می‌کنید، همان bootstrap فعلی `install_as_MySQLdb` باید قبل از دسترسی Django به backend اجرا شود؛ driver فعلی virtualenv را حفظ کنید. این فایل‌ها خارج از repository و document root می‌مانند. worker محیط JSON را صریحاً بار می‌کند و به ارث‌بردن تنظیمات Passenger از Cron اعتماد نمی‌کند.

**فعلاً startup زنده، متغیرهای Passenger و settings فعال سایت را تغییر ندهید.** فایل‌های خصوصی را آماده کنید و check-db را جداگانه با آن‌ها بیازمایید. پیش از اولین انتشار آینده، Passenger و Cron باید دقیقاً از همین منبع استفاده کنند؛ در startup، قبل از هر import برنامه و guard_lazy، چنین بارگذاری‌ای لازم خواهد بود:

```python
import json
import os
with open('/home/daftard1/.config/dana-shop/production.env.json', encoding='utf-8') as stream:
    os.environ.update(json.load(stream))
```

sys.path موجود در startup را حفظ کنید و پوشه `/home/daftard1/.config/dana-shop` را نیز به sys.path اضافه کنید؛ تغییر PYTHONPATH در زمان اجرای Python به‌تنهایی sys.path همان process را تغییر نمی‌دهد. این هماهنگی و restart Passenger مربوط به مرحله آینده است، نه آزمون خواندنی فعلی.

### ۴ـج. شناسایی ابزارهای MySQL/MariaDB

در Terminal، بدون password در فرمان:

```bash
command -v mariadb-dump mysqldump mariadb mysql
```

برای ابزارهای موجود، نسخه را با `--version` بررسی کنید. جفت هم‌خانواده انتخاب کنید: ترجیحاً `mariadb-dump` با `mariadb` برای MariaDB، یا `mysqldump` با `mysql`. مسیرهای مطلق خروجی را در mysql_dump و mysql_client تنظیم کنید؛ اگر خالی باشند، worker در PATH می‌گردد. ابزارها باید در PATH **Cron** هم قابل دسترسی باشند، بنابراین مسیر مطلق مطمئن‌تر است. اگر وجود ندارند، نصب/دسترسی آن‌ها را از پشتیبانی بخواهید؛ نیازی به بازکردن SSH ورودی نیست.

بکاپ MySQL از `--single-transaction --quick --skip-lock-tables --skip-add-locks --hex-blob --triggers --no-tablespaces` استفاده می‌کند و برای MySQL، GTID را خاموش می‌کند. فقط InnoDB پشتیبانی می‌شود؛ وجود MyISAM یا routine/event قابل مشاهده باعث توقف است و نیاز به روش بکاپ جداگانه دارد. هنگام snapshot هیچ DDL هم‌زمانی نباید اجرا شود؛ نویسنده‌های خارج از وب نیز باید متوقف شوند. view و trigger نیازمند privilege مناسب هستند؛ کمبود مجوز یا ناسازگاری ابزار، بکاپ را ناموفق می‌کند و نصب کد شروع نمی‌شود.

رمز از DATABASES همان settings خصوصی خوانده می‌شود و فقط در فایل موقت `.mysql-*.cnf` با mode 0600 قرار می‌گیرد. اولین گزینه client مسیر `--defaults-file` است؛ هیچ `-pPASSWORD` یا MYSQL_PWD استفاده نمی‌شود. فایل در پایان موفق/ناموفق معمول حذف می‌شود؛ اگر process با SIGKILL قطع شد، پس از اطمینان از نبود worker فعال فایل موقت باقی‌مانده را از پوشه خصوصی حذف کنید. خطای خام client/Django در لاگ انتشار چاپ نمی‌شود. dump و فایل محیط نیز محرمانه‌اند.

### ۴ـد. آزمون فعلی فقط خواندنی

با همان Python پایه‌ای که قبلاً تأیید کرده‌اید (اگر متفاوت است مسیر زیر را جایگزین کنید):

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py check-db
```

انتظار: JSON با engine برابر django.db.backends.mysql، نام settings_module، و read_only_check=true. این فرمان فقط settings را بارگذاری می‌کند، SELECT و بررسی metadata جدول‌ها انجام می‌دهد و وجود ابزارها را کنترل می‌کند. **نه dump می‌سازد، نه migration یا restore اجرا می‌کند و نه داده/schema اصلی را می‌نویسد.** فایل‌های lock/دایرکتوری‌های خصوصی محلی ممکن است ایجاد شوند. کد سفارشی settings باید صرفاً تنظیمات باشد و نباید خودش عملیات نوشتن DB انجام دهد.

همین check-db را یک‌بار به‌صورت Cron موقت هم اجرا کنید تا ثابت شود shell تعاملی با محیط Cron متفاوت نیست:

```cron
* * * * * /opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py check-db >> /home/daftard1/.local/share/dana-shop/logs/db-check.log 2>&1
```

بعد از دیدن خروجی موفق آن Cron موقت را حذف کنید. در این مرحله `run` با gate فعال، `migrate`، `backup` دستی یا `rollback` اجرا نکنید. `check-db` موفق، آزمون بازیابی نیست؛ restore واقعی فقط در دیتابیس آزمایشی مستقل CI انجام می‌شود. بکاپ اولیه ۴۲MB را حفظ کنید؛ بکاپ کامل MySQL در اولین انتشار مجاز گرفته خواهد شد.

### قرارداد بازیابی MySQL برای آینده، اکنون اجرا نکنید

قبل از restore، هر دو gate و همه نویسنده‌های DB باید متوقف باشند. دستور فقط با دو گزینه زیر به restore دسترسی دارد؛ SHA باید دقیقاً شناسه بکاپ باشد:

```bash
# مثال مستندات؛ روی دیتابیس اصلی اکنون اجرا نکنید.
worker.py rollback "$FAILED_SHA" --restore-db --confirm-db-restore "$FAILED_SHA"
```

هویت backend/نام/host/port با fingerprint و checksum بکاپ کنترل می‌شود؛ قبل از دستکاری DB نسخه نجات pre-restore-* گرفته می‌شود. MySQL restore تراکنشی نیست: جدول‌ها و viewهای مقصد (از جمله اشیای اضافه‌شده بعد از snapshot) حذف و dump وارد می‌شود. شکست وسط import نیازمند بازیابی اپراتور است و maintenance روشن می‌ماند. سفارش‌های بعد از snapshot در مقصد از بین می‌روند، ولی نسخه نجات برای بررسی حفظ می‌شود. media و تنظیمات اختصاصی خودکار restore نمی‌شوند. این عملیات فقط با پذیرش اپراتور و maintenance انجام می‌شود؛ اکنون هیچ‌کدام را اجرا نکنید.

پس از موفقیت check-db در Terminal و Cron، از مرحله پنجم ادامه دهید، ولی تنظیم Passenger/maintenance را برای زمان مناسب جداگانه برنامه‌ریزی کنید. مراحل موفق قبلی نیازی به تکرار ندارند و gateها همچنان false می‌مانند.

منابع بکاپ: [MySQL mysqldump](https://dev.mysql.com/doc/refman/8.4/en/mysqldump.html)، [MariaDB dump و سازگاری client](https://mariadb.com/docs/server/clients-and-utilities/backup-restore-and-import-clients/mariadb-dump).

**انتشار واقعی فعال نشده است.** فعلاً `DEPLOY_ENABLED=false` را هم در GitHub و هم در تنظیمات هاست نگه دارید. تمام دستورات هاست در **cPanel → Terminal** اجرا می‌شوند؛ اتصال خارجی به `karen.pws-dns.net:22` لازم نیست.

## نتیجه بررسی آموزش پشتیبانی

[آموزش کامل پارس وب سرور](https://parswebserver.com/git-version-control/) ایجاد PAT و `.netrc`، clone در Git Version Control، دریافت دستی، PHP webhook روی push، rewrite و لاگ‌گیری را پوشش می‌دهد. دسترسی خروجی Git شما از قبل کار می‌کند؛ دوباره PAT برای clone نسازید و رمز را در URL مخزن نگذارید.

نمونه آموزش از SHA-1، دریافت مستقیم push، `reset --hard` و لاگ با permission باز استفاده می‌کند و انتظار برای CI و تثبیت SHA را تأمین نمی‌کند. این پیاده‌سازی، بخش auto-pull را با HMAC-SHA256، صف خصوصی و Cron جایگزین می‌کند. پوشه فعال سایت Git نمی‌شود؛ هیچ reset یا pull روی آن اجرا نمی‌شود.

## معماری و محدودیت‌ها

1. Actions روی push و Pull Request، تست‌ها، migrationها، collectstatic و تست‌های ابزار انتشار را اجرا می‌کند.
2. فقط پس از موفقیت job `Django checks and tests` روی main و با gate فعال، درخواست HTTPS امضاشده شامل SHA، run و attempt ارسال می‌شود.
3. PHP امضای `X-Hub-Signature-256` را روی بدنه خام با `hash_equals` کنترل می‌کند. repository، branch، SHA و تازگی timestamp حداکثر ۵ دقیقه نیز کنترل می‌شوند. هر SHA فقط یک رکورد خصوصی دارد؛ ارسال تکراری همان وضعیت را برمی‌گرداند.
4. PHP هیچ Shell یا Git اجرا نمی‌کند. Cron هر دقیقه worker خصوصی را اجرا می‌کند؛ محدودیت زمان پاسخ HTTP مانع انتشار طولانی نیست.
5. worker با قفل سیستم‌عامل هم‌زمانی را می‌بندد و از API گیت‌هاب موفقیت تست‌های **همان SHA و attempt در workflow مشخص** را دوباره بررسی می‌کند. سپس clone خصوصی را fetch می‌کند؛ اگر main جلو رفته باشد، درخواست قبلی superseded می‌شود. هیچ SHA دیگری جای SHA تست‌شده منتشر نمی‌شود.
6. قبل از تغییرات، guard سایت را maintenance می‌کند و پاسخ 503 با header اختصاصی را بررسی می‌کند. بعد از مهلت تخلیه درخواست‌های جاری، از کد، MySQL یا SQLite، virtualenv، media و تنظیمات هاست بکاپ می‌گیرد. سپس فقط فایل‌های runtime مدیریت‌شده همان SHA نصب می‌شوند؛ pip، check، migrate، collectstatic، restart Passenger و بررسی HTTP اجرا می‌شوند.
7. Actions نتیجه صف را پیگیری می‌کند؛ HTTP 202 موفقیت انتشار محسوب نمی‌شود. هر ۱۵ ثانیه درخواست تازه و امضاشده می‌فرستد؛ حداکثر ۲۵ دقیقه منتظر نتیجه می‌ماند.

این روش **بازه maintenance** دارد و بدون قطعی نیست. guard وب، Cronهای تجاری، workerهای دیگر یا درخواست‌های از قبل شروع‌شده را متوقف نمی‌کند. پیش از اولین انتشار و migration حساس، نویسنده‌های دیگر DB را متوقف کنید و از پایان درخواست‌های جاری مطمئن شوید. مهلت تخلیه پیش‌فرض ۳۰ ثانیه است؛ برای درخواست طولانی باید بیشتر شود.

## مسیرهای واقعی

| کاربرد | مقدار |
| --- | --- |
| حساب / میزبان | `daftard1` / `karen.pws-dns.net` |
| مخزن / شاخه | `https://github.com/a3ahmadi/dana-shop.git` / `main` |
| اپلیکیشن فعلی؛ حفظ می‌شود | `/home/daftard1/daftardana_pro` |
| Python اپلیکیشن | `/home/daftard1/virtualenv/daftardana_pro/3.11/bin/python3.11_bin` |
| virtualenv | `/home/daftard1/virtualenv/daftardana_pro/3.11` |
| clone مدیریت‌شده cPanel | `/home/daftard1/repositories/dana-shop` |
| ابزار خصوصی | `/home/daftard1/.local/lib/dana-shop-deploy` |
| تنظیمات و secret خصوصی | `/home/daftard1/.config/dana-shop` |
| صف، بکاپ، manifest و لاگ | `/home/daftard1/.local/share/dana-shop` |
| سایت | `https://daftardana.shop/` |
| endpoint پیشنهادی PHP | `https://deploy.daftardana.shop/webhook.php` |

پوشه‌های خصوصی نباید داخل document root هیچ دامنه‌ای باشند. تنظیمات و secret با permission برابر 0600 و دایرکتوری‌های خصوصی با 0700 نگهداری می‌شوند؛ از 0666 یا 0777 برای حل خطای permission استفاده نکنید.

## ۱. commit و push، با gate خاموش

در GitHub → Repository Settings → Secrets and variables → Actions → **Variables**، Repository variable به نام `DEPLOY_ENABLED` را با مقدار `false` بسازید یا اصلاح کنید. روی کامپیوتر و داخل پروژه:

```bash
git add .github/workflows/ci-cd.yml .gitattributes .gitignore deploy DEPLOYMENT.md
git diff --cached --stat
git commit -m "ci: replace SSH deployment with signed HTTPS queue and cPanel cron"
git push origin main
```

اگر فایل‌های قدیمی قبلاً commit شده باشند، `git add deploy` حذف آن‌ها را هم ثبت می‌کند. CI باید اجرا و `Request cPanel deployment` skipped شود. SSH secrets قبلی دیگر استفاده نمی‌شوند؛ می‌توانید آن‌ها را حذف کنید و کلید SSH ورودی مخصوص روش قبلی را در cPanel از حالت Authorize خارج کنید، اگر کاربرد دیگری ندارد.

## ۲. بکاپ اولیه و بررسی Shell

در cPanel یک بکاپ کامل حساب نیز بگیرید. در Terminal:

```bash
umask 077
mkdir -p /home/daftard1/.local/share/dana-shop/{queue,logs,backups}
mkdir -p /home/daftard1/.local/lib/dana-shop-deploy
mkdir -p /home/daftard1/.config/dana-shop
chmod 700 /home/daftard1/.local/share/dana-shop
chmod 700 /home/daftard1/.local/share/dana-shop/{queue,logs,backups}
chmod 700 /home/daftard1/.local/lib/dana-shop-deploy
chmod 700 /home/daftard1/.config/dana-shop
tar -czf /home/daftard1/.local/share/dana-shop/backups/before-cicd-$(date +%Y%m%d-%H%M%S).tar.gz -C /home/daftard1 daftardana_pro
command -v bash git curl php
git --version
curl -I https://api.github.com
curl -I https://pypi.org/simple/
curl -I https://daftardana.shop/
/home/daftard1/virtualenv/daftardana_pro/3.11/bin/python3.11_bin --version
df -h /home/daftard1
```

quota حساب را هم در cPanel بررسی کنید؛ df فقط فضای کل filesystem را نشان می‌دهد. هر انتشار یک کپی کامل virtualenv، media، دیتابیس و کد می‌سازد. فضای کافی برای چند نسخه و نسخه خارج از هاست لازم است؛ بکاپ‌ها خودکار پاک نمی‌شوند. tar اولیه فایل‌ها، داده MySQL روی سرور دیتابیس را شامل نمی‌شود.

worker باید با **Python پایه خارج از virtualenv اپلیکیشن** اجرا شود، چون rollback همان virtualenv را بازسازی می‌کند. مسیر پایه را پیدا کنید:

```bash
/home/daftard1/virtualenv/daftardana_pro/3.11/bin/python3.11_bin -c 'import sys; print(sys.base_prefix); print(sys._base_executable)'
```

معمولاً مسیر زیر در CloudLinux وجود دارد؛ **وجود آن را آزمایش کنید، حدس را وارد Cron نکنید**:

```bash
/opt/alt/python311/bin/python3.11 -c 'import sys, fcntl, sqlite3, ssl, subprocess; print(sys.version); print(subprocess.check_output(["git", "--version"]).decode())'
```

در ادامه این مسیر برای worker فرض شده است. اگر وجود نداشت، مسیر Python 3.11 پایه خارج از `/home/daftard1/virtualenv/daftardana_pro/3.11` را از پشتیبانی بخواهید و در تمام دستورات worker و Cron جایگزین کنید. اگر Terminal یا subprocess در Cron مجاز نباشد، این معماری بدون همکاری پشتیبانی قابل فعال‌سازی نیست. نبود PHP CLI با نبود PHP وب یکسان نیست.

## ۳. ساخت مخزن در Git Version Control

در cPanel → **Git Version Control → Create**:

- Clone a Repository: روشن
- Clone URL: `https://github.com/a3ahmadi/dana-shop.git`
- Repository Path: `/home/daftard1/repositories/dana-shop`
- Repository Name: `dana-shop-source`

مقصد باید خالی یا جدید باشد. **پوشه فعلی سایت را مقصد clone قرار ندهید.** پس از ساخت:

```bash
git -C /home/daftard1/repositories/dana-shop branch --show-current
git -C /home/daftard1/repositories/dana-shop ls-remote origin refs/heads/main
git -C /home/daftard1/repositories/dana-shop fetch --no-tags origin main
```

اگر شاخه پیش‌فرض main نیست، در همان clone خصوصی `git switch main` اجرا کنید. **Update from Remote** فقط clone را به‌روز می‌کند، سایت را منتشر نمی‌کند. عمداً `.cpanel.yml` برای کپی مستقیم HEAD نساخته‌ایم؛ **Deploy HEAD Commit را برای سایت استفاده نکنید**، چون ممکن است تست‌های آن HEAD موفق نشده باشند. worker تنها مرجع انتشار است و از `git archive <tested-SHA>` استفاده می‌کند.

## ۴. نصب ابزار و secret خصوصی

```bash
cp /home/daftard1/repositories/dana-shop/deploy/worker.py /home/daftard1/.local/lib/dana-shop-deploy/
cp /home/daftard1/repositories/dana-shop/deploy/database.py /home/daftard1/.local/lib/dana-shop-deploy/
cp /home/daftard1/repositories/dana-shop/deploy/maintenance_wsgi.py /home/daftard1/.local/lib/dana-shop-deploy/
cp /home/daftard1/repositories/dana-shop/deploy/config.example.json /home/daftard1/.config/dana-shop/config.json
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/*.py
chmod 600 /home/daftard1/.config/dana-shop/config.json
/opt/alt/python311/bin/python3.11 -c 'import secrets; from pathlib import Path; Path("/home/daftard1/.config/dana-shop/webhook.secret").write_text(secrets.token_hex(32)+"\n")'
chmod 600 /home/daftard1/.config/dana-shop/webhook.secret
```

`config.json` مسیرهای واقعی شما را دارد؛ DEPLOY_ENABLED همچنان false بماند. backend باید با expected_database_engine تطبیق داشته باشد؛ بخش ادامه از مرحله چهارم ابتدای راهنما را برای MySQL و محیط خصوصی انجام دهید. فایل .env اجباری نیست.

worker موفقیت CI را با REST API گیت‌هاب بررسی می‌کند. برای مخزن public ممکن است بدون توکن کار کند ولی rate limit کمتر است. برای private در GitHub → Settings → Developer settings → Fine-grained personal access tokens، توکنی فقط برای `a3ahmadi/dana-shop` با **Actions: Read-only** بسازید؛ Metadata خواندنی همراه آن است. تاریخ انقضا تعیین کنید و با ویرایشگر در فایل زیر بگذارید:

```bash
nano /home/daftard1/.config/dana-shop/github.token
chmod 600 /home/daftard1/.config/dana-shop/github.token
```

توکن را در فرمان، URL یا لاگ چاپ نکنید. این توکن برای API است؛ دسترسی Git فعلی مستقل است و نباید تغییر کند. نبود فایل توکن برای public مجاز است. PHP و Cron باید تحت همان حساب daftard1 اجرا شوند و به فایل‌های 0600 دسترسی داشته باشند.

## ۵. نصب guard روی Passenger فعلی

در Setup Python App فایل startup فعلی را پیدا کنید؛ معمولاً `passenger_wsgi.py` داخل app است. از آن نسخه بگیرید:

```bash
cp -p /home/daftard1/daftardana_pro/passenger_wsgi.py /home/daftard1/.config/dana-shop/passenger_wsgi.before-cicd.py
```

**تنظیمات فعلی startup را حفظ کنید.** خطوط sys.path، environment و تنظیمات اختصاصی هاست را نگه دارید؛ فقط ساخت application را به صورت lazy تغییر دهید. نمونه زیر جای خطی مثل `from config.wsgi import application` یا `application = get_wsgi_application()` می‌نشیند، نه اینکه بعد از ساخت eager آن اضافه شود:

```python
import sys
sys.path.insert(0, '/home/daftard1/.local/lib/dana-shop-deploy')
from maintenance_wsgi import guard_lazy

def load_application():
    from config.wsgi import application
    return application

application = guard_lazy(load_application)
```

اگر startup فعلی کد دیگری برای ساخت برنامه دارد، همان کد را داخل load_application قرار دهید و callable را برگردانید. قبل از guard نباید Django/application وارد شود یا به DB وصل شوید؛ این شرط اجازه می‌دهد حتی با کد خراب، maintenance قبل از import اجرا شود و rollback قابل انجام بماند. اگر callable نام دیگری دارد ابتدا تنظیمات واقعی Passenger را بررسی کنید. دکمه **Restart** در Setup Python App را بزنید و سایت را ببینید. این فایل اختصاصی، `.htaccess`، `.env`، SQLite و media هیچ‌وقت از مخزن جایگزین نمی‌شوند.

آزمون guard را فقط در یک بازه maintenance کوتاه انجام دهید؛ انتشار نیست اما موقتاً سایت را 503 می‌کند:

```bash
touch /home/daftard1/.local/share/dana-shop/maintenance
curl -i https://daftardana.shop/
```

باید 503 و `X-Dana-Maintenance: 1` ببینید. سپس بلافاصله:

```bash
rm /home/daftard1/.local/share/dana-shop/maintenance
curl -I https://daftardana.shop/
```

باید دوباره ۲۰۰ شود. اگر CDN دارید، نباید پاسخ maintenance یا homepage قدیمی را cache کند. worker قبل از هر تغییر خطرناک همین guard را می‌آزماید؛ redirect پذیرفته نمی‌شود. `health_url` باید URL نهایی با پاسخ مستقیم ۲۰۰ باشد. endpoint webhook مستقل است تا هنگام maintenance هم کار کند.

## ۶. PHP روی endpoint مستقل HTTPS

در cPanel → **Domains → Create A New Domain** ساب‌دامنه `deploy.daftardana.shop` را بسازید. گزینه اشتراک document root با دامنه اصلی را خاموش کنید؛ document root پیشنهادی `/home/daftard1/deploy-public` است. آن را به Python App متصل نکنید. DNS باید به همین هاست اشاره کند و AutoSSL فعال باشد. در MultiPHP Manager نسخه پشتیبانی‌شده PHP حداقل 7.4، ترجیحاً نسخه پشتیبانی‌شده جدید هاست را انتخاب کنید. اگر ایجاد ساب‌دامنه یا PHP مجاز نیست، endpoint مستقل HTTPS را از پشتیبانی بخواهید؛ `.htaccess` سایت Python را کورکورانه تغییر ندهید.

```bash
mkdir -p /home/daftard1/deploy-public
cp /home/daftard1/repositories/dana-shop/deploy/webhook.php /home/daftard1/deploy-public/webhook.php
cp /home/daftard1/repositories/dana-shop/deploy/probe.php /home/daftard1/deploy-public/probe.php
chmod 644 /home/daftard1/deploy-public/*.php
curl --fail https://deploy.daftardana.shop/probe.php
```

باید JSON اجراشده ببینید، نه کد PHP یا دانلود فایل. مقادیر `php_executed`، `php_supported`، `hmac`، `flock`، `config_readable` و `private_queue_writable` باید true باشند. `exec_available_optional` و `proc_open_available_optional` صرفاً وضعیت را گزارش می‌کنند؛ false بودن آن‌ها مشکلی ندارد، چون PHP هیچ Shell اجرا نمی‌کند. اجرای واقعی subprocess با worker و Cron آزمایش می‌شود. اگر open_basedir مسیر خصوصی را بسته، پشتیبانی باید دسترسی همان حساب به همان مسیرها را تنظیم کند؛ secret را عمومی نکنید.

پس از آزمون:

```bash
rm /home/daftard1/deploy-public/probe.php
curl -i -X POST -H 'Content-Type: application/json' --data '{}' https://deploy.daftardana.shop/webhook.php
```

انتظار: HTTP 503 با `disabled`. GET باید 405 بدهد. اگر PHP CLI موجود است `php -l /home/daftard1/deploy-public/webhook.php` نیز اجرا کنید. نیازی به rewrite یا افزودن مسیر `/webhook` نیست. فقط فایل‌های PHP گیرنده عمومی‌اند؛ هیچ پوشه تنظیمات، tools، repo، state یا لاگ را در این document root کپی نکنید.

## ۷. ثبت وضعیت کد فعلی و نصب Cron، همچنان خاموش

وجود .env اجباری نیست. worker محیط را از production.env.json خصوصی و DJANGO_SETTINGS_MODULE صریح می‌گیرد؛ متغیرهای فقط داخل پنل خودکار به Cron منتقل نمی‌شوند. بخش ادامه از مرحله چهارم ابتدای راهنما را انجام دهید. تنظیمات production، Redis و پرداخت باید با Passenger یکسان باشند.

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py check
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py adopt
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py run
```

`check` فقط ابزار، مسیر و HTTP را می‌آزماید و بررسی می‌کند Python تنظیم‌شده واقعاً Python 3.11 همان virtualenv باشد؛ `adopt` فقط هش فایل‌های کد موجود را ثبت می‌کند. اگر فایل python3.11_bin باعث فعال‌شدن virtualenv نمی‌شود، مسیر صحیح executable را از دستور فعال‌سازی پنل بگیرید و مقدار python در config را اصلاح کنید. virtualenv باید pyvenv.cfg داشته باشد. `run` با gate خاموش منتشر نمی‌کند. adopt فقط یک‌بار است؛ manifest را برای دورزدن local changes بازنویسی نکنید. هر فایل داخل پوشه‌های runtime، به جز cache پایتون، کد مدیریت‌شده محسوب می‌شود و ممکن است در انتشار حذف شود. فایل‌های اختصاصی و داده را قبل از adopt بررسی و در مسیرهای محافظت‌شده نگه دارید.

در cPanel → **Cron Jobs** ابتدا آزمون موقت یک‌دقیقه‌ای بسازید:

```cron
* * * * * /opt/alt/python311/bin/python3.11 -c 'import subprocess; print(subprocess.check_output(["git", "--version"]).decode())' >> /home/daftard1/.local/share/dana-shop/logs/cron-probe.log 2>&1
```

بعد از یک دقیقه در File Manager لاگ را ببینید؛ باید نسخه Git ثبت شده باشد. سپس آزمون را حذف و Cron اصلی را جایگزین کنید. در فیلد Command فقط قسمت بعد از پنج ستاره را وارد کنید:

```cron
* * * * * /opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py run >> /home/daftard1/.local/share/dana-shop/logs/cron.log 2>&1
```

اگر حداقل فاصله مجاز هاست بیشتر است، با پشتیبانی و زمان انتظار Actions هماهنگ کنید. worker قطع‌شده خودکار از وسط کار ادامه نمی‌دهد؛ رکورد running یا maintenance مانع انتشار بعدی است تا اپراتور وضعیت را بررسی کند.

## ۸. GitHub، بدون فعال‌سازی

در Repository → Settings → Secrets and variables → Actions → **Secrets**:

| Repository Secret | مقدار |
| --- | --- |
| `DEPLOY_WEBHOOK_URL` | `https://deploy.daftardana.shop/webhook.php` |
| `DEPLOY_WEBHOOK_SECRET` | محتوای تک‌خطی فایل خصوصی `webhook.secret`، بدون newline آخر |

Secret را از File Manager با اتصال امن پنل بخوانید، فقط به GitHub Secret منتقل کنید و در چت نفرستید. در **Variables** مقدار `DEPLOY_ENABLED=false` و در تنظیمات هاست هم false بماند.

**در Settings → Webhooks هیچ push webhook نسازید.** درخواست را job موفق Actions می‌فرستد، نه push مستقیم گیت‌هاب. webhook قدیمی push، auto-pull قبلی و PHP قدیمی را اگر دارید غیرفعال و از دسترس عمومی خارج کنید.

پیشنهاد: روی main ruleset یا branch protection بگذارید و check `Django checks and tests` را اجباری کنید. تغییر workflow نیز باید review شود. HMAC به دارنده secret اعتماد می‌کند؛ API check هم موفقیت job مشخص را تأیید می‌کند، نه ایمن‌بودن تغییر خود workflow را.

**تا اینجا پایان تنظیمات فعلی است؛ انتشار واقعی خاموش می‌ماند.**

## فعال‌سازی در آینده؛ اکنون اجرا نکنید

فقط پس از تأیید guard، quota، بکاپ، API، PHP و Cron و انتخاب زمان انتشار:

1. نویسنده‌های دیگر DB را موقتاً متوقف کنید و از تخلیه درخواست‌های جاری مطمئن شوید.
2. `DEPLOY_ENABLED` هاست در config.json را true کنید.
3. Repository variable گیت‌هاب را `true` کنید.
4. Actions → CI / CD → Run workflow → main را اجرا کنید. همان نسخه دوباره تست می‌شود.
5. لاگ خصوصی و نتیجه Actions و سپس صفحه محصول، ورود و سبد خرید را بررسی کنید؛ آزمون پرداخت را طبق روش امن کسب‌وکارتان انجام دهید.

اگر main جلو رفته باشد، درخواست قدیمی superseded و job آن ناموفق می‌شود؛ نسخه جدید باید تست و منتشر شود. SHA موفق، failed، running یا rolled_back خودکار دوباره اجرا نمی‌شود. برای retry معمولاً مشکل را با commit جدید رفع کنید؛ صف یا بکاپ را کورکورانه پاک نکنید.

## بکاپ، لاگ و حفاظت فایل‌ها

- `logs/<SHA>.log`: خروجی فرمان‌ها و traceback؛ خصوصی و حاوی اطلاعات عملیاتی.
- `queue/<SHA>.json`: وضعیت queued، running، success، failed، superseded یا rolled_back.
- `manifest.json`: SHA نصب‌شده و هش کد. تغییر محلی فایل مدیریت‌شده انتشار بعدی را متوقف می‌کند.
- `backups/<SHA>/code/` و manifest: کد پیشین؛ venv/: کپی کامل virtualenv؛ database.sql یا db.sqlite3: snapshot دیتابیس؛ database.json: backend، fingerprint مقصد و checksum؛ host-data.tar.gz: media و تنظیمات داخل app. private-production.tar.gz نیز از پوشه خصوصی تنظیمات بکاپ می‌گیرد؛ این فایل‌ها خودکار بازیابی نمی‌شوند و نسخه خارج از هاست هم لازم است.
- `complete` یعنی snapshotهای اولیه کامل شده‌اند؛ `migration-started` یعنی migration ممکن است بخشی یا همه تغییرات DB را انجام داده باشد.
- پوشه‌های runtime صریحاً در worker فهرست شده‌اند. `.github`، `deploy`، مستندات و zipها وارد app نمی‌شوند. برای app جدید، فهرست runtime و ابزار خصوصی نصب‌شده را با review به‌روز کنید.
- `.env`، `.htaccess`، `passenger_wsgi.py`، `local_settings.py`، media، SQLite، staticfiles، tmp، `.git` و virtualenv از Git کپی یا حذف نمی‌شوند. staticfiles فقط با collectstatic تغییر می‌کند؛ پاک‌سازی فایل‌های قدیمی آن انجام نمی‌شود. symlink و برخورد فایل/دایرکتوری در مسیر کد باعث توقف می‌شود.
- ابزار خصوصی و PHP خودکار از مخزن جایگزین نمی‌شوند؛ نصب نسخه جدید آن‌ها باید پس از CI و review، با gateهای خاموش و بدون worker فعال انجام شود.

## Rollback و بازیابی خطا

بازگشت خودکار DB انجام نمی‌شود؛ ممکن است سفارش جدید حذف شود. خطای بعد از شروع maintenance آن را روشن نگه می‌دارد. اول هر دو gate را false کنید و Cron اصلی را موقتاً غیرفعال کنید. اگر worker فعال است منتظر پایان/توقف کنترل‌شده بمانید؛ rollback هم از همان lock استفاده می‌کند. فرمان اپراتور در زمان اشغال lock با خطای روشن متوقف می‌شود؛ لاگ و وضعیت را بررسی کنید.

برای **بازگشت عادی کد بدون بازگشت داده**، روی کامپیوتر commit مشکل‌دار را با `git revert` برگردانید، CI را بگذرانید و نسخه اصلاحی را در زمان مجاز منتشر کنید. schema باید سازگار باشد؛ این راه پس از انتشار سالم و برگشت ترافیک ترجیح دارد.

اگر انتشار شکست خورده و maintenance فعال مانده، شناسه بکاپ **SHA انتشار مشکل‌دار** است؛ بکاپ وضعیت قبل از آن انتشار را دارد:

```bash
FAILED_SHA='REPLACE_WITH_40_CHARACTER_FAILED_COMMIT_SHA'
ls -la /home/daftard1/.local/share/dana-shop/backups/"$FAILED_SHA"
cat /home/daftard1/.local/share/dana-shop/queue/"$FAILED_SHA".json
```

اگر complete یا incoming.json وجود ندارد، بکاپ ناقص است یا نصب شروع نشده؛ از روی لاگ و بکاپ کامل اولیه بررسی کنید. اگر migration-started وجود ندارد، بازگشت کد و virtualenv بدون تغییر DB:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py rollback "$FAILED_SHA"
```

اگر migration شروع شده، فرمان بالا عمداً متوقف می‌شود. ابتدا schema، لاگ و سفارش‌های احتمالی بعد از بکاپ را بررسی کنید. **فقط با پذیرش بازگشت داده به لحظه بکاپ و توقف همه نویسنده‌های DB**:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py rollback "$FAILED_SHA" --restore-db --confirm-db-restore "$FAILED_SHA"
```

فرمان ابتدا DB فعلی را در پوشه pre-restore-* حفظ می‌کند، سپس برای MySQL جدول‌ها و viewهای مقصد بازسازی و dump وارد می‌شود؛ برای SQLite از API backup استفاده می‌شود. کد و virtualenv قبلی و collectstatic بازیابی می‌شوند. media و تنظیمات هاست خودکار برنمی‌گردند. لاگ در logs/operator-*.log نوشته می‌شود و maintenance روشن می‌ماند.

بعد از بررسی نتیجه، برای بازکردن سایت:

```bash
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py resume
curl -I https://daftardana.shop/
```

resume ابتدا هش manifest و check Django را کنترل می‌کند؛ اگر health check شکست بخورد maintenance را دوباره روشن می‌کند. رکورد انتشار rollbackشده rolled_back می‌شود. اگر اجرای قطع‌شده پیش از بکاپ رکورد running باقی گذاشته، فقط بعد از بررسی نبود worker فعال و سلامت app با ویرایشگر آن را failed کنید؛ به queued برنگردانید. پس از رفع علت، commit جدید و انتشار تازه انجام دهید.

آرشیو host-data فقط برای بازیابی دستی هدفمند است؛ آن را کلی روی سایت فعال extract نکنید. خرابی storage یا بکاپ ناقص نیازمند بکاپ کامل cPanel/خارج از هاست و هماهنگی پشتیبانی است.

## اعتبارسنجی و موارد نیازمند آزمون هاست

تست‌ها با `python -m unittest discover -s deploy/tests -v` اجرا می‌شوند: بردار مرجع HMAC، تطبیق CI و SHA، محافظت مسیرها، بکاپ و rollback کد/virtualenv/SQLite و حفظ media/تنظیمات. با PHP CLI، گیرنده واقعی نیز برای امضا، timestamp، branch، SHA، تکرار و gate آزموده می‌شود. CI نصب PHP CLI، lint و اجرای تست‌ها را الزامی کرده است. روی Windows بدون PHP فقط تست‌های HTTP آن skip می‌شوند.

PHP وب، دسترسی filesystem، Shell در Cron، Python پایه، SSL، quota و زمان مجاز پردازش و restart واقعی Passenger فقط روی همین هاست تأیید می‌شوند. health check پاسخ اپلیکیشن را می‌سنجد؛ اثبات نسخه همه processهای Passenger یا درستی پرداخت نیست. لاگ، SHA manifest و آزمون عملی بعد از restart را کنار هم بررسی کنید.

منابع:

- [آموزش پارس وب سرور](https://parswebserver.com/git-version-control/)
- [Git Version Control و مسیر خالی در cPanel](https://docs.cpanel.net/cpanel/files/git-version-control/)
- [اعتبارسنجی HMAC-SHA256 گیت‌هاب](https://docs.github.com/en/webhooks/using-webhooks/validating-webhook-deliveries)
- [REST API: workflow runs](https://docs.github.com/en/rest/actions/workflow-runs)
- [REST API: workflow jobs](https://docs.github.com/en/rest/actions/workflow-jobs)
