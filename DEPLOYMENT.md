# CI/CD بدون SSH ورودی؛ cPanel پارس وب سرور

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
6. قبل از تغییرات، guard سایت را maintenance می‌کند و پاسخ 503 با header اختصاصی را بررسی می‌کند. بعد از مهلت تخلیه درخواست‌های جاری، از کد، SQLite، virtualenv، media و تنظیمات هاست بکاپ می‌گیرد. سپس فقط فایل‌های runtime مدیریت‌شده همان SHA نصب می‌شوند؛ pip، check، migrate، collectstatic، restart Passenger و بررسی HTTP اجرا می‌شوند.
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

quota حساب را هم در cPanel بررسی کنید؛ df فقط فضای کل filesystem را نشان می‌دهد. هر انتشار یک کپی کامل virtualenv، media، SQLite و کد مدیریت‌شده می‌سازد. فضای کافی برای چند نسخه و نسخه خارج از هاست لازم است؛ بکاپ‌ها خودکار پاک نمی‌شوند. tar بالا بکاپ اولیه است؛ snapshot تراکنشی دیتابیس فعال به SQLite online backup یا توقف نوشتن نیاز دارد.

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
cp /home/daftard1/repositories/dana-shop/deploy/maintenance_wsgi.py /home/daftard1/.local/lib/dana-shop-deploy/
cp /home/daftard1/repositories/dana-shop/deploy/config.example.json /home/daftard1/.config/dana-shop/config.json
chmod 600 /home/daftard1/.local/lib/dana-shop-deploy/*.py
chmod 600 /home/daftard1/.config/dana-shop/config.json
/opt/alt/python311/bin/python3.11 -c 'import secrets; from pathlib import Path; Path("/home/daftard1/.config/dana-shop/webhook.secret").write_text(secrets.token_hex(32)+"\n")'
chmod 600 /home/daftard1/.config/dana-shop/webhook.secret
```

`config.json` مسیرهای واقعی شما را دارد؛ بررسی کنید `DEPLOY_ENABLED` همچنان `false` باشد. `drain_seconds` را برای طولانی‌ترین درخواست واقعی بیشتر از ۳۰ ثانیه بگذارید. اگر SQLite در مسیر دیگری است یا backend عوض شده، worker متوقف می‌شود؛ قبل از فعال‌سازی backup متناسب با آن باید پیاده شود.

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

`.env` واقعی باید داخل app وجود داشته باشد و تنظیمات production، Redis و پرداخت درست باشند. متغیرهای اختصاصی پنل ممکن است به Cron نرسند؛ آن‌ها را با دقت در `.env` خصوصی app هماهنگ کنید. worker همیشه settings اصلی و DEBUG=false را استفاده می‌کند.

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
- `backups/<SHA>/code/` و manifest: کد قبل از انتشار؛ `venv/`: کپی کامل virtualenv با symlinkها؛ `db.sqlite3`: snapshot سازگار؛ `host-data.tar.gz`: media و تنظیمات موجود.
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
/opt/alt/python311/bin/python3.11 /home/daftard1/.local/lib/dana-shop-deploy/worker.py rollback "$FAILED_SHA" --restore-db
```

فرمان ابتدا DB فعلی را با نام `pre-rollback-*.sqlite3` حفظ می‌کند، سپس snapshot SQLite را با API backup به DB موجود برمی‌گرداند؛ کد و virtualenv قبلی و collectstatic بازیابی می‌شوند. media و تنظیمات هاست خودکار برنمی‌گردند. لاگ اپراتور در `logs/operator-*.log` نوشته می‌شود. maintenance بعد از rollback روشن می‌ماند.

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
